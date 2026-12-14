"""A review or a plan made in another Claude session on the same git branch credits the
change session that wrote the code (#125).

Claude Code stamps every event with the session's `gitBranch`. A scheduled reviewer that
checks out a PR branch and reviews it, or a spec planned in one session and built in a
fresh one, leave no other link between the two sessions."""
import json
import os
import tempfile
import unittest

from gnomon.cli.accumulator import branch_linked_sessions
from gnomon.cli.local import _accumulate

BRANCH, CWD = "dhaka/export", "/repo"


def _event(sid, ts, content, role="assistant", branch=BRANCH):
    message = {"role": role, "content": content}
    if role == "assistant":
        message["model"] = "claude-opus-4"
    event = {"type": role, "sessionId": sid, "timestamp": ts, "cwd": CWD,
             "isSidechain": False, "message": message}
    if branch is not None:
        event["gitBranch"] = branch
    return event


def _tool(sid, ts, name, tool_input, branch=BRANCH):
    return _event(sid, ts, [{"type": "tool_use", "id": f"{sid}-{ts}", "name": name,
                             "input": tool_input}], branch=branch)


def _change(day="2026-06-10", branch=BRANCH, sid="change"):
    """A change session: a prompt, then two code writes from 12:00:10."""
    return [
        _event(sid, f"{day}T12:00:00Z", "build the export", role="user", branch=branch),
        _tool(sid, f"{day}T12:00:10Z", "Write",
              {"file_path": "/repo/src/a.py", "content": "x = 1\n"}, branch=branch),
        _tool(sid, f"{day}T12:00:11Z", "Write",
              {"file_path": "/repo/src/b.py", "content": "y = 2\n"}, branch=branch),
    ]


def _review(ts, branch=BRANCH, sid="reviewer"):
    return [_event(sid, ts, "review the PR", role="user", branch=branch),
            _tool(sid, ts, "Bash", {"command": "gh pr review 12 --comment -b ok"}, branch=branch)]


def _plan(ts, branch=BRANCH, sid="planner"):
    return [_event(sid, ts, "plan the export", role="user", branch=branch),
            _tool(sid, ts, "Skill", {"skill": "sdd-propose"}, branch=branch)]


def _task_doc(ts, branch=BRANCH, sid="planner"):
    return [_event(sid, ts, "write the task doc", role="user", branch=branch),
            _tool(sid, ts, "Write", {"file_path": "/repo/odd/tasks/export.md",
                                     "content": "# Export\n"}, branch=branch)]


# An unrelated Codex session, so the run also builds the per-source slices.
_CODEX = [
    {"type": "session_meta", "timestamp": "2026-06-01T09:00:00Z",
     "payload": {"id": "codex-other", "cwd": "/elsewhere", "originator": "codex_cli_rs"}},
    {"type": "response_item", "timestamp": "2026-06-01T09:00:01Z",
     "payload": {"type": "message", "role": "user", "content": "hello"}},
]


class BranchSessionCreditTests(unittest.TestCase):
    def _run(self, *sessions):
        with tempfile.TemporaryDirectory() as root:
            sources = []
            for index, rows in enumerate(list(sessions) + [_CODEX]):
                source = "codex" if rows is _CODEX else "claude"
                path = os.path.join(root, f"s{index}.jsonl")
                with open(path, "w", encoding="utf-8") as fh:
                    fh.writelines(json.dumps(row) + "\n" for row in rows)
                sources.append((source, path, source))
            return _accumulate(sources, None, None, None, False, verbose=False)

    def _views(self, *sessions, month="2026-06"):
        """The behavior block of the corpus, the claude slice and their month."""
        stats, narrative = self._run(*sessions)
        claude = narrative["_per_source_stats"]["claude"]

        def in_month(payload):
            return next(m["stats_full"]["behavior"] for m in payload["_scoring_monthly_full"]
                        if m["month"] == month)
        return [stats["behavior"], claude["behavior"], in_month(stats), in_month(claude)]

    def _reviewed(self, *sessions, **kw):
        return [(b["review_covered_change_sessions"], b["eligible_change_sessions"])
                for b in self._views(*sessions, **kw)]

    def _planned(self, *sessions, **kw):
        return [(b["planning_skill_sessions"], b["planning_skill_eligible_sessions"])
                for b in self._views(*sessions, **kw)]

    # ---- review ----------------------------------------------------------------------

    def test_a_review_in_another_session_on_the_branch_covers_the_change(self):
        self.assertEqual(self._reviewed(_change(), _review("2026-06-11T09:00:00Z")),
                         [(1, 1)] * 4)

    def test_a_review_before_the_first_code_write_does_not(self):
        self.assertEqual(self._reviewed(_change(), _review("2026-06-10T11:00:00Z")),
                         [(0, 1)] * 4)

    def test_a_review_on_another_branch_does_not(self):
        self.assertEqual(self._reviewed(_change(), _review("2026-06-11T09:00:00Z",
                                                           branch="dhaka/other")),
                         [(0, 1)] * 4)

    def test_sessions_on_a_base_branch_are_never_linked(self):
        for base in ("main", "master", "develop", "development", "dev", "trunk", "staging",
                     "uat", "production", "prod", "next", "HEAD", "release/1.2", "release-1.2"):
            with self.subTest(base=base):
                self.assertEqual(self._reviewed(_change(branch=base),
                                                _review("2026-06-11T09:00:00Z", branch=base)),
                                 [(0, 1)] * 4)

    def test_events_without_a_branch_are_never_linked(self):
        self.assertEqual(self._reviewed(_change(branch=None),
                                        _review("2026-06-11T09:00:00Z", branch=None)),
                         [(0, 1)] * 4)

    def test_a_review_in_a_later_month_covers_the_change_in_its_month(self):
        self.assertEqual(self._reviewed(_change(day="2026-06-30"),
                                        _review("2026-07-01T09:00:00Z")),
                         [(1, 1)] * 4)

    def _monthly(self, field, *sessions):
        stats, _ = self._run(*sessions)
        return {m["month"]: (m["stats_full"]["behavior"][field],
                             m["stats_full"]["behavior"]["eligible_change_sessions"])
                for m in stats["_scoring_monthly_full"]
                if m["stats_full"]["behavior"]["eligible_change_sessions"]}

    def _two_months(self):
        """A change session that writes two files on June 30 and two more on July 1."""
        return _change(day="2026-06-30") + [
            _tool("change", "2026-07-01T10:00:00Z", "Write",
                  {"file_path": "/repo/src/c.py", "content": "c = 1\n"}),
            _tool("change", "2026-07-01T10:00:01Z", "Write",
                  {"file_path": "/repo/src/d.py", "content": "d = 1\n"})]

    def test_a_review_covers_only_the_months_whose_code_it_came_after(self):
        reviewed = self._monthly("review_covered_change_sessions", self._two_months(),
                                 _review("2026-07-01T09:00:00Z"))
        self.assertEqual(reviewed, {"2026-06": (1, 1), "2026-07": (0, 1)})

    def test_a_linked_plan_counts_in_the_month_the_build_began(self):
        planned = self._monthly("planning_skill_sessions", _plan("2026-06-29T09:00:00Z"),
                                self._two_months())
        self.assertEqual(planned, {"2026-06": (1, 1), "2026-07": (0, 1)})

    def test_a_first_write_without_a_branch_takes_the_branch_of_a_later_write(self):
        # A linked codex exec worker's write folds into its parent's bucket without a branch.
        def write(order, branch):
            return {"name": "Write", "file_class": "code", "target": f"/repo/{order}.py",
                    "order": order, "git_branch": branch}
        buckets = {
            ("claude", "change"): [write(1.0, None), write(2.0, BRANCH)],
            ("claude", "reviewer"): [{"name": "Bash", "order": 3.0, "review": True,
                                      "git_branch": BRANCH}],
        }
        self.assertEqual(branch_linked_sessions(buckets), ({("claude", "change")}, set()))

    def test_a_first_write_on_a_shared_branch_never_links_the_session(self):
        def write(order, branch):
            return {"name": "Write", "file_class": "code", "target": f"/repo/{order}.py",
                    "order": order, "git_branch": branch}
        buckets = {
            ("claude", "change"): [write(1.0, "main"), write(2.0, BRANCH)],
            ("claude", "reviewer"): [{"name": "Bash", "order": 3.0, "review": True,
                                      "git_branch": BRANCH}],
        }
        self.assertEqual(branch_linked_sessions(buckets), (set(), set()))

    def test_a_reviewer_that_fixes_what_it_found_covers_only_the_earlier_change(self):
        # The scheduled reviewer reviews, then writes the fix: its own first write comes
        # after its review, so nothing on the branch reviewed it afterwards.
        fixer = _review("2026-06-11T09:00:00Z") + [
            _tool("reviewer", "2026-06-11T09:10:00Z", "Write",
                  {"file_path": "/repo/src/a.py", "content": "x = 2\n"}),
            _tool("reviewer", "2026-06-11T09:10:01Z", "Write",
                  {"file_path": "/repo/src/c.py", "content": "z = 3\n"})]
        self.assertEqual(self._reviewed(_change(), fixer), [(1, 2)] * 4)

    def test_a_review_more_than_two_weeks_after_the_first_code_write_does_not(self):
        # A branch name such as fix/typo is reused across repositories and months.
        self.assertEqual(self._reviewed(_change(), _review("2026-06-24T12:00:11Z")),
                         [(0, 1)] * 4)

    def test_a_review_two_weeks_after_the_first_code_write_still_counts(self):
        self.assertEqual(self._reviewed(_change(), _review("2026-06-24T12:00:09Z")),
                         [(1, 1)] * 4)

    def test_a_review_in_the_same_session_still_counts(self):
        own = _change() + [_tool("change", "2026-06-10T12:30:00Z", "Bash",
                                 {"command": "gh pr review 12 --approve"})]
        self.assertEqual(self._reviewed(own), [(1, 1)] * 4)

    # ---- planning --------------------------------------------------------------------

    def test_a_plan_in_another_session_on_the_branch_credits_the_change(self):
        self.assertEqual(self._planned(_plan("2026-06-09T09:00:00Z"), _change()),
                         [(1, 1)] * 4)

    def test_a_task_doc_written_in_another_session_credits_the_change(self):
        self.assertEqual(self._planned(_task_doc("2026-06-09T09:00:00Z"), _change()),
                         [(1, 1)] * 4)

    def test_plan_mode_in_another_session_credits_the_change(self):
        planner = [_event("planner", "2026-06-09T09:00:00Z", "plan the export", role="user"),
                   _tool("planner", "2026-06-09T09:00:01Z", "ExitPlanMode",
                         {"plan": "1. add the export\n2. test it"})]
        self.assertEqual(self._planned(planner, _change()), [(1, 1)] * 4)

    def test_a_plan_more_than_two_weeks_before_the_first_code_write_does_not(self):
        self.assertEqual(self._planned(_plan("2026-05-27T12:00:09Z"), _change()),
                         [(0, 1)] * 4)

    def test_a_plan_two_weeks_before_the_first_code_write_still_counts(self):
        self.assertEqual(self._planned(_plan("2026-05-27T12:00:10Z"), _change()),
                         [(1, 1)] * 4)

    def test_a_plan_after_the_first_code_write_does_not(self):
        self.assertEqual(self._planned(_plan("2026-06-10T13:00:00Z"), _change()),
                         [(0, 1)] * 4)

    def test_a_plan_on_another_branch_does_not(self):
        self.assertEqual(self._planned(_plan("2026-06-09T09:00:00Z", branch="dhaka/other"),
                                       _change()),
                         [(0, 1)] * 4)

    def test_a_plan_on_main_does_not(self):
        self.assertEqual(self._planned(_plan("2026-06-09T09:00:00Z", branch="main"),
                                       _change(branch="main")),
                         [(0, 1)] * 4)

    def test_the_planning_session_adds_no_skill_use_to_the_change(self):
        stats, _ = self._run(_plan("2026-06-09T09:00:00Z"), _change())
        self.assertEqual(dict(stats["stack"]["skills_all"]), {"sdd-propose": 1})
        self.assertEqual(stats["behavior"]["plan_sessions"], 1)


if __name__ == "__main__":
    unittest.main()
