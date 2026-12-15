import os
import subprocess
import tempfile
import unittest

from gnomon.analysis.churn import git_churn


def _commit(repo, name, when):
    with open(os.path.join(repo, name), "w", encoding="utf-8") as fh:
        fh.write("x\n")
    env = dict(os.environ, GIT_AUTHOR_DATE=when, GIT_COMMITTER_DATE=when)
    subprocess.run(["git", "-C", repo, "add", name], check=True)
    subprocess.run(["git", "-C", repo, "commit", "-qm", name], check=True, env=env)


class GitChurnDayBoundsTest(unittest.TestCase):
    def test_month_bounds_do_not_depend_on_the_time_of_day_of_the_run(self):
        with tempfile.TemporaryDirectory() as repo:
            subprocess.run(["git", "init", "-q", repo], check=True)
            subprocess.run(["git", "-C", repo, "config", "user.email", ""], check=True)
            subprocess.run(["git", "-C", repo, "config", "user.name", "dev"], check=True)
            _commit(repo, "nov-last", "2026-11-30T23:59:59")
            _commit(repo, "dec-midnight", "2026-12-01T00:00:00")
            _commit(repo, "dec-early", "2026-12-01T00:00:01")
            _commit(repo, "dec-late", "2026-12-01T23:59:59")
            november = git_churn([repo], "2026-11-01", "2026-12-01")
            december = git_churn([repo], "2026-12-01", "2027-01-01")
        self.assertEqual(november["commits"], 1)
        self.assertEqual(december["commits"], 3)


if __name__ == "__main__":
    unittest.main()
