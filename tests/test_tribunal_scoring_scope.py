import json
from datetime import datetime, timezone
import os
import tempfile
import unittest
from types import MappingProxyType

from gnomon.cli.accumulator import Accumulator
from gnomon.cli.local import _accumulate, _source_session_ids
from gnomon.sources.codex import CodexSessionRoles
from gnomon.sources.codex_exec_links import CodexExecLinkIndex
from tests.test_codex_exec_workers import _claude_events, _codex_rows


def _write_native_children(root, count):
    """One rollout file per native thread_spawn Codex child (not a codex exec worker)."""
    sources = []
    for i in range(count):
        rows = _codex_rows(originator="codex_cli_rs", native_parent="parent-thread",
                           started=f"2026-06-01T12:0{i}:05Z")
        rows[0]["payload"]["id"] = f"native-{i}"
        path = os.path.join(root, f"native-{i}.jsonl")
        with open(path, "w", encoding="utf-8") as fh:
            fh.writelines(json.dumps(row) + "\n" for row in rows)
        sources.append(("codex", path, "codex"))
    return sources


def _write_codex_rollouts(root, rows_by_name):
    sources = []
    for name, rows in rows_by_name.items():
        path = os.path.join(root, f"{name}.jsonl")
        with open(path, "w", encoding="utf-8") as fh:
            fh.writelines(json.dumps(row) + "\n" for row in rows)
        sources.append(("codex", path, "codex"))
    return sources


def _scored(sources):
    preflight = _source_session_ids(sources, None, None, {})
    result = _accumulate(sources, None, None, {}, False, verbose=False)
    stats = result[0] if isinstance(result, tuple) else result
    return preflight, stats


class TestCodexSessionRoles(unittest.TestCase):
    def test_only_ids_never_seen_outside_a_subagent_rollout_are_subagents(self):
        roles = CodexSessionRoles()
        roles.observe("codex", {"sessionId": "child", "isSidechain": True})
        roles.observe("codex", {"sessionId": "forked-parent", "isSidechain": True})
        roles.observe("codex", {"sessionId": "forked-parent", "isSidechain": False})
        roles.observe("codex", {"sessionId": "bad", "isSidechain": True})
        roles.observe("codex", {"sessionId": "bad", "__bad__": True})
        roles.observe("claude", {"sessionId": "claude-child", "isSidechain": True})
        self.assertEqual(roles.subagent_only(), {"child", "bad"})


class TestPreflightMatchesScoringSessions(unittest.TestCase):
    def test_native_subagent_sessions_are_not_developer_sessions(self):
        # A Codex subagent is the agent's delegate, like a Claude subagent: its work
        # counts, but it adds no session of its own, in preflight or in scoring.
        with tempfile.TemporaryDirectory() as root:
            preflight, stats = _scored(_write_native_children(root, 3))
        self.assertEqual(stats["corpus"]["sources"]["codex"]["sessions"], 0)
        self.assertEqual(stats["volume"]["total_sessions"], 0)
        self.assertEqual(stats["volume"]["tool_calls_total"], 3)
        self.assertEqual(len(preflight.get("codex", ())), 0)

    def test_month_counts_leave_native_subagents_out_too(self):
        root = _codex_rows(originator="codex_vscode")
        root[0]["payload"]["id"] = "root-1"
        root[0]["payload"]["source"] = "vscode"
        with tempfile.TemporaryDirectory() as tmp:
            sources = (_write_native_children(tmp, 2)
                       + _write_codex_rollouts(tmp, {"root": root}))
            _preflight, stats = _scored(sources)
            result = _accumulate(sources, None, None, {}, False, verbose=False)
        self.assertEqual(stats["volume"]["total_sessions"], 1)
        self.assertEqual([m["sessions"] for m in stats["progression"]["monthly"]], [1])
        # The per-month ids the coverage index reads.
        self.assertEqual(result[1]["month_sessions"], {"2026-06": {"root-1"}})

    def test_a_native_subagent_keeps_its_tool_calls_and_skills(self):
        rows = _codex_rows(originator="codex_vscode", native_parent="parent-thread")
        rows[0]["payload"]["id"] = "native-skill"
        rows[3]["payload"]["arguments"] = json.dumps(
            {"cmd": "cat /Users/u/.codex/skills/code-review/SKILL.md"})
        with tempfile.TemporaryDirectory() as root:
            _preflight, stats = _scored(_write_codex_rollouts(root, {"native": rows}))
        self.assertEqual(stats["corpus"]["sources"]["codex"]["sessions"], 0)
        self.assertEqual(stats["volume"]["tool_calls_total"], 1)
        self.assertEqual((stats["stack"]["skills_total"], stats["stack"]["skills_distinct"]),
                         (1, 1))

    def test_a_forked_subagent_does_not_hide_its_parent_session(self):
        # A forked subagent replays its parent's session_meta last, so its events carry
        # the parent's id; the parent is still the developer's session.
        parent = _codex_rows(originator="codex_vscode")
        parent[0]["payload"]["id"] = "parent-thread"
        parent[0]["payload"]["source"] = "vscode"
        child = _codex_rows(originator="codex_vscode", native_parent="parent-thread",
                            started="2026-06-01T12:05:00Z")
        child[0]["payload"]["id"] = "child-thread"
        child.insert(1, {"type": "session_meta", "timestamp": "2026-06-01T12:05:00Z",
                         "payload": {"id": "parent-thread", "source": "vscode"}})
        for order in (("child", "parent"), ("parent", "child")):
            rows = {"parent": parent, "child": child}
            with tempfile.TemporaryDirectory() as root:
                preflight, stats = _scored(_write_codex_rollouts(
                    root, {name: rows[name] for name in order}))
            self.assertEqual(stats["corpus"]["sources"]["codex"]["sessions"], 1, order)
            self.assertEqual(stats["volume"]["total_sessions"], 1, order)
            self.assertEqual(len(preflight.get("codex", ())), 1, order)

    def test_window_session_numerators_leave_native_subagents_out_like_the_months(self):
        # A subagent that plans adds no plan session: the window numerator stays inside
        # total_sessions and equals the per-month one.
        child = _codex_rows(originator="codex_vscode", native_parent="parent-thread")
        child[0]["payload"]["id"] = "native-planner"
        child[3]["payload"].update(name="update_plan", arguments=json.dumps(
            {"plan": [{"step": "x", "status": "pending"}]}))
        root = _codex_rows(originator="codex_vscode")
        root[0]["payload"]["id"] = "root-1"
        root[0]["payload"]["source"] = "vscode"
        with tempfile.TemporaryDirectory() as tmp:
            _preflight, stats = _scored(
                _write_codex_rollouts(tmp, {"child": child, "root": root}))
        self.assertEqual(stats["volume"]["total_sessions"], 1)
        self.assertEqual(stats["behavior"]["plan_sessions"], 0)
        self.assertEqual([m["stats_full"]["behavior"]["plan_sessions"]
                          for m in stats["_scoring_monthly_full"]], [0])

    def test_session_minutes_leave_native_subagents_out(self):
        # The average and median describe the sessions total_sessions counts.
        child = _codex_rows(originator="codex_vscode", native_parent="parent-thread")
        child[0]["payload"]["id"] = "native-1"
        root = _codex_rows(originator="codex_vscode")
        root[0]["payload"]["id"] = "root-1"
        root[0]["payload"]["source"] = "vscode"
        for row in root[3:]:
            row["timestamp"] = "2026-06-01T12:10:05Z"
        with tempfile.TemporaryDirectory() as tmp:
            _preflight, stats = _scored(
                _write_codex_rollouts(tmp, {"child": child, "root": root}))
        self.assertEqual(stats["volume"]["total_sessions"], 1)
        self.assertEqual((stats["behavior"]["avg_session_minutes"],
                          stats["behavior"]["median_session_minutes"]), (10.0, 10.0))

    def test_a_parent_seen_outside_the_window_keeps_its_forked_work_in_it(self):
        # The parent's own events fall before the window; inside it, only its forked
        # subagent works under the parent's id. Roles are judged on every event, so the
        # parent stays a session in scoring and preflight alike.
        parent = _codex_rows(originator="codex_vscode", started="2026-05-20T12:00:00Z")
        parent[0]["payload"]["id"] = "parent-thread"
        parent[0]["payload"]["source"] = "vscode"
        child = _codex_rows(originator="codex_vscode", native_parent="parent-thread",
                            started="2026-06-01T12:05:00Z")
        child[0]["payload"]["id"] = "child-thread"
        child.insert(1, {"type": "session_meta", "timestamp": "2026-06-01T12:05:00Z",
                         "payload": {"id": "parent-thread", "source": "vscode"}})
        since = datetime(2026, 6, 1, tzinfo=timezone.utc)
        until = datetime(2026, 6, 30, 23, 59, tzinfo=timezone.utc)
        with tempfile.TemporaryDirectory() as root:
            sources = _write_codex_rollouts(root, {"parent": parent, "child": child})
            preflight = _source_session_ids(sources, since, until, {})
            result = _accumulate(sources, since, until, {}, False, verbose=False)
        stats = result[0] if isinstance(result, tuple) else result
        self.assertEqual(stats["corpus"]["sources"]["codex"]["sessions"], 1)
        self.assertEqual(len(preflight.get("codex", ())), 1)

    def test_a_guardian_session_is_not_a_developer_session(self):
        rows = _codex_rows(originator="codex_vscode")
        rows[0]["payload"]["id"] = "guardian-1"
        rows[0]["payload"]["source"] = {"subagent": {"other": "guardian"}}
        with tempfile.TemporaryDirectory() as root:
            preflight, stats = _scored(_write_codex_rollouts(root, {"guardian": rows}))
        self.assertEqual(stats["corpus"]["sources"]["codex"]["sessions"], 0)
        self.assertEqual(stats["volume"]["tool_calls_total"], 1)
        self.assertEqual(len(preflight.get("codex", ())), 0)

    @staticmethod
    def _codex_writer(sid, started, **kw):
        """A Codex rollout that edits two code files, enough for a change session."""
        rows = _codex_rows(originator="codex_vscode", started=started, **kw)
        rows[0]["payload"]["id"] = sid
        first, second = rows[3], json.loads(json.dumps(rows[3]))
        for n, row in enumerate((first, second)):
            row["payload"].update(name="apply_patch", call_id=f"patch-{n}",
                                  arguments=json.dumps({"path": f"src/{sid}_{n}.py",
                                                        "patch": "x = 1\n"}))
        rows.insert(4, second)
        return rows

    def test_a_native_subagent_change_belongs_to_its_parent_change_session(self):
        # Like a Claude subagent, a spawned Codex agent's code write is its parent's
        # change: one eligible change session, not two.
        parent = self._codex_writer("parent-thread", "2026-06-01T12:00:05Z")
        parent[0]["payload"]["source"] = "vscode"
        child = self._codex_writer("child-thread", "2026-06-01T12:05:00Z",
                                   native_parent="parent-thread")
        with tempfile.TemporaryDirectory() as tmp:
            _preflight, stats = _scored(
                _write_codex_rollouts(tmp, {"parent": parent, "child": child}))
        self.assertEqual(stats["volume"]["total_sessions"], 1)
        self.assertEqual(stats["behavior"]["eligible_change_sessions"], 1)
        self.assertEqual(
            [m["stats_full"]["behavior"]["eligible_change_sessions"]
             for m in stats["_scoring_monthly_full"]], [1])

    def test_an_agent_spawned_by_a_spawned_agent_joins_the_root_session(self):
        # Root R spawns agent A, which spawns agent B. B's change is R's change, not a
        # change session for A, which is no developer session.
        root = self._codex_writer("root-thread", "2026-06-01T12:00:05Z")
        root[0]["payload"]["source"] = "vscode"
        middle = _codex_rows(originator="codex_vscode", native_parent="root-thread",
                             started="2026-06-01T12:03:00Z")
        middle[0]["payload"]["id"] = "middle-thread"
        leaf = self._codex_writer("leaf-thread", "2026-06-01T12:05:00Z",
                                  native_parent="middle-thread")
        for order in (("leaf", "middle", "root"), ("root", "middle", "leaf")):
            rows = {"root": root, "middle": middle, "leaf": leaf}
            with tempfile.TemporaryDirectory() as tmp:
                _preflight, stats = _scored(_write_codex_rollouts(
                    tmp, {name: rows[name] for name in order}))
            self.assertEqual(stats["behavior"]["eligible_change_sessions"], 1, order)
            self.assertEqual(
                [m["stats_full"]["behavior"]["eligible_change_sessions"]
                 for m in stats["_scoring_monthly_full"]], [1], order)

    def test_an_agent_spawned_by_a_forked_agent_joins_the_root_session(self):
        # Forked agent F of root R replays R's session_meta, so F's own work is filed
        # under R; an agent F spawns names F's thread id, and must reach R as well.
        root = self._codex_writer("root-thread", "2026-06-01T12:00:05Z")
        root[0]["payload"]["source"] = "vscode"
        forked = _codex_rows(originator="codex_vscode", native_parent="root-thread",
                             started="2026-06-01T12:03:00Z")
        forked[0]["payload"]["id"] = "forked-thread"
        forked.insert(1, {"type": "session_meta", "timestamp": "2026-06-01T12:03:00Z",
                          "payload": {"id": "root-thread", "source": "vscode"}})
        leaf = self._codex_writer("leaf-thread", "2026-06-01T12:05:00Z",
                                  native_parent="forked-thread")
        with tempfile.TemporaryDirectory() as tmp:
            _preflight, stats = _scored(_write_codex_rollouts(
                tmp, {"root": root, "forked": forked, "leaf": leaf}))
        self.assertEqual(stats["behavior"]["eligible_change_sessions"], 1)
        self.assertEqual(
            [m["stats_full"]["behavior"]["eligible_change_sessions"]
             for m in stats["_scoring_monthly_full"]], [1])

    def test_a_native_subagent_test_run_covers_its_parent_change(self):
        # The parent writes the code; the agent it spawned runs the tests afterwards.
        parent = self._codex_writer("parent-thread", "2026-06-01T12:00:05Z")
        parent[0]["payload"]["source"] = "vscode"
        child = _codex_rows(originator="codex_vscode", native_parent="parent-thread",
                            started="2026-06-01T12:05:00Z")
        child[0]["payload"]["id"] = "child-thread"
        child[3]["payload"].update(call_id="test-call",
                                   arguments=json.dumps({"cmd": "pytest"}))
        child.insert(4, {"type": "response_item", "timestamp": "2026-06-01T12:05:00Z",
                         "payload": {"type": "function_call_output", "call_id": "test-call",
                                     "output": {"success": True}}})
        with tempfile.TemporaryDirectory() as tmp:
            _preflight, stats = _scored(
                _write_codex_rollouts(tmp, {"parent": parent, "child": child}))
        self.assertEqual((stats["behavior"]["eligible_change_sessions"],
                          stats["behavior"]["test_covered_change_sessions"]), (1, 1))

    def test_a_root_codex_session_still_counts(self):
        rows = _codex_rows(originator="codex_vscode")
        rows[0]["payload"]["id"] = "root-1"
        rows[0]["payload"]["source"] = "vscode"
        with tempfile.TemporaryDirectory() as root:
            preflight, stats = _scored(_write_codex_rollouts(root, {"root": rows}))
        self.assertEqual(stats["corpus"]["sources"]["codex"]["sessions"], 1)
        self.assertEqual(stats["volume"]["total_sessions"], 1)
        self.assertEqual(len(preflight.get("codex", ())), 1)


def _edit_then_test(acc, sid, src, linked=False):
    acc.begin_file(src, f"/tmp/{sid}.jsonl")
    for i, name in enumerate(("Edit", "Edit", "Bash")):
        inp = ({"file_path": f"/r/{i}.py", "new_string": "x", "old_string": ""}
               if name == "Edit" else {"command": "python3 -m pytest"})
        acc.observe({"type": "assistant", "sessionId": sid, "isSidechain": linked,
                     "cwd": "/r", "timestamp": f"2026-12-03T12:00:0{i}Z",
                     "message": {"role": "assistant", "model": "gpt-5", "content": [
                         {"type": "tool_use", "id": f"{sid}-{i}", "name": name,
                          "input": inp}]}}, None, None)


def _month_eligible(monthly):
    return {entry["month"]: entry["stats_full"]["behavior"]["eligible_change_sessions"]
            for entry in monthly}


class TestPerSourceMonthlyExcludesLinkedChildren(unittest.TestCase):
    def test_codex_month_slice_drops_linked_child_buckets(self):
        links = CodexExecLinkIndex(MappingProxyType({"child": ("parent", "call")}),
                                   frozenset({("parent", "call")}))
        acc = Accumulator(codex_exec_links=links)
        _edit_then_test(acc, "child", "codex", linked=True)
        corpus = acc.to_monthly(None, False, False)
        self.assertEqual(_month_eligible(corpus), {"2026-12": 1})
        monthly = acc.to_source_stats("codex", None, None)["_scoring_monthly_full"]
        self.assertEqual(_month_eligible(monthly), {"2026-12": 0})

    def test_non_codex_month_slice_keeps_linked_child_buckets(self):
        links = CodexExecLinkIndex(MappingProxyType({"child": ("parent", "call")}),
                                   frozenset({("parent", "call")}))
        acc = Accumulator(codex_exec_links=links)
        _edit_then_test(acc, "child", "codex", linked=True)
        acc.begin_file("claude", "/tmp/parent.jsonl")
        monthly = acc.to_source_stats("claude", None, None)["_scoring_monthly_full"]
        self.assertEqual(_month_eligible(monthly), {"2026-12": 1})


def _spawned_edits(acc, sid, spawner):
    """A Codex agent spawned by `spawner` that edits two code files."""
    acc.begin_file("codex", f"/tmp/{sid}.jsonl")
    for i in range(2):
        acc.observe({"type": "assistant", "sessionId": sid, "isSidechain": True,
                     "codexParentThreadId": spawner, "cwd": "/r",
                     "timestamp": f"2026-12-03T12:01:0{i}Z",
                     "message": {"role": "assistant", "model": "gpt-5", "content": [
                         {"type": "tool_use", "id": f"{sid}-{i}", "name": "Edit",
                          "input": {"file_path": f"/r/{sid}{i}.py", "new_string": "x",
                                    "old_string": ""}}]}}, None, None)


class TestAgentsSpawnedByCodexExecWorkers(unittest.TestCase):
    def test_an_agent_spawned_by_a_linked_worker_joins_the_claude_parent(self):
        links = CodexExecLinkIndex(MappingProxyType({"worker": ("parent", "call")}),
                                   frozenset({("parent", "call")}))
        acc = Accumulator(codex_exec_links=links)
        _edit_then_test(acc, "parent", "claude")
        _spawned_edits(acc, "agent", "worker")
        _spawned_edits(acc, "grand-agent", "agent")     # two hops from the worker
        self.assertEqual(_month_eligible(acc.to_monthly(None, False, False)),
                         {"2026-12": 1})
        moved = [f for f in acc.session_ordered_tools[("claude", "parent")]
                 if f["_session_key"][0] == "codex"]
        self.assertEqual(len(moved), 4)
        self.assertTrue(all(f["_linked_codex_exec_child"] for f in moved))
        # The Codex partition leaves it to the Claude parent, as it does the worker's.
        codex = Accumulator(codex_exec_links=links)
        _spawned_edits(codex, "agent", "worker")
        monthly = codex.to_source_stats("codex", None, None)["_scoring_monthly_full"]
        self.assertEqual(_month_eligible(monthly), {"2026-12": 0})

    def test_the_claude_partition_adopts_a_worker_spawned_agent_test_run(self):
        links = CodexExecLinkIndex(MappingProxyType({"worker": ("parent", "call")}),
                                   frozenset({("parent", "call")}))
        claude, codex = (Accumulator(codex_exec_links=links) for _ in range(2))
        claude.begin_file("claude", "/tmp/parent.jsonl")
        for i in range(2):
            claude.observe({"type": "assistant", "sessionId": "parent", "isSidechain": False,
                            "cwd": "/r", "timestamp": f"2026-12-03T12:00:0{i}Z",
                            "message": {"role": "assistant", "model": "claude", "content": [
                                {"type": "tool_use", "id": f"p-{i}", "name": "Edit",
                                 "input": {"file_path": f"/r/p{i}.py", "new_string": "x",
                                           "old_string": ""}}]}}, None, None)
        codex.begin_file("codex", "/tmp/agent.jsonl")
        base = {"sessionId": "agent", "isSidechain": True, "codexParentThreadId": "worker",
                "cwd": "/r", "timestamp": "2026-12-03T12:01:00Z"}
        codex.observe({**base, "type": "assistant", "message": {
            "role": "assistant", "model": "gpt-5", "content": [
                {"type": "tool_use", "id": "t", "name": "Bash",
                 "input": {"command": "python3 -m pytest"}}]}}, None, None)
        codex.observe({**base, "type": "user", "message": {"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": "t", "is_error": False}]}}, None, None)
        claude.adopt_linked_worker_facts(codex)
        behavior = claude.to_source_stats("claude", None, None)["behavior"]
        self.assertEqual((behavior["eligible_change_sessions"],
                          behavior["test_covered_change_sessions"]), (1, 1))

    def test_an_agent_spawned_by_an_orphan_worker_adds_no_change_session(self):
        links = CodexExecLinkIndex(MappingProxyType({}), frozenset(),
                                   orphans=frozenset({"orphan"}))
        acc = Accumulator(codex_exec_links=links)
        _spawned_edits(acc, "agent", "orphan")
        self.assertEqual(_month_eligible(acc.to_monthly(None, False, False)),
                         {"2026-12": 0})


class TestPlanSkillShellReads(unittest.TestCase):
    PATH = "~/.claude/skills/writing-plans/SKILL.md"

    def _plan(self, command):
        return Accumulator._fact_plan_skill("Bash", {"command": command}, {})

    def test_cat_of_planning_skill_counts(self):
        self.assertTrue(self._plan(f"cat {self.PATH}"))

    def test_git_diff_of_planning_skill_does_not_count(self):
        self.assertFalse(self._plan(f"git diff {self.PATH}"))

    def test_redirect_into_planning_skill_does_not_count(self):
        self.assertFalse(self._plan(f"cat draft.md > {self.PATH}"))

    def test_grep_of_planning_skill_does_not_count(self):
        self.assertFalse(self._plan(f"grep -n Steps {self.PATH}"))



def _codex_skill_read(acc, sid, ts, *, sidechain):
    acc.observe({"type": "assistant", "sessionId": sid, "isSidechain": sidechain,
                 "cwd": "/r", "timestamp": ts,
                 "message": {"role": "assistant", "model": "gpt-5", "content": [
                     {"type": "tool_use", "id": f"{sid}-{ts}", "name": "Bash",
                      "input": {"command": "cat ~/.codex/skills/writing-plans/SKILL.md"}}]}},
                None, None)


class TestRepeatShellSkillReadKeepsPlanningSignal(unittest.TestCase):
    def test_later_eligible_read_still_credits_planning(self):
        acc = Accumulator()
        acc.begin_file("codex", "/tmp/s.jsonl")
        _codex_skill_read(acc, "s", "2026-12-03T12:00:00Z", sidechain=True)
        _codex_skill_read(acc, "s", "2026-12-03T12:00:05Z", sidechain=False)
        self.assertIn(("codex", "s"), acc.planning_skill_sessions)
        self.assertEqual(acc.skill_counter["writing-plans"], 1)

    def test_two_eligible_reads_count_once(self):
        acc = Accumulator()
        acc.begin_file("codex", "/tmp/s.jsonl")
        _codex_skill_read(acc, "s", "2026-12-03T12:00:00Z", sidechain=False)
        _codex_skill_read(acc, "s", "2026-12-03T12:00:05Z", sidechain=False)
        self.assertIn(("codex", "s"), acc.planning_skill_sessions)
        self.assertEqual(acc.skill_counter["writing-plans"], 1)



class TestLinkedWorkerRoutingPerSource(unittest.TestCase):
    def test_source_partitions_keep_routing_measured(self):
        with tempfile.TemporaryDirectory() as root:
            cpath, xpath = os.path.join(root, "claude.jsonl"), os.path.join(root, "codex.jsonl")
            for path, rows in ((cpath, _claude_events()), (xpath, _codex_rows())):
                with open(path, "w", encoding="utf-8") as fh:
                    fh.writelines(json.dumps(row) + "\n" for row in rows)
            stats, narrative = _accumulate(
                [("codex", xpath, "codex"), ("claude", cpath, "claude")],
                None, None, None, False, verbose=False)
        by_source = narrative["_per_source_stats"]
        self.assertEqual(stats["behavior"]["linked_model_routing_state"], "measured")
        self.assertEqual(by_source["claude"]["behavior"]["linked_model_routing_state"],
                         "measured")
        # The linked worker belongs to its Claude parent, so Codex has no pair left to
        # judge. "measured" means no routing link was left incomplete; zero pairs on a
        # source that supports routing is still measured, not unmeasured.
        self.assertEqual(by_source["codex"]["behavior"]["linked_model_routing_state"],
                         "measured")



class TestCodexParsingEdges(unittest.TestCase):
    def test_only_shell_argv_is_unwrapped(self):
        from gnomon.sources.codex import _codex_completion_command
        self.assertEqual(_codex_completion_command(["/bin/zsh", "-lc", "pytest"]), "pytest")
        self.assertEqual(_codex_completion_command(["python3", "-c", "pytest"]),
                         "python3 -c pytest")
        self.assertEqual(_codex_completion_command(["C:\\Git\\bin\\bash.exe", "-c", "pytest"]),
                         "pytest")

    def test_link_timestamps_are_comparable_or_absent(self):
        from gnomon.sources.codex_exec_links import _timestamp
        self.assertIsNone(_timestamp(4))
        naive, aware = _timestamp("2026-06-01T12:00:00"), _timestamp("2026-06-01T12:00:00Z")
        self.assertEqual(naive, aware)


if __name__ == "__main__":
    unittest.main()
