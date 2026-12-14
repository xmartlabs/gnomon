"""skills/metrics-research/scripts/cheap_gain_search.py: how a gain is attributed to axes."""
import importlib.util
import os
import unittest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_spec = importlib.util.spec_from_file_location(
    "cheap_gain_search", os.path.join(_ROOT, "skills", "metrics-research", "scripts", "cheap_gain_search.py"))
search = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(search)


class AxisMovesTests(unittest.TestCase):
    def test_lists_moved_axes_largest_move_first(self):
        base = {"Verification": 50.0, "Tool command (MCP + CLI)": 40.0, "Discipline": 70.0}
        axes = {"Verification": 51.0, "Tool command (MCP + CLI)": 43.5, "Discipline": 68.0}
        self.assertEqual(search.axis_moves(axes, base),
                         "Tool command (MCP + CLI) +3.5, Discipline -2.0, Verification +1.0")

    def test_leaves_out_unchanged_and_unmeasured_axes(self):
        base = {"Verification": 50.0, "Discipline": None, "Model mix": 30.0}
        axes = {"Verification": 50.0, "Discipline": 60.0, "Model mix": None}
        self.assertEqual(search.axis_moves(axes, base), "")

    def test_ignores_an_axis_missing_from_the_baseline(self):
        self.assertEqual(search.axis_moves({"Compounding": 10.0}, {}), "")


if __name__ == "__main__":
    unittest.main()
