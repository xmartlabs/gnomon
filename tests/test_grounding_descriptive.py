import unittest

from gnomon.scoring.aq import compute_aq
from tests.test_gnomon import _sample_stats


class TestGroundingDescriptive(unittest.TestCase):
    def test_grounding_is_published_but_not_scored(self):
        stats = _sample_stats()
        stats["behavior"]["planning_ratio_explore_to_doing"] = 0.8
        stats["behavior"]["planning_ratio_without_thinking"] = 0.4

        result = compute_aq(stats)
        craft = next(p for p in result["pillars"] if p["name"] == "Craft")

        self.assertNotIn("Grounding", {axis["name"] for axis in craft["axes"]})
        self.assertEqual(result["descriptive"]["grounding"], {
            "planning_ratio": 0.8,
            "planning_ratio_without_thinking": 0.4,
        })

    def test_missing_thinking_adjusted_ratio_is_published_as_none(self):
        stats = _sample_stats()
        stats["behavior"]["planning_ratio_explore_to_doing"] = 0.8
        stats["behavior"]["planning_ratio_without_thinking"] = None

        result = compute_aq(stats)

        self.assertIsNone(
            result["descriptive"]["grounding"]["planning_ratio_without_thinking"])


if __name__ == "__main__":
    unittest.main()
