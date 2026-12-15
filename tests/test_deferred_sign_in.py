"""Force and backfill sign in only after every month is analysed.

Upload tokens expire 15 minutes after sign-in, and a busy user's months can take
longer than that to analyse, so signing in first made every upload fail with 401.
"""

import contextlib
import io
import unittest
from unittest.mock import MagicMock, patch

from gnomon.cli import upload_pipeline
from gnomon.upload.auth import _DEFERRED_AUTH_TIMEOUT
from gnomon.upload.mirdash import _Analyzed

CREDS = {"team_token": "T0K", "name": "Ada", "email": "ada@example.com"}
SUMMARY = {"window": {"since": "2026-12-01"}}


class TestConsoleForceSignsInAfterAnalysis(unittest.TestCase):
    def _run(self, credentials=None):
        calls = []

        def analyse(mirdash_base, token, *a, **k):
            calls.append(("analyse", token))
            return (_Analyzed(dict(SUMMARY)), None)

        def request(*a, **k):
            calls.append(("sign_in",))
            return (["tok"], {"state": "legacy", "months": []})

        def post(mirdash_base, token, label, summary):
            calls.append(("upload", token))
            return ("/uploaded?next=x", summary)

        out = io.StringIO()
        with patch.object(upload_pipeline, "_upload_window", side_effect=analyse), \
                patch.object(upload_pipeline, "_post_window", side_effect=post), \
                patch.object(upload_pipeline, "_request_cli_tokens", side_effect=request), \
                patch.object(upload_pipeline, "_capture_cli_token", side_effect=request) as capture, \
                patch.object(upload_pipeline, "webbrowser") as wb, \
                patch.object(upload_pipeline.os.path, "isfile", return_value=True), \
                contextlib.redirect_stdout(out):
            wb.open.return_value = True
            upload_pipeline._main_console(
                [], "https://dashboard.example", "backfill", 1, [], True, False, False,
                credentials=credentials, brand="gnomon",
            )
        return calls, capture, out.getvalue()

    def test_team_token_signs_in_after_analysis(self):
        calls, _, out = self._run(CREDS)
        self.assertEqual(calls, [("analyse", None), ("sign_in",), ("upload", "tok")])
        self.assertIn("uploaded 1/1 months", out)

    def test_browser_sign_in_waits_an_hour_after_analysis(self):
        calls, capture, out = self._run()
        self.assertEqual(calls, [("analyse", None), ("sign_in",), ("upload", "tok")])
        self.assertEqual(capture.call_args.kwargs["timeout"], _DEFERRED_AUTH_TIMEOUT)
        self.assertIn("Sign in to upload: https://dashboard.example/cli-auth", out)


class TestWebForceSignsInAfterAnalysis(unittest.TestCase):
    def test_progress_page_first_sign_in_after_analysis(self):
        calls = []
        server = MagicMock()
        server.url = "http://localhost:8799"
        server.push_event.side_effect = lambda kind, data: calls.append(("event", kind))
        server.arm.side_effect = lambda: calls.append(("arm",))

        def analyse(mirdash_base, token, *a, **k):
            calls.append(("analyse", token))
            return _Analyzed(dict(SUMMARY))

        def wait(server, port, timeout=None):
            calls.append(("sign_in", timeout))
            return ["tok"]

        def post(mirdash_base, token, label, summary, server, index, total):
            calls.append(("upload", token))
            return "/uploaded?next=x"

        with patch.object(upload_pipeline, "ProgressServer", return_value=server) as progress, \
                patch.object(upload_pipeline, "_upload_window_web", side_effect=analyse), \
                patch.object(upload_pipeline, "_post_window_web", side_effect=post), \
                patch.object(upload_pipeline, "_wait_for_auth_tokens", side_effect=wait), \
                patch.object(upload_pipeline, "webbrowser") as wb, \
                patch.object(upload_pipeline.os.path, "isfile", return_value=True), \
                contextlib.redirect_stdout(io.StringIO()):
            wb.open.return_value = True
            upload_pipeline._main_web(
                [], "https://dashboard.example", "backfill", 1, [], True, True, False,
                brand="gnomon",
            )

        self.assertEqual(wb.open.call_args_list[0].args[0], "http://localhost:8799")
        self.assertIn("/cli-auth", wb.open.call_args_list[1].args[0])
        self.assertFalse(progress.call_args.kwargs["armed"])
        steps = [c for c in calls if c[0] != "event" or c[1] in ("plan", "signin_needed", "signed_in")]
        self.assertEqual(steps, [
            ("event", "plan"), ("analyse", None), ("arm",), ("event", "signin_needed"),
            ("sign_in", _DEFERRED_AUTH_TIMEOUT), ("event", "signed_in"), ("upload", "tok"),
        ])


class TestProgressServerIgnoresCallbacksUntilArmed(unittest.TestCase):
    def test_callback_before_arm_is_ignored(self):
        import urllib.request
        from gnomon.upload.progress_server import ProgressServer

        server = ProgressServer(port=8797, armed=False)
        try:
            urllib.request.urlopen(f"{server.url}/callback?token=planted", timeout=5).read()
            self.assertIsNone(server.wait_for_auth(timeout=0.2))
            server.arm()
            urllib.request.urlopen(f"{server.url}/callback?token=real", timeout=5).read()
            self.assertEqual(server.wait_for_auth(timeout=2), ["real"])
        finally:
            server.shutdown(delay=0)


if __name__ == "__main__":
    unittest.main()
