import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock
from tests._clock import legacy_all_history

import paxel
from gnomon.scoring.versioning import SCORING_INPUTS_VERSION
from gnomon.cli.accumulator import Accumulator
from tests.test_smoke import _claude_turn, _run_claude_transcript


def _user_prompt_event(sid, ts, text="hello there refactor", cwd="/repo"):
    """A genuine human prompt event in the Claude-shaped form Accumulator.observe expects."""
    ev = {"type": "user", "sessionId": sid, "cwd": cwd,
          "message": {"role": "user", "content": text}}
    if ts is not None:
        ev["timestamp"] = ts
    return ev


class TestPerSourceChurnIsolation(unittest.TestCase):
    """Per-source git churn must be restricted to each source's cwd set."""

    def test_each_source_churn_sees_only_its_own_cwds(self):
        claude_dir = tempfile.mkdtemp(prefix="paxel-iso-claude-")
        gemini_dir = tempfile.mkdtemp(prefix="paxel-iso-gemini-")
        out = tempfile.mkdtemp(prefix="paxel-iso-out-")
        empty = tempfile.mkdtemp(prefix="paxel-iso-empty-")
        for d in (claude_dir, gemini_dir, out, empty):
            self.addCleanup(shutil.rmtree, d, ignore_errors=True)

        csess = os.path.join(claude_dir, "proj-a")
        os.makedirs(csess, exist_ok=True)
        with open(os.path.join(csess, "s.jsonl"), "w", encoding="utf-8") as fh:
            for r in _claude_turn("c1", "2026-04-01T10:00:00.000Z", cwd="/repoA",
                                  tool="Edit", file_path="/repoA/x.py",
                                  new_string="a", prompt="claude work"):
                fh.write(json.dumps(r) + "\n")

        gsess = os.path.join(gemini_dir, "hash1")
        os.makedirs(gsess, exist_ok=True)
        gem = {"sessionId": "g1", "projectHash": "hash1",
               "messages": [
                   {"id": "u1", "type": "user", "content": "gemini work",
                    "timestamp": "2026-04-02T10:00:00.000Z"},
                   {"id": "m1", "type": "gemini", "content": "done",
                    "timestamp": "2026-04-02T10:00:01.000Z",
                    "toolCalls": [{"name": "read_file",
                                   "args": {"dir_path": "/repoB"}}]},
               ]}
        with open(os.path.join(gsess, "session-x.json"), "w", encoding="utf-8") as fh:
            json.dump(gem, fh)

        churn_cwds = []

        def spy(cwds, since, until):
            churn_cwds.append(set(cwds))
            return {"repos_seen": 0, "repos_with_commits": 0, "insertions": 0,
                    "deletions": 0, "churn": 0, "commits": 0, "per_repo": []}

        dirs = dict(BASE=claude_dir, GEMINI_DIR=gemini_dir, CODEX_DIR=empty,
                    ANTIGRAVITY_CLI_DIR=empty, ANTIGRAVITY_IDE_DIR=empty, ANTIGRAVITY_DB=os.path.join(empty, "nope.vscdb"),
                    PI_DIR=empty, OPENCODE_DIR=empty, CURSOR_DIR=empty,
                    CURSOR_DB=os.path.join(empty, "no.vscdb"))
        with legacy_all_history(), \
                mock.patch.multiple(paxel, OUT_DIR=out, **dirs), \
                mock.patch.object(paxel, "git_churn", spy), \
                mock.patch.object(sys, "argv",
                                  ["paxel.py", "claude", "gemini", "--include-low-volume",
                                   "--no-open"]), \
                contextlib.redirect_stdout(io.StringIO()):
            paxel.main()

        self.assertTrue(any(c == {"/repoA"} for c in churn_cwds),
                        f"no claude-only churn call; saw {churn_cwds}")
        self.assertTrue(any(c == {"/repoB"} for c in churn_cwds),
                        f"no gemini-only churn call; saw {churn_cwds}")
        self.assertTrue(any(c == {"/repoA", "/repoB"} for c in churn_cwds),
                        f"expected a whole-corpus churn call over both repos; saw {churn_cwds}")


class TestScoringInputsBySource(unittest.TestCase):
    """scoring_inputs_by_source — raw scoring inputs per source x (window + month)."""

    # Two fields joined the set at v12, one on each side of `behavior.actions_per_prompt`:
    #   * `sidechain_tool_calls` -- a diagnostic sibling of tool_calls_total that nothing
    #     scores, published so the delegated share of the tool total is visible
    #     (`partial_terms` cannot express it -- that only fires when wsum DROPS a term, and
    #     the dilution silently lowered a term that stayed fully scored);
    #   * `total_instructions` -- the ratio's DENOMINATOR, typed-text turns plus bare slash
    #     commands. Published rather than implicit so the scored ratio reconciles from the
    #     block alone: (tool_calls_total - sidechain_tool_calls) / total_instructions.
    #     Distinct from `total_prompts`, which stays narrower because the prompt-length and
    #     politeness statistics are built from typed text only.
    _VOLUME = {"total_sessions", "total_prompts", "total_instructions",
               "tool_calls_total", "sidechain_tool_calls", "thinking_blocks"}
    _VELOCITY = {"active_hours", "tool_churn_edit_write", "shell_authored_lines_est"}
    _BEHAVIOR = {"planning_ratio_explore_to_doing", "planning_ratio_without_thinking",
                 "actions_per_prompt", "questions_asked",
                 "error_recovery_ratio", "error_rate_per_100_tools", "api_errors_retries",
                 "fanout_median", "max_session_fanout", "shell_test_runs",
                 "plan_sessions", "planning_skill_sessions",
                 "planning_skill_eligible_sessions",
                 "planning_skill_unmeasured_sessions",
                 "planning_skill_session_scope_state",
                 "planning_skill_session_share", "planning_skill_session_coverage",
                 "eligible_change_sessions", "test_covered_change_sessions",
                 "review_covered_change_sessions", "browser_checked_change_sessions",
                 "static_only_change_sessions",
                 "planned_eligible_sessions",
                 "evidence_eligible_sessions", "orchestratable_sessions",
                 "delegated_orchestratable_sessions", "ordered_facts_state",
                 "delegate_actions", "linked_model_pairs", "linked_model_routing_state",
                 # v12: whether `actions_per_prompt`'s top-level numerator is trustworthy for
                 # the source(s) in this block. A `*_state` string, same convention as
                 # `ordered_facts_state` / `linked_model_routing_state` -- "unmeasured" means
                 # the adapter dispatched a subagent without being able to label the resulting
                 # calls, so aq.py drops the Steering-leverage term instead of scoring 0.0.
                 "sidechain_label_state",
                 "parallel_dispatch_turns", "delegating_sessions", "parallel_session_share",
                 "background_tasks", "iteration_depth_mean", "iteration_depth_p90",
                 "iteration_depth_max", "files_hammered_over_15x", "no_tool_activity"}
    _STACK = {"skills_distinct", "skills_total", "compounding_writes",
              "subagent_types_distinct", "subagent_types", "max_session_subagent_types",
              "top_skills", "skills_all", "models"}
    _TOOLS = {"agent_calls", "mcp_servers_distinct", "clis_distinct", "toolsearch_calls",
              "task_tool_calls", "cli_calls", "mcp_calls", "tool_diversity",
              "tool_entropy_normalized", "top_tools",
              "mcp_knowledge_calls", "mcp_knowledge_servers", "mcp_knowledge_server_names",
              "mcp_subcategory_breakdown", "mcp_grounded_sessions", "mcp_write_sessions"}

    def _stats(self):
        rows = []
        rows += _claude_turn("si-jan", "2026-01-10T10:00:00.000Z", tool="Edit",
                             file_path="/Users/demo/proj/a.py",
                             new_string="x\ny", prompt="jan one")
        rows += _claude_turn("si-feb", "2026-02-12T11:00:00.000Z", tool="Write",
                             file_path="/Users/demo/proj/b.py",
                             new_string="z", prompt="feb one")
        return _run_claude_transcript(self, rows)

    def test_payload_has_version_and_by_source(self):
        stats = self._stats()
        summary = paxel.build_summary(stats)
        # Compared against the constant on purpose: this test is about the payload WIRING
        # (does build_summary echo the version at all), not about which version is current.
        # The literal is hard-pinned in test_scoring_vectors, test_scoring_v5 and
        # test_documentation_contract, so an accidental bump still fails three tests.
        self.assertEqual(summary["scoring_inputs_version"], SCORING_INPUTS_VERSION)
        self.assertIn("claude", summary["scoring_inputs_by_source"])

    def test_block_field_set_window_and_monthly(self):
        stats = self._stats()
        sibs = paxel.build_summary(stats)["scoring_inputs_by_source"]
        block = sibs["claude"]
        self.assertIn("window", block)
        self.assertIn("monthly", block)
        all_blocks = [block["window"]] + list(block["monthly"])
        for b in all_blocks:
            self.assertEqual(b["source"], "claude")
            self.assertEqual(set(b["volume"]), self._VOLUME)
            self.assertEqual(set(b["velocity"]), self._VELOCITY)
            self.assertEqual(set(b["behavior"]), self._BEHAVIOR)
            self.assertEqual(set(b["stack"]), self._STACK)
            self.assertEqual(set(b["tools"]), self._TOOLS)
        months = sorted(m["month"] for m in block["monthly"])
        self.assertEqual(months, ["2026-01", "2026-02"])

    def test_window_volume_matches_corpus(self):
        stats = self._stats()
        sibs = paxel.build_summary(stats)["scoring_inputs_by_source"]
        w = sibs["claude"]["window"]["volume"]
        self.assertEqual(w["total_prompts"], stats["volume"]["total_prompts"])
        self.assertEqual(w["tool_calls_total"], stats["volume"]["tool_calls_total"])

    def test_scoring_monthly_full_not_serialized(self):
        stats = self._stats()
        self.assertNotIn("_scoring_monthly_full", stats)

    def test_raw_skill_names_present(self):
        rows = _claude_turn("sk", "2026-03-01T10:00:00.000Z", prompt="use skill",
                            tool="Skill")
        rows[1]["message"]["content"][1]["input"]["skill"] = "writing-plans"
        stats = _run_claude_transcript(self, rows)
        block = paxel.build_summary(stats)["scoring_inputs_by_source"]["claude"]["window"]
        names = [k for k, _ in block["stack"]["skills_all"]]
        self.assertIn("writing-plans", names)

    def test_shareable_payload_retains_raw_custom_skill_and_mcp_identifiers(self):
        custom_skill = "customer-acme-release-review"
        custom_mcp_server = "customer-acme-prod"
        skill_rows = _claude_turn(
            "raw-skill", "2026-03-01T10:00:00.000Z", prompt="use custom skill", tool="Skill")
        skill_rows[1]["message"]["content"][1]["input"]["skill"] = custom_skill
        mcp_rows = _claude_turn(
            "raw-mcp", "2026-03-01T11:00:00.000Z", prompt="query custom server",
            tool=f"mcp__{custom_mcp_server}__lookup")

        summary = paxel.build_summary(_run_claude_transcript(self, skill_rows + mcp_rows))

        self.assertIn(custom_skill, [entry["name"] for entry in summary["ecosystem"]["top_skills"]])
        self.assertIn(
            custom_mcp_server,
            [entry["server"] for entry in summary["ecosystem"]["top_mcp_servers"]],
        )
        window = summary["scoring_inputs_by_source"]["claude"]["window"]
        self.assertIn(custom_skill, dict(window["stack"]["skills_all"]))
        self.assertIn(
            f"mcp__{custom_mcp_server}__lookup",
            dict(window["tools"]["top_tools"]),
        )

    def _grounded_rows(self, sid, ts):
        return [
            {"type": "assistant", "sessionId": sid, "cwd": "/repo", "timestamp": ts,
             "message": {"role": "assistant", "content": [
                 {"type": "tool_use", "name": "mcp__engram__mem_search", "input": {}}]}},
            {"type": "assistant", "sessionId": sid, "cwd": "/repo", "timestamp": ts,
             "message": {"role": "assistant", "content": [
                 {"type": "tool_use", "name": "Edit",
                  "input": {"file_path": "/repo/a.py", "new_string": "x", "old_string": ""}}]}},
        ]

    def test_window_tools_block_carries_mcp_grounded_sessions(self):
        rows = _claude_turn("g1", "2026-03-01T10:00:00.000Z", prompt="ground it")
        rows += self._grounded_rows("g1", "2026-03-01T10:05:00.000Z")
        stats = _run_claude_transcript(self, rows)
        window = paxel.build_summary(stats)["scoring_inputs_by_source"]["claude"]["window"]
        self.assertEqual(window["tools"]["mcp_grounded_sessions"], 1)

    def test_monthly_tools_block_carries_mcp_grounded_sessions(self):
        rows = self._grounded_rows("g1", "2026-03-01T10:00:00.000Z")
        stats = _run_claude_transcript(self, rows)
        block = paxel.build_summary(stats)["scoring_inputs_by_source"]["claude"]
        march = next(m for m in block["monthly"] if m["month"] == "2026-03")
        self.assertEqual(march["tools"]["mcp_grounded_sessions"], 1)


class TestPerSourceParityRegressions(unittest.TestCase):
    """Per-source stats must match a per-slice _accumulate (the pre-single-pass path):
    source-local null-honesty, source-local git window, and the session-count fallback."""

    def test_single_active_source_among_many_does_not_crash(self):
        """P1: ≥2 source types discovered but only 1 active in-window must not make
        main() take the multi-source path with None entries (build_scoring_inputs(None))."""
        claude_dir = tempfile.mkdtemp(prefix="paxel-p1-claude-")
        gemini_dir = tempfile.mkdtemp(prefix="paxel-p1-gemini-")
        out = tempfile.mkdtemp(prefix="paxel-p1-out-")
        empty = tempfile.mkdtemp(prefix="paxel-p1-empty-")
        for d in (claude_dir, gemini_dir, out, empty):
            self.addCleanup(shutil.rmtree, d, ignore_errors=True)

        csess = os.path.join(claude_dir, "proj-a")
        os.makedirs(csess, exist_ok=True)
        with open(os.path.join(csess, "s.jsonl"), "w", encoding="utf-8") as fh:
            for r in _claude_turn("c1", "2026-04-01T10:00:00.000Z", cwd="/repoA",
                                  prompt="claude in window"):
                fh.write(json.dumps(r) + "\n")

        # Gemini is discovered (file mtime is now) but every event is far before the
        # window, so its slice ends up with zero in-window prompts/tools/sessions.
        gsess = os.path.join(gemini_dir, "hash1")
        os.makedirs(gsess, exist_ok=True)
        gem = {"sessionId": "g1", "projectHash": "hash1",
               "messages": [{"id": "u1", "type": "user", "content": "old gemini work",
                             "timestamp": "2020-01-01T10:00:00.000Z"}]}
        with open(os.path.join(gsess, "session-x.json"), "w", encoding="utf-8") as fh:
            json.dump(gem, fh)

        dirs = dict(BASE=claude_dir, GEMINI_DIR=gemini_dir, CODEX_DIR=empty,
                    ANTIGRAVITY_CLI_DIR=empty, ANTIGRAVITY_IDE_DIR=empty, ANTIGRAVITY_DB=os.path.join(empty, "nope.vscdb"),
                    PI_DIR=empty, OPENCODE_DIR=empty, CURSOR_DIR=empty,
                    CURSOR_DB=os.path.join(empty, "no.vscdb"))
        with mock.patch.multiple(paxel, OUT_DIR=out, **dirs), \
                mock.patch.object(sys, "argv",
                                  ["paxel.py", "claude", "gemini", "--include-low-volume",
                                   "--no-open", "--since=2026-01-01"]), \
                contextlib.redirect_stdout(io.StringIO()):
            paxel.main()  # must not raise

        with open(os.path.join(out, "stats.json"), encoding="utf-8") as fh:
            stats = json.load(fh)
        # Both source types discovered → multi-source path, real entry for the active one.
        self.assertIn("claude", stats["scoring_inputs_by_source"])

    def test_prompt_only_source_reports_none_for_tool_metrics(self):
        """P2: a source with sessions but zero tool calls is null-honest source-locally
        (None), not numeric 0 inherited from a tool-active corpus."""
        acc = Accumulator()
        acc.begin_file("gemini", "/g/s.json")
        for ev in (_user_prompt_event("g1", "2026-03-01T10:00:00.000Z"),
                   _user_prompt_event("g1", "2026-03-01T10:05:00.000Z", "another note")):
            acc.observe(ev, None, None)
        acc.end_file()
        s = acc.to_source_stats("gemini", None, None)

        self.assertEqual(s["volume"]["tool_calls_total"], 0)
        self.assertGreater(s["volume"]["total_prompts"], 0)
        b = s["behavior"]
        self.assertIsNone(b["error_rate_per_100_tools"])
        self.assertIsNone(b["error_recovery_ratio"])
        self.assertIsNone(b["iteration_depth_mean"])
        self.assertIsNone(b["fanout_median"])

    def test_undated_session_counted_via_session_files_fallback(self):
        """P3: a slice whose events are undated (no parseable timestamp) still counts
        the session via the len(session_files) fallback."""
        acc = Accumulator()
        acc.begin_file("gemini", "/g/s.json")
        acc.observe(_user_prompt_event("u1", None, "undated work"), None, None)
        acc.end_file()
        s = acc.to_source_stats("gemini", None, None)
        self.assertEqual(s["volume"]["total_sessions"], 1)


class TestPlanCeremonyToolCounting(unittest.TestCase):
    """Plan-ceremony metric: a session with any plan-signal tool must mark exactly one
    planning session (behavior.plan_sessions), read-only plan tools must NOT, and the
    count must NOT leak a fabricated 'plan' skill into the raw skill exports.

    Regression: commit #22 counted only EnterPlanMode/TodoWrite, so Claude Code's native
    plan mode — which emits ExitPlanMode (shift+tab -> present plan) — scored 0."""

    def _source_stats(self, tool, sid="s1"):
        acc = Accumulator()
        acc.begin_file("claude", "/c/s.jsonl")
        for row in _claude_turn(sid, "2026-05-01T10:00:00.000Z",
                                tool=tool, prompt="plan it"):
            # sources.iter_events stamps isSidechain=False on Claude root transcripts;
            # feed rows the same way so planning identity resolves as it does in
            # production instead of failing closed to `unmeasured`.
            acc.observe(dict(row, isSidechain=False), None, None)
        acc.end_file()
        return acc.to_source_stats("claude", None, None)

    def _plan_count(self, tool):
        return self._source_stats(tool)["behavior"]["plan_sessions"]

    def _qualified_count(self, tool):
        """The QUALIFIED numerator that actually scores (planning_skill_sessions),
        as opposed to the legacy plan_sessions union."""
        return self._source_stats(tool)["behavior"]["planning_skill_sessions"]

    def test_exit_plan_mode_without_change_is_not_in_qualified_numerator(self):
        # Claude Code native plan mode (shift+tab -> present plan -> approve) produces an
        # approved plan before any code is written. That is the same construct a planning
        # Skill expresses, but plan-only sessions are outside the eligible-change denominator.
        self.assertEqual(self._qualified_count("ExitPlanMode"), 0)

    def test_enter_plan_mode_without_change_is_not_in_qualified_numerator(self):
        # Cursor's create_plan / switch_mode(plan) normalize to EnterPlanMode.
        self.assertEqual(self._qualified_count("EnterPlanMode"), 0)

    def test_todo_write_is_not_a_qualified_planning_signal(self):
        # The todo family is execution bookkeeping the agent maintains on its own, not a
        # plan produced before building. It already earns "Ordered planning readiness" via
        # the PLAN_MIN_STEPS distinct-step gate, and TaskCreate appears in a large majority
        # of sessions — admitting it here would saturate the term with no behavior change.
        # The legacy union must keep counting it.
        self.assertEqual(self._qualified_count("TodoWrite"), 0)
        self.assertEqual(self._plan_count("TodoWrite"), 1)

    def test_task_create_is_not_a_qualified_planning_signal(self):
        self.assertEqual(self._qualified_count("TaskCreate"), 0)

    def test_todo_read_is_not_a_qualified_planning_signal(self):
        self.assertEqual(self._qualified_count("TodoRead"), 0)

    def test_non_plan_tool_is_not_a_qualified_planning_signal(self):
        self.assertEqual(self._qualified_count("Read"), 0)

    def test_exit_plan_mode_counts(self):
        # The bug: Claude Code native plan mode emits ExitPlanMode, not EnterPlanMode.
        self.assertEqual(self._plan_count("ExitPlanMode"), 1)

    def test_enter_plan_mode_counts(self):
        # Cursor's create_plan normalizes to EnterPlanMode — must stay counted.
        self.assertEqual(self._plan_count("EnterPlanMode"), 1)

    def test_todo_write_counts(self):
        # Codex update_plan / Antigravity manage_task / Cursor todos normalize here.
        self.assertEqual(self._plan_count("TodoWrite"), 1)

    def test_todo_read_does_not_count(self):
        # TodoRead is a read, not a planning act — must not inflate the metric.
        self.assertEqual(self._plan_count("TodoRead"), 0)

    def test_non_plan_tool_does_not_count(self):
        self.assertEqual(self._plan_count("Read"), 0)

    def test_repeated_plan_tool_in_one_session_counts_once(self):
        # The whole point of Option B: TodoWrite fires many times per session but must
        # count the session ONCE, not per call.
        acc = Accumulator()
        acc.begin_file("claude", "/c/s.jsonl")
        for _ in range(5):
            for row in _claude_turn("s1", "2026-05-01T10:00:00.000Z",
                                    tool="TodoWrite", prompt="track"):
                acc.observe(row, None, None)
        acc.end_file()
        self.assertEqual(acc.to_source_stats("claude", None, None)["behavior"]["plan_sessions"], 1)

    def test_plan_tools_do_not_pollute_raw_skill_exports(self):
        # Issue 1: plan-tool counting must NOT fabricate a 'plan' skill in top_skills/
        # skills_all — those exports are for real Skill invocations only.
        stats = self._source_stats("ExitPlanMode")
        st = stats["stack"]
        self.assertNotIn("plan", dict(st["top_skills"]))
        self.assertNotIn("plan", dict(st["skills_all"]))
        self.assertEqual(st["skills_total"], 0)
        # Plan mode remains diagnostic, but does not count without eligible code change.
        # Proves the plan-mode marker does not route through _record_skill.
        self.assertEqual(stats["behavior"]["planning_skill_sessions"], 0)

    def test_plan_sessions_never_exceeds_total_sessions(self):
        # Invariant: plan_sessions (numerator) must never exceed total_sessions
        # (denominator). An UNDATED planning session never enters session_ts, so it
        # is not in the denominator — it must not leak into the numerator either.
        acc = Accumulator()
        acc.begin_file("claude", "/c/s.jsonl")
        # One DATED non-plan session (enters session_ts).
        for row in _claude_turn("dated-1", "2026-05-01T10:00:00.000Z",
                                tool="Read", prompt="just read"):
            acc.observe(row, None, None)
        # One UNDATED plan session (ts=None → no timestamp → not in session_ts).
        for row in _claude_turn("undated-1", None,
                                tool="ExitPlanMode", prompt="plan it"):
            acc.observe(row, None, None)
        acc.end_file()
        s = acc.to_source_stats("claude", None, None)
        self.assertLessEqual(
            s["behavior"]["plan_sessions"], s["volume"]["total_sessions"])

    def test_exit_plan_mode_counts_in_monthly_slice(self):
        # The monthly scoring path must also credit the plan session: a dated ExitPlanMode
        # turn must yield behavior.plan_sessions == 1 for that month's slice, mirroring
        # month_shell_test_runs. Regression guard for the monthly aggregation.
        rows = _claude_turn("m1", "2026-05-01T10:00:00.000Z",
                            tool="ExitPlanMode", prompt="plan it")
        stats = _run_claude_transcript(self, rows)
        block = paxel.build_summary(stats)["scoring_inputs_by_source"]["claude"]
        may = next(m for m in block["monthly"] if m["month"] == "2026-05")
        self.assertEqual(may["behavior"]["plan_sessions"], 1)
        self.assertEqual(may["behavior"]["planning_skill_sessions"], 0)


class TestPlanCeremonyIsNeitherExploreNorDoing(unittest.TestCase):
    """planning_ratio_explore_to_doing must not count planning ceremony on either side.

    The corpus path reads cat_counter; the monthly path in scoring/inputs.py rebuilds
    categories from month_tool_counter by NAME. Both must agree, or the rolling-AQ blend
    mixes two definitions of the same ratio."""

    def _transcript(self, tools):
        """One turn per tool. Turn count is held constant across compared variants on
        purpose: every _claude_turn also emits a thinking block, and thinking_blocks is
        added to the explore numerator, so varying the turn count would confound the
        category effect this class is measuring."""
        rows = []
        for i, tool in enumerate(tools):
            rows += _claude_turn(f"s{i}", f"2026-05-1{i}T12:00:00.000Z",
                                 tool=tool, prompt="work")
        return _run_claude_transcript(self, rows)

    def test_plan_tools_are_excluded_from_the_explore_numerator(self):
        # Same three turns, so the same three thinking blocks: the only difference is
        # whether the two extra tools classify as explore.
        as_reads = self._transcript(["Read", "Read", "Read"])
        as_plan = self._transcript(["Read", "ExitPlanMode", "TodoWrite"])
        self.assertEqual(as_reads["behavior"]["explore_actions"], 6)   # 3 reads + 3 thinking
        self.assertEqual(as_plan["behavior"]["explore_actions"], 4)    # 1 read  + 3 thinking

    def test_plan_tools_do_not_move_the_explore_to_doing_ratio(self):
        as_reads = self._transcript(["Edit", "Read", "Read"])
        as_plan = self._transcript(["Edit", "ExitPlanMode", "EnterPlanMode"])
        self.assertGreater(as_reads["behavior"]["planning_ratio_explore_to_doing"],
                           as_plan["behavior"]["planning_ratio_explore_to_doing"])
        # doing is unchanged: plan tools were never a doing class, and must not become one.
        self.assertEqual(as_plan["behavior"]["produce_actions"],
                         as_reads["behavior"]["produce_actions"])
        self.assertEqual(as_plan["behavior"]["execute_actions"],
                         as_reads["behavior"]["execute_actions"])
        self.assertEqual(as_plan["behavior"]["delegate_actions"],
                         as_reads["behavior"]["delegate_actions"])

    def test_monthly_slice_uses_the_same_ratio_definition_as_the_corpus(self):
        # Honest scope: this passes with or without the taxonomy change, because both the
        # corpus and the monthly rebuild in scoring/inputs.py go through classify_tool, so
        # a name-decidable change lands on both for free. It is here as the standing guard
        # for the half that is NOT name-decidable — excluding planning Skill/Agent calls
        # from `doing` needs a counter threaded into the monthly path, and if that
        # threading is ever dropped the two implementations diverge silently.
        stats = self._transcript(["Read", "Edit", "ExitPlanMode", "TodoWrite"])
        block = paxel.build_summary(stats)["scoring_inputs_by_source"]["claude"]
        may = next(m for m in block["monthly"] if m["month"] == "2026-05")
        self.assertEqual(may["behavior"]["planning_ratio_explore_to_doing"],
                         stats["behavior"]["planning_ratio_explore_to_doing"])

    def test_plan_category_is_still_reported_in_the_tool_mix(self):
        # Neutral in the ratio, but not invisible: the descriptive breakdown keeps it.
        stats = self._transcript(["ExitPlanMode", "TodoWrite"])
        self.assertEqual(stats["tools"]["category_breakdown"].get("plan"), 2)


class TestPlanningCeremonyCallsLeaveTheDoingDenominator(unittest.TestCase):
    """The other half of one-home-per-signal. A planning Skill classifies `execute` and a
    planning Agent dispatch classifies `delegate`, so both land in the `doing` DENOMINATOR
    of planning_ratio_explore_to_doing — invoking a planning skill LOWERED the very term
    meant to reward thinking first. They are now subtracted from `doing` only.

    Deliberately narrow: only the Skill call itself and the Agent dispatch itself. NOT
    attributionSkill, which is a per-TURN field — excluding on that basis would strip
    every Edit and Bash in a planning-attributed turn out of `doing`."""

    # Every variant carries the SAME two explore calls, so the explore numerator is fixed
    # at 2 and the ratio moves only when `doing` does. Without a positive numerator the
    # ratio is 0 regardless of the denominator and every assertion below would be vacuous.
    _EXPLORE = 2

    def _tool(self, name, inp=None):
        return {"type": "tool_use", "name": name, "input": inp or {}}

    def _edit(self):
        return self._tool("Edit", {"file_path": "a.py", "new_string": "x", "old_string": ""})

    def _stats(self, blocks, attribution=None):
        """One assistant turn, no thinking blocks, prefixed with two Reads so explore is 2."""
        content = [self._tool("Read", {"file_path": f"r{i}.py"}) for i in range(self._EXPLORE)]
        content += blocks
        assistant = {"type": "assistant", "sessionId": "s1", "cwd": "/repo",
                     "timestamp": "2026-05-15T12:00:00.000Z",
                     "message": {"role": "assistant", "model": "claude-opus-4-8",
                                 "content": content}}
        if attribution:
            assistant["attributionSkill"] = attribution
        rows = [
            {"type": "user", "sessionId": "s1", "cwd": "/repo",
             "timestamp": "2026-05-15T12:00:00.000Z",
             "message": {"role": "user", "content": "work"}},
            assistant,
        ]
        return _run_claude_transcript(self, rows)

    def _ratio(self, stats):
        return stats["behavior"]["planning_ratio_explore_to_doing"]

    def test_planning_skill_call_leaves_doing_but_stays_a_counted_skill(self):
        stats = self._stats([self._edit(), self._tool("Skill", {"skill": "writing-plans"})])
        self.assertEqual(stats["behavior"]["planning_dispatch_actions"], 1)
        # Edit is the only doing call left: 2 explore / 1 doing. Without the subtraction
        # the planning Skill would also count as doing and this would be 1.0.
        self.assertEqual(self._ratio(stats), 2.0)
        # Raw category counts are deliberately untouched — only the ratio is adjusted.
        self.assertEqual(stats["behavior"]["execute_actions"], 1)
        # ...and the skill is still a real, counted skill invocation.
        self.assertEqual(stats["stack"]["skills_total"], 1)
        self.assertEqual(stats["stack"]["skills_distinct"], 1)
        self.assertIn("writing-plans", dict(stats["stack"]["skills_all"]))

    def test_planning_agent_dispatch_leaves_doing_but_stays_delegation(self):
        planning = self._stats([self._edit(),
                                self._tool("Agent", {"subagent_type": "writing-plans"})])
        general = self._stats([self._edit(),
                               self._tool("Agent", {"subagent_type": "general-purpose"})])
        self.assertEqual(planning["behavior"]["planning_dispatch_actions"], 1)
        self.assertEqual(general["behavior"]["planning_dispatch_actions"], 0)
        # The planning dispatch leaves the denominator; the general one does not.
        self.assertEqual(self._ratio(planning), 2.0)
        self.assertEqual(self._ratio(general), 1.0)
        # Delegation is Execution-axis credit and must be identical either way.
        self.assertEqual(planning["behavior"]["delegate_actions"],
                         general["behavior"]["delegate_actions"])

    def test_non_planning_skill_and_agent_stay_in_doing(self):
        stats = self._stats([self._tool("Skill", {"skill": "code-review"}),
                             self._tool("Agent", {"subagent_type": "general-purpose"})])
        self.assertEqual(stats["behavior"]["planning_dispatch_actions"], 0)
        self.assertEqual(self._ratio(stats), 1.0)   # 2 explore / 2 doing

    def test_attribution_skill_does_not_strip_the_whole_turn_from_doing(self):
        """The regression this narrow predicate exists to prevent. attributionSkill is
        per-turn, so honouring it here would remove every tool call in the turn from the
        denominator. On a real corpus most planning-skill evidence arrives this way, so the
        ratio would be inflated across the board."""
        stats = self._stats([self._edit(), self._tool("Bash", {"command": "pytest"})],
                            attribution="writing-plans")
        self.assertEqual(stats["behavior"]["planning_dispatch_actions"], 0)
        self.assertEqual(self._ratio(stats), 1.0)   # 2 explore / 2 doing, nothing stripped

    def test_bash_skill_md_read_is_a_read_not_a_ceremony_dispatch(self):
        stats = self._stats([self._edit(), self._tool(
            "Bash", {"command": "cat /Users/me/.codex/skills/writing-plans/SKILL.md"})])
        self.assertEqual(stats["behavior"]["planning_dispatch_actions"], 0)
        # A read-only `cat` is exploration (S8), so it joins the numerator rather than
        # leaving the denominator as a ceremony would: 3 explore / 1 Edit.
        self.assertEqual(self._ratio(stats), 3.0)

    def test_monthly_slice_subtracts_ceremony_like_the_corpus(self):
        """The monthly ratio is a second implementation in scoring/inputs.py that rebuilds
        categories from tool NAMES, so it cannot see subagent_type or skill. Without the
        counter threaded through it would publish 1.0 while the corpus publishes 2.0."""
        stats = self._stats([self._edit(), self._tool("Skill", {"skill": "writing-plans"})])
        block = paxel.build_summary(stats)["scoring_inputs_by_source"]["claude"]
        may = next(m for m in block["monthly"] if m["month"] == "2026-05")
        self.assertEqual(may["behavior"]["planning_ratio_explore_to_doing"], 2.0)
        self.assertEqual(may["behavior"]["planning_ratio_explore_to_doing"],
                         self._ratio(stats))
        # The corpus slice publishes the subtrahend so its ratio can be reconciled in the
        # report. The monthly published block deliberately does NOT: that payload is the
        # mirdash wire contract, pinned by an exact key-set test elsewhere in this file,
        # and nothing on the other side reads it.
        self.assertEqual(stats["behavior"]["planning_dispatch_actions"], 1)
        self.assertNotIn("planning_dispatch_actions", may["behavior"])

    def test_a_planning_only_corpus_keeps_a_meaningful_ratio(self):
        """The subtraction must never zero the denominator out from under a real numerator.

        A corpus whose ONLY execute/delegate activity is planning dispatch, with no writes,
        would otherwise clamp `doing` to 0 and publish a ratio of 0 — the WORST value for a
        term that rewards exploring, awarded to someone who did nothing but explore and plan.
        Before the subtraction existed this corpus scored 2.0. Inverting a score is worse than
        not adjusting it, so when the subtraction would empty the denominator we keep the raw
        one: a corpus with no build has nothing to compare its exploring against."""
        stats = self._stats([self._tool("Skill", {"skill": "writing-plans"}),
                             self._tool("Agent", {"subagent_type": "sdd-design"})])
        self.assertEqual(stats["behavior"]["planning_dispatch_actions"], 2)
        self.assertEqual(self._ratio(stats), 1.0)   # 2 explore / 2 raw doing, not 2/0

    def test_the_subtraction_still_applies_whenever_real_doing_survives(self):
        # One Edit survives the subtraction, so the adjusted denominator is used: 2/1.
        stats = self._stats([self._edit(),
                             self._tool("Skill", {"skill": "writing-plans"})])
        self.assertEqual(stats["behavior"]["planning_dispatch_actions"], 1)
        self.assertEqual(self._ratio(stats), 2.0)


class TestCrossSourcePlanToolNormalization(unittest.TestCase):
    """FU-3: close the chain — each source's NATIVE plan tool must normalize to a name
    the plan-ceremony counter recognizes ("EnterPlanMode"/"ExitPlanMode"/"TodoWrite").
    The accumulator tests above prove canonical names mark a planning session; these
    prove the source readers actually produce those canonical names before the session
    is marked as a planning session."""

    _COUNTED = {"EnterPlanMode", "ExitPlanMode", "TodoWrite"}

    def test_cursor_create_plan_normalizes_to_counted_name(self):
        from gnomon.sources.cursor import _cursor_tool_name
        self.assertEqual(_cursor_tool_name("create_plan"), "EnterPlanMode")
        self.assertIn(_cursor_tool_name("create_plan"), self._COUNTED)

    def test_cursor_todo_tools_normalize_to_counted_name(self):
        from gnomon.sources.cursor import _cursor_tool_name
        for native in ("update_todo", "update_todos", "update_current_step"):
            self.assertEqual(_cursor_tool_name(native), "TodoWrite", native)

    def test_codex_update_plan_normalizes_to_counted_name(self):
        from gnomon.sources.codex import _codex_tool
        name, _ = _codex_tool({"name": "update_plan", "arguments": "{}"})
        self.assertEqual(name, "TodoWrite")
        self.assertIn(name, self._COUNTED)

    def test_antigravity_manage_task_normalizes_to_counted_name(self):
        from gnomon.sources.antigravity import _AG_TOOL
        self.assertEqual(_AG_TOOL["manage_task"], "TodoWrite")
        self.assertIn(_AG_TOOL["manage_task"], self._COUNTED)


class TestContextGroundingStateMachine(unittest.TestCase):
    """Context Intelligence's behavioral grounding signal: a session is GROUNDED when a
    knowledge-MCP call (any) OR an explore-class project/data/design MCP call precedes
    a later Edit/Write/MultiEdit/NotebookEdit event in that SAME session. Mirrors the
    `_pending_error` per-session, per-file transient state machine pattern."""

    @staticmethod
    def _mcp_ev(sid, ts, server="engram", tool="mem_search"):
        return {"type": "assistant", "sessionId": sid, "timestamp": ts,
                "message": {"role": "assistant", "content": [
                    {"type": "tool_use", "name": f"mcp__{server}__{tool}", "input": {}}]}}

    @staticmethod
    def _native_ev(sid, ts, tool):
        return {"type": "assistant", "sessionId": sid, "timestamp": ts,
                "message": {"role": "assistant", "content": [
                    {"type": "tool_use", "name": tool,
                     "input": {"url": "https://example.com"}}]}}

    @staticmethod
    def _write_ev(sid, ts, name="Edit", file_path="/repo/a.py"):
        inp = {"file_path": file_path}
        if name == "Edit":
            inp["new_string"] = "x"
            inp["old_string"] = ""
        elif name == "Write":
            inp["content"] = "x"
        elif name == "NotebookEdit":
            inp = {"notebook_path": file_path, "new_source": "x"}
        elif name == "MultiEdit":
            inp = {"file_path": file_path,
                   "edits": [{"new_string": "x", "old_string": ""}]}
        return {"type": "assistant", "sessionId": sid, "timestamp": ts,
                "message": {"role": "assistant", "content": [
                    {"type": "tool_use", "name": name, "input": inp}]}}

    def _acc(self, events):
        acc = Accumulator()
        acc.begin_file("claude", "/c/s.jsonl")
        for ev in events:
            acc.observe(ev, None, None)
        acc.end_file()
        return acc

    def test_knowledge_call_then_edit_same_session_is_grounded(self):
        acc = self._acc([
            self._mcp_ev("s1", "2026-05-01T10:00:00.000Z"),
            self._write_ev("s1", "2026-05-01T10:01:00.000Z", "Edit"),
        ])
        self.assertIn("s1", acc.grounded_sessions)

    def test_edit_then_knowledge_call_wrong_order_not_grounded(self):
        acc = self._acc([
            self._write_ev("s1", "2026-05-01T10:00:00.000Z", "Edit"),
            self._mcp_ev("s1", "2026-05-01T10:01:00.000Z"),
        ])
        self.assertNotIn("s1", acc.grounded_sessions)

    def test_knowledge_call_with_no_later_write_not_grounded(self):
        acc = self._acc([self._mcp_ev("s1", "2026-05-01T10:00:00.000Z")])
        self.assertNotIn("s1", acc.grounded_sessions)

    def test_write_with_no_preceding_knowledge_call_not_grounded(self):
        acc = self._acc([self._write_ev("s1", "2026-05-01T10:00:00.000Z", "Edit")])
        self.assertNotIn("s1", acc.grounded_sessions)

    def test_two_writes_after_one_call_counts_one_grounded_session(self):
        # Consume-once: the first grounded write flips the pending flag off.
        acc = self._acc([
            self._mcp_ev("s1", "2026-05-01T10:00:00.000Z"),
            self._write_ev("s1", "2026-05-01T10:01:00.000Z", "Edit"),
            self._write_ev("s1", "2026-05-01T10:02:00.000Z", "Edit"),
        ])
        self.assertEqual(len(acc.grounded_sessions), 1)
        self.assertIn("s1", acc.grounded_sessions)

    def test_write_branch_covers_all_four_tool_types(self):
        for tool in ("Edit", "Write", "MultiEdit", "NotebookEdit"):
            with self.subTest(tool=tool):
                acc = self._acc([
                    self._mcp_ev(f"s-{tool}", "2026-05-01T10:00:00.000Z"),
                    self._write_ev(f"s-{tool}", "2026-05-01T10:01:00.000Z", tool),
                ])
                self.assertIn(f"s-{tool}", acc.grounded_sessions, tool)

    def test_non_knowledge_mcp_call_does_not_ground(self):
        # A browser-category MCP call must NOT mark grounding.
        acc = self._acc([
            self._mcp_ev("s1", "2026-05-01T10:00:00.000Z", server="playwright", tool="navigate"),
            self._write_ev("s1", "2026-05-01T10:01:00.000Z", "Edit"),
        ])
        self.assertNotIn("s1", acc.grounded_sessions)

    def test_web_fetch_and_search_do_not_ground_while_disabled(self):
        for tool in ("WebFetch", "WebSearch"):
            with self.subTest(tool=tool):
                acc = self._acc([
                    self._native_ev("s1", "2026-05-01T10:00:00.000Z", tool),
                    self._write_ev("s1", "2026-05-01T10:01:00.000Z", "Edit"),
                ])
                self.assertNotIn("s1", acc.grounded_sessions)

    def test_distinct_sessions_independent(self):
        acc = self._acc([
            self._mcp_ev("s1", "2026-05-01T10:00:00.000Z"),
            self._write_ev("s1", "2026-05-01T10:01:00.000Z", "Edit"),
            self._write_ev("s2", "2026-05-01T10:02:00.000Z", "Edit"),  # no grounding call
        ])
        self.assertIn("s1", acc.grounded_sessions)
        self.assertNotIn("s2", acc.grounded_sessions)

    def test_corpus_stats_surfaces_grounded_sessions_count(self):
        acc = self._acc([
            self._mcp_ev("s1", "2026-05-01T10:00:00.000Z"),
            self._write_ev("s1", "2026-05-01T10:01:00.000Z", "Edit"),
        ])
        stats = acc.to_corpus_stats(None, None, False)
        self.assertEqual(stats["tools"]["mcp_grounded_sessions"], 1)

    def test_source_stats_surfaces_grounded_sessions_count(self):
        acc = self._acc([
            self._mcp_ev("s1", "2026-05-01T10:00:00.000Z"),
            self._write_ev("s1", "2026-05-01T10:01:00.000Z", "Edit"),
        ])
        s_stats = acc.to_source_stats("claude", None, None)
        self.assertEqual(s_stats["tools"]["mcp_grounded_sessions"], 1)

    def test_monthly_slice_surfaces_grounded_sessions(self):
        acc = self._acc([
            self._mcp_ev("s1", "2026-05-01T10:00:00.000Z"),
            self._write_ev("s1", "2026-05-01T10:01:00.000Z", "Edit"),
        ])
        stats = acc.to_corpus_stats(None, None, False)
        may = next(m for m in stats["_scoring_monthly_full"] if m["month"] == "2026-05")
        self.assertEqual(may["stats_full"]["tools"]["mcp_grounded_sessions"], 1)

    # ---- expanded context grounding (project/data/design explore calls) ----

    def test_project_read_mcp_grounds(self):
        acc = self._acc([
            self._mcp_ev("s1", "2026-05-01T10:00:00.000Z",
                         server="Atlassian", tool="get_issue"),
            self._write_ev("s1", "2026-05-01T10:01:00.000Z", "Edit"),
        ])
        self.assertIn("s1", acc.grounded_sessions)

    def test_project_write_mcp_does_not_ground(self):
        acc = self._acc([
            self._mcp_ev("s1", "2026-05-01T10:00:00.000Z",
                         server="Atlassian", tool="create_issue"),
            self._write_ev("s1", "2026-05-01T10:01:00.000Z", "Edit"),
        ])
        self.assertNotIn("s1", acc.grounded_sessions)

    def test_data_read_mcp_grounds(self):
        acc = self._acc([
            self._mcp_ev("s1", "2026-05-01T10:00:00.000Z",
                         server="claude_ai_Notion", tool="notion_search"),
            self._write_ev("s1", "2026-05-01T10:01:00.000Z", "Edit"),
        ])
        self.assertIn("s1", acc.grounded_sessions)

    def test_data_write_mcp_does_not_ground(self):
        acc = self._acc([
            self._mcp_ev("s1", "2026-05-01T10:00:00.000Z",
                         server="claude_ai_Notion", tool="notion_update_page"),
            self._write_ev("s1", "2026-05-01T10:01:00.000Z", "Edit"),
        ])
        self.assertNotIn("s1", acc.grounded_sessions)

    def test_design_read_mcp_grounds(self):
        acc = self._acc([
            self._mcp_ev("s1", "2026-05-01T10:00:00.000Z",
                         server="Figma", tool="get_design_context"),
            self._write_ev("s1", "2026-05-01T10:01:00.000Z", "Edit"),
        ])
        self.assertIn("s1", acc.grounded_sessions)

    def test_communication_read_mcp_does_not_ground(self):
        acc = self._acc([
            self._mcp_ev("s1", "2026-05-01T10:00:00.000Z",
                         server="claude_ai_Slack", tool="slack_read_channel"),
            self._write_ev("s1", "2026-05-01T10:01:00.000Z", "Edit"),
        ])
        self.assertNotIn("s1", acc.grounded_sessions)

    def test_infra_mcp_does_not_ground(self):
        acc = self._acc([
            self._mcp_ev("s1", "2026-05-01T10:00:00.000Z",
                         server="coolify", tool="status"),
            self._write_ev("s1", "2026-05-01T10:01:00.000Z", "Edit"),
        ])
        self.assertNotIn("s1", acc.grounded_sessions)


class TestSkillUsesAnyReadsFullList(unittest.TestCase):
    """Issue 2: _skill_uses_any must scan skills_all (up to 200), not just top_skills (15).
    A planning/quality skill ranked past the 15th slot must still count."""

    def test_counts_skill_beyond_top_15(self):
        from gnomon.scoring.gstack import _skill_uses_any
        # 15 unrelated high-use skills crowd out top_skills; the plan skill ranks 16th.
        filler = [[f"skill-{i}", 100 - i] for i in range(15)]
        skills_all = filler + [["writing-plan", 3]]
        stats = {"stack": {"top_skills": filler, "skills_all": skills_all}}
        self.assertEqual(_skill_uses_any(stats, ("writing-plan",)), 3)

    def test_falls_back_to_top_skills_when_no_skills_all(self):
        from gnomon.scoring.gstack import _skill_uses_any
        stats = {"stack": {"top_skills": [["writing-plan", 2]]}}
        self.assertEqual(_skill_uses_any(stats, ("writing-plan",)), 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
