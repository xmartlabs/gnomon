"""Verification evidence beyond a shell test run: a browser or simulator check, and a
static check (typecheck, lint) that counts half."""
import unittest

from gnomon.cli.accumulator import Accumulator, aggregate_ordered
from gnomon.taxonomy import mcp_inspects_result
from tests.test_accumulator import _fact_event, _facts_for, _tool_result_event

SESSION = ("claude", "s1")


def _edits():
    return [
        {"name": "Edit", "target": "/repo/src/a.tsx", "cwd": "/repo", "order": 1,
         "file_class": "code", "loc": 90, "_session_key": SESSION},
        {"name": "Edit", "target": "/repo/src/b.tsx", "cwd": "/repo", "order": 2,
         "file_class": "code", "loc": 10, "_session_key": SESSION},
    ]


def _check(order, tool_use_id, **flags):
    fact = {"name": "mcp__playwright__browser_take_screenshot", "target": "", "cwd": "/repo",
            "order": order, "tool_use_id": tool_use_id, "_session_key": SESSION}
    fact.update(flags)
    return fact


class BrowserCheckNameTest(unittest.TestCase):
    def test_inspecting_tools_of_browser_and_simulator_servers_are_checks(self):
        for name in ("mcp__playwright__browser_take_screenshot",
                     "mcp__playwright__browser_snapshot",
                     "mcp__claude-in-chrome__read_console_messages",
                     "mcp__claude-in-chrome__read_network_requests",
                     "mcp__claude-in-chrome__get_page_text",
                     "mcp__chrome-devtools__evaluate_script",
                     "mcp__mobile-mcp__mobile_take_screenshot",
                     "mcp__mobile-mcp__mobile_list_elements_on_screen",
                     "mcp__argent__describe_ui"):
            self.assertTrue(mcp_inspects_result(name), name)

    def test_navigating_clicking_and_other_servers_are_not_checks(self):
        for name in ("mcp__playwright__browser_navigate", "mcp__playwright__browser_click",
                     "mcp__claude-in-chrome__tabs_create_mcp",
                     "mcp__mobile-mcp__mobile_launch_app",
                     "mcp__figma__get_screenshot", "mcp__engram__mem_search",
                     "Bash", "mcp__playwright"):
            self.assertFalse(mcp_inspects_result(name), name)


class BrowserCheckCoverageTest(unittest.TestCase):
    def test_a_successful_check_after_the_first_code_write_covers_the_session(self):
        # MCP results usually carry no is_error flag; a seen result that is not an
        # error is a success (recorded as None).
        result = aggregate_ordered([_edits() + [_check(3, "t1", browser_check=True)]],
                                   tool_result_is_error={(*SESSION, "t1"): None})
        self.assertEqual(result["test_covered"], 1)
        self.assertEqual(result["browser_checked"], 1)

    def test_a_check_before_the_first_code_write_does_not_cover(self):
        result = aggregate_ordered([[_check(0.5, "t1", browser_check=True)] + _edits()],
                                   tool_result_is_error={(*SESSION, "t1"): None})
        self.assertEqual(result["test_covered"], 0)
        self.assertEqual(result["browser_checked"], 0)

    def test_an_errored_or_unseen_check_does_not_cover(self):
        errored = aggregate_ordered([_edits() + [_check(3, "t1", browser_check=True)]],
                                    tool_result_is_error={(*SESSION, "t1"): True})
        unseen = aggregate_ordered([_edits() + [_check(3, "t1", browser_check=True)]],
                                   tool_result_is_error={})
        self.assertEqual((errored["test_covered"], unseen["test_covered"]), (0, 0))

    def test_a_shell_test_still_needs_an_explicit_success(self):
        test_run = {"name": "Bash", "target": "", "cwd": "/repo", "order": 3,
                    "tool_use_id": "t1", "_session_key": SESSION, "runs_tests": True}
        unflagged = aggregate_ordered([_edits() + [test_run]],
                                      tool_result_is_error={(*SESSION, "t1"): None})
        passed = aggregate_ordered([_edits() + [test_run]],
                                   tool_result_is_error={(*SESSION, "t1"): False})
        self.assertEqual((unflagged["test_covered"], passed["test_covered"]), (0, 1))
        self.assertEqual(passed["browser_checked"], 0)


class BrowserCheckThroughTheAccumulatorTest(unittest.TestCase):
    def _session(self, result_flag):
        acc = Accumulator()
        acc.begin_file("claude", "f.jsonl")
        for i, path in enumerate(("src/a.tsx", "src/b.tsx")):
            acc.observe(_fact_event("s1", "2026-01-01T00:00:0%dZ" % i, "Write",
                                    {"file_path": path, "content": "x\n"}), None, None)
        acc.observe(_fact_event("s1", "2026-01-01T00:00:02Z",
                                "mcp__playwright__browser_take_screenshot", {},
                                tool_use_id="shot"), None, None)
        result = _tool_result_event("s1", "2026-01-01T00:00:03Z", "shot")
        if result_flag == "missing":
            result["message"]["content"][0].pop("is_error")
        else:
            result["message"]["content"][0]["is_error"] = result_flag
        acc.observe(result, None, None)
        return aggregate_ordered([_facts_for(acc, "claude", "s1")], acc._tool_result_is_error)

    def test_an_mcp_screenshot_without_an_error_flag_covers_the_session(self):
        agg = self._session("missing")
        self.assertEqual((agg["eligible"], agg["test_covered"], agg["browser_checked"]),
                         (1, 1, 1))

    def test_an_mcp_screenshot_that_errored_does_not(self):
        agg = self._session(True)
        self.assertEqual((agg["test_covered"], agg["browser_checked"]), (0, 0))

if __name__ == "__main__":
    unittest.main()
