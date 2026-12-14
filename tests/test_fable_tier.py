import unittest

from gnomon.scoring.aq import score_linked_routing


def _pair(lead, child):
    return {"provider": "anthropic", "parent_session": "parent", "child_session": "child",
            "lead_model": lead, "child_model": child, "completed": True,
            "substantive_calls": 1, "writes": 1}


class FableRoutingTierTests(unittest.TestCase):
    def test_fable_lead_routing_to_opus_is_a_lower_tier_pair(self):
        scored = score_linked_routing([_pair("claude-fable-5-2", "claude-opus-5-5")], "measured")
        self.assertEqual(scored["excluded_reasons"], {})
        self.assertEqual(scored["eligible_completed_substantive_pairs"], 1)
        self.assertEqual(scored["successful_lower_tier_pairs"], 1)

    def test_opus_lead_routing_to_fable_is_not_lower_tier(self):
        scored = score_linked_routing([_pair("claude-opus-5-5", "claude-fable-5-2")], "measured")
        self.assertEqual(scored["eligible_completed_substantive_pairs"], 1)
        self.assertEqual(scored["successful_lower_tier_pairs"], 0)

    def test_existing_anthropic_tiers_are_unchanged(self):
        scored = score_linked_routing([_pair("claude-opus-5-5", "claude-sonnet-5-5"),
                                       _pair("claude-sonnet-5-5", "claude-haiku-5-5"),
                                       _pair("claude-haiku-5-5", "claude-opus-5-5")], "measured")
        self.assertEqual(scored["eligible_completed_substantive_pairs"], 3)
        self.assertEqual(scored["successful_lower_tier_pairs"], 2)


if __name__ == "__main__":
    unittest.main()
