"""Signing the CLI in with TEAM_TOKEN, a name and an email, without a browser."""

import contextlib
import io
import json
import unittest
import urllib.error
import urllib.parse
from unittest.mock import MagicMock, patch

from tests._retention import isolate_retention_preflight as setUpModule  # noqa: F401

CREDS = {"team_token": "T0K", "name": "Ada", "email": "ada@example.com"}
HISTORY = {
    "outcome": "valid",
    "months": [{"monthKey": "2026-05", "uploadedAt": 1, "scoreContractId": "c1"}],
}


def _response(payload):
    resp = MagicMock()
    resp.read.return_value = json.dumps(payload).encode("utf-8")
    resp.__enter__.return_value = resp
    resp.__exit__.return_value = False
    return resp


def _http_error(status, payload):
    return urllib.error.HTTPError(
        "https://dashboard.example/api/cli-auth", status, "err", {},
        io.BytesIO(json.dumps(payload).encode("utf-8")),
    )


class TestRequestCliTokens(unittest.TestCase):
    def test_posts_the_credentials_and_returns_tokens_and_history(self):
        from gnomon.upload.auth import _request_cli_tokens

        with patch("urllib.request.urlopen",
                   return_value=_response({"tokens": ["a", "b"], "uploaded_history": HISTORY})) as urlopen:
            tokens, history = _request_cli_tokens("https://dashboard.example", CREDS, 2)

        self.assertEqual(tokens, ["a", "b"])
        self.assertEqual(history["state"], "valid")
        self.assertEqual(history["months"][0]["monthKey"], "2026-05")
        req = urlopen.call_args.args[0]
        self.assertEqual(req.full_url, "https://dashboard.example/api/cli-auth")
        self.assertEqual(req.get_method(), "POST")
        self.assertEqual(req.get_header("Accept"), "application/json")
        self.assertEqual(
            urllib.parse.parse_qs(req.data.decode("utf-8")),
            {"team_token": ["T0K"], "name": ["Ada"], "email": ["ada@example.com"], "count": ["2"]},
        )

    def test_a_rejected_token_returns_no_tokens_and_says_why(self):
        from gnomon.upload.auth import _request_cli_tokens

        out = io.StringIO()
        with patch("urllib.request.urlopen",
                   side_effect=_http_error(401, {"error": "Invalid team token"})), \
                contextlib.redirect_stdout(out):
            tokens, _ = _request_cli_tokens("https://dashboard.example", CREDS, 1)

        self.assertIsNone(tokens)
        self.assertIn("Invalid team token", out.getvalue())
        self.assertNotIn("T0K", out.getvalue())

    def test_a_server_without_the_json_sign_in_is_reported(self):
        from gnomon.upload.auth import _request_cli_tokens

        out = io.StringIO()
        with patch("urllib.request.urlopen",
                   side_effect=_http_error(400, {"error": "redirect_uri must be a loopback URL"})), \
                contextlib.redirect_stdout(out):
            tokens, _ = _request_cli_tokens("https://dashboard.example", CREDS, 1)

        self.assertIsNone(tokens)
        self.assertIn("redirect_uri", out.getvalue())

    def test_a_network_error_returns_no_tokens(self):
        from gnomon.upload.auth import _request_cli_tokens

        out = io.StringIO()
        with patch("urllib.request.urlopen", side_effect=urllib.error.URLError("down")), \
                contextlib.redirect_stdout(out):
            tokens, _ = _request_cli_tokens("https://dashboard.example", CREDS, 1)
        self.assertIsNone(tokens)


class TestConsolePipelineWithCredentials(unittest.TestCase):
    def _run(self, credentials, *, tokens=(["tok"], {"state": "legacy", "months": []})):
        from gnomon.cli import upload_pipeline

        out = io.StringIO()
        with patch.object(upload_pipeline, "_request_cli_tokens", return_value=tokens) as request, \
                patch.object(upload_pipeline, "_capture_cli_token",
                             return_value=(None, {"state": "legacy", "months": []})) as capture, \
                patch.object(upload_pipeline, "webbrowser") as wb, \
                patch.object(upload_pipeline, "_upload_window", return_value=("/uploaded?next=x", None)), \
                patch.object(upload_pipeline.os.path, "isfile", return_value=True), \
                contextlib.redirect_stdout(out):
            wb.open.return_value = True
            try:
                upload_pipeline._main_console(
                    [], "https://dashboard.example", "backfill", 1, [], True, False, False,
                    credentials=credentials, brand="gnomon",
                )
                code = 0
            except SystemExit as exc:
                code = exc.code
        return request, capture, wb, out.getvalue(), code

    def test_full_credentials_skip_the_browser_and_upload(self):
        request, capture, wb, out, code = self._run(CREDS)
        request.assert_called_once_with("https://dashboard.example", CREDS, 1)
        capture.assert_not_called()
        wb.open.assert_not_called()
        self.assertEqual(code, 0)
        self.assertIn("uploaded 1/1 months", out)
        self.assertIn("Report ready: https://dashboard.example/uploaded?next=x", out)
        self.assertNotIn("T0K", out)

    def test_rejected_credentials_exit_nonzero_without_uploading(self):
        _, _, wb, out, code = self._run(CREDS, tokens=(None, {"state": "legacy", "months": []}))
        self.assertEqual(code, 1)
        wb.open.assert_not_called()
        self.assertIn("nothing was analysed or shared", out)

    def test_token_alone_prefills_the_browser_form(self):
        _, capture, wb, _, _ = self._run({"team_token": "T 0K", "name": "", "email": ""})
        auth_url = wb.open.call_args_list[0].args[0]
        query = urllib.parse.parse_qs(urllib.parse.urlparse(auth_url).query)
        self.assertEqual(query["team_token"], ["T 0K"])
        capture.assert_called_once()

    def test_no_credentials_leave_the_token_out_of_the_url(self):
        _, _, wb, _, _ = self._run(None)
        self.assertNotIn("team_token", wb.open.call_args_list[0].args[0])


class TestWebPipelinePrefill(unittest.TestCase):
    def test_token_alone_prefills_the_browser_form(self):
        from gnomon.cli import upload_pipeline

        server = MagicMock()
        with patch.object(upload_pipeline, "ProgressServer", return_value=server) as progress, \
                patch.object(upload_pipeline, "webbrowser") as wb, \
                patch.object(upload_pipeline, "_wait_for_auth_tokens", return_value=None), \
                contextlib.redirect_stdout(io.StringIO()), self.assertRaises(SystemExit):
            wb.open.return_value = True
            upload_pipeline._main_web(
                [], "https://dashboard.example", "force", 1, [], True, True, False,
                credentials={"team_token": "T0K", "name": "", "email": ""}, brand="gnomon",
            )
        auth_url = wb.open.call_args.args[0]
        self.assertEqual(progress.call_args.kwargs["auth_url"], auth_url)
        self.assertEqual(urllib.parse.parse_qs(urllib.parse.urlparse(auth_url).query)["team_token"], ["T0K"])


if __name__ == "__main__":
    unittest.main()
