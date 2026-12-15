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

    def _entries(self, suffix=""):
        return [os.path.join(d, f) for d, _, fs in os.walk(self.cache.name) for f in fs
                if f.endswith(suffix)]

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
        self.assertEqual(self._read(path, links=_links(children={CHILD: ("parent-session", "call-1")})),
                         linked)
        self.assertEqual(self.calls, 3)
        self.assertEqual(self._read(path, links=_links(children={CHILD: ("parent-session", "call-1")})),
                         linked)
        self.assertEqual(self.calls, 3)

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

    def test_a_rollout_that_could_not_be_read_is_not_stored(self):
        path = _write(self.root.name, "rollout.jsonl", _codex_rows(originator="codex_vscode"))
        with mock.patch("gnomon.sources._codex_events", lambda fp, codex_exec_links=None: iter(())):
            self.assertEqual(self._read(path), [])
        self.assertEqual(self._entries(), [])
        self.assertNotEqual(self._read(path), [])

    def test_pruning_leaves_files_the_cache_did_not_write(self):
        events = os.path.join(self.cache.name, "events")
        os.makedirs(os.path.join(events, "ab"), mode=0o700)
        os.chmod(events, 0o700)
        foreign = [os.path.join(events, "notes.txt"), os.path.join(events, "ab", "data.csv")]
        for path in foreign:
            open(path, "w").close()
            old = os.path.getmtime(path) - 31 * 86400
            os.utime(path, (old, old))
        self._read(_write(self.root.name, "r.jsonl", _codex_rows(originator="codex_vscode")))
        (entry,) = self._entries(suffix=".json")
        os.utime(entry, (0, 0))
        with event_cache.event_cache_run():
            pass
        self.assertTrue(all(os.path.exists(path) for path in foreign))
        self.assertFalse(os.path.exists(entry))

    def test_a_changed_timezone_is_read_again(self):
        path = _write(self.root.name, "rollout.jsonl", _codex_rows(originator="codex_vscode"))
        self._read(path)
        with mock.patch.object(event_cache.time, "timezone", event_cache.time.timezone + 3600):
            self._read(path)
        self.assertEqual(self.calls, 2)

    @unittest.skipUnless(hasattr(os, "getuid"), "POSIX permissions")
    def test_a_directory_others_can_write_is_not_used(self):
        path = _write(self.root.name, "rollout.jsonl", _codex_rows(originator="codex_vscode"))
        events = os.path.join(self.cache.name, "events")
        os.makedirs(events)
        os.chmod(events, 0o777)
        self._read(path)
        self._read(path)
        self.assertEqual(self.calls, 2)
        self.assertEqual(self._entries(), [])

    def test_switching_the_cache_off_still_prunes(self):
        path = _write(self.root.name, "rollout.jsonl", _codex_rows(originator="codex_vscode"))
        self._read(path)
        (entry,) = self._entries()
        old = os.path.getmtime(entry) - 31 * 86400
        os.utime(entry, (old, old))
        with mock.patch.dict(os.environ, {event_cache.ENV_SWITCH: "0"}):
            with event_cache.event_cache_run():
                pass
        self.assertEqual(self._entries(), [])

    def test_without_posix_permissions_the_cache_is_still_used(self):
        path = _write(self.root.name, "rollout.jsonl", _codex_rows(originator="codex_vscode"))
        events = os.path.join(self.cache.name, "events")
        os.makedirs(events)
        os.chmod(events, 0o777)
        with mock.patch.object(event_cache, "_POSIX", False):
            self._read(path)
            self._read(path)
        self.assertEqual(self.calls, 1)

    def test_a_home_relative_cache_dir_is_expanded(self):
        with mock.patch.dict(os.environ, {event_cache.ENV_DIR: "~/gnomon-cache",
                                          "HOME": self.cache.name,
                                          "USERPROFILE": self.cache.name}):
            self.assertEqual(event_cache.cache_dir(),
                             os.path.join(self.cache.name, "gnomon-cache", "events"))

    def test_a_relative_cache_dir_does_not_follow_the_working_directory(self):
        with mock.patch.dict(os.environ, {event_cache.ENV_DIR: "rel-cache"}):
            self.assertTrue(os.path.isabs(event_cache.cache_dir()))
        env = {k: v for k, v in os.environ.items() if k != event_cache.ENV_DIR}
        env["XDG_CACHE_HOME"] = "rel-xdg"
        with mock.patch.dict(os.environ, env, clear=True):
            self.assertEqual(event_cache.cache_dir(),
                             os.path.join(os.path.expanduser("~/.cache"), "gnomon", "events"))

    def test_a_changed_text_encoding_is_read_again(self):
        path = _write(self.root.name, "rollout.jsonl", _codex_rows(originator="codex_vscode"))
        self._read(path)
        with mock.patch.object(event_cache.locale, "getpreferredencoding", return_value="cp1252"):
            self._read(path)
        self.assertEqual(self.calls, 2)

    def test_entries_are_plain_json(self):
        path = _write(self.root.name, "rollout.jsonl", _codex_rows(originator="codex_vscode"))
        events = self._read(path)
        (entry,) = self._entries()
        with open(entry, encoding="utf-8") as fh:
            self.assertEqual(json.load(fh)["events"], events)

    def test_a_malformed_entry_is_read_again(self):
        path = _write(self.root.name, "rollout.jsonl", _codex_rows())
        links = _links(children={CHILD: ("parent-session", "call-1")})
        self._read(path, links=links)
        (entry,) = self._entries()
        with open(entry, encoding="utf-8") as fh:
            data = json.load(fh)
        data["answers"] = [["child"]]
        with open(entry, "w", encoding="utf-8") as fh:
            json.dump(data, fh)
        self.assertNotEqual(self._read(path, links=links), [])
        self.assertEqual(self.calls, 2)

    @unittest.skipUnless(os.name == "posix", "surrogate-escaped paths are a POSIX thing")
    def test_a_path_that_is_not_utf8_gets_an_entry(self):
        self.assertTrue(event_cache._entry_path("/tmp/bad-\udcff.jsonl", "codex").endswith(".json"))

    def test_unreadable_source_turns_the_cache_off(self):
        path = _write(self.root.name, "rollout.jsonl", _codex_rows(originator="codex_vscode"))
        with mock.patch.object(event_cache, "code_digest", return_value=None):
            self._read(path)
            self._read(path)
        self.assertEqual(self.calls, 2)
        self.assertEqual(self._entries(suffix=".json"), [])

    def test_a_source_tree_without_python_files_has_no_digest(self):
        event_cache.code_digest.cache_clear()
        self.addCleanup(event_cache.code_digest.cache_clear)
        with mock.patch.object(event_cache.os, "walk", return_value=[(self.root.name, [], ["x.pyc"])]):
            self.assertIsNone(event_cache.code_digest())

    def test_a_different_python_is_read_again(self):
        path = _write(self.root.name, "rollout.jsonl", _codex_rows(originator="codex_vscode"))
        self._read(path)
        with mock.patch.object(event_cache.sys, "version_info", (9, 9, 9, "final", 0)):
            self._read(path)
        self.assertEqual(self.calls, 2)

    def _recorder(self):
        children = {CHILD: ("parent-session", "call-1")}
        return children, event_cache._RecordingLinks(_links(children=children, orphans={"o"}))

    def test_key_lookups_on_the_index_are_recorded(self):
        children, rec = self._recorder()
        self.assertEqual(rec.children[CHILD], children[CHILD])
        with self.assertRaises(KeyError):
            rec.children["missing"]
        self.assertFalse(rec.uncacheable)
        stored = event_cache._plain(rec.answers)
        self.assertTrue(event_cache._replay(stored, _links(children=children)))
        self.assertFalse(event_cache._replay(stored, _links()))

    def test_a_membership_test_on_children_is_recorded(self):
        children, rec = self._recorder()
        self.assertIn(CHILD, rec.children)
        self.assertFalse(rec.uncacheable)
        stored = event_cache._plain(rec.answers)
        self.assertTrue(event_cache._replay(stored, _links(children=children)))
        self.assertFalse(event_cache._replay(stored, _links()))

    def test_a_membership_test_on_orphans_is_recorded(self):
        _, rec = self._recorder()
        self.assertIn("o", rec.orphans)
        stored = event_cache._plain(rec.answers)
        self.assertTrue(event_cache._replay(stored, _links(orphans={"o"})))
        self.assertFalse(event_cache._replay(stored, _links()))

    def test_iterating_the_index_is_not_stored(self):
        _, rec = self._recorder()
        self.assertEqual(next(iter(rec.children)), CHILD)
        self.assertTrue(rec.uncacheable)

    def test_the_length_of_the_index_is_not_stored(self):
        _, rec = self._recorder()
        self.assertEqual(len(rec.orphans), 1)
        self.assertTrue(rec.uncacheable)

    def test_other_mapping_methods_are_not_stored(self):
        children, rec = self._recorder()
        self.assertEqual(dict(rec.children.items()), children)
        self.assertTrue(rec.uncacheable)
    def test_a_run_that_stores_nothing_creates_no_directory(self):
        path = _write(self.root.name, "claude.jsonl", _claude_events())
        self._read(path, fmt="claude")
        self.assertFalse(os.path.exists(os.path.join(self.cache.name, "events")))

    @unittest.skipUnless(os.name == "posix", "POSIX permissions")
    def test_a_directory_created_under_a_loose_umask_is_still_used(self):
        path = _write(self.root.name, "rollout.jsonl", _codex_rows(originator="codex_vscode"))
        old = os.umask(0o002)
        try:
            self._read(path)
            self._read(path)
        finally:
            os.umask(old)
        self.assertEqual(self.calls, 1)


if __name__ == "__main__":
    unittest.main()
