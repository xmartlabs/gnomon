"""Properties the AQ should keep, checked on an invented month (see _synthetic_month.py).

Each test changes the month in a way whose effect on the score is known in advance and asserts
it. They need no transcripts, so they can run before any scoring release. A property that does
not hold today is marked expectedFailure with the reason; if a change makes it hold, the run
reports an unexpected success, which is the cue to drop the marker. expectedFailure also
swallows errors, so test_known_gaps_still_compute runs the same months without the marker:
if a fixture breaks, that test errors instead of hiding behind an expected failure.
"""
import math
import unittest

from tests._synthetic_month import month, replace, score


class AqPropertiesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = month()
        cls.base_aq, cls.base_axes, cls.base_stats = score(cls.base)
        # one session in four runs no tests, so test-coverage rules have room to move
        cls.lean = month(untested_every=4)
        cls.lean_aq, cls.lean_axes, cls.lean_stats = score(cls.lean)

    def delta(self, sessions):
        return score(sessions)[0] - self.base_aq

    def test_control_month_counts(self):
        # Without this, a property that "holds" could be a month that never reached the term.
        b = self.base_stats["behavior"]
        self.assertEqual(b["eligible_change_sessions"], 60)
        self.assertEqual(b["test_covered_change_sessions"], 60)
        self.assertEqual(b["review_covered_change_sessions"], 30)

    def lean_delta(self, sessions):
        aq, axes, _ = score(sessions)
        return aq - self.lean_aq, axes["Verification"] - self.lean_axes["Verification"]

    def untested(self):
        return [k for k, s in enumerate(self.lean) if "test" not in s]

    def test_lean_month_counts(self):
        b = self.lean_stats["behavior"]
        self.assertEqual(b["eligible_change_sessions"], 60)
        self.assertEqual(b["test_covered_change_sessions"], 45)
        self.assertEqual(len(self.untested()), 15)

    def test_adding_reviews_raises_the_aq(self):
        reviewed = [s + ["review"] if "review" not in s else s for s in self.base]
        aq, axes, _ = score(reviewed)
        self.assertGreater(aq, self.base_aq)
        self.assertGreater(axes["Verification"], self.base_axes["Verification"])

    def test_a_static_check_in_an_untested_session_earns_part_of_a_test_run(self):
        def add(step):
            return [s + [step] if k in self.untested() else s for k, s in enumerate(self.lean)]
        static_aq, static_verification = self.lean_delta(add("static_check"))
        tested_aq, tested_verification = self.lean_delta(add("test"))
        self.assertGreater(static_verification, 0)
        self.assertLess(static_verification, tested_verification)
        self.assertGreater(static_aq, 0)

    def test_a_static_check_in_a_tested_session_adds_no_verification(self):
        checked = [s + ["static_check"] if "test" in s else s for s in self.lean]
        self.assertAlmostEqual(self.lean_delta(checked)[1], 0, places=6)

    def test_prompt_only_sessions_do_not_change_the_aq(self):
        self.assertAlmostEqual(self.delta(self.base + [["prompt"]] * 20), 0, places=2)

    def test_review_pr_skill_counts_like_code_review(self):
        renamed = replace(self.base, "review", ("review", "review-pr"))
        self.assertAlmostEqual(self.delta(renamed), 0, places=2)

    def split_month(self):
        split = []
        for s in self.base:
            if "review" in s:
                split += [[x for x in s if x != "review"], ["prompt", "review"]]
            else:
                split.append(s)
        return split

    def commit_month(self):
        return replace(self.base, "test", "commit_mentioning_jest")

    def no_errors_month(self):
        return [[x for x in s if x != "failing"] for s in self.base]

    def version_month(self):
        return [s + ["runner_version"] if "test" not in s else s for s in self.lean]

    def test_known_gaps_still_compute(self):
        for build in (self.split_month, self.commit_month, self.no_errors_month, self.version_month):
            self.assertTrue(math.isfinite(self.delta(build())), build.__name__)

    @unittest.expectedFailure
    def test_same_work_split_across_two_sessions_scores_the_same(self):
        # Review coverage is credited only inside the change session, so moving the review to a
        # follow-up session drops Verification by about 12 points (#125).
        self.assertLess(abs(self.delta(self.split_month())), 0.5)

    @unittest.expectedFailure
    def test_a_commit_message_naming_a_test_runner_is_not_a_test_run(self):
        # bash_runs_tests matches the runner name anywhere in the command, so the commit message
        # counts as a test run. On our corpus it decides no eligible session's coverage.
        self.assertLess(self.delta(self.commit_month()), -1)

    @unittest.expectedFailure
    def test_a_test_runner_version_check_is_not_a_test_run(self):
        # Same cause as the commit message: `jest --version` names a runner, so it counts as a
        # test run and an untested session gets full test coverage for it.
        self.assertAlmostEqual(self.lean_delta(self.version_month())[1], 0, places=6)

    @unittest.expectedFailure
    def test_a_month_without_tool_errors_does_not_score_below_one_with_recoveries(self):
        # _error_recovery_ratio returns 0, not None, when there are no errors, so Recovery
        # scores 0.15. Leaving the axis out is not enough to fix it: Recovery is the only live
        # axis in Efficiency while steering is withheld, and an empty pillar scores 0 at full
        # weight. Real months almost always have errors, so this reaches very light users only.
        self.assertGreaterEqual(self.delta(self.no_errors_month()), -0.5)


if __name__ == "__main__":
    unittest.main()
