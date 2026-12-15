"""#176: avoidable work in `gnomon --local`, on the shell and Claude side.

A Bash command is tokenized once, not once per check and per accumulator: every event
is folded into two or three accumulators (corpus, source, self-heal, trend month), and
each asks the same command whether it runs tests, a static check, a browser check, a
skill read or a review. The codex_exec link pre-scan reads a file only when it can link.
"""
import json
import os
import tempfile
import unittest
from unittest import mock

from gnomon import taxonomy
from gnomon.cli import accumulator
from gnomon.cli.accumulator import Accumulator, _is_review_call
from gnomon.shell_lexer import shell_tokens
from gnomon.sources import codex_exec_links
from gnomon.taxonomy import (
    bash_inspects_result, bash_runs_static_check, bash_runs_tests, classify_bash_tool,
)

# Every per-command cache (#176): cleared before each test so a parse count never
# depends on which test ran the same command first.
_CACHED = (
    taxonomy._classify_bash_command, taxonomy._command_segment_tuples,
    taxonomy.bash_runs_tests, taxonomy.bash_runs_static_check, taxonomy.bash_inspects_result,
    codex_exec_links._command_tuples, accumulator._shell_skill_read_names,
    accumulator._is_review_command,
)


def _bash_event(command, tool_use_id):
    return {"type": "assistant", "sessionId": "s-parse", "cwd": "/repo",
            "timestamp": "2026-07-06T10:00:00.000Z", "isSidechain": False,
            "message": {"role": "assistant", "model": "claude-sonnet-4-6",
                        "content": [{"type": "tool_use", "name": "Bash", "id": tool_use_id,
                                     "input": {"command": command}}]}}


def _lexers_during(fn):
    created = []

    def counting(*args, **kwargs):
        created.append(args)
        return shell_tokens(*args, **kwargs)

    with mock.patch.object(taxonomy, "shell_tokens", counting), \
            mock.patch.object(accumulator, "shell_tokens", counting), \
            mock.patch.object(codex_exec_links, "shell_tokens", counting):
        fn()
    return len(created)


class ShellParseReuseTest(unittest.TestCase):
    def setUp(self):
        for cached in _CACHED:
            cached.cache_clear()

    def test_other_accumulators_reuse_the_first_parse(self):
        command = "cd /repo && uv run pytest -q tests/test_shell_parse_reuse_176.py"
        event = _bash_event(command, "toolu_parse_1")
        accumulators = [Accumulator() for _ in range(3)]
        for accumulator in accumulators:
            accumulator.begin_file("claude", "/tmp/parse.jsonl")

        first = _lexers_during(lambda: accumulators[0].observe(event, None, None))
        rest = _lexers_during(lambda: [acc.observe(event, None, None)
                                       for acc in accumulators[1:]])

        self.assertGreater(first, 0)
        self.assertEqual(rest, 0)

    def test_checks_answer_the_same_when_asked_again(self):
        command = "npx eslint src && agent-browser screenshot && pytest -q"
        first = (bash_runs_tests(command), bash_runs_static_check(command),
                 bash_inspects_result(command), classify_bash_tool("Bash", command))
        again = _lexers_during(lambda: self.assertEqual(
            first, (bash_runs_tests(command), bash_runs_static_check(command),
                    bash_inspects_result(command), classify_bash_tool("Bash", command))))
        self.assertEqual(first, (True, True, True, "execute"))
        self.assertEqual(again, 0)

    def test_an_unclosed_quote_after_a_match_keeps_the_match(self):
        # The cached parse builds every segment before answering; a later segment the
        # lexer cannot close still leaves the earlier ones (review advisory R3-001).
        self.assertTrue(bash_runs_tests("pytest -q && echo don't"))
        self.assertTrue(bash_runs_static_check('npx eslint . ; echo "open'))
        self.assertTrue(bash_inspects_result("agent-browser screenshot; echo 'bad"))
        self.assertFalse(bash_runs_tests("echo 'x && pytest"))
        self.assertTrue(_is_review_call(
            "Bash", {"command": "cat ~/.claude/skills/code-review/SKILL.md; echo 'x"}))

    def test_a_non_string_command_is_still_answered(self):
        self.assertFalse(bash_runs_tests(None))
        self.assertFalse(bash_runs_static_check(None))
        self.assertFalse(bash_inspects_result(None))


def _write_rows(path, rows):
    with open(path, "w", encoding="utf-8") as fh:
        fh.writelines(json.dumps(row) + "\n" for row in rows)


_CLAUDE_LAUNCH = [
    {"type": "assistant", "sessionId": "parent", "timestamp": "2026-06-01T12:00:00Z",
     "cwd": "/repo", "message": {"role": "assistant", "content": [
         {"type": "tool_use", "id": "bash-1", "name": "Bash",
          "input": {"command": "codex exec 'do the work'"}}]}},
    {"type": "user", "sessionId": "parent", "timestamp": "2026-06-01T12:00:10Z",
     "cwd": "/repo", "message": {"role": "user", "content": [
         {"type": "tool_result", "tool_use_id": "bash-1"}]}},
]


def _codex_rollout(originator):
    started = "2026-06-01T12:00:05Z"
    return [
        {"type": "session_meta", "timestamp": started,
         "payload": {"id": "child", "cwd": "/repo", "originator": originator}},
        {"type": "response_item", "timestamp": started, "payload": {
            "type": "message", "role": "user", "content": "do the work"}},
    ]


class CodexExecLinkScanTest(unittest.TestCase):
    def _index(self, originator):
        with tempfile.TemporaryDirectory() as root:
            claude, codex = os.path.join(root, "c.jsonl"), os.path.join(root, "x.jsonl")
            _write_rows(claude, _CLAUDE_LAUNCH)
            _write_rows(codex, _codex_rollout(originator))
            sources = [("claude", claude, "claude"), ("codex", codex, "codex")]
            with mock.patch.object(codex_exec_links, "_scan_claude",
                                   wraps=codex_exec_links._scan_claude) as scan:
                index = codex_exec_links.build_codex_exec_link_index(sources)
        return index, scan.call_count

    def test_claude_files_are_not_reread_without_a_codex_exec_rollout(self):
        index, scans = self._index("codex_cli_rs")
        self.assertEqual(scans, 0)
        self.assertEqual(dict(index.children), {})
        self.assertEqual(index.linked_calls, frozenset())
        self.assertEqual(index.orphans, frozenset())

    def test_a_codex_exec_rollout_is_read_once(self):
        with tempfile.TemporaryDirectory() as root:
            codex = os.path.join(root, "x.jsonl")
            _write_rows(codex, _codex_rollout("codex_exec"))
            with mock.patch.object(codex_exec_links, "open_text",
                                   wraps=codex_exec_links.open_text) as opened:
                meta = codex_exec_links._scan_codex(codex)
        self.assertEqual(opened.call_count, 1)
        self.assertEqual((meta["id"], meta["prompt"], meta["user_messages"]),
                         ("child", "do the work", 1))

    def test_a_codex_exec_rollout_still_links_to_its_claude_launch(self):
        index, scans = self._index("codex_exec")
        self.assertEqual(scans, 1)
        self.assertEqual(dict(index.children), {"child": ("parent", "bash-1")})


if __name__ == "__main__":
    unittest.main()
