"""End to end: a Claude session plans, launches a codex exec worker that changes code
and runs tests, then reviews. The worker's facts fold into the parent change session, so
that one session is eligible, test covered, review covered and planned, while each
source slice counts the work once."""
import json
import os
import tempfile
import unittest

from gnomon.cli.local import _accumulate

PARENT, CHILD, CWD = "claude-parent", "codex-child", "/repo"
PATCH = ("*** Begin Patch\n*** Update File: a.py\n@@\n-old\n+new\n"
         "*** Update File: b.py\n@@\n-old\n+new\n*** End Patch")


def _claude(ts, content, role="assistant"):
    message = {"role": role, "content": content}
    if role == "assistant":
        message["model"] = "claude-opus-4"
    return {"type": role, "sessionId": PARENT, "timestamp": ts, "cwd": CWD,
            "isSidechain": False, "message": message}


def _claude_events():
    return [
        _claude("2026-06-01T12:00:00Z", "fix the parser", role="user"),
        _claude("2026-06-01T12:00:01Z", [{"type": "tool_use", "id": "plan-1", "name": "Skill",
                                          "input": {"skill": "writing-plans"}}]),
        _claude("2026-06-01T12:00:02Z", [{"type": "tool_use", "id": "bash-1", "name": "Bash",
                                          "input": {"command": "codex exec -C /repo 'fix it'"}}]),
        _claude("2026-06-01T12:00:30Z", [{"type": "tool_result", "tool_use_id": "bash-1"}],
                role="user"),
        _claude("2026-06-01T12:01:00Z", [{"type": "tool_use", "id": "review-1", "name": "Skill",
                                          "input": {"skill": "security-review"}}]),
    ]


def _codex_rows():
    ts = "2026-06-01T12:00:05Z"
    return [
        {"type": "session_meta", "timestamp": ts,
         "payload": {"id": CHILD, "cwd": CWD, "originator": "codex_exec"}},
        {"type": "response_item", "timestamp": ts, "payload": {
            "type": "message", "role": "user", "content": "fix it"}},
        {"type": "turn_context", "timestamp": ts,
         "payload": {"model": "gpt-5", "turn_id": "turn-1"}},
        {"type": "response_item", "timestamp": "2026-06-01T12:00:06Z", "payload": {
            "type": "custom_tool_call", "name": "apply_patch", "call_id": "patch-1",
            "input": PATCH}},
        {"type": "response_item", "timestamp": "2026-06-01T12:00:07Z", "payload": {
            "type": "function_call", "name": "exec_command", "call_id": "test-1",
            "arguments": json.dumps({"cmd": "pytest -q"})}},
        {"type": "response_item", "timestamp": "2026-06-01T12:00:08Z", "payload": {
            "type": "function_call_output", "call_id": "test-1", "output": {"success": True}}},
        {"type": "event_msg", "timestamp": "2026-06-01T12:00:09Z",
         "payload": {"type": "task_complete", "turn_id": "turn-1"}},
    ]


class TestLinkedWorkerCoverage(unittest.TestCase):
    def _run(self, claude=None, codex=None, extra_codex=None):
        claude = _claude_events() if claude is None else claude
        codex = _codex_rows() if codex is None else codex
        with tempfile.TemporaryDirectory() as root:
            cpath, xpath = os.path.join(root, "claude.jsonl"), os.path.join(root, "codex.jsonl")
            sources = [("claude", cpath, "claude"), ("codex", xpath, "codex")]
            files = [(cpath, claude), (xpath, codex)]
            for name, rows in (extra_codex or {}).items():
                path = os.path.join(root, name + ".jsonl")
                files.append((path, rows))
                sources.append(("codex", path, "codex"))
            for path, rows in files:
                with open(path, "w", encoding="utf-8") as fh:
                    fh.writelines(json.dumps(row) + "\n" for row in rows)
            return _accumulate(sources, None, None, None, False, verbose=False)

    def test_parent_change_session_gains_worker_tests_and_parent_review(self):
        stats, narrative = self._run()
        behavior = stats["behavior"]
        self.assertEqual(stats["volume"]["total_sessions"], 1)
        self.assertEqual(behavior["eligible_change_sessions"], 1)
        self.assertEqual(behavior["test_covered_change_sessions"], 1)
        self.assertEqual(behavior["review_covered_change_sessions"], 1)
        self.assertEqual((behavior["planning_skill_sessions"],
                          behavior["planning_skill_eligible_sessions"],
                          behavior["planning_skill_unmeasured_sessions"]), (1, 1, 0))

        by_source = narrative["_per_source_stats"]
        claude, codex = by_source["claude"]["behavior"], by_source["codex"]["behavior"]
        self.assertEqual((claude["eligible_change_sessions"],
                          claude["test_covered_change_sessions"],
                          claude["review_covered_change_sessions"]), (1, 1, 1))
        self.assertEqual(codex["eligible_change_sessions"], 0)
        for source, expected in (("claude", (1, 1, 1, 1)), ("codex", (0, 0, 0, 0))):
            month = by_source[source]["_scoring_monthly_full"][0]["stats_full"]["behavior"]
            self.assertEqual((month["eligible_change_sessions"],
                              month["test_covered_change_sessions"],
                              month["review_covered_change_sessions"],
                              month["planning_skill_sessions"]), expected, source)

    def test_worker_planning_skill_read_does_not_credit_the_parent(self):
        # Planning practice counts only markers from the root session; a linked worker
        # is a child session, so its SKILL.md read is a skill use, not parent planning.
        claude = [e for e in _claude_events()
                  if "plan-1" not in json.dumps(e.get("message", {}).get("content", ""))]
        codex = _codex_rows()
        codex.insert(3, {"type": "response_item", "timestamp": "2026-06-01T12:00:05Z",
                         "payload": {"type": "function_call", "name": "exec_command",
                                     "call_id": "plan-read", "arguments": json.dumps(
                                         {"cmd": "cat ~/.codex/skills/writing-plans/SKILL.md"})}})
        stats, narrative = self._run(claude, codex)
        # The worker's read is observed as a skill use, and nothing else plans.
        self.assertEqual(dict(stats["stack"]["skills_all"]),
                         {"security-review": 1, "writing-plans": 1})
        claude_slice = narrative["_per_source_stats"]["claude"]
        months = (stats["_scoring_monthly_full"][0]["stats_full"]["behavior"],
                  claude_slice["_scoring_monthly_full"][0]["stats_full"]["behavior"])
        for behavior in (stats["behavior"], claude_slice["behavior"], *months):
            self.assertEqual((behavior["planning_skill_sessions"],
                              behavior["planning_skill_eligible_sessions"]), (0, 1))

    def test_unrelated_untimed_codex_fact_leaves_the_claude_slice_measured(self):
        # An unlinked Codex session with an untimed tool call makes only the Codex slice
        # incomplete; the Claude slice adopts linked worker facts, not that flag.
        other = [
            {"type": "session_meta", "timestamp": "2026-06-01T13:00:00Z",
             "payload": {"id": "other", "cwd": CWD, "originator": "codex_cli_rs"}},
            {"type": "response_item", "timestamp": "2026-06-01T13:00:00Z", "payload": {
                "type": "message", "role": "user", "content": "look around"}},
            {"type": "turn_context", "timestamp": "2026-06-01T13:00:00Z",
             "payload": {"model": "gpt-5", "turn_id": "turn-9"}},
            {"type": "response_item", "payload": {
                "type": "function_call", "name": "exec_command", "call_id": "untimed",
                "arguments": json.dumps({"cmd": "ls"})}},
        ]
        _, narrative = self._run(extra_codex={"other": other})
        by_source = narrative["_per_source_stats"]
        self.assertEqual(by_source["codex"]["behavior"]["ordered_facts_state"], "unmeasured")
        self.assertEqual(by_source["claude"]["behavior"]["ordered_facts_state"], "measured")

    def test_untimed_linked_worker_fact_marks_the_claude_slice_incomplete(self):
        codex = _codex_rows()
        codex.insert(4, {"type": "response_item", "payload": {
            "type": "function_call", "name": "exec_command", "call_id": "untimed",
            "arguments": json.dumps({"cmd": "ls"})}})
        _, narrative = self._run(codex=codex)
        self.assertEqual(
            narrative["_per_source_stats"]["claude"]["behavior"]["ordered_facts_state"],
            "unmeasured")


if __name__ == "__main__":
    unittest.main()
