"""A review skill the developer types as a slash command is a review.

Claude Code records a typed `/code-review` as a user row with `<command-name>`, then the
skill body as an `isMeta` row, then assistant turns carrying `attributionSkill`. There is
no Skill tool call, so review coverage must read the turn attribution, the same way
planning already does (`_fact_plan_skill`)."""
import json
import os
import tempfile
import unittest

from gnomon.cli.local import _accumulate

SID, CWD = "typed-review", "/repo"


def _row(ts, content, role="assistant", **extra):
    message = {"role": role, "content": content}
    if role == "assistant":
        message["model"] = "claude-opus-4"
    row = {"type": role, "sessionId": SID, "timestamp": ts, "cwd": CWD,
           "isSidechain": False, "message": message}
    row.update(extra)
    return row


def _edit(ts, tool_id, path):
    return _row(ts, [{"type": "tool_use", "id": tool_id, "name": "Edit",
                      "input": {"file_path": path, "old_string": "a", "new_string": "b"}}])


def _typed_skill(ts, skill):
    """The two user rows Claude Code writes when the developer types `/<skill>`."""
    return [
        _row(ts, "<command-message>{0}</command-message>\n<command-name>/{0}</command-name>"
             .format(skill), role="user"),
        _row(ts, [{"type": "text",
                   "text": "Base directory for this skill: /home/me/.claude/skills/" + skill}],
             role="user", isMeta=True),
    ]


def _attributed_read(ts, tool_id, skill):
    return _row(ts, [{"type": "tool_use", "id": tool_id, "name": "Bash",
                      "input": {"command": "git diff"}}], attributionSkill=skill)


def _review(second, skill, fix=False):
    """A typed review starting at 12:00:<second>: the command, its skill body and one
    attributed read. With `fix`, the review then edits code and runs a command in the
    same attributed span, with no second review."""
    ts = "2026-06-01T12:00:{:02d}Z".format
    rows = _typed_skill(ts(second), skill) + [
        _attributed_read(ts(second + 1), "diff-{}".format(second), skill)]
    if fix:
        rows += [_row(ts(second + 2), [{"type": "tool_use", "id": "fix-1", "name": "Edit",
                                         "input": {"file_path": "/repo/src/a.py",
                                                   "old_string": "b", "new_string": "c"}}],
                      attributionSkill=skill),
                 _attributed_read(ts(second + 3), "after-fix-1", skill)]
    return rows


def _session(skill, review_between_writes=False, fix=False):
    opening = [_row("2026-06-01T12:00:00Z", "fix the parser", role="user"),
               _edit("2026-06-01T12:00:01Z", "edit-1", "/repo/src/a.py")]
    if review_between_writes:
        return opening + _review(2, skill) + [
            _edit("2026-06-01T12:00:10Z", "edit-2", "/repo/src/b.py")]
    return opening + [_edit("2026-06-01T12:00:02Z", "edit-2", "/repo/src/b.py")] + _review(
        3, skill, fix=fix)


def _review_first(skill):
    """A typed review that runs before any code exists, then edits code and runs on inside
    the same attributed span."""
    return [_row("2026-06-01T12:00:00Z", "review and fix", role="user")] + _review(
        1, skill, fix=True) + [
        _row("2026-06-01T12:00:05Z", [{"type": "tool_use", "id": "fix-2", "name": "Edit",
                                        "input": {"file_path": "/repo/src/b.py",
                                                  "old_string": "b", "new_string": "c"}}],
             attributionSkill=skill),
        _attributed_read("2026-06-01T12:00:06Z", "after-fix-2", skill)]


class _Behavior:
    def _behavior(self, rows):
        with tempfile.TemporaryDirectory() as root:
            path = os.path.join(root, "claude.jsonl")
            with open(path, "w", encoding="utf-8") as fh:
                fh.writelines(json.dumps(row) + "\n" for row in rows)
            stats, _ = _accumulate([("claude", path, "claude")], None, None, None, False,
                                   verbose=False)
        return stats["behavior"]


class TestTypedReviewCommand(_Behavior, unittest.TestCase):
    def test_a_typed_review_skill_after_the_last_write_covers_the_session(self):
        behavior = self._behavior(_session("code-review"))
        self.assertEqual(behavior["eligible_change_sessions"], 1)
        self.assertEqual(behavior["review_covered_change_sessions"], 1)

    def test_a_typed_skill_that_is_not_a_review_does_not(self):
        behavior = self._behavior(_session("writing-docs"))
        self.assertEqual(behavior["eligible_change_sessions"], 1)
        self.assertEqual(behavior["review_covered_change_sessions"], 0)

    def test_a_typed_review_between_writes_covers_the_session(self):
        behavior = self._behavior(_session("code-review", review_between_writes=True))
        self.assertEqual(behavior["eligible_change_sessions"], 1)
        self.assertEqual(behavior["review_covered_change_sessions"], 1)

    def test_fixes_inside_a_typed_review_keep_the_session_covered(self):
        behavior = self._behavior(_session("code-review", fix=True))
        self.assertEqual(behavior["eligible_change_sessions"], 1)
        self.assertEqual(behavior["review_covered_change_sessions"], 1)

    def test_a_typed_review_before_any_code_does_not_cover_what_it_then_writes(self):
        # The span counts once, where it starts: before the first write, so the code its
        # own turns write afterwards stays unreviewed.
        behavior = self._behavior(_review_first("code-review"))
        self.assertEqual(behavior["eligible_change_sessions"], 1)
        self.assertEqual(behavior["review_covered_change_sessions"], 0)


class TestTypedReviewWithRealInterleaving(_Behavior, unittest.TestCase):
    """Real transcripts put a tool_result user row after every tool call, and the
    developer can reply in the middle of a review span."""

    def test_tool_results_inside_the_span_do_not_restart_the_review(self):
        rows = []
        for row in _review_first("code-review"):
            rows.append(row)
            for block in (row["message"]["content"] if row["type"] == "assistant" else []):
                rows.append(_row(row["timestamp"], [{"type": "tool_result",
                                                     "tool_use_id": block["id"],
                                                     "content": "ok"}], role="user"))
        behavior = self._behavior(rows)
        self.assertEqual(behavior["review_covered_change_sessions"], 0)

    def _first_then(self, interruption):
        """A typed review that starts before any code, then `interruption` after its
        first fix, then one more attributed read."""
        rows = _review_first("code-review")
        fix = next(i for i, r in enumerate(rows) if r["type"] == "assistant"
                   and r["message"]["content"][0].get("name") == "Edit")
        return self._behavior(rows[:fix + 1] + interruption + rows[fix + 1:])

    def test_an_unattributed_tool_call_does_not_restart_the_review(self):
        behavior = self._first_then([_row("2026-06-01T12:00:03Z", [
            {"type": "tool_use", "id": "plain-1", "name": "Bash",
             "input": {"command": "ls"}}])])
        self.assertEqual(behavior["review_covered_change_sessions"], 0)

    def test_an_injected_user_row_does_not_restart_the_review(self):
        behavior = self._first_then([
            _row("2026-06-01T12:00:03Z",
                 "<task-notification><task-id>t1</task-id><status>completed</status>"
                 "</task-notification>", role="user",
                 origin={"kind": "task-notification"}),
            _row("2026-06-01T12:00:03Z",
                 "<system-reminder>tests finished</system-reminder>", role="user")])
        self.assertEqual(behavior["review_covered_change_sessions"], 0)

    def test_a_plain_reply_does_not_start_a_new_review(self):
        # "go ahead and fix it" inside the span is not a second review.
        rows = _review_first("code-review") + [
            _row("2026-06-01T12:00:30Z", "ok, apply the fixes", role="user"),
            _attributed_read("2026-06-01T12:00:31Z", "again-1", "code-review")]
        behavior = self._behavior(rows)
        self.assertEqual(behavior["review_covered_change_sessions"], 0)

    def test_typing_the_review_again_starts_a_new_one(self):
        rows = _review_first("code-review") + _review(30, "code-review")
        behavior = self._behavior(rows)
        self.assertEqual(behavior["review_covered_change_sessions"], 1)


if __name__ == "__main__":
    unittest.main()
