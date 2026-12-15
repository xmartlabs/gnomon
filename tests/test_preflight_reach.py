import json
import os
import tempfile
import unittest
from datetime import datetime, timezone
from unittest import mock

import gnomon.cli.local as local
from gnomon.cli.local import _source_session_ids
from tests.test_codex_exec_workers import _claude_events, _codex_rows

SINCE = datetime(2026, 6, 1, tzinfo=timezone.utc)
UNTIL = datetime(2026, 6, 30, 23, 59, tzinfo=timezone.utc)
BEFORE_WINDOW = datetime(2026, 5, 20, 12, tzinfo=timezone.utc).timestamp()


def _write(root, name, rows, mtime=None):
    path = os.path.join(root, name)
    with open(path, "w", encoding="utf-8") as fh:
        fh.writelines(json.dumps(row) + "\n" for row in rows)
    if mtime is not None:
        os.utime(path, (mtime, mtime))
    return path


class PreflightReachTest(unittest.TestCase):
    def test_codex_parent_written_before_the_window_still_keeps_its_forked_session(self):
        parent = _codex_rows(originator="codex_vscode", started="2026-05-20T12:00:00Z")
        parent[0]["payload"]["id"] = "parent-thread"
        parent[0]["payload"]["source"] = "vscode"
        child = _codex_rows(originator="codex_vscode", native_parent="parent-thread",
                            started="2026-06-01T12:05:00Z")
        child[0]["payload"]["id"] = "child-thread"
        child.insert(1, {"type": "session_meta", "timestamp": "2026-06-01T12:05:00Z",
                         "payload": {"id": "parent-thread", "source": "vscode"}})
        with tempfile.TemporaryDirectory() as root:
            sources = [("codex", _write(root, "parent.jsonl", parent, BEFORE_WINDOW), "codex"),
                       ("codex", _write(root, "child.jsonl", child), "codex")]
            preflight = _source_session_ids(sources, SINCE, UNTIL, {})
        self.assertEqual(preflight.get("codex"), {"parent-thread"})

    def test_a_claude_file_written_before_the_window_is_not_read(self):
        with tempfile.TemporaryDirectory() as root:
            old = _write(root, "old.jsonl", _claude_events(
                start="2026-05-20T12:00:00Z", end="2026-05-20T12:00:10Z"), BEFORE_WINDOW)
            new = _write(root, "new.jsonl", _claude_events(
                start="2026-06-02T12:00:00Z", end="2026-06-02T12:00:10Z"))
            sources = [("claude", old, "claude"), ("claude", new, "claude")]
            read = []
            real = local.iter_events

            def spy(fp, *args, **kwargs):
                read.append(fp)
                return real(fp, *args, **kwargs)

            with mock.patch.object(local, "iter_events", spy):
                preflight = _source_session_ids(sources, SINCE, UNTIL, {})
        self.assertEqual(read, [new])
        self.assertEqual(preflight.get("claude"), {"claude-parent"})

    def test_a_non_claude_file_written_before_the_window_is_still_read(self):
        with tempfile.TemporaryDirectory() as root:
            db = os.path.join(root, "opencode.db")
            open(db, "w").close()
            os.utime(db, (BEFORE_WINDOW, BEFORE_WINDOW))
            read = []

            def spy(fp, *args, **kwargs):
                read.append(fp)
                return iter(())

            with mock.patch.object(local, "iter_events", spy):
                _source_session_ids([("opencode", db, "opencode-sqlite")], SINCE, UNTIL, {})
        self.assertEqual(read, [db])


if __name__ == "__main__":
    unittest.main()
