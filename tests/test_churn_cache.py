"""Run-scoped git churn query reuse."""
import subprocess
import tempfile
import unittest
from collections import Counter
from unittest import mock

from gnomon.analysis import churn
from gnomon.cli import local


CWDS = ["/repo-z-clone", "/repo-a-clone", "/project-b", "/repo-a-clone"]
SINCE = "2026-06-01"
UNTIL = "2026-07-01"
# git_churn bounds `git log` by whole local days; until is exclusive.
SINCE_BOUND = "2026-06-01 00:00:00"
UNTIL_BOUND = "2026-06-30 23:59:59"

EXPECTED_CHURN = {
    "repos_seen": 2,
    "repos_with_commits": 2,
    "insertions": 5,
    "deletions": 2,
    "churn": 7,
    "commits": 2,
    "per_repo": [("project-b", 4, 0, 1), ("repo-z", 1, 2, 1)],
}


def _fake_git(cwd, args, timeout=30):
    args = tuple(args)
    if args == ("rev-parse", "--show-toplevel"):
        return {
            "/repo-z-clone": "/repo-z",
            "/repo-a-clone": "/repo-a",
            "/project-b": "/project-b",
        }[cwd]
    if args == ("rev-list", "--max-parents=0", "HEAD"):
        return {"/repo-z": "shared-root", "/repo-a": "shared-root",
                "/project-b": ""}[cwd]
    if args == ("config", "remote.origin.url"):
        return "https://example.invalid/project-b.git"
    if args == ("config", "user.email"):
        return {"/project-b": "bob@example.invalid",
                "/repo-z": "alice@example.invalid"}[cwd]
    if args[0] == "log":
        if "--author=bob@example.invalid" in args:
            return "4\t0\tnew.txt\n__C__\n"
        if "--author=alice@example.invalid" in args:
            return "1\t2\told.txt\n__C__\n"
    raise AssertionError(f"Unexpected git query: {cwd!r} {args!r}")


def _cacheable_fake_git(cwd, args, timeout=30):
    return _fake_git(cwd, args, timeout), True


def _expected_git_queries():
    discovery = ("rev-parse", "--show-toplevel")
    roots = ("rev-list", "--max-parents=0", "HEAD")
    return Counter({
        ("/repo-z-clone", discovery): 1,
        ("/repo-a-clone", discovery): 1,
        ("/project-b", discovery): 1,
        ("/repo-z", roots): 1,
        ("/repo-a", roots): 1,
        ("/project-b", roots): 1,
        ("/project-b", ("config", "remote.origin.url")): 1,
        ("/project-b", ("config", "user.email")): 1,
        ("/repo-z", ("config", "user.email")): 1,
        ("/project-b", ("log", "--numstat", "--no-merges",
                         f"--since={SINCE_BOUND}", f"--until={UNTIL_BOUND}",
                         "--pretty=tformat:__C__", "--author=bob@example.invalid")): 1,
        ("/repo-z", ("log", "--numstat", "--no-merges",
                      f"--since={SINCE_BOUND}", f"--until={UNTIL_BOUND}",
                      "--pretty=tformat:__C__", "--author=alice@example.invalid")): 1,
    })


class TestGitChurnRunCache(unittest.TestCase):
    def test_local_runs_reuse_queries_but_restart_with_fresh_git_state(self):
        results = []

        class StopAfterChurn(Exception):
            pass

        def stop_after_churn(*_args):
            results.append(churn.git_churn(CWDS, SINCE, UNTIL))
            results.append(churn.git_churn(CWDS, SINCE, UNTIL))
            raise StopAfterChurn

        expected = _expected_git_queries()
        with tempfile.TemporaryDirectory() as output_dir, \
                mock.patch("gnomon.analysis.churn.os.path.isdir", return_value=True), \
                mock.patch.object(
                    churn, "_git_with_cacheability", side_effect=_cacheable_fake_git
                ) as git_runner, \
                mock.patch.object(local, "resolve_period", side_effect=stop_after_churn):
            for run_number in (1, 2):
                with self.assertRaises(StopAfterChurn):
                    local.main(argv=[], output_dir=output_dir)

                actual = Counter(
                    (call.args[0], tuple(call.args[1]))
                    for call in git_runner.call_args_list
                )
                expected_for_runs = Counter({
                    query: count * run_number for query, count in expected.items()
                })
                self.assertEqual(
                    actual,
                    expected_for_runs,
                    "git runner calls by cwd and args should be once per query per run; "
                    f"observed {actual}",
                )
                log_cwds = [
                    call.args[0] for call in git_runner.call_args_list
                    if call.args[1][0] == "log"
                ]
                self.assertEqual(log_cwds, ["/project-b", "/repo-z"] * run_number)
                self.assertEqual(results[-2:], [EXPECTED_CHURN, EXPECTED_CHURN])

    def test_calls_outside_run_repeat_every_git_query(self):
        expected = _expected_git_queries()
        cwds = CWDS[:3]
        with mock.patch("gnomon.analysis.churn.os.path.isdir", return_value=True), \
                mock.patch.object(churn, "_git", side_effect=_fake_git) as git_runner:
            first = churn.git_churn(cwds, SINCE, UNTIL)
            second = churn.git_churn(cwds, SINCE, UNTIL)

        actual = Counter(
            (call.args[0], tuple(call.args[1]))
            for call in git_runner.call_args_list
        )
        expected_for_calls = Counter({
            query: count * 2 for query, count in expected.items()
        })
        self.assertEqual(actual, expected_for_calls)
        self.assertEqual([first, second], [EXPECTED_CHURN, EXPECTED_CHURN])

    def test_timeout_is_retried_in_run_and_later_success_is_used(self):
        calls = Counter()

        def run_git(command, capture_output, text, timeout):
            cwd = command[2]
            args = tuple(command[3:])
            key = (cwd, args)
            calls[key] += 1
            if args == ("rev-parse", "--show-toplevel") and calls[key] == 1:
                raise subprocess.TimeoutExpired(command, timeout)
            if args == ("rev-parse", "--show-toplevel"):
                return subprocess.CompletedProcess(command, 0, "/repo", "")
            if args == ("rev-list", "--max-parents=0", "HEAD"):
                return subprocess.CompletedProcess(command, 0, "root-sha", "")
            if args == ("config", "user.email"):
                return subprocess.CompletedProcess(command, 1, "", "")
            if args[0] == "log":
                return subprocess.CompletedProcess(
                    command, 0, "5\t1\tfile.txt\n__C__\n", ""
                )
            raise AssertionError(f"Unexpected git query: {cwd!r} {args!r}")

        with mock.patch("gnomon.analysis.churn.os.path.isdir", return_value=True), \
                mock.patch.object(churn.subprocess, "run", side_effect=run_git):
            with churn.git_churn_run():
                first = churn.git_churn(["/repo"], SINCE, UNTIL)
                second = churn.git_churn(["/repo"], SINCE, UNTIL)

        self.assertEqual(first["churn"], 0)
        self.assertEqual(second["churn"], 6)
        self.assertEqual(second["per_repo"], [("repo", 5, 1, 1)])
        self.assertEqual(
            calls[("/repo", ("rev-parse", "--show-toplevel"))], 2
        )

    def test_completed_nonzero_query_is_cached_within_run(self):
        command = ["git", "-C", "/repo", "config", "user.email"]
        failed_process = subprocess.CompletedProcess(command, 1, "", "unset")
        with mock.patch.object(
                churn.subprocess, "run", return_value=failed_process) as run_git:
            with churn.git_churn_run():
                first = churn._git_for_run("/repo", ["config", "user.email"])
                second = churn._git_for_run("/repo", ["config", "user.email"])

        self.assertEqual([first, second], ["", ""])
        run_git.assert_called_once()


if __name__ == "__main__":
    unittest.main()
