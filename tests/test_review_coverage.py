import unittest

from gnomon.cli.accumulator import aggregate_ordered, _is_review_call
from gnomon.scoring.aq import compute_aq
from tests.test_gnomon import _sample_stats


def _change_facts(review_order=None):
    facts = [
        {"name": "Edit", "target": "/repo/src/a.py", "cwd": "/repo",
         "order": 1, "file_class": "code", "loc": 90},
        {"name": "Edit", "target": "/repo/src/b.py", "cwd": "/repo",
         "order": 2, "file_class": "code", "loc": 10},
    ]
    if review_order is not None:
        facts.append({"name": "Skill", "target": "", "cwd": "/repo",
                      "order": review_order, "review": True})
    return facts


class TestReviewCoverage(unittest.TestCase):
    def test_review_after_last_code_write_covers_eligible_session(self):
        result = aggregate_ordered([_change_facts(review_order=3)])

        self.assertEqual(result["eligible"], 1)
        self.assertEqual(result["review_covered"], 1)

    def test_review_between_code_writes_covers_session(self):
        # A review that leads to a fix still reviewed the session's code: the fix after it
        # must not turn the session unreviewed.
        result = aggregate_ordered([_change_facts(review_order=1.5)])

        self.assertEqual(result["review_covered"], 1)

    def test_review_before_first_code_write_does_not_cover_session(self):
        result = aggregate_ordered([_change_facts(review_order=0.5)])

        self.assertEqual(result["review_covered"], 0)

    def test_session_without_review_is_not_covered(self):
        result = aggregate_ordered([_change_facts()])

        self.assertEqual(result["review_covered"], 0)

    def test_review_commands_are_detected_without_path_false_positives(self):
        self.assertTrue(_is_review_call("Bash", {}, "gentle-ai review capture-result"))
        self.assertTrue(_is_review_call("Bash", {}, "codex review"))
        self.assertTrue(_is_review_call("Bash", {}, "gh pr review 12"))
        self.assertFalse(_is_review_call("Bash", {}, "gentle-ai review status"))
        self.assertFalse(_is_review_call("Bash", {}, "cat presentations/panels/code-review-2026/"))
        self.assertFalse(_is_review_call("Bash", {}, "echo gentle-ai review start"))
        self.assertFalse(_is_review_call("Bash", {}, "gentle-ai review assess"))
        self.assertFalse(_is_review_call("Bash", {}, "gentle-ai review mode"))
        self.assertFalse(_is_review_call("Bash", {}, "gentle-ai review capabilities"))
        self.assertTrue(_is_review_call("Agent", {"subagent_type": "Code-Reviewer"}))
        self.assertFalse(_is_review_call("Agent", {"subagent_type": "general-purpose"}))
        self.assertTrue(_is_review_call("Skill", {"skill": "security-review"}))
        self.assertFalse(_is_review_call("Skill", {"skill": "plan-eng-review"}))

    def test_tribunal_engine_run_through_bash_is_a_review(self):
        self.assertTrue(_is_review_call("Bash", {}, "tribunal-engine run --pr 12 --repo o/r"))
        self.assertTrue(_is_review_call(
            "Bash", {}, "/home/u/.local/bin/tribunal-engine run --pr 12"))
        self.assertFalse(_is_review_call("Bash", {}, "tribunal-engine status"))
        self.assertFalse(_is_review_call("Bash", {}, "echo tribunal-engine run"))

    def test_review_commands_match_their_first_token_by_basename(self):
        self.assertTrue(_is_review_call("Bash", {}, "/usr/local/bin/gh pr review 12"))
        self.assertTrue(_is_review_call("Bash", {}, "./bin/codex review"))
        self.assertFalse(_is_review_call("Bash", {}, "/usr/local/bin/gh pr view 12"))

    def test_review_skill_names_accept_the_plural_and_reject_pr_listing(self):
        self.assertTrue(_is_review_call("Skill", {"skill": "responding-to-pr-reviews"}))
        self.assertTrue(_is_review_call("Skill", {"skill": "full-pr-review"}))
        self.assertTrue(_is_review_call("Skill", {"skill": "reviews"}))
        self.assertFalse(_is_review_call("Skill", {"skill": "ready-for-review"}))
        self.assertFalse(_is_review_call("Skill", {"skill": "performance-reviews"}))
        self.assertFalse(_is_review_call("Skill", {"skill": "plan-eng-reviews"}))

    def test_absent_review_coverage_keeps_test_coverage_unrenormalized(self):
        stats = _sample_stats()
        stats["stack"]["skills_all"] = []
        stats["stack"]["top_skills"] = []
        stats["behavior"].update({
            "ordered_facts_state": "measured",
            "eligible_change_sessions": 10,
            "test_covered_change_sessions": 6,
        })

        result = compute_aq(stats)
        craft = next(p for p in result["pillars"] if p["name"] == "Craft")
        verification = next(a for a in craft["axes"] if a["name"] == "Verification")

        self.assertEqual(verification["normalized_score"], 0.6)
        self.assertIsNone(verification["signals"]["review_coverage"])

    def test_verification_scores_test_and_review_coverage_equally(self):
        stats = _sample_stats()
        stats["volume"]["total_sessions"] = 10
        stats["stack"]["skills_all"] = []
        stats["stack"]["top_skills"] = []
        stats["behavior"].update({
            "ordered_facts_state": "measured",
            "eligible_change_sessions": 10,
            "test_covered_change_sessions": 0,
            "review_covered_change_sessions": 10,
        })

        result = compute_aq(stats)
        craft = next(p for p in result["pillars"] if p["name"] == "Craft")
        verification = next(a for a in craft["axes"] if a["name"] == "Verification")

        self.assertEqual(verification["normalized_score"], 0.5)
        self.assertEqual(verification["signals"]["review_covered_change_sessions"], 10)
        self.assertEqual(verification["signals"]["review_coverage"], 1.0)


    def test_codex_shell_read_of_review_skill_is_a_review(self):
        self.assertTrue(_is_review_call(
            "Bash", {}, "cat ~/.codex/skills/security-review/SKILL.md"))
        self.assertFalse(_is_review_call(
            "Bash", {}, "git diff ~/.codex/skills/security-review/SKILL.md"))
        self.assertFalse(_is_review_call(
            "Bash", {}, "cat ~/.codex/skills/plan-eng-review/SKILL.md"))

    def test_read_tool_load_of_review_skill_is_a_review(self):
        self.assertTrue(_is_review_call(
            "Read", {"file_path": "/home/u/.claude/skills/security-review/SKILL.md"}))
        self.assertFalse(_is_review_call(
            "Read", {"file_path": "/home/u/.claude/skills/plan-eng-review/SKILL.md"}))
        self.assertFalse(_is_review_call("Read", {"file_path": "/repo/docs/review.md"}))

    def test_review_coverage_is_not_scored_where_skills_are_unobservable(self):
        stats = _sample_stats()
        stats["corpus"] = {"sources": {"gemini": {"files": 1, "sessions": 10, "prompts": 10}}}
        stats["volume"]["total_sessions"] = 10
        stats["behavior"].update({
            "ordered_facts_state": "measured",
            "eligible_change_sessions": 10,
            "test_covered_change_sessions": 6,
            "review_covered_change_sessions": 0,
        })

        result = compute_aq(stats)
        craft = next(p for p in result["pillars"] if p["name"] == "Craft")
        verification = next(a for a in craft["axes"] if a["name"] == "Verification")

        self.assertEqual(verification["normalized_score"], 0.6)


    def test_quoted_separators_do_not_hide_a_review_command(self):
        self.assertTrue(_is_review_call(
            "Bash", {}, 'gh pr review 12 --comment --body "nit; fine | ok"'))
        self.assertTrue(_is_review_call(
            "Bash", {}, "FOO=1 nohup gentle-ai review start --cwd ."))

    def test_review_agent_names_match_whole_words(self):
        self.assertTrue(_is_review_call("Agent", {"subagent_type": "review-risk"}))
        self.assertTrue(_is_review_call("Agent", {"subagent_type": "jd-judge-a"}))
        self.assertTrue(_is_review_call("Agent", {"subagent_type": "tribunal:tribunal-refuter"}))
        self.assertFalse(_is_review_call("Agent", {"subagent_type": "ui-previewer"}))
        for name in ("pr-reviews", "code-reviewing", "codeReviewer", "judges"):
            with self.subTest(name):
                self.assertTrue(_is_review_call("Agent", {"subagent_type": name}))


if __name__ == "__main__":
    unittest.main()
