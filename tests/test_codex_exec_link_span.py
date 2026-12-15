import json
import os
import tempfile
import unittest
from unittest import mock

from gnomon.sources import codex_exec_links
from gnomon.sources.codex_exec_links import build_codex_exec_link_index

from tests.test_codex_exec_workers import CHILD, PARENT, _claude_events, _codex_rows


def _write(root, name, rows, compact=False):
    path = os.path.join(root, name)
    sep = (",", ":") if compact else None
    with open(path, "w", encoding="utf-8") as fh:
        fh.writelines(json.dumps(row, separators=sep) + "\n" for row in rows)
    return path


def _unfiltered(sources):
    with mock.patch.object(codex_exec_links, "_timestamp_span", return_value=None):
        return build_codex_exec_link_index(sources)


class TestCodexExecLinkSpan(unittest.TestCase):
    def test_parent_found_when_its_call_is_not_the_first_row(self):
        late_note = {"type": "user", "sessionId": PARENT, "timestamp": "2026-06-01T13:00:00Z",
                     "cwd": "/repo", "message": {"role": "user", "content": "later"}}
        for compact in (False, True):
            with self.subTest(compact=compact), tempfile.TemporaryDirectory() as root:
                claude = _write(root, "claude.jsonl", [late_note] + _claude_events(), compact)
                codex = _write(root, "codex.jsonl", _codex_rows())
                sources = [("claude", claude, "claude"), ("codex", codex, "codex")]
                index = build_codex_exec_link_index(sources)
                self.assertIn(CHILD, index.children)
                self.assertEqual(index.children, _unfiltered(sources).children)

    def test_file_outside_every_rollout_start_is_not_scanned(self):
        with tempfile.TemporaryDirectory() as root:
            parent = _write(root, "parent.jsonl", _claude_events())
            other = _write(root, "other.jsonl", _claude_events(
                start="2026-05-01T12:00:00Z", end="2026-05-01T12:00:10Z"))
            codex = _write(root, "codex.jsonl", _codex_rows())
            sources = [("claude", parent, "claude"), ("claude", other, "claude"),
                       ("codex", codex, "codex")]
            scanned = []
            real = codex_exec_links._scan_claude

            def spy(fp, calls):
                scanned.append(fp)
                real(fp, calls)

            with mock.patch.object(codex_exec_links, "_scan_claude", spy):
                index = build_codex_exec_link_index(sources)
            self.assertEqual(scanned, [parent])
            self.assertIn(CHILD, index.children)

    def test_file_without_timestamps_is_still_scanned(self):
        with tempfile.TemporaryDirectory() as root:
            path = _write(root, "empty.jsonl", [{"type": "summary", "summary": "x"}])
            self.assertIsNone(codex_exec_links._timestamp_span(path))


if __name__ == "__main__":
    unittest.main()
