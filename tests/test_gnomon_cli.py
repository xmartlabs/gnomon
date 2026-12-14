import contextlib
import io
import os
import unittest
from unittest.mock import patch
from tests._retention import isolate_retention_preflight


def setUpModule():
    isolate_retention_preflight()
    # Never reach the network from this suite: the release lookup fails, which
    # reports "unknown" and never blocks, unless a test stubs it.
    patcher = patch("gnomon.cli.freshness.urllib.request.urlopen",
                    side_effect=OSError("no network in tests"))
    patcher.start()
    unittest.addModuleCleanup(patcher.stop)


class TestGnomonCli(unittest.TestCase):
    def test_help_is_branded_for_gnomon(self):
        from gnomon.cli import gnomon_cli

        output = io.StringIO()
        with contextlib.redirect_stdout(output), self.assertRaises(SystemExit) as raised:
            gnomon_cli.main(["--help"])

        self.assertEqual(raised.exception.code, 0)
        self.assertIn("gnomon", output.getvalue())

    def test_help_lists_every_flag_gnomon_accepts(self):
        from gnomon.cli import gnomon_cli

        output = io.StringIO()
        with contextlib.redirect_stdout(output), self.assertRaises(SystemExit):
            gnomon_cli.main(["--help"])
        for flag in ("--local", "--since=DATE", "--until=DATE", "--last=SPAN",
                     "--include-low-volume", "--dashboard-url=URL", "--backfill[=N]",
                     "--force", "--dry-run", "--window=N", "--output-dir=PATH"):
            with self.subTest(flag=flag):
                self.assertIn(flag, output.getvalue())

    def test_local_mode_delegates_to_local_main(self):
        from gnomon.cli import gnomon_cli

        with patch("gnomon.cli.gnomon_cli.local.main") as local_main:
            gnomon_cli.main(["--local", "claude"])

        local_main.assert_called_once()
        self.assertIn("claude", local_main.call_args.kwargs["argv"])
        self.assertIn("--summary", local_main.call_args.kwargs["argv"])

    def test_missing_url_analyzes_locally_before_upload_error(self):
        from gnomon.cli import gnomon_cli

        # No URL from the developer's env or config may leak in: with one set, this
        # run would start the real auth and upload flow instead of erroring out.
        env = {k: v for k, v in os.environ.items()
               if k not in ("GNOMON_DASHBOARD_URL", "GNOMON_MIRDASH_BASE")}
        with patch.dict(os.environ, env, clear=True), patch(
            "gnomon.upload.mirdash._gnomon_config", return_value={}
        ), patch("gnomon.cli.gnomon_cli.local.main") as local_main, contextlib.redirect_stderr(
            io.StringIO()
        ) as stderr:
            with self.assertRaisesRegex(SystemExit, "1"):
                gnomon_cli.main(["claude"])

        local_main.assert_called_once()
        self.assertIn("dashboard URL required", stderr.getvalue())

    def test_removed_mirdash_env_stops_before_analysis_or_upload(self):
        from gnomon.cli import gnomon_cli

        env = {k: v for k, v in os.environ.items() if k != "GNOMON_DASHBOARD_URL"}
        env["GNOMON_MIRDASH_BASE"] = "https://self-hosted.example"
        with patch.dict(os.environ, env, clear=True), patch(
            "gnomon.upload.mirdash._gnomon_config", return_value={}
        ), patch("gnomon.cli.gnomon_cli.local.main") as local_main, patch(
            "gnomon.cli.gnomon_cli._main_web"
        ) as main_web:
            with self.assertRaises(SystemExit) as raised:
                gnomon_cli.main(["claude"])

        self.assertEqual(
            str(raised.exception.code),
            "GNOMON_MIRDASH_BASE is no longer supported; use GNOMON_DASHBOARD_URL instead.",
        )
        local_main.assert_not_called()
        main_web.assert_not_called()

    def test_dashboard_url_delegates_to_shared_pipeline(self):
        from gnomon.cli import gnomon_cli

        with patch("gnomon.cli.gnomon_cli._maybe_offer_retention"), patch(
            "gnomon.cli.gnomon_cli._main_web"
        ) as main_web:
            gnomon_cli.main(["--dashboard-url=https://dashboard.example", "claude"])

        kwargs = main_web.call_args.kwargs
        self.assertEqual(kwargs["dashboard_url"], "https://dashboard.example")
        self.assertEqual(kwargs["brand"], "gnomon")
        self.assertEqual(kwargs["mode"], "auto")

    def _upload_kwargs(self, argv):
        from gnomon.cli import gnomon_cli

        with patch("gnomon.cli.gnomon_cli._maybe_offer_retention") as offer, patch(
            "gnomon.cli.gnomon_cli._main_web"
        ) as main_web, contextlib.redirect_stderr(io.StringIO()):
            gnomon_cli.main(argv)
        return main_web.call_args.kwargs, offer

    def test_bare_value_flags_do_not_swallow_the_next_argument(self):
        url = "--dashboard-url=https://dashboard.example"
        cases = (
            ([url, "--backfill", "claude"], ["claude"]),
            ([url, "claude", "--window", "codex"], ["claude", "codex"]),
            ([url, "--output-dir", "claude"], ["claude"]),
        )
        for argv, expected in cases:
            with self.subTest(argv=argv):
                kwargs, _ = self._upload_kwargs(argv)
                self.assertEqual(kwargs["paxel_forward"], expected)

    def test_bare_backfill_keeps_its_default_month_count(self):
        kwargs, _ = self._upload_kwargs(
            ["--dashboard-url=https://dashboard.example", "--backfill", "claude"]
        )
        self.assertEqual((kwargs["mode"], kwargs["token_count"]), ("backfill", 6))

    def test_separate_dashboard_url_value_is_still_consumed(self):
        kwargs, _ = self._upload_kwargs(["--dashboard-url", "https://dashboard.example", "claude"])
        self.assertEqual(kwargs["dashboard_url"], "https://dashboard.example")
        self.assertEqual(kwargs["paxel_forward"], ["claude"])

    def test_allow_stale_cli_is_not_forwarded(self):
        # The release-check override is the wrapper's own flag, never paxel's.
        from gnomon.cli import gnomon_cli

        kwargs, _ = self._upload_kwargs(
            ["--dashboard-url=https://dashboard.example", "claude", "--allow-stale-cli"]
        )
        self.assertEqual(kwargs["paxel_forward"], ["claude"])

        with patch("gnomon.cli.gnomon_cli.local.main") as local_main:
            gnomon_cli.main(["--local", "--allow-stale-cli", "claude"])
        self.assertEqual(local_main.call_args.kwargs["argv"], ["claude", "--summary"])

    def test_bare_url_option_does_not_swallow_a_following_flag(self):
        kwargs, _ = self._upload_kwargs(
            ["--dashboard-url=https://dashboard.example", "claude", "--mirdash-base", "--include-low-volume"]
        )
        self.assertEqual(kwargs["paxel_forward"], ["claude", "--include-low-volume"])

    def test_local_mode_strips_bare_backfill_without_dropping_sources(self):
        from gnomon.cli import gnomon_cli

        with patch("gnomon.cli.gnomon_cli.local.main") as local_main, patch(
            "gnomon.cli.gnomon_cli._maybe_offer_retention"
        ):
            gnomon_cli.main(["--local", "--backfill", "claude"])

        argv = local_main.call_args.kwargs["argv"]
        self.assertIn("claude", argv)
        self.assertNotIn("--backfill", argv)

    def test_dry_run_without_url_exits_before_local_analysis(self):
        from gnomon.cli import gnomon_cli

        with patch("gnomon.cli.gnomon_cli.resolve_dashboard_url", return_value=None), patch(
            "gnomon.cli.gnomon_cli.local.main"
        ) as local_main, contextlib.redirect_stderr(io.StringIO()) as stderr:
            with self.assertRaises(SystemExit) as raised:
                gnomon_cli.main(["--dry-run", "claude"])

        self.assertEqual(raised.exception.code, 1)
        local_main.assert_not_called()
        self.assertIn("dashboard URL required", stderr.getvalue())

    def test_upload_retention_offer_is_scoped_to_the_current_window(self):
        _, offer = self._upload_kwargs(["--dashboard-url=https://dashboard.example", "claude"])

        window = offer.call_args.kwargs["default_window"]
        self.assertEqual(len(window), 2)
        self.assertLess(window[0], window[1])

    def test_local_mode_offers_retention_for_the_local_period(self):
        from gnomon.cli import gnomon_cli
        from gnomon.cli.period import resolve_period

        with patch("gnomon.cli.gnomon_cli.local.main") as local_main, patch(
            "gnomon.cli.gnomon_cli._maybe_offer_retention"
        ) as offer:
            gnomon_cli.main(["--local", "claude"])

        period = resolve_period(local_main.call_args.kwargs["argv"])
        self.assertEqual(offer.call_args.kwargs["default_window"], (period.since, period.until))

    def _stdout_before_slow_work(self, argv):
        """Run main() and return (stdout seen when the first slow step starts, full stdout)."""
        from gnomon.cli import gnomon_cli

        output = io.StringIO()
        seen = []
        with patch("gnomon.cli.gnomon_cli._maybe_offer_retention",
                   side_effect=lambda *a, **k: seen.append(output.getvalue())), patch(
            "gnomon.cli.gnomon_cli._main_web"
        ), patch("gnomon.cli.gnomon_cli.local.main"), contextlib.redirect_stdout(output):
            gnomon_cli.main(argv)
        return (seen[0] if seen else None), output.getvalue()

    def test_upload_run_announces_version_and_dashboard_host_before_any_work(self):
        from gnomon.cli import gnomon_cli

        before, _ = self._stdout_before_slow_work(
            ["--dashboard-url=https://dashboard.example/some/path", "claude"])
        self.assertEqual(
            before,
            f"  gnomon {gnomon_cli._cli_version()} -- uploading to dashboard.example\n")

    def test_local_run_announces_version_and_local_analysis_before_any_work(self):
        from gnomon.cli import gnomon_cli

        before, _ = self._stdout_before_slow_work(["--local", "claude"])
        self.assertEqual(
            before,
            f"  gnomon {gnomon_cli._cli_version()} -- analyzing your AI sessions locally\n")

    def test_quiet_run_prints_no_startup_line(self):
        for argv in (["--dashboard-url=https://dashboard.example", "--quiet"],
                     ["--local", "--quiet"]):
            with self.subTest(argv=argv):
                _, out = self._stdout_before_slow_work(argv)
                self.assertNotIn("gnomon ", out)

    def test_help_prints_no_startup_line(self):
        from gnomon.cli import gnomon_cli

        output = io.StringIO()
        with contextlib.redirect_stdout(output), self.assertRaises(SystemExit):
            gnomon_cli.main(["--help"])
        self.assertTrue(output.getvalue().startswith("Usage:"))

    def test_cli_version_reads_the_installed_distribution(self):
        from gnomon.cli import gnomon_cli

        with patch("gnomon.cli.gnomon_cli.importlib_metadata.version", return_value="9.9.9"):
            self.assertEqual(gnomon_cli._cli_version(), "9.9.9")
        with patch("gnomon.cli.gnomon_cli.importlib_metadata.version",
                   side_effect=gnomon_cli.importlib_metadata.PackageNotFoundError):
            self.assertEqual(gnomon_cli._cli_version(), "dev")


class TestGnomonCliTeamToken(unittest.TestCase):
    """--team-token/--name/--email (or GNOMON_TEAM_TOKEN/_NAME/_EMAIL)."""

    URL = "--dashboard-url=https://dashboard.example"
    CRED_ENV = ("GNOMON_TEAM_TOKEN", "GNOMON_NAME", "GNOMON_EMAIL")

    def _run(self, argv, env=None):
        from gnomon.cli import gnomon_cli

        clean = {k: v for k, v in os.environ.items() if k not in self.CRED_ENV}
        clean.update(env or {})
        with patch.dict(os.environ, clean, clear=True), patch(
            "gnomon.cli.gnomon_cli._maybe_offer_retention"
        ), patch("gnomon.cli.gnomon_cli._main_web") as main_web, patch(
            "gnomon.cli.gnomon_cli._main_console"
        ) as main_console:
            gnomon_cli.main(argv)
        return main_web, main_console

    def test_full_credentials_upload_without_a_browser(self):
        main_web, main_console = self._run(
            [self.URL, "--team-token=T0K", "--name=Ada", "--email=ada@example.com", "claude"]
        )
        main_web.assert_not_called()
        kwargs = main_console.call_args.kwargs
        self.assertEqual(
            kwargs["credentials"],
            {"team_token": "T0K", "name": "Ada", "email": "ada@example.com"},
        )
        self.assertEqual(kwargs["paxel_forward"], ["claude"])

    def test_separate_values_are_consumed_and_never_forwarded_to_paxel(self):
        _, main_console = self._run(
            [self.URL, "--team-token", "T0K", "--name", "Ada", "--email", "ada@example.com", "claude"]
        )
        kwargs = main_console.call_args.kwargs
        self.assertEqual(kwargs["credentials"]["team_token"], "T0K")
        self.assertEqual(kwargs["paxel_forward"], ["claude"])

    def test_environment_supplies_the_credentials(self):
        env = {"GNOMON_TEAM_TOKEN": "ENV", "GNOMON_NAME": "Ada", "GNOMON_EMAIL": "ada@example.com"}
        main_web, main_console = self._run([self.URL, "claude"], env)
        main_web.assert_not_called()
        self.assertEqual(main_console.call_args.kwargs["credentials"]["team_token"], "ENV")

    def test_flag_beats_environment(self):
        env = {"GNOMON_TEAM_TOKEN": "ENV", "GNOMON_NAME": "Ada", "GNOMON_EMAIL": "ada@example.com"}
        _, main_console = self._run([self.URL, "--team-token=FLAG", "claude"], env)
        self.assertEqual(main_console.call_args.kwargs["credentials"]["team_token"], "FLAG")

    def test_token_alone_keeps_the_browser_sign_in_with_the_token_prefilled(self):
        main_web, main_console = self._run([self.URL, "--team-token=T0K", "claude"])
        main_console.assert_not_called()
        self.assertEqual(
            main_web.call_args.kwargs["credentials"],
            {"team_token": "T0K", "name": "", "email": ""},
        )
        self.assertEqual(main_web.call_args.kwargs["paxel_forward"], ["claude"])

    def test_without_a_token_the_sign_in_is_unchanged(self):
        main_web, _ = self._run([self.URL, "claude"])
        self.assertIsNone(main_web.call_args.kwargs["credentials"])

    def test_local_mode_drops_the_credential_options(self):
        from gnomon.cli import gnomon_cli

        with patch("gnomon.cli.gnomon_cli.local.main") as local_main, patch(
            "gnomon.cli.gnomon_cli._maybe_offer_retention"
        ):
            gnomon_cli.main(["--local", "--team-token", "T0K", "--name=Ada", "claude"])
        self.assertEqual(local_main.call_args.kwargs["argv"], ["claude", "--summary"])

    def test_help_lists_the_credential_options(self):
        from gnomon.cli import gnomon_cli

        output = io.StringIO()
        with contextlib.redirect_stdout(output), self.assertRaises(SystemExit):
            gnomon_cli.main(["--help"])
        for text in ("--team-token=TOKEN", "--name=NAME", "--email=EMAIL",
                     "GNOMON_TEAM_TOKEN", "GNOMON_NAME", "GNOMON_EMAIL"):
            with self.subTest(text=text):
                self.assertIn(text, output.getvalue())



class TestGnomonReleaseCheck(unittest.TestCase):
    STALE = {"status": "mismatch", "current": "0.5.0", "latest": "0.6.0", "reason": None}
    CURRENT = {"status": "current", "current": "0.6.0", "latest": "0.6.0", "reason": None}
    UNKNOWN = {"status": "unknown", "current": "0.6.0", "latest": None, "reason": "offline"}

    def _run(self, argv, release, *, installed=True):
        from gnomon.cli import gnomon_cli

        stdout = io.StringIO()
        with patch("gnomon.cli.freshness.running_installed_release", return_value=installed), \
                patch("gnomon.cli.freshness.check_latest_pypi_release", return_value=release) as check, \
                patch("gnomon.cli.gnomon_cli._maybe_offer_retention"), \
                patch("gnomon.cli.gnomon_cli._main_web") as main_web, \
                patch("gnomon.cli.gnomon_cli.local.main") as local_main, \
                contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(io.StringIO()):
            code = None
            try:
                gnomon_cli.main(argv)
            except SystemExit as exc:
                code = exc.code
        return code, stdout.getvalue(), check, main_web, local_main

    def test_stale_release_aborts_upload_with_refresh_command(self):
        code, out, _, main_web, local_main = self._run(
            ["--dashboard-url=https://dashboard.example", "claude"], self.STALE)

        self.assertEqual(code, 1)
        self.assertIn("! gnomon is not running the published release", out)
        self.assertIn("Installed:        0.5.0", out)
        self.assertIn("Published latest: 0.6.0", out)
        self.assertIn("\n      uvx --refresh gnomon-cli\n", out)
        self.assertIn("\n  Override:\n      uvx gnomon-cli --allow-stale-cli ...\n", out)
        self.assertIn("Aborted before auth/upload.", out)
        main_web.assert_not_called()
        local_main.assert_not_called()

    def test_local_run_makes_no_release_lookup(self):
        # --local promises no network calls, so it never checks the release.
        code, out, check, _, local_main = self._run(["--local", "claude"], self.STALE)

        self.assertIsNone(code)
        check.assert_not_called()
        self.assertNotIn("published release", out)
        local_main.assert_called_once()

    def test_static_dry_run_plan_makes_no_release_lookup(self):
        code, _, check, main_web, _ = self._run(
            ["--dashboard-url=https://dashboard.example", "--dry-run", "--force"], self.STALE)

        self.assertEqual(code, 0)
        check.assert_not_called()
        main_web.assert_not_called()

    def test_allow_stale_cli_warns_and_continues(self):
        code, out, _, main_web, _ = self._run(
            ["--dashboard-url=https://dashboard.example", "--allow-stale-cli", "claude"], self.STALE)

        self.assertIsNone(code)
        self.assertIn("Continuing because --allow-stale-cli was provided.", out)
        self.assertEqual(main_web.call_args.kwargs["paxel_forward"], ["claude"])

    def test_current_or_unknown_release_runs_without_warning(self):
        for release in (self.CURRENT, self.UNKNOWN):
            with self.subTest(status=release["status"]):
                code, out, _, main_web, _ = self._run(
                    ["--dashboard-url=https://dashboard.example", "claude"], release)
                self.assertIsNone(code)
                self.assertNotIn("published release", out)
                main_web.assert_called_once()

    def test_checkout_run_skips_the_check(self):
        code, out, check, main_web, _ = self._run(
            ["--dashboard-url=https://dashboard.example", "claude"], self.STALE, installed=False)

        self.assertIsNone(code)
        check.assert_not_called()
        main_web.assert_called_once()

    def test_help_skips_the_check(self):
        code, _, check, _, _ = self._run(["--help"], self.STALE)

        self.assertEqual(code, 0)
        check.assert_not_called()

    def test_help_documents_the_override(self):
        _, out, _, _, _ = self._run(["--help"], self.STALE)

        self.assertIn("--allow-stale-cli", out)


class TestLatestPypiRelease(unittest.TestCase):
    """gnomon compares against PyPI, what `uvx gnomon-cli` installs.

    The release workflow creates the GitHub Release before it publishes to PyPI,
    so between the two, GitHub's latest is a version `uvx --refresh` cannot get.
    """

    def _lookup(self, installed, payload):
        import importlib.metadata
        from unittest.mock import MagicMock
        from gnomon.cli import freshness

        response = MagicMock()
        response.__enter__.return_value.read.return_value = payload
        with patch.object(importlib.metadata, "version", return_value=installed), \
                patch("gnomon.cli.freshness.urllib.request.urlopen", return_value=response) as urlopen:
            return freshness.check_latest_pypi_release(), urlopen

    def test_queries_pypi_and_compares_its_version(self):
        result, urlopen = self._lookup("0.5.0", b'{"info": {"version": "0.6.0"}}')

        self.assertEqual(urlopen.call_args.args[0], "https://pypi.org/pypi/gnomon-cli/json")
        self.assertEqual(result["status"], "mismatch")
        self.assertEqual((result["current"], result["latest"]), ("0.5.0", "0.6.0"))

        result, _ = self._lookup("0.6.0", b'{"info": {"version": "0.6.0"}}')
        self.assertEqual(result["status"], "current")

    def test_unreadable_or_non_stable_version_is_unknown(self):
        for payload in (b"not json", b'{"info": {}}', b'{"info": {"version": "0.7.0rc1"}}'):
            with self.subTest(payload=payload):
                result, _ = self._lookup("0.5.0", payload)
                self.assertEqual(result["status"], "unknown")


class TestRunningInstalledRelease(unittest.TestCase):
    def _distribution(self, direct_url, path="/site-packages/gnomon_cli-0.6.0.dist-info"):
        from unittest.mock import MagicMock

        dist = MagicMock()
        dist._path = path
        dist.read_text.return_value = direct_url
        return dist

    def test_classifies_install_sources(self):
        import importlib.metadata
        from gnomon.cli import freshness

        cases = (
            ("pypi wheel (no direct_url.json)", None, True),
            ("git tag", '{"url": "https://github.com/xmartlabs/gnomon", "vcs_info": {"vcs": "git"}}', True),
            ("editable checkout", '{"url": "file:///src/gnomon", "dir_info": {"editable": true}}', False),
            ("local directory", '{"url": "file:///src/gnomon", "dir_info": {}}', False),
        )
        egg_info = self._distribution(None, path="/src/gnomon/gnomon_cli.egg-info")
        with self.subTest("egg-info left in a checkout by a build"), patch.object(
            importlib.metadata, "distribution", return_value=egg_info
        ):
            self.assertFalse(freshness.running_installed_release())
        for label, direct_url, expected in cases:
            with self.subTest(label), patch.object(
                importlib.metadata, "distribution", return_value=self._distribution(direct_url)
            ):
                self.assertIs(freshness.running_installed_release(), expected)

    def test_not_installed_is_not_a_release(self):
        import importlib.metadata
        from gnomon.cli import freshness

        with patch.object(importlib.metadata, "distribution",
                          side_effect=importlib.metadata.PackageNotFoundError("gnomon-cli")):
            self.assertFalse(freshness.running_installed_release())


if __name__ == "__main__":
    unittest.main()
