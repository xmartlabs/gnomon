import os
import contextlib
import datetime
import io
import shutil
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

import gnomon.cli.insights as _insights
from tests._retention import isolate_retention_preflight as setUpModule  # noqa: F401
from gnomon.cli import upload_pipeline as _upload_pipeline
import gnomon.upload.mirdash as _mirdash
from gnomon.upload.mirdash import (
    _format_summary, _run_paxel, _absolutize_dir_flags,
    _upload_window, _upload_window_web,
)
from gnomon.upload.mirdash import month_windows


def _full_summary():
    return {
        "context": {
            "date_range": ["2026-01-01", "2026-06-01"],
            "sources": ["claude", "codex"],
            "total_sessions": 42,
        },
        "planning_ratio_explore_to_doing": 0.62,
        "errors": {
            "error_recovery_ratio": 0.87,
            "error_rate_per_100_tools": 3.5,
        },
        "iteration_depth": {
            "mean": 4.2,
            "median": 3.0,
            "p90": 11,
            "max": 28,
            "files_over_15x": 2,
        },
        "churn": {
            "git_churn_total": 1840,
            "tool_churn_edit_write": 950,
        },
        "orchestration": {
            "fanout_median": 3.5,
            "delegate_actions": 120,
        },
        "compounding_writes": 17,
        "ecosystem": {
            "skills_distinct": 39,
            "skills_total": 8000,
            "mcp_servers_distinct": 12,
        },
    }


class TestFormatSummaryQuiet(unittest.TestCase):
    def test_quiet_returns_empty_string(self):
        result = _format_summary(_full_summary(), quiet=True)
        self.assertEqual(result, "")

    def test_quiet_false_is_default(self):
        # Calling without quiet should return a non-empty string
        result = _format_summary(_full_summary())
        self.assertNotEqual(result, "")


class TestFormatSummaryContent(unittest.TestCase):
    def setUp(self):
        self.out = _format_summary(_full_summary())

    def test_session_count_present(self):
        self.assertIn("42", self.out)

    def test_date_range_present(self):
        self.assertIn("2026-01-01", self.out)
        self.assertIn("2026-06-01", self.out)

    def test_planning_ratio_as_percent(self):
        # 0.62 → 62%
        self.assertIn("62%", self.out)

    def test_error_recovery_as_percent(self):
        # 0.87 → 87%
        self.assertIn("87%", self.out)

    def test_error_rate_labeled(self):
        self.assertIn("3.5 errors / 100 tools", self.out)

    def test_iteration_depth_mean_and_p90(self):
        self.assertIn("4.2", self.out)
        self.assertIn("p90 11", self.out)

    def test_churn_git(self):
        self.assertIn("1840", self.out)
        self.assertIn("(git)", self.out)

    def test_orchestration_fanout_and_delegate(self):
        self.assertIn("3.5", self.out)
        self.assertIn("120", self.out)

    def test_compounding_writes(self):
        self.assertIn("17", self.out)

    def test_ecosystem_skills_and_mcp(self):
        self.assertIn("39", self.out)
        self.assertIn("12", self.out)

    def test_only_two_percent_signs(self):
        # Exactly the two real ratios render as %; everything else stays labeled
        pct_count = self.out.count("%")
        self.assertEqual(pct_count, 2, f"Expected 2 '%%' occurrences, got {pct_count}:\n{self.out}")


class TestFormatSummaryDefensive(unittest.TestCase):
    def test_empty_dict_does_not_crash(self):
        result = _format_summary({})
        self.assertIsInstance(result, str)

    def test_missing_context_keys(self):
        result = _format_summary({"context": {}})
        self.assertIsInstance(result, str)

    def test_missing_errors_block(self):
        s = _full_summary()
        del s["errors"]
        result = _format_summary(s)
        self.assertNotIn("recovery", result.lower())

    def test_missing_iteration_depth(self):
        s = _full_summary()
        del s["iteration_depth"]
        result = _format_summary(s)
        self.assertNotIn("edits/file", result)

    def test_missing_orchestration(self):
        s = _full_summary()
        del s["orchestration"]
        result = _format_summary(s)
        self.assertNotIn("fanout", result)

    def test_none_values_in_errors(self):
        # Both ratio fields set to None: only error block lines should be suppressed
        s = _full_summary()
        s["errors"] = {"error_recovery_ratio": None, "error_rate_per_100_tools": None}
        result = _format_summary(s)
        self.assertIsInstance(result, str)
        self.assertNotIn("Error recovery", result)
        self.assertNotIn("errors / 100 tools", result)

    def test_partial_ecosystem(self):
        s = _full_summary()
        s["ecosystem"] = {"skills_distinct": 5}
        result = _format_summary(s)
        self.assertIn("5 skills", result)
        self.assertNotIn("MCP", result)


class TestPaxelArtifacts(unittest.TestCase):
    def _write_fake_paxel(self, root):
        path = os.path.join(root, "paxel.py")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(
                "import json, os\n"
                "for name in ('stats.json', 'report.md', 'narrative_input.md', 'profile.html'):\n"
                "    with open(name, 'w', encoding='utf-8') as out:\n"
                "        out.write(name)\n"
                "with open('summary.json', 'w', encoding='utf-8') as out:\n"
                "    json.dump({'context': {'total_sessions': 1}, 'artifact_dir': os.getcwd()}, out)\n"
            )
        return path

    def test_default_preserves_artifact_directory_without_printing_path(self):
        with tempfile.TemporaryDirectory() as src_dir:
            paxel_src = self._write_fake_paxel(src_dir)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                summary = _run_paxel(
                    paxel_src, ["--summary", "--no-open"], verbose=False
                )

        artifact_dir = summary["artifact_dir"]
        self.addCleanup(lambda: os.path.isdir(artifact_dir) and shutil.rmtree(artifact_dir))
        self.assertTrue(os.path.isdir(artifact_dir))
        self.assertTrue(os.path.isfile(os.path.join(artifact_dir, "summary.json")))
        self.assertTrue(os.path.isfile(os.path.join(artifact_dir, "narrative_input.md")))
        self.assertNotIn("Artifacts kept at:", buf.getvalue())

    def test_quiet_suppresses_default_artifact_path(self):
        with tempfile.TemporaryDirectory() as src_dir:
            paxel_src = self._write_fake_paxel(src_dir)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                summary = _run_paxel(
                    paxel_src, ["--summary", "--no-open"], verbose=False, quiet=True
                )

        artifact_dir = summary["artifact_dir"]
        self.addCleanup(lambda: os.path.isdir(artifact_dir) and shutil.rmtree(artifact_dir))
        self.assertEqual(buf.getvalue(), "")

    def test_output_dir_copies_files_and_prints_destination(self):
        with tempfile.TemporaryDirectory() as src_dir:
            cwd = tempfile.mkdtemp()
            self.addCleanup(lambda: os.path.isdir(cwd) and shutil.rmtree(cwd))
            paxel_src = self._write_fake_paxel(src_dir)
            prev_cwd = os.getcwd()
            os.chdir(cwd)
            try:
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    summary = _run_paxel(
                        paxel_src, ["--summary", "--no-open"], verbose=False, output_dir="./exports"
                    )
            finally:
                os.chdir(prev_cwd)

        artifact_dir = summary["artifact_dir"]
        export_dir = os.path.join(cwd, "exports")
        self.addCleanup(lambda: os.path.isdir(artifact_dir) and shutil.rmtree(artifact_dir))
        self.assertTrue(os.path.isdir(export_dir))
        self.assertTrue(os.path.isfile(os.path.join(export_dir, "summary.json")))
        self.assertTrue(os.path.isfile(os.path.join(export_dir, "narrative_input.md")))
        self.assertIn(f"Artifacts copied to: {os.path.realpath(export_dir)}", buf.getvalue())

    def test_output_dir_overwrites_existing_files(self):
        with tempfile.TemporaryDirectory() as src_dir:
            dest = tempfile.mkdtemp()
            self.addCleanup(lambda: os.path.isdir(dest) and shutil.rmtree(dest))
            paxel_src = self._write_fake_paxel(src_dir)
            summary_path = os.path.join(dest, "summary.json")
            with open(summary_path, "w", encoding="utf-8") as fh:
                fh.write("old")
            summary = _run_paxel(
                paxel_src, ["--summary", "--no-open"], verbose=False, output_dir=dest, quiet=True
            )

        artifact_dir = summary["artifact_dir"]
        self.addCleanup(lambda: os.path.isdir(artifact_dir) and shutil.rmtree(artifact_dir))
        with open(summary_path, encoding="utf-8") as fh:
            self.assertIn("artifact_dir", fh.read())


class TestOutputDirArgParsing(unittest.TestCase):
    def test_output_dir_is_consumed_by_wrapper_not_forwarded_to_paxel(self):
        with (
            patch.object(_insights, "_check_latest_cli_release", return_value={"status": "current"}),
            # main() offers the retention config once it clears the freshness gate;
            # stub it so no test prompts on stdin or writes ~/.claude/settings.json.
            patch.object(_upload_pipeline, "offer_retention_config"),
            patch.object(_insights, "_main_web") as mock_main_web,
            patch.object(
                _insights.sys,
                "argv",
                ["xl-ai-insights", "--output-dir=.", "claude", "--no-open"],
            ),
        ):
            _insights.main()

        args = mock_main_web.call_args[0]
        paxel_forward = args[4]
        output_dir = args[8]
        self.assertNotIn("--output-dir=.", paxel_forward)
        self.assertIn("claude", paxel_forward)
        self.assertEqual(output_dir, ".")


class TestDashboardUrlArgParsing(unittest.TestCase):
    """Every URL form the shared resolver reads is consumed, never forwarded."""

    def _upload_call(self, argv):
        with (
            patch.object(_insights, "_check_latest_cli_release", return_value={"status": "current"}),
            patch.object(_upload_pipeline, "offer_retention_config"),
            patch.object(_insights, "_main_web") as mock_main_web,
        ):
            _insights.main(argv)
        args = mock_main_web.call_args[0]
        return args[1], args[4]

    def test_url_options_are_consumed_by_wrapper_not_forwarded_to_paxel(self):
        cases = (
            ["--dashboard-url=https://x.example", "claude"],
            ["--dashboard-url", "https://x.example", "claude"],
        )
        for argv in cases:
            with self.subTest(argv=argv):
                base, paxel_forward = self._upload_call(argv)
                self.assertEqual(base, "https://x.example")
                self.assertEqual(paxel_forward, ["claude"])

    def test_bare_url_option_does_not_swallow_a_following_flag(self):
        _, paxel_forward = self._upload_call(["claude", "--mirdash-base", "--include-low-volume"])
        self.assertEqual(paxel_forward, ["claude", "--include-low-volume"])

    def test_removed_mirdash_base_stops_before_any_upload(self):
        with (
            patch.object(_insights, "_check_latest_cli_release") as mock_check,
            patch.object(_upload_pipeline, "offer_retention_config"),
            patch.object(_insights, "_main_web") as mock_main_web,
            patch.object(_insights, "_main_console") as mock_main_console,
        ):
            with self.assertRaises(SystemExit) as raised:
                _insights.main(["--mirdash-base=https://self-hosted.example", "claude"])

        self.assertEqual(
            str(raised.exception.code),
            "--mirdash-base is no longer supported; use --dashboard-url instead.",
        )
        mock_check.assert_not_called()
        mock_main_web.assert_not_called()
        mock_main_console.assert_not_called()

    def test_local_mode_drops_url_options(self):
        with (
            patch.object(_upload_pipeline, "offer_retention_config"),
            patch("gnomon.cli.local.main") as local_main,
        ):
            _insights.main(["--local", "--dashboard-url", "https://x.example", "claude"])
        self.assertEqual(local_main.call_args.kwargs["argv"], ["claude", "--summary"])


class TestOutputDirPropagation(unittest.TestCase):
    def _summary(self, sessions=1):
        return {
            "context": {
                "date_range": ["2026-01-01", "2026-02-01"],
                "total_sessions": sessions,
            }
        }

    def _run_console(self, *, mode, token_count, run_paxel_side_effect, uploaded=None):
        """Drive _main_console directly; the per-window loop now runs through
        _mirdash._upload_window → _mirdash._run_paxel, so patch the mirdash names."""
        if uploaded is None:
            uploaded = []
        with (
            patch.object(_upload_pipeline, "_capture_cli_token",
                         return_value=(["tok"] * max(token_count, 1), uploaded)),
            patch.object(_upload_pipeline, "webbrowser") as mock_wb,
            patch.object(_insights.os.path, "isfile", return_value=True),
            patch.object(_mirdash, "_run_paxel", side_effect=run_paxel_side_effect) as mock_run,
            patch.object(_mirdash, "_upload_summary", return_value="/r/1"),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            mock_wb.open.return_value = True
            try:
                _insights._main_console(
                    [], "https://mirdash.example", mode, token_count, [], True, True, False,
                    output_dir="./exports",
                )
            except SystemExit:
                pass
        return mock_run

    def test_force_passes_output_dir_to_run_paxel(self):
        """force mode: every window's _run_paxel call gets output_dir."""
        mock_run = self._run_console(
            mode="force", token_count=12,
            run_paxel_side_effect=[self._summary() for _ in range(12)],
        )
        self.assertEqual(mock_run.call_count, 12)
        self.assertTrue(all(c.kwargs["output_dir"] == "./exports" for c in mock_run.call_args_list))

    def test_auto_multi_window_passes_output_dir_to_all_run_paxel_calls(self):
        """auto mode with empty server-state sweeps 12 windows; each call carries output_dir."""
        mock_run = self._run_console(
            mode="auto", token_count=12,
            run_paxel_side_effect=[self._summary() for _ in range(12)],
            uploaded=[],
        )
        self.assertEqual(mock_run.call_count, 12)
        self.assertTrue(all(c.kwargs["output_dir"] == "./exports" for c in mock_run.call_args_list))

    def test_batch_upload_window_passes_output_dir_to_run_paxel(self):
        with (
            patch.object(_mirdash, "_run_paxel", return_value=self._summary()) as mock_run,
            patch.object(_mirdash, "_upload_summary", return_value="/r/1"),
        ):
            _upload_window(
                "https://mirdash.example", "tok", __file__, [], "2026-01-01", "2026-02-01",
                "2026-01", False, True, output_dir="./exports",
            )
        self.assertEqual(mock_run.call_args.kwargs["output_dir"], "./exports")

    def test_web_upload_window_passes_output_dir_to_run_paxel(self):
        server = MagicMock()
        with (
            patch.object(_mirdash, "_run_paxel", return_value=self._summary()) as mock_run,
            patch.object(_mirdash, "_upload_summary", return_value="/r/1"),
        ):
            _upload_window_web(
                "https://mirdash.example", "tok", __file__, [], "2026-01-01", "2026-02-01",
                "2026-01", False, server, 0, 1, output_dir="./exports",
            )
        self.assertEqual(mock_run.call_args.kwargs["output_dir"], "./exports")


class TestConsoleFailureAndSummary(unittest.TestCase):
    """P1 + _format_summary restoration: the console loop must surface real
    failures (exit 1, not 'nothing to share') and print the build-profile block
    on a successful single-month run."""

    TODAY = datetime.date(2025, 7, 15)

    def _summary(self, sessions=1):
        return {
            "context": {
                "date_range": ["2025-07-01", "2025-08-01"],
                "total_sessions": sessions,
            },
            "planning_ratio_explore_to_doing": 0.62,
        }

    def _run_console(self, *, mode, token_count, run_paxel_side_effect,
                     upload_side_effect=None, uploaded=None, quiet=False):
        """Drive _main_console directly; return (stdout, exited, exit_code)."""
        if uploaded is None:
            uploaded = []
        buf = io.StringIO()
        mock_date = MagicMock()
        mock_date.today.return_value = self.TODAY
        upload_kwargs = {}
        if upload_side_effect is not None:
            upload_kwargs["side_effect"] = upload_side_effect
        else:
            upload_kwargs["return_value"] = "/r/1"
        with (
            patch.object(_upload_pipeline, "_capture_cli_token",
                         return_value=(["tok"] * max(token_count, 1), uploaded)),
            patch.object(_upload_pipeline, "webbrowser") as mock_wb,
            patch.object(_insights.os.path, "isfile", return_value=True),
            patch.object(_mirdash, "_run_paxel", side_effect=run_paxel_side_effect),
            patch.object(_mirdash, "_upload_summary", **upload_kwargs),
            patch("gnomon.cli.upload_pipeline.datetime") as mock_dt,
            contextlib.redirect_stdout(buf),
        ):
            mock_wb.open.return_value = True
            mock_dt.date = mock_date
            mock_dt.datetime = datetime.datetime
            mock_dt.timezone = datetime.timezone
            mock_dt.timedelta = datetime.timedelta
            try:
                _insights._main_console(
                    [], "https://mirdash.example", mode, token_count, [],
                    True, quiet, False,
                )
                exited, code = False, None
            except SystemExit as e:
                exited, code = True, e.code
        return buf.getvalue(), exited, code

    def test_single_month_paxel_failure_exits_1_not_nothing_to_share(self):
        """auto single-month run where paxel fails → exit 1, not 'nothing to share'."""
        uploaded = [{"monthKey": "2025-07", "uploadedAt": 9999999999999}]
        out, exited, code = self._run_console(
            mode="auto", token_count=12,
            run_paxel_side_effect=[None],  # paxel error for the single window
            uploaded=uploaded,
        )
        self.assertTrue(exited)
        self.assertEqual(code, 1)
        self.assertNotIn("nothing to share", out)
        self.assertIn("failed to upload", out)

    def test_single_month_upload_failure_exits_1(self):
        """auto single-month run where the upload POST fails → exit 1."""
        uploaded = [{"monthKey": "2025-07", "uploadedAt": 9999999999999}]
        out, exited, code = self._run_console(
            mode="auto", token_count=12,
            run_paxel_side_effect=[self._summary()],
            upload_side_effect=RuntimeError("boom"),
            uploaded=uploaded,
        )
        self.assertTrue(exited)
        self.assertEqual(code, 1)
        self.assertNotIn("nothing to share", out)

    def test_empty_month_still_nothing_to_share_exit_0(self):
        """A genuinely empty window (0 sessions) keeps the legitimate skip path."""
        uploaded = [{"monthKey": "2025-07", "uploadedAt": 9999999999999}]
        out, exited, code = self._run_console(
            mode="auto", token_count=12,
            run_paxel_side_effect=[self._summary(sessions=0)],
            uploaded=uploaded,
        )
        self.assertTrue(exited)
        self.assertEqual(code, 0)
        self.assertIn("nothing to share", out)

    def test_single_month_success_prints_build_profile(self):
        """auto single-month success → stdout includes the 'Your build profile' block."""
        uploaded = [{"monthKey": "2025-07", "uploadedAt": 9999999999999}]
        out, exited, code = self._run_console(
            mode="auto", token_count=12,
            run_paxel_side_effect=[self._summary()],
            uploaded=uploaded,
        )
        self.assertIn("Your build profile", out)
        self.assertIn("Report ready", out)
        self.assertFalse(exited)

    def test_archive_only_is_counted_as_guarded_not_uploaded(self):
        uploaded = [{"monthKey": "2025-07", "uploadedAt": 9999999999999}]
        out, exited, code = self._run_console(
            mode="auto",
            token_count=12,
            run_paxel_side_effect=[self._summary()],
            upload_side_effect=[{"outcome": "archived_only", "reportUrl": "/metrics"}],
            uploaded=uploaded,
        )

        self.assertIn("guarded 1", out)
        self.assertIn("uploaded 0/1 months", out)
        self.assertNotIn("uploaded 1/1 months", out)
        self.assertFalse(exited)
        self.assertIsNone(code)


class TestCliReleaseFreshness(unittest.TestCase):
    MISMATCH_OLDER = {"status": "mismatch", "current": "1.0.0", "latest": "1.1.0", "reason": None}
    MISMATCH_NEWER = {"status": "mismatch", "current": "0.4.0", "latest": "0.2.0", "reason": None}
    CURRENT = {"status": "current", "current": "1.1.0", "latest": "1.1.0", "reason": None}
    UNKNOWN = {"status": "unknown", "current": None, "latest": None, "reason": "offline"}

    def test_confirmed_stale_network_flow_aborts_with_refresh_command(self):
        stdout = io.StringIO()
        with (
            patch.object(_insights, "_check_latest_cli_release", return_value=self.MISMATCH_OLDER),
            patch.object(_insights, "_main_web") as mock_main_web,
            patch.object(_insights.sys, "argv", ["xl-ai-insights"]),
            contextlib.redirect_stdout(stdout),
            self.assertRaises(SystemExit) as exc,
        ):
            _insights.main()

        self.assertEqual(exc.exception.code, 1)
        self.assertIn("uvx --refresh --from gnomon-cli xl-ai-insights", stdout.getvalue())
        mock_main_web.assert_not_called()


    def test_confirmed_newer_than_published_release_aborts_with_refresh_command(self):
        stdout = io.StringIO()
        with (
            patch.object(_insights, "_check_latest_cli_release", return_value=self.MISMATCH_NEWER),
            patch.object(_insights, "_main_web") as mock_main_web,
            patch.object(_insights.sys, "argv", ["xl-ai-insights"]),
            contextlib.redirect_stdout(stdout),
            self.assertRaises(SystemExit) as exc,
        ):
            _insights.main()

        output = stdout.getvalue()
        self.assertEqual(exc.exception.code, 1)
        self.assertTrue(output.startswith("\n  ! xl-ai-insights is not running the published release\n\n"))
        self.assertIn("not running the published release", output)
        self.assertIn("Installed:        0.4.0", output)
        self.assertIn("Published latest: 0.2.0", output)
        self.assertIn("Use the latest stable release before uploading metrics.", output)
        self.assertIn("\n      uvx --refresh --from gnomon-cli xl-ai-insights\n", output)
        self.assertIn("\n  Run latest version:\n", output)
        self.assertIn("\n  Override:\n      xl-ai-insights --allow-stale-cli ...\n", output)
        mock_main_web.assert_not_called()

    def test_allow_stale_cli_warns_and_continues_without_forwarding_wrapper_flag(self):
        stdout = io.StringIO()
        with (
            patch.object(_insights, "_check_latest_cli_release", return_value=self.MISMATCH_OLDER),
            patch.object(_upload_pipeline, "offer_retention_config"),  # never prompt/write in tests
            patch.object(_insights, "_main_web") as mock_main_web,
            patch.object(_insights.sys, "argv", ["xl-ai-insights", "--allow-stale-cli", "claude"]),
            contextlib.redirect_stdout(stdout),
        ):
            _insights.main()

        self.assertIn("uvx --refresh --from gnomon-cli xl-ai-insights", stdout.getvalue())
        paxel_forward = mock_main_web.call_args.args[4]
        self.assertEqual(paxel_forward, ["claude"])

    def test_current_release_continues_without_warning(self):
        stdout = io.StringIO()
        with (
            patch.object(_insights, "_check_latest_cli_release", return_value=self.CURRENT),
            patch.object(_upload_pipeline, "offer_retention_config"),  # never prompt/write in tests
            patch.object(_insights, "_main_web") as mock_main_web,
            patch.object(_insights.sys, "argv", ["xl-ai-insights", "codex"]),
            contextlib.redirect_stdout(stdout),
        ):
            _insights.main()

        mock_main_web.assert_called_once()
        self.assertNotIn("stale", stdout.getvalue().lower())

    def test_unknown_release_check_continues_without_warning(self):
        stdout = io.StringIO()
        with (
            patch.object(_insights, "_check_latest_cli_release", return_value=self.UNKNOWN),
            patch.object(_upload_pipeline, "offer_retention_config"),  # never prompt/write in tests
            patch.object(_insights, "_main_web") as mock_main_web,
            patch.object(_insights.sys, "argv", ["xl-ai-insights", "gemini"]),
            contextlib.redirect_stdout(stdout),
        ):
            _insights.main()

        mock_main_web.assert_called_once()
        self.assertNotIn("uvx --refresh", stdout.getvalue())

    def test_custom_dashboard_url_skips_public_release_check(self):
        with (
            patch.object(_insights, "_check_latest_cli_release") as mock_check,
            patch.object(_upload_pipeline, "offer_retention_config"),  # never prompt/write in tests
            patch.object(_insights, "_main_web") as mock_main_web,
            patch.object(
                _insights.sys,
                "argv",
                ["xl-ai-insights", "--dashboard-url=https://mirdash.internal.example", "claude"],
            ),
        ):
            _insights.main()

        mock_check.assert_not_called()
        self.assertEqual(mock_main_web.call_args.args[1], "https://mirdash.internal.example")

    def test_help_bypasses_freshness_check(self):
        stdout = io.StringIO()
        with (
            patch.object(_insights, "_check_latest_cli_release") as mock_check,
            patch.object(_insights.sys, "argv", ["xl-ai-insights", "--help", "--allow-stale-cli"]),
            contextlib.redirect_stdout(stdout),
            self.assertRaises(SystemExit) as exc,
        ):
            _insights.main()

        self.assertEqual(exc.exception.code, 0)
        self.assertIn("Usage:", stdout.getvalue())
        mock_check.assert_not_called()

    def test_local_bypasses_freshness_check_and_strips_wrapper_flag(self):
        with (
            patch.object(_insights, "_check_latest_cli_release") as mock_check,
            # never prompt/write in tests: --local offers the retention config too, and
            # the offer's only guard is a real tty, which `unittest discover` preserves
            patch.object(_upload_pipeline, "offer_retention_config"),
            patch("gnomon.cli.local.main") as mock_local_main,
            patch.object(_insights.sys, "argv", ["xl-ai-insights", "--local", "--allow-stale-cli", "claude"]),
        ):
            _insights.main()

        mock_check.assert_not_called()
        self.assertNotIn("--allow-stale-cli", mock_local_main.call_args.kwargs["argv"])
        self.assertIn("claude", mock_local_main.call_args.kwargs["argv"])

    def test_force_dry_run_bypasses_freshness_check_before_no_network_plan(self):
        stdout = io.StringIO()
        with (
            patch.object(_insights, "_check_latest_cli_release") as mock_check,
            patch.object(_insights.sys, "argv", ["xl-ai-insights", "--dry-run", "--force"]),
            contextlib.redirect_stdout(stdout),
            self.assertRaises(SystemExit) as exc,
        ):
            _insights.main()

        self.assertEqual(exc.exception.code, 0)
        self.assertIn("Dry run -- no uploads", stdout.getvalue())
        mock_check.assert_not_called()

    def test_check_latest_cli_release_reports_mismatch_for_plain_numeric_versions(self):
        response = MagicMock()
        response.__enter__.return_value.read.return_value = b'{"tag_name":"v1.2.0"}'
        with (
            patch.object(_insights.importlib.metadata, "version", return_value="1.1.9"),
            patch.object(_insights.urllib.request, "urlopen", return_value=response) as mock_urlopen,
        ):
            result = _insights._check_latest_cli_release()

        self.assertEqual(result["status"], "mismatch")
        self.assertEqual(result["current"], "1.1.9")
        self.assertEqual(result["latest"], "1.2.0")
        self.assertEqual(
            mock_urlopen.call_args.args[0],
            "https://api.github.com/repos/xmartlabs/gnomon/releases/latest",
        )

        newer_response = MagicMock()
        newer_response.__enter__.return_value.read.return_value = b'{"tag_name":"0.2.0"}'
        with (
            patch.object(_insights.importlib.metadata, "version", return_value="0.4.0"),
            patch.object(_insights.urllib.request, "urlopen", return_value=newer_response),
        ):
            newer_result = _insights._check_latest_cli_release()

        self.assertEqual(newer_result["status"], "mismatch")
        self.assertEqual(newer_result["current"], "0.4.0")
        self.assertEqual(newer_result["latest"], "0.2.0")

        equal_response = MagicMock()
        equal_response.__enter__.return_value.read.return_value = b'{"tag_name":"v0.2.0"}'
        with (
            patch.object(_insights.importlib.metadata, "version", return_value="0.2.0"),
            patch.object(_insights.urllib.request, "urlopen", return_value=equal_response),
        ):
            equal_result = _insights._check_latest_cli_release()

        self.assertEqual(equal_result["status"], "current")
        self.assertEqual(equal_result["current"], "0.2.0")
        self.assertEqual(equal_result["latest"], "0.2.0")

    def test_check_latest_cli_release_reports_mismatch_for_non_published_variants(self):
        published_response = MagicMock()
        published_response.__enter__.return_value.read.return_value = b'{"tag_name":"v1.2.0"}'

        for current_version in ("1.2.0rc1", "1.2.0+local", "1.2.0.post1"):
            with self.subTest(current_version=current_version):
                with (
                    patch.object(_insights.importlib.metadata, "version", return_value=current_version),
                    patch.object(_insights.urllib.request, "urlopen", return_value=published_response),
                ):
                    result = _insights._check_latest_cli_release()
                self.assertEqual(result["status"], "mismatch")
                self.assertEqual(result["current"], current_version)
                self.assertEqual(result["latest"], "1.2.0")

    def test_check_latest_cli_release_fails_soft_for_network_failure(self):
        with (
            patch.object(_insights.importlib.metadata, "version", return_value="1.2.0"),
            patch.object(_insights.urllib.request, "urlopen", side_effect=OSError("offline")),
        ):
            failure = _insights._check_latest_cli_release()
        self.assertEqual(failure["status"], "unknown")

    def test_check_latest_cli_release_fails_soft_for_invalid_release_payloads(self):
        for payload in (b'not-json', b'{}', b'{"tag_name":"v1.2.0-rc.1"}', b'{"tag_name":12}'):
            with self.subTest(payload=payload):
                response = MagicMock()
                response.__enter__.return_value.read.return_value = payload
                with (
                    patch.object(_insights.importlib.metadata, "version", return_value="1.2.0"),
                    patch.object(_insights.urllib.request, "urlopen", return_value=response),
                ):
                    result = _insights._check_latest_cli_release()
                self.assertEqual(result["status"], "unknown")


class TestHelpOutput(unittest.TestCase):
    def test_help_prints_usage_and_exits_before_running(self):
        stdout = io.StringIO()
        with (
            patch.object(_insights, "_main_web") as mock_main_web,
            patch.object(_insights, "_main_console") as mock_main_console,
            patch.object(_insights.sys, "argv", ["xl-ai-insights", "--help"]),
            contextlib.redirect_stdout(stdout),
            self.assertRaises(SystemExit) as exc,
        ):
            _insights.main()

        self.assertEqual(exc.exception.code, 0)
        self.assertIn("Usage:", stdout.getvalue())
        self.assertIn("--output-dir=PATH", stdout.getvalue())
        self.assertIn("--force", stdout.getvalue())
        self.assertNotIn("--init", stdout.getvalue())
        self.assertNotIn("--keep-artifacts", stdout.getvalue())
        mock_main_web.assert_not_called()
        mock_main_console.assert_not_called()

    def test_short_help_alias_prints_usage_and_exits(self):
        stdout = io.StringIO()
        with (
            patch.object(_insights, "_main_web") as mock_main_web,
            patch.object(_insights, "_main_console") as mock_main_console,
            patch.object(_insights.sys, "argv", ["xl-ai-insights", "-h"]),
            contextlib.redirect_stdout(stdout),
            self.assertRaises(SystemExit) as exc,
        ):
            _insights.main()

        self.assertEqual(exc.exception.code, 0)
        self.assertIn("--output-dir=PATH", stdout.getvalue())
        self.assertIn("--force", stdout.getvalue())
        self.assertNotIn("--init", stdout.getvalue())
        mock_main_web.assert_not_called()
        mock_main_console.assert_not_called()


class TestMonthWindows(unittest.TestCase):
    """Test month_windows function with window_months parameter."""

    def test_window_months_1_trailing_current_month(self):
        """window_months=1: closed months use calendar bounds, current month uses trailing 30d."""
        today = datetime.date(2026, 6, 16)
        windows = month_windows(3, today, window_months=1)

        # Should be 3 months: 2026-04, 2026-05, 2026-06 (oldest first)
        self.assertEqual(len(windows), 3)

        # Check 2026-04 (first/oldest) - closed month, calendar bounds
        since, until, label = windows[0]
        self.assertEqual(label, "2026-04")
        self.assertEqual(since, "2026-04-01")
        self.assertEqual(until, "2026-05-01")

        # Check 2026-05 (middle) - closed month, calendar bounds
        since, until, label = windows[1]
        self.assertEqual(label, "2026-05")
        self.assertEqual(since, "2026-05-01")
        self.assertEqual(until, "2026-06-01")

        # Check 2026-06 (last/newest, the current month) - trailing 30-day window
        since, until, label = windows[2]
        self.assertEqual(label, "2026-06")
        self.assertEqual(since, (today - datetime.timedelta(days=30)).isoformat())
        self.assertEqual(until, (today + datetime.timedelta(days=1)).isoformat())

    def test_window_months_6_current_month(self):
        """window_months=6 with current month 2026-06 should span 6 months."""
        today = datetime.date(2026, 6, 16)
        windows = month_windows(1, today, window_months=6)

        self.assertEqual(len(windows), 1)
        since, until, label = windows[0]

        # Label should be the anchor (end) month
        self.assertEqual(label, "2026-06")
        # Window should span from 2026-01-01 to 2026-07-01 (6 months: Jan through Jun)
        self.assertEqual(since, "2026-01-01")
        self.assertEqual(until, "2026-07-01")

    def test_window_months_6_with_year_boundary(self):
        """window_months=6 with n=2 should handle year boundary crossing correctly."""
        today = datetime.date(2026, 6, 16)
        windows = month_windows(2, today, window_months=6)

        self.assertEqual(len(windows), 2)

        # First window: anchor 2026-05, spans 6 months (2025-12 through 2026-05)
        since, until, label = windows[0]
        self.assertEqual(label, "2026-05")
        self.assertEqual(since, "2025-12-01")
        self.assertEqual(until, "2026-06-01")

        # Second window: anchor 2026-06, spans 6 months (2026-01 through 2026-06)
        since, until, label = windows[1]
        self.assertEqual(label, "2026-06")
        self.assertEqual(since, "2026-01-01")
        self.assertEqual(until, "2026-07-01")

    def test_window_months_default_is_1(self):
        """Default window_months should be 1 (legacy behavior)."""
        today = datetime.date(2026, 6, 16)
        windows_default = month_windows(2, today)
        windows_explicit = month_windows(2, today, window_months=1)

        self.assertEqual(len(windows_default), len(windows_explicit))
        for d, e in zip(windows_default, windows_explicit):
            self.assertEqual(d, e)

    def test_window_months_label_always_anchor_month(self):
        """Label should always be the anchor (end) month, never the start month."""
        today = datetime.date(2026, 6, 16)
        windows = month_windows(3, today, window_months=4)

        # All labels should be the anchor months (oldest first in order)
        labels = [label for _, _, label in windows]
        self.assertEqual(labels, ["2026-04", "2026-05", "2026-06"])

        # Verify that the first window (anchor 2026-04) starts 3 months before (2026-01)
        since, _, _ = windows[0]
        self.assertEqual(since, "2026-01-01")

    def test_window_months_3_at_year_start(self):
        """window_months=3 with anchor near year start should handle year boundary."""
        today = datetime.date(2026, 2, 1)
        windows = month_windows(2, today, window_months=3)

        self.assertEqual(len(windows), 2)

        # First window: anchor 2026-01, spans 3 months (2025-11 through 2026-01)
        since, until, label = windows[0]
        self.assertEqual(label, "2026-01")
        self.assertEqual(since, "2025-11-01")
        self.assertEqual(until, "2026-02-01")

        # Second window: anchor 2026-02, spans 3 months (2025-12 through 2026-02)
        since, until, label = windows[1]
        self.assertEqual(label, "2026-02")
        self.assertEqual(since, "2025-12-01")
        self.assertEqual(until, "2026-03-01")

    def test_window_months_february_leap_year_trailing(self):
        """Verify correct handling of February in a leap year (current month → trailing)."""
        today = datetime.date(2024, 2, 15)
        windows = month_windows(1, today, window_months=1)

        self.assertEqual(len(windows), 1)
        since, until, label = windows[0]
        self.assertEqual(label, "2024-02")
        # Current month: trailing 30 days
        self.assertEqual(since, (today - datetime.timedelta(days=30)).isoformat())
        self.assertEqual(until, (today + datetime.timedelta(days=1)).isoformat())

    def test_window_months_february_non_leap_year_trailing(self):
        """Verify correct handling of February in a non-leap year (current month → trailing)."""
        today = datetime.date(2025, 2, 15)
        windows = month_windows(1, today, window_months=1)

        self.assertEqual(len(windows), 1)
        since, until, label = windows[0]
        self.assertEqual(label, "2025-02")
        # Current month: trailing 30 days
        self.assertEqual(since, (today - datetime.timedelta(days=30)).isoformat())
        self.assertEqual(until, (today + datetime.timedelta(days=1)).isoformat())

    def test_window_months_single_window_spanning_two_years(self):
        """window_months larger than 12 can span across year boundaries."""
        today = datetime.date(2026, 6, 15)
        windows = month_windows(1, today, window_months=12)

        self.assertEqual(len(windows), 1)
        since, until, label = windows[0]
        self.assertEqual(label, "2026-06")
        # 12 months before June 2026 is July 2025
        self.assertEqual(since, "2025-07-01")
        self.assertEqual(until, "2026-07-01")

    def test_window_months_n_equals_1_with_different_window_sizes(self):
        """n=1 with different window sizes should only return the current month window."""
        today = datetime.date(2026, 6, 16)

        for window_size in [1, 2, 3, 6, 12]:
            windows = month_windows(1, today, window_months=window_size)
            self.assertEqual(len(windows), 1, f"Failed for window_size={window_size}")
            _, _, label = windows[0]
            self.assertEqual(label, "2026-06", f"Failed for window_size={window_size}")


if __name__ == "__main__":
    unittest.main()
