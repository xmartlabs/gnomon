"""Run-scoped git churn query reuse."""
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
        with mock.patch("gnomon.analysis.churn.os.path.isdir", return_value=True), \
                mock.patch.object(churn, "_git", side_effect=_fake_git) as git_runner, \
                mock.patch.object(local, "resolve_period", side_effect=stop_after_churn):
            for run_number in (1, 2):
                with self.assertRaises(StopAfterChurn):
                    local.main(argv=[], output_dir="/private/tmp")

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


if __name__ == "__main__":
    unittest.main()
