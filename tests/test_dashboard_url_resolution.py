import io
import os
import unittest
from contextlib import redirect_stderr
from unittest.mock import patch

import gnomon.upload.mirdash as mirdash


class TestDashboardUrlResolution(unittest.TestCase):
    def test_dashboard_url_precedence_has_seven_levels(self):
        config = {
            "dashboard_url": "https://config-dashboard.example/",
            "mirdash_base": "https://config-mirdash.example/",
        }
        cases = (
            (
                ["--dashboard-url=https://cli-dashboard.example/", "--mirdash-base=https://cli-mirdash.example/"],
                {"GNOMON_DASHBOARD_URL": "https://env-dashboard.example/", "GNOMON_MIRDASH_BASE": "https://env-mirdash.example/"},
                "https://cli-dashboard.example",
            ),
            (
                ["--mirdash-base=https://cli-mirdash.example/"],
                {"GNOMON_DASHBOARD_URL": "https://env-dashboard.example/", "GNOMON_MIRDASH_BASE": "https://env-mirdash.example/"},
                "https://cli-mirdash.example",
            ),
            (
                [],
                {"GNOMON_DASHBOARD_URL": "https://env-dashboard.example/", "GNOMON_MIRDASH_BASE": "https://env-mirdash.example/"},
                "https://env-dashboard.example",
            ),
            (
                ["--mirdash-base=https://cli-mirdash.example/"],
                {"GNOMON_MIRDASH_BASE": "https://env-mirdash.example/"},
                "https://cli-mirdash.example",
            ),
            (
                [],
                {"GNOMON_MIRDASH_BASE": "https://env-mirdash.example/"},
                "https://env-mirdash.example",
            ),
            ([], {}, "https://config-dashboard.example", config),
            ([], {}, "https://config-mirdash.example", {"mirdash_base": config["mirdash_base"]}),
            ([], {}, "https://fallback.example", {}),
        )

        for case in cases:
            argv, env, expected = case[:3]
            source_config = case[3] if len(case) == 4 else config
            with self.subTest(expected=expected), patch.dict(os.environ, env, clear=True), patch.object(
                mirdash, "_gnomon_config", return_value=source_config
            ):
                self.assertEqual(
                    mirdash.resolve_dashboard_url(argv, default="https://fallback.example/"),
                    expected,
                )

    def test_explicit_mirdash_base_flag_beats_dashboard_env(self):
        env = {"GNOMON_DASHBOARD_URL": "https://env-dashboard.example"}
        with patch.dict(os.environ, env, clear=True), patch.object(mirdash, "_gnomon_config", return_value={}):
            self.assertEqual(
                mirdash._resolve_mirdash_base(["--mirdash-base=https://cli-mirdash.example"]),
                "https://cli-mirdash.example",
            )

    def test_mirdash_wrapper_preserves_baked_default(self):
        with patch.dict(os.environ, {}, clear=True), patch.object(mirdash, "_gnomon_config", return_value={}):
            self.assertEqual(mirdash._resolve_mirdash_base([]), mirdash._DEFAULT_MIRDASH_BASE)

    def test_missing_dashboard_url_can_return_none(self):
        with patch.dict(os.environ, {}, clear=True), patch.object(mirdash, "_gnomon_config", return_value={}):
            self.assertIsNone(mirdash.resolve_dashboard_url([], default=None))


class TestLegacyNameDeprecation(unittest.TestCase):
    """A legacy mirdash name still resolves, and says once which name replaces it."""

    def _resolve(self, argv, env, config):
        stderr = io.StringIO()
        with patch.dict(os.environ, env, clear=True), patch.object(
            mirdash, "_gnomon_config", return_value=config
        ), redirect_stderr(stderr):
            url = mirdash.resolve_dashboard_url(argv, default="https://fallback.example")
        return url, stderr.getvalue()

    def test_each_legacy_name_warns_and_still_resolves(self):
        cases = (
            (["--mirdash-base=https://flag.example/"], {}, {}, "https://flag.example",
             "--mirdash-base", "--dashboard-url"),
            (["--mirdash-base", "https://flag.example"], {}, {}, "https://flag.example",
             "--mirdash-base", "--dashboard-url"),
            ([], {"GNOMON_MIRDASH_BASE": "https://env.example"}, {}, "https://env.example",
             "GNOMON_MIRDASH_BASE", "GNOMON_DASHBOARD_URL"),
            ([], {}, {"mirdash_base": "https://config.example"}, "https://config.example",
             '"mirdash_base" in ~/.config/gnomon/config.json', '"dashboard_url"'),
        )
        for argv, env, config, expected, old, new in cases:
            with self.subTest(old=old, argv=argv):
                url, err = self._resolve(argv, env, config)
                self.assertEqual(url, expected)
                self.assertEqual(err.count("deprecated"), 1, err)
                self.assertIn(f"{old} is deprecated", err)
                self.assertIn(f"use {new} instead", err)

    def test_new_names_and_default_do_not_warn(self):
        cases = (
            (["--dashboard-url=https://flag.example"], {}, {}),
            ([], {"GNOMON_DASHBOARD_URL": "https://env.example"}, {}),
            ([], {}, {"dashboard_url": "https://config.example"}),
            ([], {}, {}),
        )
        for argv, env, config in cases:
            with self.subTest(argv=argv, env=env, config=config):
                _, err = self._resolve(argv, env, config)
                self.assertEqual(err, "")

    def test_legacy_name_that_loses_to_a_new_one_does_not_warn(self):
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


if __name__ == "__main__":
    unittest.main()
