import json
import os
import tempfile
import unittest

from gnomon.cli.accumulator import Accumulator
from gnomon.sources.codex import _codex_events

TS = "2026-12-01T12:00:00Z"
PATCH = ("*** Begin Patch\n*** Update File: a.py\n@@\n-old\n+new\n"
         "*** Update File: b.py\n@@\n-old\n+new\n*** End Patch")


def _completion(command, exit_code, turn_id="turn-1", process_id=None):
    return {"type": "event_msg", "timestamp": TS,
            "payload": {"type": "item_completed", "turn_id": turn_id,
                        "item": {"type": "CommandExecution", "command": command,
                                 "exit_code": exit_code, "process_id": process_id}}}


def _rollout(script, wrapper_output, completions=(), function_output=False):
    """A synthetic Codex rollout: one code change, then one exec wrapper running `script`."""
    rows = [
        {"type": "session_meta", "timestamp": TS,
         "payload": {"id": "synthetic-session", "cwd": "/repo"}},
        {"type": "turn_context", "timestamp": TS,
         "payload": {"model": "gpt-5", "turn_id": "turn-1"}},
        {"type": "response_item", "timestamp": TS,
         "payload": {"type": "custom_tool_call", "name": "apply_patch",
                     "call_id": "patch-call", "input": PATCH}},
    ]
    if function_output:
        rows += [{"type": "response_item", "timestamp": TS,
                  "payload": {"type": "function_call", "name": "exec_command",
                              "call_id": "function-call", "arguments": '{"cmd":"pytest"}'}},
                 {"type": "response_item", "timestamp": TS,
                  "payload": {"type": "function_call_output", "call_id": "function-call",
                              "output": {"success": True}}}]
    else:
        # Real rollouts log each nested command's completion while the script runs, i.e.
        # between the wrapper's tool call and its output row.
        rows += [{"type": "response_item", "timestamp": TS,
                  "payload": {"type": "custom_tool_call", "name": "exec",
                              "call_id": "exec-wrapper", "input": script}}]
        rows += list(completions)
        rows += [{"type": "response_item", "timestamp": TS,
                  "payload": {"type": "custom_tool_call_output", "call_id": "exec-wrapper",
                              "output": [{"type": "input_text", "text": wrapper_output}]}}]
    return rows


class TestCodexTestOutcomes(unittest.TestCase):
    def _run(self, rows):
        with tempfile.NamedTemporaryFile(mode="w", suffix=".jsonl", delete=False) as fh:
            for row in rows:
                fh.write(json.dumps(row) + "\n")
            path = fh.name
        try:
            events = list(_codex_events(path))
            acc = Accumulator()
            acc.begin_file("codex", path)
            for event in events:
                acc.observe(event, None, None)
            stats = acc.to_source_stats("codex", None, None)
            return events, stats["behavior"]["test_covered_change_sessions"]
        finally:
            os.unlink(path)

    def _wrapper_results(self, events):
        return [block.get("is_error") for ev in events if ev.get("type") == "user"
                for block in (ev.get("message") or {}).get("content") or []
                if isinstance(block, dict) and block.get("type") == "tool_result"
                and block.get("tool_use_id") == "exec-wrapper"]

    PYTEST = "await tools.exec_command({cmd: 'pytest'});"

    def test_successful_nested_shell_test_covers_change_session(self):
        _, covered = self._run(_rollout(self.PYTEST, "Script completed\nWall time 1.0 seconds",
                                        [_completion("pytest", 0)]))
        self.assertEqual(covered, 1)

    def test_real_argv_shaped_command_pairs_with_nested_call(self):
        # Real rollouts record the command as shell argv, not as the bare string.
        _, covered = self._run(_rollout(self.PYTEST, "Script completed\nWall time 1.0 seconds",
                                        [_completion(["/bin/zsh", "-lc", "pytest"], 0)]))
        self.assertEqual(covered, 1)

    def test_failed_nested_shell_test_does_not_cover_change_session(self):
        events, covered = self._run(_rollout(self.PYTEST, "Script failed\nWall time 1.0 seconds",
                                             [_completion(["/bin/zsh", "-lc", "pytest"], 1)]))
        self.assertEqual(covered, 0)
        self.assertEqual(self._wrapper_results(events), [True])

    def test_any_failed_nested_command_makes_the_shared_wrapper_result_an_error(self):
        # Nested calls share the wrapper call_id; a later passing `ls` must not mask a
        # failing test run in the same wrapper.
        script = ("await tools.exec_command({cmd: 'pytest'});\n"
                  "await tools.exec_command({cmd: 'ls'});")
        events, covered = self._run(_rollout(script, "Script completed\nWall time 1.0 seconds",
                                             [_completion(["/bin/zsh", "-lc", "pytest"], 1),
                                              _completion(["/bin/zsh", "-lc", "ls"], 0)]))
        self.assertEqual(covered, 0)
        self.assertEqual(self._wrapper_results(events), [True])

    def test_failed_wrapper_without_pairable_completion_is_an_error(self):
        events, covered = self._run(_rollout(self.PYTEST, "Script failed\nWall time 0.1 seconds"))
        self.assertEqual(covered, 0)
        self.assertEqual(self._wrapper_results(events), [True])

    def test_unpaired_nested_shell_test_remains_unresolved(self):
        events, covered = self._run(_rollout(self.PYTEST, "Script completed\nWall time 1.0 seconds"))
        self.assertEqual(covered, 0)
        self.assertEqual(self._wrapper_results(events), [])

    def test_null_payload_row_does_not_crash_the_scan(self):
        rows = _rollout(self.PYTEST, "Script completed\nWall time 1.0 seconds",
                        [_completion(["/bin/zsh", "-lc", "pytest"], 0)])
        # Between the wrapper and its output, where the output lookup scans.
        rows.insert(4, {"type": "response_item", "timestamp": TS, "payload": None})
        _, covered = self._run(rows)
        self.assertEqual(covered, 1)

    def test_failed_wrapper_result_is_emitted_after_its_tool_use(self):
        # Without a paired completion the error result anchors at the wrapper's output row,
        # strictly after the wrapper's own tool_use, so the accumulator can attribute it.
        events, _ = self._run(_rollout(self.PYTEST, "Script failed\nWall time 0.1 seconds"))
        kinds = [block.get("type")
                 for ev in events for block in (ev.get("message") or {}).get("content") or []
                 if isinstance(block, dict) and block.get("type") in ("tool_use", "tool_result")
                 and (block.get("id") or block.get("tool_use_id")) == "exec-wrapper"]
        self.assertIn("tool_use", kinds)
        self.assertEqual(kinds[-1], "tool_result")
        self.assertLess(kinds.index("tool_use"), kinds.index("tool_result"))

    def test_completion_without_integer_exit_code_stays_unresolved(self):
        events, covered = self._run(_rollout(self.PYTEST, "Script completed\nWall time 1.0 seconds",
                                             [_completion(["/bin/zsh", "-lc", "pytest"], None)]))
        self.assertEqual(covered, 0)
        self.assertEqual(self._wrapper_results(events), [])

    def _two_wrappers(self, first_completion):
        """Two exec wrappers in one turn, each running pytest; the second one passes."""
        rows = _rollout(self.PYTEST, "Script completed\nWall time 1.0 seconds",
                        [first_completion] if first_completion else [])
        rows += [{"type": "response_item", "timestamp": TS,
                  "payload": {"type": "custom_tool_call", "name": "exec",
                              "call_id": "exec-wrapper-2", "input": self.PYTEST}},
                 _completion(["/bin/zsh", "-lc", "pytest"], 0),
                 {"type": "response_item", "timestamp": TS,
                  "payload": {"type": "custom_tool_call_output", "call_id": "exec-wrapper-2",
                              "output": [{"type": "input_text", "text": "Script completed"}]}}]
        return rows

    def test_missing_completion_never_takes_a_later_wrappers_completion(self):
        events, _ = self._run(self._two_wrappers(first_completion=None))
        self.assertEqual(self._wrapper_results(events), [])   # first stays unresolved
        events, _ = self._run(self._two_wrappers(
            first_completion=_completion(["/bin/zsh", "-lc", "pytest"], None)))
        self.assertEqual(self._wrapper_results(events), [])

    def test_completion_before_the_wrapper_or_in_another_turn_never_pairs(self):
        rows = _rollout(self.PYTEST, "Script completed\nWall time 1.0 seconds")
        rows.insert(2, _completion(["/bin/zsh", "-lc", "pytest"], 0))       # before wrapper
        events, covered = self._run(rows)
        self.assertEqual((self._wrapper_results(events), covered), ([], 0))
        rows = _rollout(self.PYTEST, "Script completed\nWall time 1.0 seconds",
                        [_completion(["/bin/zsh", "-lc", "pytest"], 0, turn_id="turn-2")])
        events, covered = self._run(rows)
        self.assertEqual((self._wrapper_results(events), covered), ([], 0))

    def test_long_running_test_left_in_background_pairs_by_process_id(self):
        # Codex reports the wrapper before a long test finishes; the wrapper output names
        # the background process and its completion arrives after the output row.
        yielded = ('Script completed\nWall time 5.0 seconds\nOutput:\n'
                   '{"chunk_id":"a1","session_id":94009,"output":"RUN"}')
        late = _completion(["/bin/zsh", "-lc", "pytest"], 0, turn_id="turn-2", process_id=94009)
        events, covered = self._run(_rollout(self.PYTEST, yielded) + [late])
        self.assertEqual((self._wrapper_results(events), covered), ([False], 1))
        # A late completion of a process the wrapper did NOT report stays unpaired.
        other = _completion(["/bin/zsh", "-lc", "pytest"], 0, process_id=11111)
        events, covered = self._run(_rollout(self.PYTEST, yielded) + [other])
        self.assertEqual((self._wrapper_results(events), covered), ([], 0))

    def test_reused_process_id_belongs_to_the_wrapper_that_reported_it_last(self):
        yielded = ('Script completed\nWall time 5.0 seconds\nOutput:\n'
                   '{"session_id":777,"output":"RUN"}')
        rows = _rollout(self.PYTEST, yielded)
        rows += [{"type": "response_item", "timestamp": TS,
                  "payload": {"type": "custom_tool_call", "name": "exec",
                              "call_id": "exec-wrapper-2", "input": self.PYTEST}},
                 {"type": "response_item", "timestamp": TS,
                  "payload": {"type": "custom_tool_call_output", "call_id": "exec-wrapper-2",
                              "output": [{"type": "input_text", "text": yielded}]}},
                 _completion(["/bin/zsh", "-lc", "pytest"], 1, process_id=777)]
        events, _ = self._run(rows)
        self.assertEqual(self._wrapper_results(events), [])   # first wrapper: unresolved
        second = [block.get("is_error") for ev in events if ev.get("type") == "user"
                  for block in (ev.get("message") or {}).get("content") or []
                  if isinstance(block, dict) and block.get("tool_use_id") == "exec-wrapper-2"]
        self.assertEqual(second, [True])

    def test_polling_wrapper_does_not_take_the_result_of_the_process_it_polls(self):
        # A later wrapper that only polls the still-running process re-reports its
        # session_id; the completion still belongs to the wrapper that ran pytest.
        yielded = ('Script completed\nWall time 5.0 seconds\nOutput:\n'
                   '{"chunk_id":"a1","session_id":555,"output":"RUN"}')
        poll = "await tools.write_stdin({session_id: 555, chars: ''});"
        rows = _rollout(self.PYTEST, yielded)
        rows += [{"type": "response_item", "timestamp": TS,
                  "payload": {"type": "custom_tool_call", "name": "exec",
                              "call_id": "exec-poll", "input": poll}},
                 {"type": "response_item", "timestamp": TS,
                  "payload": {"type": "custom_tool_call_output", "call_id": "exec-poll",
                              "output": [{"type": "input_text", "text": yielded}]}},
                 _completion(["/bin/zsh", "-lc", "pytest"], 0, process_id=555)]
        events, covered = self._run(rows)
        self.assertEqual((self._wrapper_results(events), covered), ([False], 1))

    def test_boolean_exit_code_never_pairs(self):
        events, covered = self._run(_rollout(self.PYTEST, "Script completed\nWall time 1.0 seconds",
                                             [_completion(["/bin/zsh", "-lc", "pytest"], False)]))
        self.assertEqual((self._wrapper_results(events), covered), ([], 0))

    def test_function_call_output_success_still_covers_change_session(self):
        _, covered = self._run(_rollout(None, None, function_output=True))
        self.assertEqual(covered, 1)


if __name__ == "__main__":
    unittest.main()
