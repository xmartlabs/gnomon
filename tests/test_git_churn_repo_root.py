import os
import subprocess
import tempfile
import unittest
from unittest import mock

from gnomon.analysis import churn


def _git(repo, *args, when=None):
    env = dict(os.environ)
    if when:
        env.update(GIT_AUTHOR_DATE=when, GIT_COMMITTER_DATE=when)
    subprocess.run(["git", "-C", repo, *args], check=True, env=env, capture_output=True)


def _repo(root):
    subprocess.run(["git", "init", "-q", root], check=True)
    _git(root, "config", "user.email", "")
    _git(root, "config", "user.name", "dev")


def _commit(repo, name, when="2026-11-10T12:00:00"):
    with open(os.path.join(repo, name), "w", encoding="utf-8") as fh:
        fh.write("x\n")
    _git(repo, "add", name)
    _git(repo, "commit", "-qm", name, when=when)


class GitChurnRepoRootTest(unittest.TestCase):
    def setUp(self):
        churn._REPO_ROOTS.clear()
        self.addCleanup(churn._REPO_ROOTS.clear)

    def _count_rev_parse(self):
        calls = []
        real = churn._git

        def spy(cwd, args, timeout=30):
            if args[0] == "rev-parse":
                calls.append(cwd)
            return real(cwd, args, timeout)

        return calls, mock.patch.object(churn, "_git", spy)

    def test_each_cwd_is_resolved_once_across_windows(self):
        with tempfile.TemporaryDirectory() as repo:
            _repo(repo)
            sub = os.path.join(repo, "src")
            os.makedirs(sub)
            _commit(repo, "a")
            calls, patch = self._count_rev_parse()
            with patch:
                first = churn.git_churn([repo, sub], "2026-11-01", "2026-12-01")
                second = churn.git_churn([repo, sub], "2026-11-01", "2026-12-01")
        self.assertEqual(first["commits"], 1)
        self.assertEqual(second, first)
        self.assertEqual(len(calls), 2)

    def test_a_repo_with_no_commit_yet_is_asked_again(self):
        with tempfile.TemporaryDirectory() as root:
            repo, clone = os.path.join(root, "repo"), os.path.join(root, "clone")
            _repo(repo)
            churn.git_churn([repo], "2026-11-01", "2026-12-01")
            _commit(repo, "a")
            subprocess.run(["git", "clone", "-q", repo, clone], check=True)
            _git(clone, "config", "user.email", "")
            both = churn.git_churn([repo, clone], "2026-11-01", "2026-12-01")
        self.assertEqual(both["repos_seen"], 1)
        self.assertEqual(both["commits"], 1)

if __name__ == "__main__":
    unittest.main()
