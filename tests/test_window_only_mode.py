"""GNOMON_WINDOW_ONLY=1: a test mode that scores the requested window and skips the trend
and self-heal months. The scored window must come out identical, and nothing may upload."""
import io
import json
import os
import shutil
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stdout
from datetime import datetime
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paxel  # noqa: E402
from gnomon import gnomon as gnomon_api  # noqa: E402
from gnomon.cli import local, upload_pipeline  # noqa: E402

ON = {local.WINDOW_ONLY_ENV: "1"}


def _session(sid, day, mtime):
    """One eligible change session (two code files) with a passing test after, dated `day`."""
    lines = [{"type": "user", "sessionId": sid, "cwd": "/repo", "gitBranch": "feat/x",
              "timestamp": f"{day}T09:59:00.000Z", "message": {"role": "user", "content": "go"}}]
    calls = [("Write", {"file_path": "/repo/src/app.py", "content": "x = 1\n"}, "ok"),
             ("Write", {"file_path": "/repo/src/util.py", "content": "y = 2\n"}, "ok"),
             ("Bash", {"command": "pytest -q"}, "1 passed")]
    for i, (tool, inp, out) in enumerate(calls):
        ts = f"{day}T10:0{i}:00.000Z"
        base = {"sessionId": sid, "cwd": "/repo", "gitBranch": "feat/x", "timestamp": ts}
        lines.append({**base, "type": "assistant", "message": {
            "role": "assistant", "model": "claude-opus-4-8",
            "content": [{"type": "tool_use", "id": f"{sid}-{i}", "name": tool, "input": inp}]}})
        lines.append({**base, "type": "user", "message": {"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": f"{sid}-{i}", "content": out, "is_error": False}]}})
    return lines, mtime


class _Run:
    """Runs the local pipeline on a two-month corpus: the scored month and the one before."""

    def __init__(self, case):
        self.tmp = tempfile.mkdtemp(prefix="gnomon-window-only-")
        case.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        proj = os.path.join(self.tmp, "claude", "proj")
        os.makedirs(proj)
        for sid, day in (("old", "2026-05-12"), ("now", "2026-06-10"), ("now2", "2026-06-11")):
            path = os.path.join(proj, f"{sid}.jsonl")
            lines, _ = _session(sid, day, None)
            with open(path, "w") as fh:
                fh.write("\n".join(json.dumps(x) for x in lines) + "\n")
            stamp = time.mktime(datetime.fromisoformat(day + "T12:00:00").timetuple())
            os.utime(path, (stamp, stamp))
        self.empty = tempfile.mkdtemp(prefix="gnomon-window-only-empty-")
        case.addCleanup(shutil.rmtree, self.empty, ignore_errors=True)

    def __call__(self, env):
        out = tempfile.mkdtemp(prefix="out-", dir=self.tmp)
        e = self.empty
        dirs = dict(
            BASE=os.path.join(self.tmp, "claude"),
            CODEX_DIR=os.path.join(e, "codex"), GEMINI_DIR=os.path.join(e, "gemini"),
            ANTIGRAVITY_CLI_DIR=os.path.join(e, "ag"), ANTIGRAVITY_IDE_DIR=os.path.join(e, "agi"),
            ANTIGRAVITY_DB=os.path.join(e, "nope.vscdb"), PI_DIR=os.path.join(e, "pi"),
            OPENCODE_DIR=os.path.join(e, "opencode"),
            CURSOR_DIR=os.path.join(e, "cursor", "projects"),
            CURSOR_DB=os.path.join(e, "cursor", "state.vscdb"),
        )
        argv = ["paxel.py", "--summary", "--include-low-volume", "--no-open",
                "--since=2026-06-01", "--until=2026-06-30"]
        with mock.patch.dict(os.environ, env), \
                mock.patch.multiple(paxel, OUT_DIR=out, **dirs), \
                mock.patch("gnomon.coverage.HISTORY_PATH", os.path.join(self.tmp, "no-history")), \
                mock.patch.object(sys, "argv", argv), \
                mock.patch.object(local, "trend_months", wraps=local.trend_months) as trend, \
                redirect_stdout(io.StringIO()):
            paxel.main()
        with open(os.path.join(out, "stats.json"), encoding="utf-8") as fh:
            stats = json.load(fh)
        summary = os.path.join(out, "summary.json")
        return stats, os.path.exists(summary), trend.call_count


class ScoredWindow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        run = _Run(cls)
        cls.full, cls.full_summary, cls.full_trend = run({})
        cls.fast, cls.fast_summary, cls.fast_trend = run(ON)

    @classmethod
    def addCleanup(cls, fn, *args, **kwargs):
        cls._cleanups = getattr(cls, "_cleanups", []) + [(fn, args, kwargs)]

    @classmethod
    def tearDownClass(cls):
        for fn, args, kwargs in getattr(cls, "_cleanups", []):
            fn(*args, **kwargs)

    def test_the_scored_window_is_identical(self):
        from gnomon.scoring.aq import compute_aq
        self.assertEqual(self.full["behavior"]["eligible_change_sessions"], 2)
        self.assertEqual(self.full["behavior"]["test_covered_change_sessions"], 2)
        for key in ("behavior", "volume", "tools"):
            self.assertIn(key, self.full)
            self.assertEqual(self.fast[key], self.full[key], key)
        self.assertEqual(compute_aq(self.fast), compute_aq(self.full))

    def test_the_month_before_is_not_read(self):
        self.assertEqual(self.full["corpus"]["files_parsed"], 3)
        self.assertEqual(self.fast["corpus"]["files_parsed"], 2)

    def test_the_monthly_block_holds_only_the_scored_month(self):
        self.assertGreater(len(self.full["monthly_noticed_stats"]), 1)
        self.assertEqual([m["month"] for m in self.fast["monthly_noticed_stats"]], ["2026-06"])

    def test_no_trend_months_are_built(self):
        self.assertEqual(self.full_trend, 1)
        self.assertEqual(self.fast_trend, 0)

    def test_no_summary_is_written(self):
        self.assertTrue(self.full_summary)
        self.assertFalse(self.fast_summary)


class SelfHeal(unittest.TestCase):
    def test_the_self_heal_window_collapses_to_the_scored_one(self):
        since = datetime(2026, 6, 1).astimezone()
        self.assertIsNotNone(local._self_heal_since(since))
        with mock.patch.dict(os.environ, ON):
            self.assertIsNone(local._self_heal_since(since))


class NoUpload(unittest.TestCase):
    def test_the_upload_pipeline_refuses_before_any_side_effect(self):
        self.assertEqual(upload_pipeline._require_pipeline_inputs(
            None, "https://dash.example", "auto", 1), "https://dash.example")
        with mock.patch.dict(os.environ, ON):
            with self.assertRaises(SystemExit) as raised:
                upload_pipeline._require_pipeline_inputs(None, "https://dash.example", "auto", 1)
        self.assertIn(local.WINDOW_ONLY_ENV, str(raised.exception))

    def test_the_python_api_refuses_to_upload(self):
        api = gnomon_api.Gnomon(dashboard_url="https://dash.example")
        with mock.patch.object(gnomon_api, "_upload_summary") as upload:
            api.upload({}, "token")
            self.assertEqual(upload.call_count, 1)
            with mock.patch.dict(os.environ, ON), self.assertRaises(SystemExit):
                api.upload({}, "token")
            self.assertEqual(upload.call_count, 1)

    def test_the_python_api_does_not_analyze_for_an_upload(self):
        with mock.patch.dict(os.environ, ON), \
                mock.patch.object(local, "main") as main, self.assertRaises(RuntimeError):
            gnomon_api.Gnomon().analyze()
        main.assert_not_called()

    def test_only_the_value_1_turns_it_on(self):
        for value in ("", "0", "true", "yes"):
            with mock.patch.dict(os.environ, {local.WINDOW_ONLY_ENV: value}):
                self.assertFalse(local.window_only(), value)


if __name__ == "__main__":
    unittest.main()
