"""S11 (revised): the performance-reviews HR skills share the `review-*` prefix with code
review skills but are not verification, so they are excluded by name. Code reviews that edit
nothing in the same session (`tribunal:review-pr`, `review-triage`) keep counting."""

import unittest

from gnomon.analysis.metrics import _is_review_skill_name, _review_skill_uses

HR_SKILLS = ("review-comments", "review-finalization", "review-ingest", "review-plan",
             "review-reading", "review-retro", "review-walkthrough")


class TestReviewSkillsHrExclusion(unittest.TestCase):
    def test_hr_performance_review_skills_are_not_verification(self):
        for name in HR_SKILLS + tuple(f"performance-reviews:{n}" for n in HR_SKILLS):
            with self.subTest(name=name):
                self.assertFalse(_is_review_skill_name(name))

    def test_code_review_skills_keep_counting(self):
        for name in ("review-triage", "tribunal:review-pr", "review-pr", "review-readability",
                     "code-review", "security-review", "verify"):
            with self.subTest(name=name):
                self.assertTrue(_is_review_skill_name(name))

    def test_review_count_drops_only_hr(self):
        skills = [("review-walkthrough", 22), ("tribunal:review-pr", 19), ("review-triage", 35)]
        self.assertEqual(_review_skill_uses(skills), 54)


if __name__ == "__main__":
    unittest.main()
