import json
import os
import tempfile
import unittest

from gnomon.cli.accumulator import Accumulator
from gnomon.sources.codex import _codex_events
from gnomon.sources.codex_exec_links import build_codex_exec_link_index
from gnomon.sources.codex_exec_links import _codex_cwd, _commands
from gnomon.cli.local import _accumulate, _source_session_ids
from gnomon.cli.accumulator import derive_session_ordered_facts


ROOT_CWD = "/repo"
PARENT = "claude-parent"
CHILD = "codex-child"


def _claude_events(command="codex exec --model gpt-5", cwd=ROOT_CWD,
                   start="2026-06-01T12:00:00Z", end="2026-06-01T12:00:10Z",
                   background=False):
    result = [
        {"type": "assistant", "sessionId": PARENT, "timestamp": start,
         "cwd": cwd, "isSidechain": False,
         "message": {"role": "assistant", "model": "claude-opus-4",
                     "content": [{"type": "tool_use", "id": "bash-1", "name": "Bash",
                                  "input": {"command": command}}]}},
        {"type": "user", "sessionId": PARENT, "timestamp": end,
         "cwd": cwd, "isSidechain": False,
         "message": {"role": "user", "content": [{"type": "tool_result",
                                                        "tool_use_id": "bash-1"}]}},
    ]
    if background:
        result.append({"type": "user", "sessionId": PARENT,
                       "timestamp": "2026-06-01T12:00:20Z", "cwd": cwd,
                       "origin": {"kind": "task-notification"},
                       "message": {"role": "user", "content":
                                   "<task-notification><tool-use-id>bash-1</tool-use-id>"}})
    return result


def _codex_rows(originator="codex_exec", cwd=ROOT_CWD,
                started="2026-06-01T12:00:05Z", native_parent=None):
    meta = {"id": CHILD, "cwd": cwd, "originator": originator}
    if native_parent:
        meta["source"] = {"subagent": {"thread_spawn": {
            "parent_thread_id": native_parent}}}
    return [
        {"type": "session_meta", "timestamp": started, "payload": meta},
        {"type": "response_item", "timestamp": started, "payload": {
            "type": "message", "role": "user", "content": "do the work"}},
        {"type": "turn_context", "timestamp": started, "payload": {
            "turn_id": "turn-1", "model": "gpt-5"}},
        {"type": "response_item", "timestamp": started, "payload": {
            "type": "function_call", "name": "exec_command", "call_id": "call-1",
            "arguments": json.dumps({"cmd": "echo work"})}},
        {"type": "event_msg", "timestamp": started, "payload": {
            "type": "task_complete", "turn_id": "turn-1"}},
    ]


def _codex_events_from_rows(rows, links):
    with tempfile.TemporaryDirectory() as root:
        path = os.path.join(root, "codex.jsonl")
        with open(path, "w", encoding="utf-8") as fh:
            fh.writelines(json.dumps(row) + "\n" for row in rows)
        return list(_codex_events(path, links))


class TestCodexExecWorkers(unittest.TestCase):
    def test_newline_cd_affects_codex_exec_launch_directory(self):
        self.assertEqual(_codex_cwd("cd /other\ncodex exec -m x", "/repo"), "/other")
        self.assertEqual(list(_commands('printf "a\nb"\ncodex exec -m x')),
                         [["printf", "a\nb"], ["codex", "exec", "-m", "x"]])

    def test_ordered_fact_category_controls_orchestration_substantive(self):
        def facts(name, category):
            return ([{"name": "Edit", "category": "produce", "target": "/r/a.py",
                      "file_class": "code", "loc": 5, "order": 1.0, "ordinal": 0}]
                    + [{"name": name, "category": category, "target": "",
                        "order": 2.0 + i, "ordinal": i + 1} for i in range(20)])
        self.assertFalse(derive_session_ordered_facts(facts("Bash", "delegate"))["orchestratable"])
        self.assertEqual(derive_session_ordered_facts(facts("Bash", "delegate"))["orchestratable"],
                         derive_session_ordered_facts(facts("Agent", "delegate"))["orchestratable"])

    def test_low_volume_preflight_excludes_linked_codex_exec_children(self):
        claude = _claude_events(end="2026-06-01T12:05:00Z")
        codex = []
        for i in range(10):
            rows = _codex_rows(started="2026-06-01T12:01:00Z")
            rows[0]["payload"]["id"] = f"child-{i}"
            codex.extend(rows)
        with tempfile.TemporaryDirectory() as root:
            cpath, xpath = os.path.join(root, "claude.jsonl"), os.path.join(root, "codex.jsonl")
            for path, rows in ((cpath, claude), (xpath, codex)):
                with open(path, "w", encoding="utf-8") as fh:
                    fh.writelines(json.dumps(row) + "\n" for row in rows)
            sources = [("claude", cpath, "claude"), ("codex", xpath, "codex")]
            ids = _source_session_ids(sources, None, None, {})
        self.assertEqual(len(ids.get("codex", ())), 0)

    def _run(self, order="claude-first", *, claude=None, codex=None):
        claude = _claude_events() if claude is None else claude
        codex = _codex_rows() if codex is None else codex
        with tempfile.TemporaryDirectory() as root:
            cpath = os.path.join(root, "claude.jsonl")
            xpath = os.path.join(root, "codex.jsonl")
            for path, rows in ((cpath, claude), (xpath, codex)):
                with open(path, "w", encoding="utf-8") as fh:
                    fh.writelines(json.dumps(row) + "\n" for row in rows)
            sources = ([ ("claude", cpath, "claude"), ("codex", xpath, "codex") ]
                       if order == "claude-first" else
                       [("codex", xpath, "codex"), ("claude", cpath, "claude")])
            links = build_codex_exec_link_index(sources)
            acc = Accumulator(codex_exec_links=links)
            for src, path, fmt in sources:
                acc.begin_file(src, path)
                if src == "codex":
                    events = _codex_events(path, links)
                else:
                    with open(path, encoding="utf-8") as fh:
                        events = [json.loads(line) for line in fh]
                for event in events:
                    acc.observe(event, None, None)
                acc.end_file()
            acc._routing_snapshot()
            return acc

    def test_linked_worker_is_not_a_top_level_session_or_human_prompt(self):
        acc = self._run()
        self.assertEqual(acc.prompts_count, 0)
        self.assertIn(CHILD, acc._linked_codex_exec_children)
        self.assertEqual(len(set(acc.session_ts) - acc._linked_codex_exec_children), 1)
        self.assertEqual(acc.source_prompts["codex"], 0)
        self.assertGreater(acc.sidechain_tool_use_total, 0)
        acc._scoped_git_churn = lambda *_: ({"churn": 0, "insertions": 0,
                                             "deletions": 0, "commits": 0,
                                             "repos_seen": 0, "repos_with_commits": 0,
                                             "per_repo": []}, None, None)
        stats = acc.to_corpus_stats(None, None, False)
        self.assertEqual(stats["volume"]["total_sessions"], 1)

    def test_parent_bash_call_counts_as_a_dispatch(self):
        acc = self._run()
        self.assertEqual(acc.cat_counter["delegate"], 1)
        self.assertEqual(acc.agents_per_session[PARENT], 1)
        self.assertEqual(acc.month_delegate["2026-06"], 1)
        self.assertEqual(acc.month_fanouts["2026-06"][PARENT], 1)

    def test_linked_bash_call_moves_from_execute_to_delegate_exactly_once(self):
        linked = self._run()
        unlinked = self._run(codex=_codex_rows(started="2026-06-02T12:00:05Z"))
        self.assertEqual(unlinked.cat_counter["delegate"], 0)
        self.assertEqual(linked.cat_counter["delegate"], 1)
        self.assertEqual(linked.cat_counter["execute"], unlinked.cat_counter["execute"] - 1)
        self.assertEqual(sum(linked.cat_counter.values()), sum(unlinked.cat_counter.values()))

    def test_link_resolution_is_independent_of_file_order(self):
        for order in ("claude-first", "codex-first"):
            with self.subTest(order=order):
                acc = self._run(order)
                pairs, state = acc._routing_snapshot()
                self.assertEqual(state, "measured")
                self.assertEqual(len(pairs), 1)
                self.assertEqual(pairs[0]["parent_session"], PARENT)
                self.assertEqual(pairs[0]["child_session"], CHILD)

    def test_accumulate_shares_links_with_corpus_and_source_partitions(self):
        with tempfile.TemporaryDirectory() as root:
            cpath, xpath = os.path.join(root, "claude.jsonl"), os.path.join(root, "codex.jsonl")
            for path, rows in ((cpath, _claude_events()), (xpath, _codex_rows())):
                with open(path, "w", encoding="utf-8") as fh:
                    fh.writelines(json.dumps(row) + "\n" for row in rows)
            stats, narrative = _accumulate(
                [("codex", xpath, "codex"), ("claude", cpath, "claude")],
                None, None, None, False, verbose=False)
            self.assertEqual(stats["volume"]["total_prompts"], 0)
            self.assertEqual(stats["volume"]["total_sessions"], 1)
            by_source = narrative["_per_source_stats"]
            self.assertEqual(by_source["codex"]["volume"]["total_prompts"], 0)
            self.assertEqual(by_source["codex"]["volume"]["total_sessions"], 0)

    def test_shell_wrappers_pipeline_and_codex_cd_are_recognized(self):
        commands = (
            "./bin/lunax --task x",
            "printf x | codex exec --model gpt-5",
        )
        for command in commands:
            with self.subTest(command=command):
                acc = self._run(claude=_claude_events(command=command))
                self.assertIn(CHILD, acc._linked_codex_exec_children)
        acc = self._run(claude=_claude_events(
            command="codex exec -C /repo --model gpt-5", cwd="/different"))
        self.assertIn(CHILD, acc._linked_codex_exec_children)

    def test_real_lunax_launch_shapes_are_recognized(self):
        # Shapes cut from real December 2026 transcripts that shlex segmentation alone missed.
        commands = (
            "cat > /tmp/p.md <<'EOF'\nSummarize; don't touch the \"exit code\".\nEOF\n"
            "codex exec -m gpt-6-luna -s read-only - < /tmp/p.md",
            "cd /repo && nohup codex exec -m gpt-6-luna \"task\" > /tmp/l.log 2>&1 &",
            "cd /repo && nohup sh -c \"codex exec -m gpt-6-luna 'task' > /tmp/l.log 2>&1\" &",
            "W=/repo/wt && LOG=$(mktemp) && codex exec -C \"$W\" \"it's a task\" < /dev/null",
        )
        for command in commands:
            with self.subTest(command=command[:40]):
                acc = self._run(claude=_claude_events(command=command))
                self.assertIn(CHILD, acc._linked_codex_exec_children)

    def test_preceding_cd_sets_the_launch_directory(self):
        command = "cd /work/wt && nohup codex exec -m gpt-6-luna 'task' &"
        acc = self._run(claude=_claude_events(command=command),
                        codex=_codex_rows(cwd="/work/wt"))
        self.assertIn(CHILD, acc._linked_codex_exec_children)
        acc = self._run(claude=_claude_events(command=command),
                        codex=_codex_rows(cwd=ROOT_CWD))
        self.assertNotIn(CHILD, acc._linked_codex_exec_children)
        # A relative -C after the cd resolves against the cd target.
        acc = self._run(claude=_claude_events(command="cd /work && codex exec -C wt 'x'"),
                        codex=_codex_rows(cwd="/work/wt"))
        self.assertIn(CHILD, acc._linked_codex_exec_children)

    def test_launch_directory_handles_timeout_and_cd_options(self):
        for command in ("cd -P /work/wt && timeout -s KILL 30 codex exec 'x'",
                        "cd -- /work/wt && timeout --kill-after=5 30 codex exec 'x'",
                        "cd /work/wt && timeout -k 5 30 nohup codex exec 'x'"):
            with self.subTest(command=command):
                acc = self._run(claude=_claude_events(command=command),
                                codex=_codex_rows(cwd="/work/wt"))
                self.assertIn(CHILD, acc._linked_codex_exec_children)
                acc = self._run(claude=_claude_events(command=command),
                                codex=_codex_rows(cwd=ROOT_CWD))
                self.assertNotIn(CHILD, acc._linked_codex_exec_children)
        # `cd -` goes to a directory the transcript does not show: time window alone.
        acc = self._run(claude=_claude_events(command="cd - && codex exec 'x'"),
                        codex=_codex_rows(cwd="/anywhere"))
        self.assertIn(CHILD, acc._linked_codex_exec_children)

    def test_linked_child_keeps_its_first_session_meta_id(self):
        rows = _codex_rows()
        rows.insert(1, {"type": "session_meta", "timestamp": "2026-06-01T12:00:05Z",
                        "payload": {"id": "replayed-later-id", "cwd": ROOT_CWD,
                                    "originator": "codex_exec"}})
        acc = self._run(codex=rows)
        self.assertIn(CHILD, acc._linked_codex_exec_children)
        self.assertNotIn("replayed-later-id", acc.session_ts)
        self.assertEqual(len(set(acc.session_ts) - acc._linked_codex_exec_children), 1)

    def test_unlinked_codex_exec_rollout_keeps_its_last_session_meta_id(self):
        rows = _codex_rows(started="2026-06-02T12:00:05Z")
        rows.insert(1, {"type": "session_meta", "timestamp": "2026-06-02T12:00:05Z",
                        "payload": {"id": "replayed-later-id", "cwd": ROOT_CWD,
                                    "originator": "codex_exec"}})
        # A second genuine prompt keeps it a conversation, not an orphan worker.
        rows.append({"type": "response_item", "timestamp": "2026-06-02T12:00:06Z",
                     "payload": {"type": "message", "role": "user", "content": "follow-up"}})
        events = list(_codex_events_from_rows(rows, links=None))
        self.assertEqual({ev.get("sessionId") for ev in events}, {"replayed-later-id"})
        acc = self._run(codex=rows)  # outside the call window: unlinked
        self.assertNotIn(CHILD, acc._linked_codex_exec_children)
        self.assertIn("replayed-later-id", acc.session_ts)

    def test_malformed_rows_do_not_abort_the_pre_scan(self):
        claude = _claude_events() + [
            {"type": "assistant", "sessionId": PARENT, "timestamp": "2026-06-01T12:00:01Z",
             "message": "not-a-dict"},
            {"type": "assistant", "sessionId": PARENT, "timestamp": "2026-06-01T12:00:01Z",
             "message": {"content": [{"type": "tool_use", "name": "Bash", "id": "b2",
                                      "input": ["not", "a", "dict"]}]}},
            {"type": "user", "sessionId": PARENT, "timestamp": "2026-06-01T12:00:02Z",
             "origin": "not-a-dict", "message": {"content": "x"}},
        ]
        bad_codex = _codex_rows()
        bad_codex[0] = dict(bad_codex[0], payload=dict(bad_codex[0]["payload"], cwd=["bad"]))
        with tempfile.TemporaryDirectory() as root:
            paths = {}
            for name, rows in (("claude", claude), ("codex", _codex_rows()),
                               ("bad", bad_codex), ("broken", None)):
                paths[name] = os.path.join(root, name + ".jsonl")
                with open(paths[name], "w", encoding="utf-8") as fh:
                    fh.write("{not json\n" if rows is None else
                             "".join(json.dumps(row) + "\n" for row in rows))
            links = build_codex_exec_link_index([
                ("claude", paths["claude"], "claude"), ("codex", paths["bad"], "codex"),
                ("codex", paths["broken"], "codex"), ("codex", paths["codex"], "codex")])
        # The well-formed pair still links; the malformed files contribute nothing.
        self.assertEqual(dict(links.children), {CHILD: (PARENT, "bash-1")})

    def test_codex_exec_mentioned_as_an_argument_is_not_a_launch(self):
        for command in ('pgrep -fl "codex exec"', "grep -n 'codex exec' notes.md"):
            with self.subTest(command=command):
                acc = self._run(claude=_claude_events(command=command))
                self.assertNotIn(CHILD, acc._linked_codex_exec_children)

    def test_background_bash_links_through_task_notification_window(self):
        acc = self._run(claude=_claude_events(end="2026-06-01T12:00:02Z", background=True))
        self.assertIn(CHILD, acc._linked_codex_exec_children)

    def test_unknown_variable_cwd_links_on_time_alone(self):
        acc = self._run(claude=_claude_events(command='codex exec -C "$REPO"'),
                        codex=_codex_rows(cwd="/elsewhere"))
        self.assertIn(CHILD, acc._linked_codex_exec_children)

    def test_pwd_cwd_uses_session_cwd_and_literal_mismatch_does_not_link(self):
        for command, child_cwd, linked in (
                ('codex exec -C "$PWD"', ROOT_CWD, True),
                ('codex exec -C /different', ROOT_CWD, False)):
            with self.subTest(command=command):
                acc = self._run(claude=_claude_events(command=command),
                                codex=_codex_rows(cwd=child_cwd))
                self.assertEqual(CHILD in acc._linked_codex_exec_children, linked)

    def test_pre_scan_is_immutable_and_returns_tool_use_pair(self):
        with tempfile.TemporaryDirectory() as root:
            cpath, xpath = os.path.join(root, "claude.jsonl"), os.path.join(root, "codex.jsonl")
            for path, rows in ((cpath, _claude_events()), (xpath, _codex_rows())):
                with open(path, "w", encoding="utf-8") as fh:
                    fh.writelines(json.dumps(row) + "\n" for row in rows)
            index = build_codex_exec_link_index([("codex", xpath, "codex"),
                                                 ("claude", cpath, "claude")])
            self.assertEqual(index.children[CHILD], (PARENT, "bash-1"))
            self.assertEqual(index.linked_calls, frozenset({(PARENT, "bash-1")}))
            with self.assertRaises(TypeError):
                index.children["another"] = (PARENT, "bash-2")

    def test_equal_start_tie_break_is_deterministic(self):
        with tempfile.TemporaryDirectory() as root:
            cpath, xpath = os.path.join(root, "claude.jsonl"), os.path.join(root, "codex.jsonl")
            start = "2026-06-01T12:00:00Z"
            claude = [
                {"type": "assistant", "sessionId": PARENT, "timestamp": start,
                 "cwd": ROOT_CWD, "message": {"role": "assistant", "model": "claude-opus-4",
                 "content": [
                     {"type": "tool_use", "id": "bash-z", "name": "Bash",
                      "input": {"command": "codex exec"}},
                     {"type": "tool_use", "id": "bash-a", "name": "Bash",
                      "input": {"command": "codex exec"}}]}},
                {"type": "user", "sessionId": PARENT, "timestamp": "2026-06-01T12:00:10Z",
                 "message": {"role": "user", "content": [
                     {"type": "tool_result", "tool_use_id": "bash-z"},
                     {"type": "tool_result", "tool_use_id": "bash-a"}]}},
            ]
            for path, rows in ((cpath, claude), (xpath, _codex_rows())):
                with open(path, "w", encoding="utf-8") as fh:
                    fh.writelines(json.dumps(row) + "\n" for row in rows)
            index = build_codex_exec_link_index([("claude", cpath, "claude"),
                                                 ("codex", xpath, "codex")])
            self.assertEqual(index.children[CHILD], (PARENT, "bash-a"))

    def test_nearest_call_start_wins_over_an_older_overlapping_window(self):
        with tempfile.TemporaryDirectory() as root:
            cpath, xpath = os.path.join(root, "claude.jsonl"), os.path.join(root, "codex.jsonl")
            claude = [
                {"type": "assistant", "sessionId": PARENT, "timestamp": "2026-06-01T12:00:00Z",
                 "cwd": ROOT_CWD, "message": {"role": "assistant", "model": "claude-opus-4",
                 "content": [{"type": "tool_use", "id": "older", "name": "Bash",
                              "input": {"command": "codex exec"}}]}},
                {"type": "assistant", "sessionId": PARENT, "timestamp": "2026-06-01T12:00:04Z",
                 "cwd": ROOT_CWD, "message": {"role": "assistant", "model": "claude-opus-4",
                 "content": [{"type": "tool_use", "id": "nearer", "name": "Bash",
                              "input": {"command": "codex exec"}}]}},
                {"type": "user", "sessionId": PARENT, "timestamp": "2026-06-01T12:00:10Z",
                 "message": {"role": "user", "content": [
                     {"type": "tool_result", "tool_use_id": "older"},
                     {"type": "tool_result", "tool_use_id": "nearer"}]}},
            ]
            for path, rows in ((cpath, claude), (xpath, _codex_rows())):
                with open(path, "w", encoding="utf-8") as fh:
                    fh.writelines(json.dumps(row) + "\n" for row in rows)
            index = build_codex_exec_link_index([("claude", cpath, "claude"),
                                                 ("codex", xpath, "codex")])
            self.assertEqual(index.children[CHILD], (PARENT, "nearer"))

    def test_cwd_mismatch_or_rollout_outside_call_window_stays_unlinked(self):
        for cwd, started in (("/elsewhere", "2026-06-01T12:00:05Z"),
                             (ROOT_CWD, "2026-06-01T12:00:20Z")):
            with self.subTest(cwd=cwd, started=started):
                acc = self._run(codex=_codex_rows(cwd=cwd, started=started))
                self.assertEqual(acc.prompts_count, 1)
                self.assertIn(CHILD, acc.source_sessions["codex"])

    def test_unlinked_codex_exec_output_matches_previous_behavior(self):
        acc = self._run(claude=[], codex=_codex_rows())
        self.assertEqual(acc.prompts_count, 1)
        self.assertIn(CHILD, acc.source_sessions["codex"])
        self.assertEqual(acc.source_prompts["codex"], 1)

    def test_native_parent_thread_id_subagent_behavior_is_unchanged(self):
        acc = self._run(claude=[], codex=_codex_rows(originator="codex", native_parent=PARENT))
        self.assertEqual(acc.prompts_count, 0)
        self.assertEqual(acc.source_prompts["codex"], 0)
        pairs, _ = acc._routing_snapshot()
        self.assertEqual(pairs[0]["parent_session"], PARENT)


    def test_parallel_exec_children_match_their_command_prompt(self):
        with tempfile.TemporaryDirectory() as root:
            def ts(seconds):
                return f"2026-06-01T12:00:{seconds:02d}Z"
            claude_path = os.path.join(root, "claude.jsonl")
            calls = [("one", "task one"), ("two", "task two")]
            rows = []
            for i, (tool_id, prompt) in enumerate(calls):
                rows.append({"type": "assistant", "sessionId": "parent", "cwd": "/repo",
                             "timestamp": ts(i), "message": {"content": [{"type": "tool_use",
                             "id": tool_id, "name": "Bash", "input": {"command":
                             f'codex exec -C /repo "{prompt}"'}}]}})
                rows.append({"type": "user", "sessionId": "parent", "cwd": "/repo",
                             "timestamp": ts(20+i), "message": {"content": [{"type": "tool_result",
                             "tool_use_id": tool_id}]}})
            with open(claude_path, "w") as fh:
                fh.writelines(json.dumps(row)+"\n" for row in rows)
            sources = [("claude", claude_path, "claude")]
            for child, prompt, second in (("child-one", "task one", 2), ("child-two", "task two", 3)):
                path = os.path.join(root, child+".jsonl")
                with open(path, "w") as fh:
                    fh.write(json.dumps({"type":"session_meta", "timestamp":ts(second),
                        "payload":{"id":child,"originator":"codex_exec","cwd":"/repo"}})+"\n")
                    fh.write(json.dumps({"type":"response_item", "payload":{"type":"message",
                        "role":"user", "content":prompt}})+"\n")
                sources.append(("codex", path, "codex"))
            links = build_codex_exec_link_index(sources)
            self.assertEqual(dict(links.children), {"child-one": ("parent", "one"),
                                                     "child-two": ("parent", "two")})

    def test_one_bash_call_with_several_launches_links_each_child(self):
        commands = {
            "background": 'codex exec -C /repo "task one" & codex exec -C /repo "task two" & wait',
            "loop": 'for t in one two; do codex exec -C /repo "task $t"; done',
        }
        for label, command in commands.items():
            with self.subTest(label), tempfile.TemporaryDirectory() as root:
                claude_path = os.path.join(root, "claude.jsonl")
                rows = [
                    {"type": "assistant", "sessionId": "parent", "cwd": "/repo",
                     "timestamp": "2026-06-01T12:00:00Z", "message": {"content": [
                         {"type": "tool_use", "id": "fan", "name": "Bash",
                          "input": {"command": command}}]}},
                    {"type": "user", "sessionId": "parent", "cwd": "/repo",
                     "timestamp": "2026-06-01T12:00:30Z", "message": {"content": [
                         {"type": "tool_result", "tool_use_id": "fan"}]}},
                ]
                with open(claude_path, "w") as fh:
                    fh.writelines(json.dumps(row) + "\n" for row in rows)
                sources = [("claude", claude_path, "claude")]
                for child, second in (("child-one", 2), ("child-two", 3)):
                    path = os.path.join(root, child + ".jsonl")
                    with open(path, "w") as fh:
                        fh.write(json.dumps({"type": "session_meta",
                                             "timestamp": f"2026-06-01T12:00:0{second}Z",
                                             "payload": {"id": child, "originator": "codex_exec",
                                                         "cwd": "/repo"}}) + "\n")
                        fh.write(json.dumps({"type": "response_item", "payload": {
                            "type": "message", "role": "user", "content": "work"}}) + "\n")
                    sources.append(("codex", path, "codex"))
                links = build_codex_exec_link_index(sources)
                self.assertEqual(dict(links.children), {"child-one": ("parent", "fan"),
                                                         "child-two": ("parent", "fan")})

    def _one_launch_two_children(self, root, command, order):
        claude_path = os.path.join(root, "claude.jsonl")
        rows = [
            {"type": "assistant", "sessionId": "parent", "cwd": "/repo",
             "timestamp": "2026-06-01T12:00:00Z", "message": {"content": [
                 {"type": "tool_use", "id": "one", "name": "Bash",
                  "input": {"command": command}}]}},
            {"type": "user", "sessionId": "parent", "cwd": "/repo",
             "timestamp": "2026-06-01T12:00:30Z", "message": {"content": [
                 {"type": "tool_result", "tool_use_id": "one"}]}},
        ]
        with open(claude_path, "w") as fh:
            fh.writelines(json.dumps(row) + "\n" for row in rows)
        children = []
        for child, second in (("child-a", 2), ("child-b", 3)):
            path = os.path.join(root, child + ".jsonl")
            with open(path, "w") as fh:
                fh.write(json.dumps({"type": "session_meta",
                                     "timestamp": f"2026-06-01T12:00:0{second}Z",
                                     "payload": {"id": child, "originator": "codex_exec",
                                                 "cwd": "/repo"}}) + "\n")
                fh.write(json.dumps({"type": "response_item", "payload": {
                    "type": "message", "role": "user", "content": "work"}}) + "\n")
            children.append(("codex", path, "codex"))
        if order == "reversed":
            children.reverse()
        return build_codex_exec_link_index([("claude", claude_path, "claude"), *children])

    def test_loop_words_inside_a_prompt_do_not_unbound_a_single_launch(self):
        with tempfile.TemporaryDirectory() as root:
            links = self._one_launch_two_children(
                root, 'codex exec -C /repo "fix the bug for users while testing"', "forward")
        self.assertEqual(len(links.children), 1)

    def test_loops_behind_control_words_or_inline_shells_stay_unbounded(self):
        from gnomon.sources.codex_exec_links import _launch_capacity
        for command in ("if true; then for i in 1 2; do codex exec -C /repo x; done; fi",
                        "(for i in 1 2; do codex exec -C /repo x; done)",
                        "bash -c 'for i in 1 2; do codex exec -C /repo x; done'"):
            with self.subTest(command):
                self.assertEqual(_launch_capacity(command), float("inf"))
        self.assertEqual(_launch_capacity('codex exec -C /repo "loop for users"'), 1)

    def test_inline_shells_match_the_codex_source_shell_names(self):
        from gnomon.sources.codex_exec_links import _launch_capacity
        for shell in ("dash", "/usr/bin/ksh", "/c/Git/bin/bash.exe"):
            with self.subTest(shell):
                command = f"{shell} -c 'for i in 1 2; do codex exec -C /repo x; done'"
                self.assertEqual(_launch_capacity(command), float("inf"))

    def test_competing_children_link_the_same_way_in_any_file_order(self):
        winners = set()
        for order in ("forward", "reversed"):
            with self.subTest(order), tempfile.TemporaryDirectory() as root:
                links = self._one_launch_two_children(root, "codex exec -C /repo", order)
                winners.add(tuple(sorted(links.children)))
        self.assertEqual(winners, {("child-a",)})

    def test_parallel_exec_children_skip_injected_first_message(self):
        # Real codex exec rollouts open with an injected AGENTS.md user message; the
        # prompt evidence must come from the first human prompt after it.
        with tempfile.TemporaryDirectory() as root:
            def ts(seconds):
                return f"2026-06-01T12:00:{seconds:02d}Z"
            claude_path = os.path.join(root, "claude.jsonl")
            rows = []
            for i, (tool_id, prompt) in enumerate((("one", "task one"), ("two", "task two"))):
                rows.append({"type": "assistant", "sessionId": "parent", "cwd": "/repo",
                             "timestamp": ts(i), "message": {"content": [{"type": "tool_use",
                             "id": tool_id, "name": "Bash", "input": {"command":
                             f'codex exec -C /repo "{prompt}"'}}]}})
                rows.append({"type": "user", "sessionId": "parent", "cwd": "/repo",
                             "timestamp": ts(20+i), "message": {"content": [{"type": "tool_result",
                             "tool_use_id": tool_id}]}})
            with open(claude_path, "w") as fh:
                fh.writelines(json.dumps(row)+"\n" for row in rows)
            sources = [("claude", claude_path, "claude")]
            # child-two starts first, so nearest-start alone would steal call "one".
            for child, prompt, second in (("child-one", "task one", 3), ("child-two", "task two", 2)):
                path = os.path.join(root, child+".jsonl")
                with open(path, "w") as fh:
                    fh.write(json.dumps({"type":"session_meta", "timestamp":ts(second),
                        "payload":{"id":child,"originator":"codex_exec","cwd":"/repo"}})+"\n")
                    fh.write(json.dumps({"type":"response_item", "payload":{"type":"message",
                        "role":"user", "content":[{"type":"input_text",
                        "text":"# AGENTS.md instructions for /repo\n\nbe nice"}]}})+"\n")
                    fh.write(json.dumps({"type":"response_item", "payload":{"type":"message",
                        "role":"user", "content":[{"type":"input_text", "text":prompt}]}})+"\n")
                sources.append(("codex", path, "codex"))
            links = build_codex_exec_link_index(sources)
            self.assertEqual(dict(links.children), {"child-one": ("parent", "one"),
                                                     "child-two": ("parent", "two")})

    def test_known_matching_cwd_beats_later_unknown_cwd_call(self):
        with tempfile.TemporaryDirectory() as root:
            claude_path = os.path.join(root, "claude.jsonl")
            t = lambda sec: f"2026-06-01T12:00:{sec:02d}Z"
            rows = []
            for tool_id, command, start in (("known", 'codex exec -C /x "task x"', 0),
                                             ("unknown", 'W=/y; codex exec -C "$W" "task y"', 1)):
                rows.append({"type":"assistant","sessionId":"parent","cwd":"/repo","timestamp":t(start),
                    "message":{"content":[{"type":"tool_use","id":tool_id,"name":"Bash","input":{"command":command}}]}})
                rows.append({"type":"user","sessionId":"parent","cwd":"/repo","timestamp":t(20+start),
                    "message":{"content":[{"type":"tool_result","tool_use_id":tool_id}]}})
            with open(claude_path,"w") as fh: fh.writelines(json.dumps(row)+"\n" for row in rows)
            child_path=os.path.join(root,"child.jsonl")
            with open(child_path,"w") as fh:
                fh.write(json.dumps({"type":"session_meta","timestamp":t(2),"payload":{"id":"child","originator":"codex_exec","cwd":"/x"}})+"\n")
            links=build_codex_exec_link_index([("claude",claude_path,"claude"),("codex",child_path,"codex")])
            self.assertEqual(dict(links.children), {"child": ("parent", "known")})

    def test_parent_written_wrapper_scripts_link_and_literal_launch_stays_supported(self):
        with tempfile.TemporaryDirectory() as root:
            def ts(sec):
                return f"2026-06-01T12:00:{sec:02d}Z"
            claude_path = os.path.join(root, "claude.jsonl")
            script = "scripts/dispatch.sh"
            rows = [
                {"type": "assistant", "sessionId": "parent", "cwd": "/repo", "timestamp": ts(0),
                 "message": {"content": [{"type": "tool_use", "name": "Write", "id": "write",
                 "input": {"file_path": "/repo/" + script, "content": "#!/bin/sh\ncodex exec \"$@\"\n"}}]}},
                {"type": "user", "sessionId": "parent", "cwd": "/repo", "timestamp": ts(1),
                 "message": {"content": [{"type": "tool_result", "tool_use_id": "write"}]}},
                {"type": "assistant", "sessionId": "parent", "cwd": "/repo", "timestamp": ts(1),
                 "message": {"content": [{"type": "tool_use", "name": "Bash", "id": "heredoc",
                 "input": {"command": "cat > scripts/heredoc.sh <<'EOF'\ncodex exec \"$@\"\nEOF"}}]}},
                {"type": "user", "sessionId": "parent", "cwd": "/repo", "timestamp": ts(2),
                 "message": {"content": [{"type": "tool_result", "tool_use_id": "heredoc"}]}},
                {"type": "assistant", "sessionId": "parent", "cwd": "/repo", "timestamp": ts(3),
                 "message": {"content": [{"type": "tool_use", "name": "Bash", "id": "wrapper",
                 "input": {"command": "bash scripts/dispatch.sh 3 'task text'"}}]}},
                {"type": "assistant", "sessionId": "parent", "cwd": "/repo", "timestamp": ts(4),
                 "message": {"content": [{"type": "tool_use", "name": "Bash", "id": "run-heredoc",
                 "input": {"command": "nohup sh scripts/heredoc.sh 2 'other task'"}}]}},
                {"type": "user", "sessionId": "parent", "cwd": "/repo", "timestamp": ts(10),
                 "message": {"content": [{"type": "tool_result", "tool_use_id": "wrapper"},
                                            {"type": "tool_result", "tool_use_id": "run-heredoc"}]}},
            ]
            with open(claude_path, "w") as fh:
                fh.writelines(json.dumps(row) + "\n" for row in rows)
            child_path = os.path.join(root, "child.jsonl")
            child_rows = _codex_rows(started=ts(4))
            child_rows[1]["payload"]["content"] = "task text"
            with open(child_path, "w") as fh:
                fh.writelines(json.dumps(row) + "\n" for row in child_rows)
            heredoc_path = os.path.join(root, "child-heredoc.jsonl")
            heredoc_rows = _codex_rows(started=ts(5))
            heredoc_rows[0]["payload"]["id"] = "child-heredoc"
            heredoc_rows[1]["payload"]["content"] = "other task"
            with open(heredoc_path, "w") as fh:
                fh.writelines(json.dumps(row) + "\n" for row in heredoc_rows)
            links = build_codex_exec_link_index([("claude", claude_path, "claude"),
                                                 ("codex", child_path, "codex"),
                                                 ("codex", heredoc_path, "codex")])
            self.assertEqual(dict(links.children), {CHILD: ("parent", "wrapper"),
                                                     "child-heredoc": ("parent", "run-heredoc")})
            self.assertIn(CHILD, self._run(claude=_claude_events(command="nohup env codex exec -m gpt-5"))._linked_codex_exec_children)

    def test_plain_call_links_at_most_one_promptless_sibling(self):
        with tempfile.TemporaryDirectory() as root:
            def ts(sec):
                return f"2026-06-01T12:00:{sec:02d}Z"
            cpath = os.path.join(root, "claude.jsonl")
            with open(cpath, "w") as fh:
                fh.writelines(json.dumps(row) + "\n" for row in _claude_events(end=ts(10)))
            sources = [("claude", cpath, "claude")]
            for child in ("child-a", "child-b"):
                path = os.path.join(root, child + ".jsonl")
                rows = _codex_rows(started=ts(5))
                rows[0]["payload"]["id"] = child
                rows[1]["payload"]["content"] = ""
                with open(path, "w") as fh:
                    fh.writelines(json.dumps(row) + "\n" for row in rows)
                sources.append(("codex", path, "codex"))
            links = build_codex_exec_link_index(sources)
            self.assertEqual(len(links.children), 1)

    def test_null_or_non_string_rollout_text_is_empty_not_a_scan_error(self):
        with tempfile.TemporaryDirectory() as root:
            cpath, xpath = os.path.join(root, "claude.jsonl"), os.path.join(root, "child.jsonl")
            with open(cpath, "w") as fh:
                fh.writelines(json.dumps(row) + "\n" for row in _claude_events())
            rows = _codex_rows()
            rows[1]["payload"]["content"] = [{"type": "input_text", "text": None},
                                               {"type": "input_text", "text": 42}]
            with open(xpath, "w") as fh:
                fh.writelines(json.dumps(row) + "\n" for row in rows)
            links = build_codex_exec_link_index([("claude", cpath, "claude"),
                                                 ("codex", xpath, "codex")])
            self.assertEqual(dict(links.children), {CHILD: (PARENT, "bash-1")})

    def test_malformed_parent_edit_does_not_abort_the_claude_scan(self):
        with tempfile.TemporaryDirectory() as root:
            cpath, xpath = os.path.join(root, "claude.jsonl"), os.path.join(root, "child.jsonl")
            events = _claude_events()
            events.insert(0, {
                "type": "assistant", "sessionId": PARENT, "timestamp": "2026-06-01T11:59:00Z",
                "cwd": ROOT_CWD, "isSidechain": False,
                "message": {"role": "assistant", "model": "claude-opus-4", "content": [
                    {"type": "tool_use", "id": "w-1", "name": "Write",
                     "input": {"file_path": "run.sh", "content": "echo hi\n"}},
                    {"type": "tool_use", "id": "e-1", "name": "Edit",
                     "input": {"file_path": "run.sh", "old_string": "hi",
                               "new_string": None}},
                    {"type": "tool_use", "id": "m-1", "name": "MultiEdit",
                     "input": {"file_path": "run.sh", "edits": None}},
                    {"type": "tool_use", "id": "m-2", "name": "MultiEdit",
                     "input": {"file_path": "run.sh", "edits": 7}}]}})
            with open(cpath, "w") as fh:
                fh.writelines(json.dumps(row) + "\n" for row in events)
            with open(xpath, "w") as fh:
                fh.writelines(json.dumps(row) + "\n" for row in _codex_rows())
            links = build_codex_exec_link_index([("claude", cpath, "claude"),
                                                 ("codex", xpath, "codex")])
            self.assertEqual(dict(links.children), {CHILD: (PARENT, "bash-1")})


    def _script_launch_links(self, command, script="/repo/scripts/d.sh", children=1,
                             child_cwd="/repo"):
        """Links for one Bash call that runs a parent-written wrapper script."""
        with tempfile.TemporaryDirectory() as root:
            claude_path = os.path.join(root, "claude.jsonl")
            rows = [
                {"type": "assistant", "sessionId": "parent", "cwd": "/repo",
                 "timestamp": "2026-06-01T12:00:00Z", "message": {"content": [
                     {"type": "tool_use", "name": "Write", "id": "write", "input": {
                         "file_path": script, "content": "#!/bin/sh\ncodex exec \"$@\"\n"}}]}},
                {"type": "assistant", "sessionId": "parent", "cwd": "/repo",
                 "timestamp": "2026-06-01T12:00:01Z", "message": {"content": [
                     {"type": "tool_use", "id": "run", "name": "Bash",
                      "input": {"command": command}}]}},
                {"type": "user", "sessionId": "parent", "cwd": "/repo",
                 "timestamp": "2026-06-01T12:00:30Z", "message": {"content": [
                     {"type": "tool_result", "tool_use_id": "run"}]}},
            ]
            with open(claude_path, "w") as fh:
                fh.writelines(json.dumps(row) + "\n" for row in rows)
            sources = [("claude", claude_path, "claude")]
            for n in range(children):
                path = os.path.join(root, f"child-{n}.jsonl")
                with open(path, "w") as fh:
                    fh.write(json.dumps({"type": "session_meta",
                                         "timestamp": f"2026-06-01T12:00:0{n + 2}Z",
                                         "payload": {"id": f"child-{n}",
                                                     "originator": "codex_exec",
                                                     "cwd": child_cwd}}) + "\n")
                    fh.write(json.dumps({"type": "response_item", "payload": {
                        "type": "message", "role": "user", "content": "work"}}) + "\n")
                sources.append(("codex", path, "codex"))
            return dict(build_codex_exec_link_index(sources).children)

    def test_each_wrapper_script_launch_in_one_call_owns_a_child(self):
        for command in ("bash scripts/d.sh a & bash scripts/d.sh b & wait",
                        "for t in a b; do bash scripts/d.sh $t; done"):
            with self.subTest(command):
                self.assertEqual(self._script_launch_links(command, children=2),
                                 {"child-0": ("parent", "run"), "child-1": ("parent", "run")})

    def test_wrapper_scripts_run_directly_sourced_or_after_cd_are_recognized(self):
        for command in ("./scripts/d.sh task", "scripts/d.sh task", "/repo/scripts/d.sh task",
                        "source scripts/d.sh", ". scripts/d.sh", "bash -o pipefail scripts/d.sh task",
                        "bash -O extglob -e scripts/d.sh task", "sh -- scripts/d.sh task"):
            with self.subTest(command):
                self.assertEqual(self._script_launch_links(command),
                                 {"child-0": ("parent", "run")})
        # After `cd`, the script resolves there and its `codex exec` runs there.
        for command in ("cd scripts && bash d.sh task", "cd scripts && ./d.sh task"):
            with self.subTest(command):
                self.assertEqual(self._script_launch_links(command, child_cwd="/repo/scripts"),
                                 {"child-0": ("parent", "run")})
                self.assertEqual(self._script_launch_links(command), {})

    def test_inline_shell_scripts_and_unwritten_paths_do_not_launch_a_wrapper(self):
        for command in ("bash -ec 'echo scripts/d.sh'", "cat scripts/d.sh",
                        "cd elsewhere && bash d.sh task", "bash scripts/other.sh"):
            with self.subTest(command):
                self.assertEqual(self._script_launch_links(command), {})

if __name__ == "__main__":
    unittest.main()
