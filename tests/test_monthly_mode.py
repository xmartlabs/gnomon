"""Tests for the monthly-dashboard mode introduced in v0.5.0.

Covers:
  - decide_mode: arg-parsing precedence (--force, --backfill=N, neither)
  - month_windows(1, ...) for current-month window + year rollover
  - latest_month_with_data: picks most recent month with data, handles edge cases
  - force/backfill loop: N windows produced (reuses month_windows)
  - current-month orchestration: non-empty upload, empty-fallback, total-empty exit
"""

import contextlib
import datetime
import calendar
import io
import os
import sys
import threading
import unittest
from unittest.mock import MagicMock, patch

import gnomon.cli.insights as _insights
from tests._retention import isolate_retention_preflight as setUpModule  # noqa: F401
from gnomon.cli import upload_pipeline as _upload_pipeline
_RELEASE_CURRENT = {"status": "current", "current": "0.4.0", "latest": "0.4.0"}

import gnomon.upload.mirdash as _mirdash
from gnomon.upload.mirdash import (
    decide_mode,
    latest_month_with_data,
    month_windows,
    _is_report_url,
    _PAXEL_ERROR,
    _UPLOAD_ERROR,
    _absolutize_dir_flags,
)


# ---------------------------------------------------------------------------
# decide_mode
# ---------------------------------------------------------------------------


class TestDecideMode(unittest.TestCase):
    """decide_mode(argv) -> ('force', 12) | ('backfill', N) | ('auto', 12)"""

    def test_no_flags_returns_auto(self):
        mode, n = decide_mode([])
        self.assertEqual(mode, "auto")
        self.assertEqual(n, 12)

    def test_force_flag_returns_force_12(self):
        mode, n = decide_mode(["--force"])
        self.assertEqual(mode, "force")
        self.assertEqual(n, 12)

    def test_backfill_3_returns_backfill_3(self):
        mode, n = decide_mode(["--backfill=3"])
        self.assertEqual(mode, "backfill")
        self.assertEqual(n, 3)

    def test_backfill_bare_flag_returns_backfill_6(self):
        mode, n = decide_mode(["--backfill"])
        self.assertEqual(mode, "backfill")
        self.assertEqual(n, 6)

    def test_force_takes_precedence_over_backfill(self):
        # --force wins if both are present
        mode, n = decide_mode(["--force", "--backfill=5"])
        self.assertEqual(mode, "force")
        self.assertEqual(n, 12)

    def test_auto_with_other_flags(self):
        mode, n = decide_mode(["--quiet", "--no-open", "claude"])
        self.assertEqual(mode, "auto")
        self.assertEqual(n, 12)

    def test_backfill_with_other_flags(self):
        mode, n = decide_mode(["--quiet", "--backfill=7", "--no-open"])
        self.assertEqual(mode, "backfill")
        self.assertEqual(n, 7)

    def test_force_with_other_flags(self):
        mode, n = decide_mode(["--no-open", "--quiet", "--force"])
        self.assertEqual(mode, "force")
        self.assertEqual(n, 12)

    def test_backfill_12_returns_12(self):
        mode, n = decide_mode(["--backfill=12"])
        self.assertEqual(mode, "backfill")
        self.assertEqual(n, 12)

    def test_backfill_1_returns_1(self):
        mode, n = decide_mode(["--backfill=1"])
        self.assertEqual(mode, "backfill")
        self.assertEqual(n, 1)


# ---------------------------------------------------------------------------
# month_windows(1, ...) — current-month window
# ---------------------------------------------------------------------------


class TestMonthWindowsCurrentMonth(unittest.TestCase):
    """Current-month windows use a trailing 30-day window from today."""

    def test_march_returns_trailing_window(self):
        today = datetime.date(2025, 3, 15)
        windows = month_windows(1, today)
        self.assertEqual(len(windows), 1)
        since, until, label = windows[0]
        self.assertEqual(since, (today - datetime.timedelta(days=30)).isoformat())
        self.assertEqual(until, (today + datetime.timedelta(days=1)).isoformat())
        self.assertEqual(label, "2025-03")

    def test_january_year_rollover(self):
        today = datetime.date(2026, 1, 5)
        windows = month_windows(1, today)
        since, until, label = windows[0]
        # Trailing 30 days from Jan 5 crosses the year boundary
        self.assertEqual(since, (today - datetime.timedelta(days=30)).isoformat())
        self.assertEqual(until, (today + datetime.timedelta(days=1)).isoformat())
        self.assertEqual(label, "2026-01")

    def test_december_trailing(self):
        today = datetime.date(2025, 12, 1)
        windows = month_windows(1, today)
        since, until, label = windows[0]
        self.assertEqual(since, (today - datetime.timedelta(days=30)).isoformat())
        self.assertEqual(until, (today + datetime.timedelta(days=1)).isoformat())
        self.assertEqual(label, "2025-12")

    def test_first_day_of_month(self):
        today = datetime.date(2025, 6, 1)
        windows = month_windows(1, today)
        since, until, label = windows[0]
        self.assertEqual(since, (today - datetime.timedelta(days=30)).isoformat())
        self.assertEqual(until, (today + datetime.timedelta(days=1)).isoformat())
        self.assertEqual(label, "2025-06")

    def test_last_day_of_month(self):
        today = datetime.date(2025, 1, 31)
        windows = month_windows(1, today)
        since, until, label = windows[0]
        self.assertEqual(since, (today - datetime.timedelta(days=30)).isoformat())
        self.assertEqual(until, (today + datetime.timedelta(days=1)).isoformat())
        self.assertEqual(label, "2025-01")


# ---------------------------------------------------------------------------
# latest_month_with_data
# ---------------------------------------------------------------------------


class TestLatestMonthWithData(unittest.TestCase):
    def test_returns_most_recent_month(self):
        prog = [
            {"month": "2025-01"},
            {"month": "2025-03"},
            {"month": "2025-02"},
        ]
        self.assertEqual(latest_month_with_data(prog), "2025-03")

    def test_single_entry(self):
        self.assertEqual(latest_month_with_data([{"month": "2024-11"}]), "2024-11")

    def test_empty_list_returns_none(self):
        self.assertIsNone(latest_month_with_data([]))

    def test_already_sorted_newest_last(self):
        prog = [{"month": "2024-10"}, {"month": "2024-11"}, {"month": "2024-12"}]
        self.assertEqual(latest_month_with_data(prog), "2024-12")

    def test_already_sorted_newest_first(self):
        prog = [{"month": "2025-06"}, {"month": "2025-04"}, {"month": "2025-01"}]
        self.assertEqual(latest_month_with_data(prog), "2025-06")

    def test_year_boundary(self):
        prog = [{"month": "2024-12"}, {"month": "2025-01"}, {"month": "2025-02"}]
        self.assertEqual(latest_month_with_data(prog), "2025-02")

    def test_extra_fields_ignored(self):
        prog = [{"month": "2025-05", "sessions": 3, "other": "x"}]
        self.assertEqual(latest_month_with_data(prog), "2025-05")

    def test_missing_month_key_entries_skipped(self):
        # Entries without 'month' key should not crash and should be ignored
        prog = [{"month": "2025-03"}, {"sessions": 5}, {"month": "2025-01"}]
        self.assertEqual(latest_month_with_data(prog), "2025-03")


# ---------------------------------------------------------------------------
# month_windows for --force (n=12) and --backfill=N
# ---------------------------------------------------------------------------


class TestMonthWindowsForInitAndBackfill(unittest.TestCase):
    def test_init_12_windows(self):
        windows = month_windows(12, datetime.date(2025, 12, 31))
        self.assertEqual(len(windows), 12)
        self.assertEqual(windows[0][2], "2025-01")
        self.assertEqual(windows[-1][2], "2025-12")

    def test_backfill_n_windows_count(self):
        for n in (1, 3, 6, 12):
            with self.subTest(n=n):
                windows = month_windows(n, datetime.date(2025, 6, 15))
                self.assertEqual(len(windows), n)

    def test_backfill_3_from_march(self):
        windows = month_windows(3, datetime.date(2025, 3, 15))
        labels = [w[2] for w in windows]
        self.assertEqual(labels, ["2025-01", "2025-02", "2025-03"])


# ---------------------------------------------------------------------------
# Orchestration tests: current-month mode (mocked)
# ---------------------------------------------------------------------------


def _make_summary(sessions=5, since="2025-03-01", until="2025-04-01",
                  progression_monthly=None):
    s = {
        "context": {
            "total_sessions": sessions,
            "date_range": [since, until],
        },
    }
    if progression_monthly is not None:
        s["progression_monthly"] = progression_monthly
    return s


def _ms(dt):
    """datetime.datetime → epoch-ms int."""
    return int(dt.replace(tzinfo=datetime.timezone.utc).timestamp() * 1000)


def _current_only_uploaded(today):
    """Server-state that makes months_to_upload(today, ...) return exactly [current].

    current is present and fresh; prev is present and NOT stale (uploadedAt >=
    first day of the month after prev), so neither gap-fill nor stale-refresh adds it.
    """
    cur_total = today.year * 12 + (today.month - 1)
    cur = f"{cur_total // 12:04d}-{cur_total % 12 + 1:02d}"
    prev_total = cur_total - 1
    prev = f"{prev_total // 12:04d}-{prev_total % 12 + 1:02d}"
    # Bound = first day of the month after prev = current month's first day.
    fresh_prev = _ms(datetime.datetime(today.year, today.month, 1))
    return [
        {"monthKey": cur, "uploadedAt": _ms(datetime.datetime(2999, 1, 1))},
        {"monthKey": prev, "uploadedAt": fresh_prev},
    ]


class TestCurrentMonthOrchestration(unittest.TestCase):
    """Light integration tests for the default (no-flag) auto mode.

    In auto mode the months to upload come from months_to_upload(today, uploaded).
    These tests pin a single-window (current month) run by supplying server-state
    where current is fresh and prev is not stale, so [current] is the only anchor.
    """

    def _run_main(self, argv, run_paxel_side_effect, upload_return_values,
                  tokens=None, uploaded=None, capture_exit=False):
        if tokens is None:
            tokens = ["tok1"]
        if uploaded is None:
            uploaded = _current_only_uploaded(datetime.date.today())
        if "--console" not in argv:
            argv = argv + ["--console"]

        # -- Token-based dispatch for deterministic parallel execution --------
        # The console loop runs months through ThreadPoolExecutor.  List-based
        # side_effects are consumed in call order, which is non-deterministic
        # with threads.  Instead, map each token to its expected paxel/upload
        # result so each window gets the right outcome regardless of order.

        _thread_token = threading.local()

        # Map token -> paxel result (positional: tokens[i] -> paxel[i]).
        _paxel_map = dict(zip(tokens, run_paxel_side_effect))

        def _paxel_succeeds(result):
            if result is None or isinstance(result, BaseException):
                return False
            return result.get("context", {}).get("total_sessions", 0) > 0

        # Map token -> upload result.  Only tokens whose paxel result leads
        # to an upload attempt get a mapping (paxel None/exception/empty skip).
        _upload_map = {}
        _upload_iter = iter(upload_return_values)
        for t in tokens[:len(run_paxel_side_effect)]:
            if _paxel_succeeds(_paxel_map.get(t)):
                try:
                    _upload_map[t] = next(_upload_iter)
                except StopIteration:
                    break

        def _paxel_dispatch(paxel_src, args, verbose, **kwargs):
            token = getattr(_thread_token, "value", None)
            if token is not None and token in _paxel_map:
                result = _paxel_map[token]
                if isinstance(result, BaseException):
                    raise result
                return result
            # Fallback for any unexpected call.
            return None

        def _upload_dispatch(mirdash_base, token, summary):
            if token in _upload_map:
                result = _upload_map[token]
                if isinstance(result, BaseException):
                    raise result
                return result
            raise RuntimeError(f"no upload result mapped for token {token!r}")

        # Wrap _upload_window so the thread-local token is set before
        # _run_paxel / _upload_summary are called inside it.
        _real_upload_window = _mirdash._upload_window

        def _window_wrapper(*args, **kwargs):
            _thread_token.value = args[1]          # token is 2nd positional arg
            return _real_upload_window(*args, **kwargs)

        with (
            patch.object(_upload_pipeline, "_capture_cli_token", return_value=(tokens, uploaded)),
            patch.object(_insights, "_check_latest_cli_release", return_value=_RELEASE_CURRENT),
            # main() now offers the retention config on a real interactive run;
            # stub it out like every other side effect here (it would otherwise
            # prompt on stdin and write the developer's ~/.claude/settings.json).
            patch.object(_upload_pipeline, "offer_retention_config"),
            patch.object(_upload_pipeline, "webbrowser") as mock_wb,
            # Set the thread-local token before each _upload_window call.
            patch.object(_upload_pipeline, "_upload_window", side_effect=_window_wrapper),
            patch.object(
                _mirdash,
                "_run_paxel",
                side_effect=_paxel_dispatch,
            ) as mock_paxel,
            patch.object(
                _mirdash,
                "_upload_summary",
                side_effect=_upload_dispatch,
            ) as mock_upload,
            patch.object(_insights.os.path, "isfile", return_value=True),
            patch.object(_insights.sys, "argv", ["xl-ai-insights"] + argv),
            # Deterministic, filesystem-free stand-in for the real cheap
            # pre-check (gnomon.coverage.probe_month over discover_sources):
            # a high producible coverage so fixtures with a low STORED
            # coverage on the previous month reconstruct a "previous +
            # current" 2-window plan without touching the real filesystem.
            patch.object(_upload_pipeline, "default_producible_coverage_for", return_value=(2, 999)),
        ):
            mock_wb.open.return_value = True
            exit_code = None
            try:
                _insights.main()
            except SystemExit as exc:
                exit_code = exc.code
            if capture_exit:
                return mock_paxel, mock_upload, exit_code
            return mock_paxel, mock_upload

    def test_current_month_nonempty_uploads_once(self):
        """auto + server-state pinned to [current] → exactly 1 paxel run + 1 upload."""
        mock_paxel, mock_upload = self._run_main(
            argv=["--no-open"],
            run_paxel_side_effect=[_make_summary(sessions=5)],
            upload_return_values=["/report/m"],
        )
        self.assertEqual(mock_paxel.call_count, 1)
        self.assertEqual(mock_upload.call_count, 1)
        self.assertEqual(mock_upload.call_args[0][1], "tok1")

    def test_current_month_nonempty_paxel_args_contain_since_until(self):
        """Paxel is called with an inclusive month window for paxel.py."""
        mock_paxel, _ = self._run_main(
            argv=["--no-open", "--window=1"],
            run_paxel_side_effect=[_make_summary(sessions=3)],
            upload_return_values=["/r"],
        )
        call_args = mock_paxel.call_args[0][1]  # paxel_args list
        since_args = [a for a in call_args if a.startswith("--since=")]
        until_args = [a for a in call_args if a.startswith("--until=")]
        self.assertEqual(len(since_args), 1)
        self.assertEqual(len(until_args), 1)
        # Current month uses a trailing 30-day window, so since is today-30 and
        # until (inclusive for paxel) is today.
        today = datetime.date.today()
        since_val = since_args[0].split("=", 1)[1]
        since_d = datetime.date.fromisoformat(since_val)
        self.assertEqual(since_d, today - datetime.timedelta(days=30))
        until_val = until_args[0].split("=", 1)[1]
        until_d = datetime.date.fromisoformat(until_val)
        # _paxel_until_arg subtracts 1 day from the exclusive bound, so
        # paxel sees today as the inclusive until.
        self.assertEqual(until_d, today)

    def test_auto_empty_server_sweeps_twelve_months(self):
        """auto + empty server-state → full backfill of 12 windows (oldest first)."""
        # 12 windows; make every one empty so no token is consumed and we just
        # count paxel runs.
        mock_paxel, mock_upload = self._run_main(
            argv=["--no-open"],
            run_paxel_side_effect=[_make_summary(sessions=0)] * 12,
            upload_return_values=[],
            tokens=[f"t{i}" for i in range(12)],
            uploaded=[],   # empty server-state → months_to_upload returns 12 months
        )
        self.assertEqual(mock_paxel.call_count, 12)
        self.assertEqual(mock_upload.call_count, 0)

    def test_auto_current_pinned_empty_uploads_nothing_no_fallback(self):
        """auto pinned to [current], current empty → no upload, no historical fallback.

        Exactly one paxel run for the current window; the old empty-month fallback
        (all-time scan + latest_month_with_data) no longer exists.
        """
        mock_paxel, mock_upload = self._run_main(
            argv=["--no-open"],
            run_paxel_side_effect=[_make_summary(sessions=0)],
            upload_return_values=[],
        )
        self.assertEqual(mock_paxel.call_count, 1)
        self.assertEqual(mock_upload.call_count, 0)

    def test_auto_prev_stale_uploads_prev_and_current(self):
        """auto + prev present-but-stale → windows = [prev, current], both uploaded."""
        today = datetime.date.today()
        cur_total = today.year * 12 + (today.month - 1)
        cur = f"{cur_total // 12:04d}-{cur_total % 12 + 1:02d}"
        prev_total = cur_total - 1
        prev = f"{prev_total // 12:04d}-{prev_total % 12 + 1:02d}"
        # prev present but stale: uploadedAt strictly before the start of current month.
        stale_prev = _ms(datetime.datetime(today.year, today.month, 1)) - 1
        uploaded = [
            {"monthKey": cur, "uploadedAt": _ms(datetime.datetime(2999, 1, 1))},
            {"monthKey": prev, "uploadedAt": stale_prev},
        ]
        mock_paxel, mock_upload = self._run_main(
            argv=["--no-open"],
            run_paxel_side_effect=[_make_summary(sessions=2), _make_summary(sessions=3)],
            upload_return_values=["/r/prev", "/r/cur"],
            tokens=["t1", "t2"],
            uploaded=uploaded,
        )
        self.assertEqual(mock_paxel.call_count, 2)
        self.assertEqual(mock_upload.call_count, 2)

    def test_contract_bridge_runs_previous_then_current_with_matching_tokens(self):
        today = datetime.date.today()
        cur_total = today.year * 12 + (today.month - 1)
        prev_total = cur_total - 1
        prev = f"{prev_total // 12:04d}-{prev_total % 12 + 1:02d}"
        history = {
            "state": "valid",
            "months": [
                {"monthKey": prev, "uploadedAt": 1,
                 "coverage": {"flag": "insufficient", "indexed": 50, "transcripts": 0}}
            ],
        }
        mock_paxel, mock_upload = self._run_main(
            argv=["--no-open"],
            run_paxel_side_effect=[_make_summary(sessions=2), _make_summary(sessions=3)],
            upload_return_values=["/r/prev", "/r/current"],
            tokens=["previous-token", "current-token"],
            uploaded=history,
        )
        self.assertEqual(mock_paxel.call_count, 2)
        self.assertEqual(
            {call.args[1] for call in mock_upload.call_args_list},
            {"previous-token", "current-token"},
        )

    def test_failed_previous_bridge_still_runs_current(self):
        today = datetime.date.today()
        cur_total = today.year * 12 + (today.month - 1)
        prev_total = cur_total - 1
        prev = f"{prev_total // 12:04d}-{prev_total % 12 + 1:02d}"
        history = {
            "state": "valid",
            "months": [
                {"monthKey": prev, "uploadedAt": 1,
                 "coverage": {"flag": "insufficient", "indexed": 50, "transcripts": 0}}
            ],
        }
        mock_paxel, mock_upload = self._run_main(
            argv=["--no-open"],
            run_paxel_side_effect=[None, _make_summary(sessions=3)],
            upload_return_values=["/r/current"],
            tokens=["previous-token", "current-token"],
            uploaded=history,
        )
        self.assertEqual(mock_paxel.call_count, 2)
        self.assertEqual(mock_upload.call_count, 1)
        self.assertEqual(mock_upload.call_args.args[1], "current-token")

    def test_empty_previous_bridge_still_runs_current(self):
        today = datetime.date.today()
        cur_total = today.year * 12 + (today.month - 1)
        prev_total = cur_total - 1
        prev = f"{prev_total // 12:04d}-{prev_total % 12 + 1:02d}"
        history = {
            "state": "valid",
            "months": [
                {"monthKey": prev, "uploadedAt": 1,
                 "coverage": {"flag": "insufficient", "indexed": 50, "transcripts": 0}}
            ],
        }
        mock_paxel, mock_upload = self._run_main(
            argv=["--no-open"],
            run_paxel_side_effect=[
                _make_summary(sessions=0),
                _make_summary(sessions=3),
            ],
            upload_return_values=["/r/current"],
            tokens=["previous-token", "current-token"],
            uploaded=history,
        )
        self.assertEqual(mock_paxel.call_count, 2)
        self.assertEqual(mock_upload.call_count, 1)
        self.assertEqual(mock_upload.call_args.args[1], "current-token")

    def test_current_month_paxel_error_does_not_fall_back(self):
        """A paxel run FAILURE (None) for the only window must NOT trigger any
        historical-month fallback — that path no longer exists. Expect exactly 1
        paxel run and 0 uploads."""
        mock_paxel, mock_upload = self._run_main(
            argv=["--no-open"],
            run_paxel_side_effect=[None],   # current-month paxel run failed
            upload_return_values=[],
        )
        self.assertEqual(mock_paxel.call_count, 1)   # no all-time run, no fallback run
        self.assertEqual(mock_upload.call_count, 0)

    def test_current_month_paxel_error_console_no_fallback(self):
        """Same guard on the console path (--console): paxel failure → no fallback, no upload."""
        mock_paxel, mock_upload = self._run_main(
            argv=["--no-open", "--console"],
            run_paxel_side_effect=[None],
            upload_return_values=[],
        )
        self.assertEqual(mock_paxel.call_count, 1)
        self.assertEqual(mock_upload.call_count, 0)

    def test_console_bridge_budget_violation_on_non_latest_month_exits_nonzero(self):
        """Console-mode mirror of the web bridge budget-violation gap: a
        non-latest (previous) month over budget, with the latest (current)
        month succeeding, must still exit nonzero."""
        from gnomon.upload.mirdash import PayloadTooLarge
        history = TestWebContractBridgeOrchestration._bridge_history()
        mock_paxel, mock_upload, exit_code = self._run_main(
            ["--no-open"],
            [_make_summary(), _make_summary()],
            [PayloadTooLarge("950000 bytes over 921600 bytes"), "/r/current"],
            ["previous-token", "current-token"], history, True,
        )
        self.assertEqual(mock_upload.call_count, 2)
        self.assertEqual(exit_code, 1)

    def test_console_all_months_low_volume_reports_filter_not_missing_sessions(self):
        history = TestWebContractBridgeOrchestration._bridge_history()
        low = {"threshold": 10, "dropped": {"claude": 4, "cursor": 2}}
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout):
            _, upload, exit_code = self._run_main(
                ["--no-open"],
                [dict(_make_summary(sessions=0), _low_volume=low),
                 dict(_make_summary(sessions=0), _low_volume=low)],
                [], ["previous-token", "current-token"], history, True,
            )
        self.assertEqual(upload.call_count, 0)
        self.assertEqual(exit_code, 0)
        self.assertIn("claude 4, cursor 2", stdout.getvalue())
        self.assertIn("--include-low-volume", stdout.getvalue())
        self.assertNotIn("no sessions found", stdout.getvalue())

    def test_console_mixed_upload_and_low_volume_lists_only_skipped_month(self):
        history = TestWebContractBridgeOrchestration._bridge_history()
        low = {"threshold": 10, "dropped": {"claude": 4}}
        labels = [w[2] for w in month_windows(2, datetime.date.today())]
        # (uploaded month index, expected exit) -- the current month uploading returns
        # normally; only the previous one uploading falls through and exits 0.
        for uploaded_index, expected_exit in ((0, 0), (1, None)):
            with self.subTest(uploaded_index=uploaded_index):
                summaries = [dict(_make_summary(sessions=0), _low_volume=low)] * 2
                summaries[uploaded_index] = _make_summary()
                stdout = io.StringIO()
                with contextlib.redirect_stdout(stdout):
                    _, upload, exit_code = self._run_main(
                        ["--no-open"], summaries, ["/r/uploaded"],
                        ["previous-token", "current-token"], history, True,
                    )
                out = stdout.getvalue()
                self.assertEqual(upload.call_count, 1)
                self.assertEqual(exit_code, expected_exit)
                self.assertNotIn("nothing to share", out)
                self.assertIn(f"  skipped {labels[1 - uploaded_index]} -- below the low-volume "
                              "threshold (sessions: claude 4); re-run with "
                              "--include-low-volume to include it", out)

    def test_console_mixed_upload_and_empty_month_reports_skip_once(self):
        history = TestWebContractBridgeOrchestration._bridge_history()
        labels = [w[2] for w in month_windows(2, datetime.date.today())]
        # Same exits as the low-volume case: the current month uploading returns
        # normally; only the previous one uploading falls through and exits 0.
        for uploaded_index, expected_exit in ((0, 0), (1, None)):
            with self.subTest(uploaded_index=uploaded_index):
                summaries = [_make_summary(sessions=0)] * 2
                summaries[uploaded_index] = _make_summary()
                stdout = io.StringIO()
                with contextlib.redirect_stdout(stdout):
                    _, upload, exit_code = self._run_main(
                        ["--no-open"], summaries, ["/r/uploaded"],
                        ["previous-token", "current-token"], history, True,
                    )
                out = stdout.getvalue()
                self.assertEqual(upload.call_count, 1)
                self.assertEqual(exit_code, expected_exit)
                self.assertNotIn("nothing to share", out)
                self.assertIn("  uploaded 1/2 months", out)
                # The per-window line already reports the empty month; the end-of-run
                # summary must not repeat it.
                self.assertEqual(out.count(f"{labels[1 - uploaded_index]} -- no activity"), 1)
                self.assertIn(f"  skip {labels[1 - uploaded_index]} -- no activity\n", out)

    def test_skipped_months_lists_empty_and_low_volume_in_month_order(self):
        low = {"outcome": "low_volume", "threshold": 10, "dropped": {"claude": 4}}
        self.assertEqual(
            _mirdash._format_skipped_months({"2026-09": low}, ["2026-10", "2026-08"]),
            "  skipped 2026-08 -- no activity\n"
            "  skipped 2026-09 -- below the low-volume threshold (sessions: claude 4); "
            "re-run with --include-low-volume to include it\n"
            "  skipped 2026-10 -- no activity")

    def test_console_bridge_enforces_cardinality_exceptions_and_current_success(self):
        history = TestWebContractBridgeOrchestration._bridge_history()
        paxel, upload, exit_code = self._run_main(
            ["--no-open"], [], [], ["previous-token"], history, True
        )
        self.assertEqual((paxel.call_count, upload.call_count, exit_code), (0, 0, 1))

        _, _, exit_code = self._run_main(
            ["--no-open"], [_make_summary(), _make_summary()],
            ["/r/previous", RuntimeError("current upload failed")],
            ["previous-token", "current-token"], history, True,
        )
        self.assertEqual(exit_code, 1)

        paxel, upload, exit_code = self._run_main(
            ["--no-open"], [RuntimeError("previous crashed"), _make_summary()],
            ["/r/current"], ["previous-token", "current-token"], history, True,
        )
        self.assertIsNone(exit_code)
        self.assertEqual((paxel.call_count, upload.call_args.args[1]), (2, "current-token"))


class TestWebContractBridgeOrchestration(unittest.TestCase):
    """Web progress mode must preserve the same ordered bridge semantics as console mode."""

    def _run_web(self, history, upload_results, tokens=None):
        server = MagicMock()
        server.url = "http://localhost:8799"
        server.history = history
        tokens = tokens or ["previous-token", "current-token"]

        with (
            patch("gnomon.cli.upload_pipeline.ProgressServer", return_value=server),
            patch.object(_upload_pipeline, "_wait_for_auth_tokens", return_value=tokens),
            patch.object(_insights, "_check_latest_cli_release", return_value=_RELEASE_CURRENT),
            # main() now offers the retention config on a real interactive run;
            # stub it out like every other side effect here (it would otherwise
            # prompt on stdin and write the developer's ~/.claude/settings.json).
            patch.object(_upload_pipeline, "offer_retention_config"),
            patch.object(_upload_pipeline.webbrowser, "open", return_value=True),
            patch.object(_insights.os.path, "isfile", return_value=True),
            patch.object(
                _upload_pipeline,
                "_upload_window_web",
                side_effect=upload_results,
            ) as mock_upload_window,
            patch.object(_upload_pipeline, "default_producible_coverage_for", return_value=(2, 999)),
        ):
            exit_code = None
            try:
                _insights.main(["--no-open"])
            except SystemExit as exc:
                exit_code = exc.code

        return server, mock_upload_window, exit_code

    @staticmethod
    def _bridge_history():
        """History with a previous month whose STORED coverage is low
        (insufficient) -- combined with the module-level patch of
        default_producible_coverage_for to a high value in _run_main/_run_web,
        this deterministically reconstructs the "previous + current" 2-window
        plan (honest-aq-series coverage gate, replacing contract-bridge)."""
        today = datetime.date.today()
        current_total = today.year * 12 + (today.month - 1)
        previous_total = current_total - 1
        previous = f"{previous_total // 12:04d}-{previous_total % 12 + 1:02d}"
        return {
            "state": "valid",
            "months": [
                {
                    "monthKey": previous,
                    "uploadedAt": 1,
                    "coverage": {"flag": "insufficient", "indexed": 50, "transcripts": 0},
                }
            ],
        }

    def test_web_bridge_runs_previous_then_current_with_matching_tokens(self):
        _, mock_upload_window, _ = self._run_web(
            self._bridge_history(),
            ["/r/previous", "/r/current"],
        )

        self.assertEqual(
            [(call.args[6], call.args[1]) for call in mock_upload_window.call_args_list],
            [
                (
                    month_windows(2, datetime.date.today())[0][2],
                    "previous-token",
                ),
                (
                    month_windows(1, datetime.date.today())[0][2],
                    "current-token",
                ),
            ],
        )

    def test_web_bridge_continues_current_after_previous_empty_or_failure(self):
        for previous_result in (None, _PAXEL_ERROR):
            with self.subTest(previous_result=previous_result):
                server, mock_upload_window, _ = self._run_web(
                    self._bridge_history(),
                    [previous_result, "/r/current"],
                )

            self.assertEqual(mock_upload_window.call_count, 2)
            self.assertEqual(mock_upload_window.call_args_list[1].args[1], "current-token")
            done_events = [
                call.args[1]
                for call in server.push_event.call_args_list
                if call.args[0] == "done"
            ]
            self.assertEqual(done_events[-1]["reportUrl"], "/r/current")
            self.assertEqual(done_events[-1]["uploaded"], 1)

    def test_web_done_counts_archive_only_as_guarded_not_uploaded(self):
        archived = {"outcome": "archived_only", "reportUrl": "/metrics"}
        server, _, exit_code = self._run_web(
            self._bridge_history(),
            [archived, "/r/current"],
        )

        done = [
            call.args[1]
            for call in server.push_event.call_args_list
            if call.args[0] == "done"
        ][-1]
        self.assertEqual(done["uploaded"], 1)
        self.assertEqual(done["guarded"], 1)
        self.assertIsNone(exit_code)

    def test_web_all_months_low_volume_reports_filter_not_missing_sessions(self):
        low = {"outcome": "low_volume", "threshold": 10, "dropped": {"claude": 4}}
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout):
            server, _, exit_code = self._run_web(self._bridge_history(), [low, low])
        done = [c.args[1] for c in server.push_event.call_args_list if c.args[0] == "done"][-1]
        self.assertEqual((done["lowVolume"], done["lowVolumeThreshold"]), (2, 10))
        self.assertIn("sessions were found", stdout.getvalue())
        self.assertNotIn("no sessions found", stdout.getvalue())
        self.assertIsNone(exit_code)

    def test_web_mixed_upload_and_low_volume_lists_only_skipped_month(self):
        low = {"outcome": "low_volume", "threshold": 10, "dropped": {"claude": 4}}
        labels = [w[2] for w in month_windows(2, datetime.date.today())]
        for uploaded_index in (0, 1):
            with self.subTest(uploaded_index=uploaded_index):
                results = [low, low]
                results[uploaded_index] = "/r/uploaded"
                stdout = io.StringIO()
                with contextlib.redirect_stdout(stdout):
                    server, _, exit_code = self._run_web(self._bridge_history(), results)
                done = [c.args[1] for c in server.push_event.call_args_list
                        if c.args[0] == "done"][-1]
                out = stdout.getvalue()
                self.assertEqual((done["uploaded"], done["lowVolume"]), (1, 1))
                self.assertNotIn("nothing to share", out)
                self.assertIn(f"  skipped {labels[1 - uploaded_index]} -- below the low-volume "
                              "threshold (sessions: claude 4)", out)
                self.assertIsNone(exit_code)

    def test_web_mixed_upload_and_empty_month_lists_skipped_month(self):
        labels = [w[2] for w in month_windows(2, datetime.date.today())]
        for uploaded_index in (0, 1):
            with self.subTest(uploaded_index=uploaded_index):
                results = [None, None]
                results[uploaded_index] = "/r/uploaded"
                stdout = io.StringIO()
                with contextlib.redirect_stdout(stdout):
                    server, _, exit_code = self._run_web(self._bridge_history(), results)
                done = [c.args[1] for c in server.push_event.call_args_list
                        if c.args[0] == "done"][-1]
                out = stdout.getvalue()
                self.assertEqual((done["uploaded"], done["lowVolume"]), (1, 0))
                self.assertNotIn("nothing to share", out)
                self.assertIn("  [ok] 1/2 months uploaded", out)
                self.assertIn(f"  skipped {labels[1 - uploaded_index]} -- no activity\n", out)
                self.assertIsNone(exit_code)

    def test_web_bridge_enforces_cardinality_exceptions_and_current_success(self):
        history = self._bridge_history()
        server, upload, exit_code = self._run_web(history, [], ["previous-token"])
        self.assertEqual((upload.call_count, exit_code), (0, 1))
        self.assertTrue(server.shutdown.called)

        for current_result in (_UPLOAD_ERROR, RuntimeError("current crashed")):
            with self.subTest(current_result=current_result):
                server, _, exit_code = self._run_web(
                    history, ["/r/previous", current_result]
                )
                done = [c.args[1] for c in server.push_event.call_args_list if c.args[0] == "done"][-1]
                self.assertEqual((exit_code, done["reportUrl"]), (1, ""))
                self.assertTrue(server.shutdown.called)

        server, upload, exit_code = self._run_web(history, [RuntimeError("previous crashed"), "/r/current"])
        done = [c.args[1] for c in server.push_event.call_args_list if c.args[0] == "done"][-1]
        self.assertEqual((exit_code, upload.call_count, done["reportUrl"]), (None, 2, "/r/current"))

    def test_web_bridge_budget_violation_on_non_latest_month_exits_nonzero(self):
        """The reupload-loop gap this change closes: a non-latest (previous) month
        over budget, with the latest (current) month succeeding, must still exit
        nonzero -- today (before the fix) this silently exits 0/None because
        current_failed only looks at the LAST window's result."""
        from gnomon.upload.mirdash import PayloadTooLarge
        history = self._bridge_history()
        server, upload, exit_code = self._run_web(
            history,
            [PayloadTooLarge("950000 bytes over 921600 bytes"), "/r/current"],
        )
        done = [c.args[1] for c in server.push_event.call_args_list if c.args[0] == "done"][-1]
        self.assertEqual(upload.call_count, 2)
        self.assertEqual(done["reportUrl"], "/r/current")
        self.assertEqual(exit_code, 1)


# ---------------------------------------------------------------------------
# Orchestration tests: --force mode (mocked)
# ---------------------------------------------------------------------------


class TestForceMode(unittest.TestCase):
    """--force runs the backfill loop with 12 months."""

    def _run_init(self, run_paxel_side_effect, upload_return_values):
        argv = ["--force", "--no-open", "--console"]
        tokens = [f"t{i}" for i in range(1, 13)]

        with (
            patch.object(_upload_pipeline, "_capture_cli_token", return_value=(tokens, [])),
            patch.object(_insights, "_check_latest_cli_release", return_value=_RELEASE_CURRENT),
            # main() now offers the retention config on a real interactive run;
            # stub it out like every other side effect here (it would otherwise
            # prompt on stdin and write the developer's ~/.claude/settings.json).
            patch.object(_upload_pipeline, "offer_retention_config"),
            patch.object(_upload_pipeline, "webbrowser") as mock_wb,
            patch.object(
                _mirdash,
                "_run_paxel",
                side_effect=run_paxel_side_effect,
            ) as mock_paxel,
            patch.object(
                _mirdash,
                "_upload_summary",
                side_effect=upload_return_values,
            ) as mock_upload,
            patch.object(_insights.os.path, "isfile", return_value=True),
            patch.object(_insights.sys, "argv", ["xl-ai-insights"] + argv),
        ):
            mock_wb.open.return_value = True
            _insights.main()
            return mock_paxel, mock_upload

    def test_init_runs_12_paxel_calls(self):
        summaries = [_make_summary(sessions=i + 1) for i in range(12)]
        upload_rets = [f"/r/{i}" for i in range(12)]
        mock_paxel, _ = self._run_init(summaries, upload_rets)
        self.assertEqual(mock_paxel.call_count, 12)

    def test_init_uploads_all_nonempty(self):
        summaries = [_make_summary(sessions=i + 1) for i in range(12)]
        upload_rets = [f"/r/{i}" for i in range(12)]
        _, mock_upload = self._run_init(summaries, upload_rets)
        self.assertEqual(mock_upload.call_count, 12)

    def test_init_skips_empty_months(self):
        # 12 months but first 2 are empty
        summaries = (
            [_make_summary(sessions=0)] * 2
            + [_make_summary(sessions=i + 1) for i in range(10)]
        )
        upload_rets = [f"/r/{i}" for i in range(10)]
        _, mock_upload = self._run_init(summaries, upload_rets)
        self.assertEqual(mock_upload.call_count, 10)

    def test_init_paxel_calls_include_since_until(self):
        summaries = [_make_summary(sessions=1) for _ in range(12)]
        upload_rets = [f"/r/{i}" for i in range(12)]
        mock_paxel, _ = self._run_init(summaries, upload_rets)
        for i, c in enumerate(mock_paxel.call_args_list):
            args = c[0][1]
            since_args = [a for a in args if a.startswith("--since=")]
            until_args = [a for a in args if a.startswith("--until=")]
            self.assertEqual(len(since_args), 1, f"call {i} missing --since")
            self.assertEqual(len(until_args), 1, f"call {i} missing --until")


class TestForceModeConcurrentBudgetViolation(unittest.TestCase):
    """Fix 3 (persist-recompute-grade-inputs review remediation): --force /
    --backfill run the CONCURRENT ThreadPoolExecutor branch (mode != "auto"),
    which -- unlike the sequential auto-mode loops -- called `fut.result()`
    with no `except PayloadTooLarge`. A budget violation on any one of the
    parallel months therefore died on an unhandled traceback: no `error:
    <label> upload failed:` line naming the offending month, no `uploaded
    N/M months` summary for the months that DID succeed, and (web mode) the
    raise happened before push_event("done")/server.shutdown(), hanging the
    browser UI and leaking the local HTTP server."""

    def test_console_force_mode_budget_violation_exits_nonzero_not_uncaught(self):
        from gnomon.upload.mirdash import PayloadTooLarge
        argv = ["--force", "--no-open", "--console"]
        tokens = [f"t{i}" for i in range(1, 13)]
        summaries = [_make_summary(sessions=i + 1) for i in range(12)]
        # Exactly one of the 12 concurrent uploads hits the budget guard; the
        # other 11 succeed. Which physical month gets the exception is
        # irrelevant to this test -- the ThreadPoolExecutor submits all 12
        # upfront regardless of iteration order in the `as_completed` loop.
        upload_rets = (
            [PayloadTooLarge("950000 bytes over 921600 bytes")]
            + [f"/r/{i}" for i in range(11)]
        )
        with (
            patch.object(_upload_pipeline, "_capture_cli_token", return_value=(tokens, [])),
            patch.object(_insights, "_check_latest_cli_release", return_value=_RELEASE_CURRENT),
            # main() now offers the retention config on a real interactive run;
            # stub it out like every other side effect here (it would otherwise
            # prompt on stdin and write the developer's ~/.claude/settings.json).
            patch.object(_upload_pipeline, "offer_retention_config"),
            patch.object(_upload_pipeline, "webbrowser") as mock_wb,
            patch.object(_mirdash, "_run_paxel", side_effect=summaries) as mock_paxel,
            patch.object(_mirdash, "_upload_summary", side_effect=upload_rets) as mock_upload,
            patch.object(_insights.os.path, "isfile", return_value=True),
            patch.object(_insights.sys, "argv", ["xl-ai-insights"] + argv),
        ):
            mock_wb.open.return_value = True
            exit_code = None
            try:
                _insights.main()
            except SystemExit as exc:
                exit_code = exc.code
            except PayloadTooLarge:
                self.fail(
                    "PayloadTooLarge escaped main() uncaught -- the concurrent "
                    "(--force) upload path must catch it, not crash with a raw "
                    "traceback that skips the exit-code/summary reporting")
        self.assertEqual(mock_paxel.call_count, 12)
        self.assertEqual(mock_upload.call_count, 12)
        self.assertEqual(exit_code, 1)

    def test_web_force_mode_budget_violation_still_pushes_done_and_shuts_down(self):
        from gnomon.upload.mirdash import PayloadTooLarge
        server = MagicMock()
        server.url = "http://localhost:8799"
        server.history = {"state": "legacy", "months": []}
        tokens = [f"t{i}" for i in range(1, 13)]
        upload_results = (
            [PayloadTooLarge("950000 bytes over 921600 bytes")]
            + [f"/r/{i}" for i in range(11)]
        )
        with (
            patch("gnomon.cli.upload_pipeline.ProgressServer", return_value=server),
            patch.object(_upload_pipeline, "_wait_for_auth_tokens", return_value=tokens),
            patch.object(_insights, "_check_latest_cli_release", return_value=_RELEASE_CURRENT),
            # main() now offers the retention config on a real interactive run;
            # stub it out like every other side effect here (it would otherwise
            # prompt on stdin and write the developer's ~/.claude/settings.json).
            patch.object(_upload_pipeline, "offer_retention_config"),
            patch.object(_upload_pipeline.webbrowser, "open", return_value=True),
            patch.object(_insights.os.path, "isfile", return_value=True),
            patch.object(_upload_pipeline, "_upload_window_web", side_effect=upload_results) as mock_upload_window,
        ):
            exit_code = None
            try:
                _insights.main(["--force", "--no-open"])
            except SystemExit as exc:
                exit_code = exc.code
            except PayloadTooLarge:
                self.fail(
                    "PayloadTooLarge escaped _main_web uncaught -- push_event('done') "
                    "and server.shutdown() must still run, or the browser UI hangs "
                    "and the local HTTP server is never torn down")
        self.assertEqual(mock_upload_window.call_count, 12)
        self.assertTrue(
            server.shutdown.called,
            "server must be torn down even when a concurrent upload hits the budget guard")
        done_events = [c.args[1] for c in server.push_event.call_args_list if c.args[0] == "done"]
        self.assertTrue(done_events, "push_event('done') must still fire so the browser UI doesn't hang")
        self.assertEqual(exit_code, 1)


class TestForceDirectiveInUploadedPayload(unittest.TestCase):
    """`--force` must cross the wire, not just steer gnomon's local plan.

    mirdash's /api/gnomon/ingest route is a field-by-field zod whitelist that
    forwards a TOP-LEVEL `force` boolean to the ingestBuildMetrics mutation,
    whose anti-degradation guard reads `!args.force`. Without `force` in the
    posted body the guard rejects any payload a stored row beats on
    completeness and still answers HTTP 200 -- so the recovery hatch fails
    silently exactly when Claude Code's shrinking 30-day retention makes a
    fresh force upload carry FEWER sessions than the stored row.

    The key is a sibling of `context` and `coverage` (matching how
    gnomon/output/summary.py attaches `coverage`), and is sent ONLY when true:
    the route types it optional and reads `!args.force`, so an explicit
    `false` is indistinguishable from an absent key -- omitting it keeps every
    auto/backfill payload byte-identical to what shipped before.
    """

    def _run_console(self, argv, summaries, tokens, uploaded=None):
        """Run main() in console mode; return the list of posted summary dicts."""
        if uploaded is None:
            uploaded = []
        posted = []

        def capture_upload(mirdash_base, token, summary):
            posted.append(summary)
            return "/r/x"

        with (
            patch.object(_upload_pipeline, "_capture_cli_token", return_value=(tokens, uploaded)),
            patch.object(_insights, "_check_latest_cli_release", return_value=_RELEASE_CURRENT),
            patch.object(_upload_pipeline, "offer_retention_config"),
            patch.object(_upload_pipeline, "webbrowser") as mock_wb,
            patch.object(_mirdash, "_run_paxel", side_effect=list(summaries)),
            patch.object(_mirdash, "_upload_summary", side_effect=capture_upload),
            patch.object(_insights.os.path, "isfile", return_value=True),
            patch.object(_insights.sys, "argv", ["xl-ai-insights"] + argv),
            patch.object(_upload_pipeline, "default_producible_coverage_for", return_value=(2, 999)),
        ):
            mock_wb.open.return_value = True
            try:
                _insights.main()
            except SystemExit:
                pass
        return posted

    def test_force_mode_posts_top_level_force_true_on_every_month(self):
        posted = self._run_console(
            argv=["--force", "--no-open", "--console"],
            summaries=[_make_summary(sessions=i + 1) for i in range(12)],
            tokens=[f"t{i}" for i in range(12)],
        )
        self.assertEqual(len(posted), 12)
        for summary in posted:
            self.assertIs(summary.get("force"), True)

    def test_force_key_is_a_sibling_of_context_not_nested_inside_it(self):
        """mirdash whitelists `force` at the TOP level of summarySchema; a nested
        copy would be dropped by the whitelist and never reach the mutation."""
        posted = self._run_console(
            argv=["--force", "--no-open", "--console"],
            summaries=[_make_summary(sessions=5)] + [_make_summary(sessions=0)] * 11,
            tokens=[f"t{i}" for i in range(12)],
        )
        self.assertEqual(len(posted), 1)
        self.assertIn("force", posted[0])
        self.assertNotIn("force", posted[0]["context"])

    def test_auto_mode_posts_no_force_key_at_all(self):
        """No regression: a normal run's payload must stay exactly as before --
        not `force: False`, but no `force` key whatsoever."""
        posted = self._run_console(
            argv=["--no-open", "--console"],
            summaries=[_make_summary(sessions=5)],
            tokens=["tok1"],
            uploaded=_current_only_uploaded(datetime.date.today()),
        )
        self.assertEqual(len(posted), 1)
        self.assertNotIn("force", posted[0])

    def test_backfill_mode_posts_no_force_key_at_all(self):
        """--backfill is an explicit re-upload of N months, NOT a force: it must
        keep obeying the server's anti-degradation guard."""
        posted = self._run_console(
            argv=["--backfill=3", "--no-open", "--console"],
            summaries=[_make_summary(sessions=i + 1) for i in range(3)],
            tokens=["t1", "t2", "t3"],
        )
        self.assertEqual(len(posted), 3)
        for summary in posted:
            self.assertNotIn("force", summary)

    def test_upload_window_stamps_force_alongside_window_months(self):
        """Unit level (console helper): the force stamp lands next to the
        existing context.window_months stamp, before the budget check."""
        posted = []

        def capture_upload(mirdash_base, token, summary):
            posted.append(summary)
            return "/r/1"

        with (
            patch.object(_mirdash, "_run_paxel", return_value=_make_summary(sessions=4)),
            patch.object(_mirdash, "_upload_summary", side_effect=capture_upload),
        ):
            _mirdash._upload_window(
                "https://mirdash.example", "tok", "/tmp/paxel.py", [],
                "2025-03-01", "2025-04-01", "2025-03", False, True,
                force=True,
            )
        self.assertEqual(len(posted), 1)
        self.assertIs(posted[0]["force"], True)
        self.assertEqual(posted[0]["context"]["window_months"], _mirdash._DEFAULT_WINDOW_MONTHS)

    def test_upload_window_web_stamps_force(self):
        posted = []

        def capture_upload(mirdash_base, token, summary):
            posted.append(summary)
            return "/r/1"

        with (
            patch.object(_mirdash, "_run_paxel", return_value=_make_summary(sessions=4)),
            patch.object(_mirdash, "_upload_summary", side_effect=capture_upload),
        ):
            _mirdash._upload_window_web(
                "https://mirdash.example", "tok", "/tmp/paxel.py", [],
                "2025-03-01", "2025-04-01", "2025-03", False, MagicMock(), 0, 1,
                force=True,
            )
        self.assertEqual(len(posted), 1)
        self.assertIs(posted[0]["force"], True)

    def test_upload_window_helpers_default_to_no_force_key(self):
        """Default (no force kwarg) leaves the payload untouched -- the replay /
        recompute payload shape is unchanged for every non-force caller."""
        posted = []

        def capture_upload(mirdash_base, token, summary):
            posted.append(summary)
            return "/r/1"

        with (
            patch.object(_mirdash, "_run_paxel", return_value=_make_summary(sessions=4)),
            patch.object(_mirdash, "_upload_summary", side_effect=capture_upload),
        ):
            _mirdash._upload_window(
                "https://mirdash.example", "tok", "/tmp/paxel.py", [],
                "2025-03-01", "2025-04-01", "2025-03", False, True,
            )
            _mirdash._upload_window_web(
                "https://mirdash.example", "tok", "/tmp/paxel.py", [],
                "2025-03-01", "2025-04-01", "2025-03", False, MagicMock(), 0, 1,
            )
        self.assertEqual(len(posted), 2)
        for summary in posted:
            self.assertNotIn("force", summary)


class TestForcePlanReasonDrivesPayloadDirective(unittest.TestCase):
    """The stamped value is derived from the per-month plan REASON returned by
    plan_upload, not from the global `mode` string. Today the two agree by
    construction (plan_upload's force branch labels every anchor 'force', and
    no other branch ever emits 'force'), but binding the payload to the reason
    means a future mixed plan cannot silently mark non-force months as force."""

    def test_only_months_planned_as_force_get_the_directive(self):
        posted = []

        def capture_upload(mirdash_base, token, summary):
            posted.append((summary["context"]["date_range"], summary.get("force")))
            return "/r/x"

        today = datetime.date.today()
        anchors = [label for _, _, label in month_windows(12, today, 1)]
        # A plan where only ONE anchor carries reason 'force'; every other month
        # is a plain 'gap'. Only the force-labelled month may be stamped.
        forced = anchors[3]
        plan = [(a, "force" if a == forced else "gap") for a in anchors]

        with (
            patch.object(_upload_pipeline, "_capture_cli_token",
                         return_value=([f"t{i}" for i in range(12)], [])),
            patch.object(_insights, "_check_latest_cli_release", return_value=_RELEASE_CURRENT),
            patch.object(_upload_pipeline, "offer_retention_config"),
            patch.object(_upload_pipeline, "webbrowser") as mock_wb,
            patch.object(_upload_pipeline, "plan_upload", return_value=plan),
            patch.object(_mirdash, "_run_paxel",
                         side_effect=[_make_summary(sessions=i + 1) for i in range(12)]),
            patch.object(_mirdash, "_upload_summary", side_effect=capture_upload),
            patch.object(_insights.os.path, "isfile", return_value=True),
            patch.object(_insights.sys, "argv",
                         ["xl-ai-insights", "--force", "--no-open", "--console"]),
            patch.object(_upload_pipeline, "default_producible_coverage_for", return_value=(2, 999)),
        ):
            mock_wb.open.return_value = True
            try:
                _insights.main()
            except SystemExit:
                pass

        self.assertEqual(len(posted), 12)
        stamped = [flag for _, flag in posted if flag is True]
        self.assertEqual(len(stamped), 1)


class TestHeadlessAuthCleanExit(unittest.TestCase):
    """No-browser environments (headless/CI/SSH) must skip cleanly, never fail the job.

    README documents: "If the browser can't open (headless/CI) or the auth times out,
    the command prints a warning and exits cleanly — nothing is uploaded." So a
    webbrowser.open() that returns False or raises must exit 0 with no upload, mirroring
    the auth-timeout path — not exit 1.
    """

    def _run_headless(self, *, raises):
        with (
            patch.object(_upload_pipeline, "_capture_cli_token") as mock_capture,
            patch.object(_insights, "_check_latest_cli_release", return_value=_RELEASE_CURRENT),
            # main() now offers the retention config on a real interactive run;
            # stub it out like every other side effect here (it would otherwise
            # prompt on stdin and write the developer's ~/.claude/settings.json).
            patch.object(_upload_pipeline, "offer_retention_config"),
            patch.object(_upload_pipeline, "webbrowser") as mock_wb,
            patch.object(_upload_pipeline, "_run_paxel") as mock_paxel,
            patch.object(_upload_pipeline, "_upload_summary") as mock_upload,
            patch.object(_insights.os.path, "isfile", return_value=True),
            patch.object(_insights.sys, "argv", ["xl-ai-insights", "--no-open", "--console"]),
        ):
            if raises:
                mock_wb.open.side_effect = RuntimeError("no display")
            else:
                mock_wb.open.return_value = False
            with self.assertRaises(SystemExit) as ctx:
                _insights.main()
            return ctx.exception, mock_capture, mock_paxel, mock_upload

    def test_browser_returns_false_exits_zero_no_upload(self):
        exc, mock_capture, mock_paxel, mock_upload = self._run_headless(raises=False)
        self.assertEqual(exc.code, 0, "no-browser must exit cleanly (0), not fail the job")
        mock_capture.assert_not_called()  # never even waited for an auth callback
        mock_paxel.assert_not_called()
        mock_upload.assert_not_called()

    def test_browser_open_raises_exits_zero_no_upload(self):
        exc, mock_capture, mock_paxel, mock_upload = self._run_headless(raises=True)
        self.assertEqual(exc.code, 0)
        mock_capture.assert_not_called()
        mock_paxel.assert_not_called()
        mock_upload.assert_not_called()


# ---------------------------------------------------------------------------
# Failure-mode plumbing: report-url sentinels, dir-flag absolutization
# ---------------------------------------------------------------------------


class TestIsReportUrl(unittest.TestCase):
    def test_real_url_is_report_url(self):
        self.assertTrue(_is_report_url("/report/abc"))

    def test_none_is_not_report_url(self):
        self.assertFalse(_is_report_url(None))

    def test_paxel_error_sentinel_is_not_report_url(self):
        self.assertFalse(_is_report_url(_PAXEL_ERROR))

    def test_upload_error_sentinel_is_not_report_url(self):
        self.assertFalse(_is_report_url(_UPLOAD_ERROR))

    def test_archive_only_result_is_not_a_successful_report_upload(self):
        self.assertFalse(
            _is_report_url({"outcome": "archived_only", "reportUrl": "/metrics"})
        )


class TestUploadWindowWebSentinels(unittest.TestCase):
    """_upload_window_web distinguishes paxel failure / empty / upload failure / success."""

    def _call(self, run_paxel_return=None, run_paxel_side=None, upload_side=None):
        server = MagicMock()
        with (
            patch.object(_mirdash, "_run_paxel",
                         return_value=run_paxel_return, side_effect=run_paxel_side),
            patch.object(_mirdash, "_upload_summary", side_effect=upload_side),
        ):
            from gnomon.upload.mirdash import _upload_window_web
            return _upload_window_web(
                "https://m", "tok", "/paxel.py", [], "2025-12-01", "2026-01-01",
                "2025-12", False, server, 0, 1,
            )

    def test_paxel_failure_returns_paxel_error_sentinel(self):
        self.assertEqual(self._call(run_paxel_return=None), _PAXEL_ERROR)

    def test_empty_summary_returns_none(self):
        empty = _make_summary(sessions=0)
        self.assertIsNone(self._call(run_paxel_return=empty))

    def test_upload_exception_returns_upload_error_sentinel(self):
        good = _make_summary(sessions=5)
        result = self._call(run_paxel_return=good, upload_side=RuntimeError("boom"))
        self.assertEqual(result, _UPLOAD_ERROR)

    def test_success_returns_report_url(self):
        good = _make_summary(sessions=5)
        result = self._call(run_paxel_return=good, upload_side=["/report/m"])
        self.assertEqual(result, "/report/m")

    def test_archive_only_pushes_guarded_instead_of_uploaded(self):
        server = MagicMock()
        archived = {"outcome": "archived_only", "reportUrl": "/metrics"}
        with (
            patch.object(_mirdash, "_run_paxel", return_value=_make_summary(sessions=5)),
            patch.object(_mirdash, "_upload_summary", return_value=archived),
        ):
            from gnomon.upload.mirdash import _upload_window_web

            result = _upload_window_web(
                "https://m", "tok", "/paxel.py", [], "2025-12-01", "2026-01-01",
                "2025-12", False, server, 0, 1,
            )

        events = [call.args[0] for call in server.push_event.call_args_list]
        self.assertEqual(result, archived)
        self.assertIn("guarded", events)
        self.assertNotIn("uploaded", events)

    def _events(self, **kw):
        """Run _upload_window_web and return the list of pushed event types."""
        server = MagicMock()
        with (
            patch.object(_mirdash, "_run_paxel",
                         return_value=kw.get("run_paxel_return"),
                         side_effect=kw.get("run_paxel_side")),
            patch.object(_mirdash, "_upload_summary", side_effect=kw.get("upload_side")),
        ):
            from gnomon.upload.mirdash import _upload_window_web
            _upload_window_web(
                "https://m", "tok", "/paxel.py", [], "2025-12-01", "2026-01-01",
                "2025-12", False, server, 0, 1,
            )
        return [c.args[0] for c in server.push_event.call_args_list]

    def test_paxel_failure_pushes_error_not_skipped(self):
        # paxel error must surface as a failure (error_msg), not a skip — the UI
        # reserves "skipped" for genuinely empty windows.
        events = self._events(run_paxel_return=None)
        self.assertIn("error_msg", events)
        self.assertNotIn("skipped", events)

    def test_empty_summary_pushes_skipped(self):
        events = self._events(run_paxel_return=_make_summary(sessions=0))
        self.assertIn("skipped", events)
        self.assertNotIn("error_msg", events)

    def test_upload_failure_pushes_error_msg(self):
        events = self._events(run_paxel_return=_make_summary(sessions=5),
                              upload_side=RuntimeError("boom"))
        self.assertIn("error_msg", events)


class TestUploadWindowPayloadTooLargeReraises(unittest.TestCase):
    """A PayloadTooLarge budget violation must propagate out of _upload_window /
    _upload_window_web, not collapse into the generic _UPLOAD_ERROR sentinel the
    existing bare `except Exception` swallows every other upload failure into."""

    def test_upload_window_reraises_payload_too_large(self):
        from gnomon.upload.mirdash import _upload_window, PayloadTooLarge
        with (
            patch.object(_mirdash, "_run_paxel", return_value=_make_summary(sessions=5)),
            patch.object(_mirdash, "_upload_summary",
                         side_effect=PayloadTooLarge("950000 bytes over 921600 bytes")),
        ):
            with self.assertRaises(PayloadTooLarge):
                _upload_window(
                    "https://m", "tok", "/paxel.py", [], "2025-12-01", "2026-01-01",
                    "2025-12", False, True,
                )

    def test_upload_window_web_pushes_error_and_reraises_payload_too_large(self):
        from gnomon.upload.mirdash import _upload_window_web, PayloadTooLarge
        server = MagicMock()
        with (
            patch.object(_mirdash, "_run_paxel", return_value=_make_summary(sessions=5)),
            patch.object(_mirdash, "_upload_summary",
                         side_effect=PayloadTooLarge("950000 bytes over 921600 bytes")),
        ):
            with self.assertRaises(PayloadTooLarge):
                _upload_window_web(
                    "https://m", "tok", "/paxel.py", [], "2025-12-01", "2026-01-01",
                    "2025-12", False, server, 0, 1,
                )
        events = [c.args[0] for c in server.push_event.call_args_list]
        self.assertIn("error_msg", events)
        error_payload = next(c.args[1] for c in server.push_event.call_args_list
                             if c.args[0] == "error_msg")
        self.assertIn("950000", error_payload["message"])


class TestAbsolutizeDirFlags(unittest.TestCase):
    def test_relative_dir_flag_made_absolute(self):
        out = _absolutize_dir_flags(["--claude-dir=./backup/.claude"])
        self.assertEqual(out[0], "--claude-dir=" + os.path.abspath("./backup/.claude"))
        self.assertTrue(out[0].split("=", 1)[1].startswith("/"))

    def test_absolute_dir_flag_unchanged(self):
        out = _absolutize_dir_flags(["--codex-dir=/abs/path"])
        self.assertEqual(out, ["--codex-dir=/abs/path"])

    def test_home_dir_flag_expanded(self):
        out = _absolutize_dir_flags(["--gemini-dir=~/x"])
        self.assertEqual(out[0], "--gemini-dir=" + os.path.abspath(os.path.expanduser("~/x")))

    def test_non_dir_flags_and_sources_untouched(self):
        args = ["claude", "--mirdash-base=https://m", "--quiet"]
        self.assertEqual(_absolutize_dir_flags(args), args)


if __name__ == "__main__":
    unittest.main()
