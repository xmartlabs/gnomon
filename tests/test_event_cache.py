import json
import os
import tempfile
import unittest
from types import MappingProxyType
from unittest import mock

from gnomon.sources import event_cache, iter_events
from gnomon.sources import codex as codex_module
from gnomon.sources.codex_exec_links import CodexExecLinkIndex
from tests.test_codex_exec_workers import CHILD, _claude_events, _codex_rows


def _write(root, name, rows):
    path = os.path.join(root, name)
    with open(path, "w", encoding="utf-8") as fh:
        fh.writelines(json.dumps(row) + "\n" for row in rows)
    return path


def _links(children=None, orphans=()):
    return CodexExecLinkIndex(MappingProxyType(children or {}), frozenset(),
                              frozenset(orphans))


class EventCacheTest(unittest.TestCase):
    def setUp(self):
        self.cache = tempfile.TemporaryDirectory()
        self.addCleanup(self.cache.cleanup)
        self.root = tempfile.TemporaryDirectory()
        self.addCleanup(self.root.cleanup)
        for patch in (
                mock.patch.dict(os.environ, {event_cache.ENV_DIR: self.cache.name}),
                mock.patch.object(event_cache, "_under_temp_dir", return_value=False)):
            patch.start()
            self.addCleanup(patch.stop)
        self.calls = 0
        real = codex_module._codex_events

        def counting(fp, codex_exec_links=None):
            self.calls += 1
            return real(fp, codex_exec_links=codex_exec_links)

        patch = mock.patch("gnomon.sources._codex_events", counting)
        patch.start()
        self.addCleanup(patch.stop)

    def _read(self, path, fmt="codex", links=None):
        with event_cache.event_cache_run():
            return list(iter_events(path, fmt, codex_exec_links=links))

    def _entries(self):
        return [os.path.join(d, f) for d, _, fs in os.walk(self.cache.name) for f in fs]

    def test_a_second_read_comes_from_the_cache(self):
        path = _write(self.root.name, "rollout.jsonl", _codex_rows(originator="codex_vscode"))
        first = self._read(path)
        second = self._read(path)
        self.assertEqual(second, first)
        self.assertEqual(self.calls, 1)

    def test_a_changed_file_is_read_again(self):
        path = _write(self.root.name, "rollout.jsonl", _codex_rows(originator="codex_vscode"))
        self._read(path)
        st = os.stat(path)
        os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000))
        self._read(path)
        self.assertEqual(self.calls, 2)

    def test_a_changed_link_decision_is_read_again(self):
        path = _write(self.root.name, "rollout.jsonl", _codex_rows())
        linked = self._read(path, links=_links(children={CHILD: ("parent-session", "call-1")}))
        unlinked = self._read(path, links=_links())
        self.assertEqual(self.calls, 2)
        self.assertNotEqual(linked, unlinked)
        self.assertEqual(self._read(path, links=_links()), unlinked)
        self.assertEqual(self.calls, 2)

    def test_changed_code_is_read_again(self):
        path = _write(self.root.name, "rollout.jsonl", _codex_rows(originator="codex_vscode"))
        self._read(path)
        with mock.patch.object(event_cache, "code_digest", return_value="other"):
            self._read(path)
        self.assertEqual(self.calls, 2)

    def test_outside_a_run_nothing_is_cached(self):
        path = _write(self.root.name, "rollout.jsonl", _codex_rows(originator="codex_vscode"))
        list(iter_events(path, "codex"))
        list(iter_events(path, "codex"))
        self.assertEqual(self.calls, 2)
        self.assertEqual(self._entries(), [])

    def test_claude_is_cached_only_when_asked(self):
        path = _write(self.root.name, "claude.jsonl", _claude_events())
        self._read(path, fmt="claude")
        self.assertEqual(self._entries(), [])
        with mock.patch.dict(os.environ, {event_cache.ENV_CLAUDE: "1"}):
            first = self._read(path, fmt="claude")
            self.assertEqual(len(self._entries()), 1)
            self.assertEqual(self._read(path, fmt="claude"), first)

    def test_a_file_in_the_temp_dir_is_not_cached(self):
        path = _write(self.root.name, "rollout.jsonl", _codex_rows(originator="codex_vscode"))
        with mock.patch.object(event_cache, "_under_temp_dir", return_value=True):
            self._read(path)
        self.assertEqual(self._entries(), [])

    def test_entries_unused_for_a_month_are_pruned(self):
        path = _write(self.root.name, "rollout.jsonl", _codex_rows(originator="codex_vscode"))
        self._read(path)
        (entry,) = self._entries()
        old = os.path.getmtime(entry) - 31 * 86400
        os.utime(entry, (old, old))
        with event_cache.event_cache_run():
            pass
        self.assertEqual(self._entries(), [])


if __name__ == "__main__":
    unittest.main()
