"""The suite must not read or prune the developer's own transcripts, history or cache."""

import os
import unittest

import tests
from gnomon import config, coverage
from gnomon.sources import discovery, event_cache


class HomeIsolationTest(unittest.TestCase):
    def assertInSandbox(self, path):
        root = os.path.join(tests.SANDBOX_HOME, "")
        self.assertTrue(path.startswith(root), f"{path} is outside the test home {root}: "
                        "a test module imported gnomon before the tests package")

    def test_paths_resolved_at_import_are_in_the_test_home(self):
        for path in (config.BASE, coverage.HISTORY_PATH, discovery.CODEX_DIR,
                     discovery.GEMINI_DIR, discovery.PI_DIR, discovery.OPENCODE_DIR,
                     discovery.CURSOR_DIR, discovery.CURSOR_CHATS_DIR):
            with self.subTest(path=path):
                self.assertInSandbox(path)

    def test_paths_resolved_at_call_time_are_in_the_test_home(self):
        self.assertInSandbox(event_cache.cache_dir())
        self.assertInSandbox(os.path.expanduser("~/.config/gnomon/config.json"))


if __name__ == "__main__":
    unittest.main()
