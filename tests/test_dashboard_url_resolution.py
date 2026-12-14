import io
import os
import unittest
from contextlib import redirect_stderr
from unittest.mock import patch

import gnomon.upload.mirdash as mirdash


class TestDashboardUrlResolution(unittest.TestCase):
    def test_dashboard_url_precedence(self):
        config = {"dashboard_url": "https://config-dashboard.example/"}
        cases = (
            (["--dashboard-url=https://cli-dashboard.example/"],
             {"GNOMON_DASHBOARD_URL": "https://env-dashboard.example/"}, config,
             "https://cli-dashboard.example"),
            ([], {"GNOMON_DASHBOARD_URL": "https://env-dashboard.example/"}, config,
             "https://env-dashboard.example"),
            ([], {}, config, "https://config-dashboard.example"),
            ([], {}, {}, "https://fallback.example"),
        )
        for argv, env, source_config, expected in cases:
            with self.subTest(expected=expected), patch.dict(os.environ, env, clear=True), patch.object(
                mirdash, "_gnomon_config", return_value=source_config
            ):
                self.assertEqual(
                    mirdash.resolve_dashboard_url(argv, default="https://fallback.example/"),
                    expected,
                )

    def test_mirdash_wrapper_preserves_baked_default(self):
        with patch.dict(os.environ, {}, clear=True), patch.object(mirdash, "_gnomon_config", return_value={}):
            self.assertEqual(mirdash._resolve_mirdash_base([]), mirdash._DEFAULT_MIRDASH_BASE)

    def test_missing_dashboard_url_can_return_none(self):
        with patch.dict(os.environ, {}, clear=True), patch.object(mirdash, "_gnomon_config", return_value={}):
            self.assertIsNone(mirdash.resolve_dashboard_url([], default=None))


class TestRemovedLegacyNames(unittest.TestCase):
    """A removed mirdash name stops the run instead of falling back to the default
    server, which would send someone's profile to a server they never chose."""

    def _resolve(self, argv, env, config):
        stderr = io.StringIO()
        with patch.dict(os.environ, env, clear=True), patch.object(
            mirdash, "_gnomon_config", return_value=config
        ), redirect_stderr(stderr):
            url = mirdash.resolve_dashboard_url(argv, default="https://fallback.example")
        return url, stderr.getvalue()

    def test_a_removed_name_that_would_pick_the_server_stops_the_run(self):
        cases = (
            (["--mirdash-base=https://old.example/"], {}, {},
             "--mirdash-base is no longer supported; use --dashboard-url instead."),
            (["--mirdash-base", "https://old.example"], {}, {},
             "--mirdash-base is no longer supported; use --dashboard-url instead."),
            # The removed flag used to beat every environment variable, so falling
            # through to GNOMON_DASHBOARD_URL would also pick another server.
            (["--mirdash-base=https://old.example"], {"GNOMON_DASHBOARD_URL": "https://new.example"}, {},
             "--mirdash-base is no longer supported; use --dashboard-url instead."),
            ([], {"GNOMON_MIRDASH_BASE": "https://old.example"}, {},
             "GNOMON_MIRDASH_BASE is no longer supported; use GNOMON_DASHBOARD_URL instead."),
            ([], {"GNOMON_MIRDASH_BASE": "https://old.example"}, {"dashboard_url": "https://new.example"},
             "GNOMON_MIRDASH_BASE is no longer supported; use GNOMON_DASHBOARD_URL instead."),
            ([], {}, {"mirdash_base": "https://old.example"},
             '"mirdash_base" in ~/.config/gnomon/config.json is no longer supported; '
             'use "dashboard_url" instead.'),
        )
        for argv, env, config, message in cases:
            with self.subTest(argv=argv, env=env, config=config):
                with self.assertRaises(SystemExit) as raised:
                    self._resolve(argv, env, config)
                self.assertEqual(str(raised.exception.code), message)

    def test_a_removed_name_that_a_current_name_outranks_is_ignored(self):
        cases = (
            (["--dashboard-url=https://new.example", "--mirdash-base=https://old.example"], {}, {}),
            (["--dashboard-url=https://new.example"], {"GNOMON_MIRDASH_BASE": "https://old.example"}, {}),
            ([], {"GNOMON_DASHBOARD_URL": "https://new.example"}, {"mirdash_base": "https://old.example"}),
            ([], {}, {"dashboard_url": "https://new.example", "mirdash_base": "https://old.example"}),
        )
        for argv, env, config in cases:
            with self.subTest(argv=argv, env=env, config=config):
                url, err = self._resolve(argv, env, config)
                self.assertEqual(url, "https://new.example")
                self.assertEqual(err, "")

    def test_a_bare_removed_flag_without_a_value_is_ignored(self):
        url, err = self._resolve(["--mirdash-base", "--quiet"], {}, {})
        self.assertEqual(url, "https://fallback.example")
        self.assertEqual(err, "")


if __name__ == "__main__":
    unittest.main()
