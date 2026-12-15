"""Renew expired upload tokens without repeating analysis or delaying initial login."""

import base64
import contextlib
import io
import http.server
import json
import time
import threading
import unittest
import urllib.parse
import urllib.error
import urllib.request
from unittest.mock import MagicMock, patch

from gnomon.cli import upload_pipeline
from gnomon.upload import auth, mirdash
from gnomon.upload.progress_server import ProgressServer

CREDS = {"team_token": "T0K", "name": "Ada", "email": "ada@example.com"}
SUMMARY = {"context": {"total_sessions": 1, "date_range": ["2026-12-01", "2026-12-02"]}}


def token(exp, email="ada@example.com"):
    payload = base64.urlsafe_b64encode(json.dumps({"exp": exp, "email": email}).encode()).decode().rstrip("=")
    return "e30." + payload + ".signature"


class TestTokenRenewal(unittest.TestCase):
    def run_pipeline(self, *, web=False, expires=False, credentials=None, renewed=None,
                     mode="backfill", upload_error=None, after_analysis=None, upload_hook=None, months=1):
        calls = []
        clock = [1000]
        initial, fresh = token(1100), token(3000) if renewed is None else renewed
        tokens = iter([[initial] * months, ([fresh] * months if not isinstance(fresh, list) else fresh) if fresh else None])
        self.signin_options = []
        self.output = io.StringIO()
        server_url = "http://localhost:8799"
        server = MagicMock()
        server.history = {"state": "legacy", "months": []}
        server.url = server_url

        def signin(*a, **kw):
            calls.append("signin")
            self.signin_options.append(kw)
            answer = next(tokens)
            return answer if web else (answer, server.history)

        def analyze(*a, **kw):
            calls.append("analyze")
            clock[0] = after_analysis if after_analysis is not None else (1200 if expires else 1050)
            return json.loads(json.dumps(SUMMARY))

        def upload(base, jwt, summary):
            calls.append(("upload", jwt))
            if upload_hook:
                upload_hook(clock, jwt, calls)
            if upload_error:
                raise upload_error
            return "/uploaded?next=x"

        with patch.object(upload_pipeline, "ProgressServer", return_value=server), \
                patch.object(upload_pipeline, "_wait_for_auth_tokens", side_effect=signin), \
                patch.object(upload_pipeline, "_capture_cli_token", side_effect=signin), \
                patch.object(upload_pipeline, "_request_cli_tokens", side_effect=signin), \
                patch.object(upload_pipeline, "webbrowser") as browser, \
                patch.object(upload_pipeline.secrets, "token_urlsafe", return_value="private-nonce"), \
                patch.object(upload_pipeline, "_UPLOAD_CONCURRENCY", 1), \
                patch.object(upload_pipeline.os.path, "isfile", return_value=True), \
                patch.object(upload_pipeline, "plan_upload", return_value=[("2026-12-01", "force")]), \
                patch.object(upload_pipeline, "windows_for_anchors", return_value=[("2026-12-01", "2027-01-01", "2026-12")]), \
                patch.object(mirdash, "_run_paxel", side_effect=analyze), \
                patch.object(mirdash, "_upload_summary", side_effect=upload), \
                patch.object(time, "time", side_effect=lambda: clock[0]), \
                contextlib.redirect_stdout(self.output):
            browser.open.return_value = True
            main = upload_pipeline._main_web if web else upload_pipeline._main_console
            try:
                main([], "https://dashboard.example", mode, months, [], True, True, False,
                     credentials=credentials)
                exit_code = 0
            except SystemExit as exc:
                exit_code = exc.code
        return calls, browser, server, exit_code

    def test_valid_tokens_keep_initial_login_and_upload_without_reopening(self):
        for web in (False, True):
            with self.subTest(web=web):
                calls, browser, _, code = self.run_pipeline(web=web)
                self.assertEqual(calls, ["signin", "analyze", ("upload", token(1100))])
                self.assertEqual(browser.open.call_count, 1)
                self.assertEqual(code, 0)

    def test_expired_tokens_reauthenticate_without_reanalyzing(self):
        for web, credentials in ((False, None), (True, None), (False, CREDS)):
            with self.subTest(web=web, team=bool(credentials)):
                calls, browser, server, code = self.run_pipeline(web=web, expires=True, credentials=credentials)
                self.assertEqual(calls, ["signin", "analyze", "signin", ("upload", token(3000))])
                self.assertEqual(code, 0)
                if web:
                    server.begin_auth.assert_called_once()
                    url = browser.open.call_args.args[0]
                    callback = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)["redirect_uri"][0]
                    self.assertIn("state=", callback)

    def test_changed_identity_or_timeout_never_uploads(self):
        for web in (False, True):
            for fresh in (token(3000, "other@example.com"), "", token(900)):
                with self.subTest(web=web, fresh=fresh):
                    calls, _, _, code = self.run_pipeline(web=web, expires=True, renewed=fresh)
                    self.assertEqual(calls, ["signin", "analyze", "signin"])
                    self.assertNotEqual(code, 0)

    def test_expiry_is_advisory_and_unknown_tokens_are_not_renewed(self):
        self.assertTrue(callable(getattr(mirdash, "_token_expired", None)))
        with patch.object(time, "time", return_value=1000):
            self.assertFalse(mirdash._token_expired("opaque"))
            self.assertFalse(mirdash._token_expired(token(1001)))
            self.assertTrue(mirdash._token_expired(token(1000)))
            for exp in (None, "900", True, float("nan"), float("inf")):
                self.assertFalse(mirdash._token_expired(token(exp)))
            self.assertFalse(mirdash._token_expired("x.!not-base64!.z"))

    def test_force_and_auto_also_renew_after_initial_login(self):
        for mode in ("force", "auto"):
            for web in (False, True):
                with self.subTest(mode=mode, web=web):
                    calls, _, _, code = self.run_pipeline(mode=mode, web=web, expires=True)
                    self.assertEqual(calls, ["signin", "analyze", "signin", ("upload", token(3000))])
                    self.assertEqual(code, 0)

    def test_generic_401_does_not_trigger_renewal(self):
        for web in (False, True):
            with self.subTest(web=web):
                error = urllib.error.HTTPError("https://dashboard.example", 401, "Invalid token", {}, None)
                calls, _, _, code = self.run_pipeline(web=web, upload_error=error)
                self.assertEqual(calls, ["signin", "analyze", ("upload", token(1100))])
                self.assertNotEqual(code, 0)

    def test_renewal_does_not_publish_team_token_or_state(self):
        for web in (False, True):
            with self.subTest(web=web):
                _, browser, server, code = self.run_pipeline(web=web, expires=True,
                                                            credentials={"team_token": "dummyteamsecret"})
                public = self.output.getvalue() + repr(server.push_event.call_args_list)
                self.assertNotIn("dummyteamsecret", public)
                self.assertNotIn("private-nonce", public)
                self.assertIn("/signin", public)
                self.assertIn("team_token=dummyteamsecret", browser.open.call_args_list[0].args[0])
                self.assertEqual(code, 0)

    def test_near_expiry_renews_before_posting(self):
        for web in (False, True):
            with self.subTest(web=web):
                calls, _, _, code = self.run_pipeline(web=web, after_analysis=1080)
                self.assertEqual(calls, ["signin", "analyze", "signin", ("upload", token(3000))])
                self.assertEqual(code, 0)

    def test_wrapped_401_after_actual_expiry_renews_once_without_reanalysis(self):
        def expire_in_flight(clock, jwt, calls):
            if jwt == token(1100):
                clock[0] = 1200
                try:
                    raise urllib.error.HTTPError("https://dashboard.example", 401, "expired", {}, None)
                except urllib.error.HTTPError as exc:
                    raise RuntimeError("upload failed (HTTP 401)") from exc
        for web in (False, True):
            with self.subTest(web=web):
                calls, _, _, code = self.run_pipeline(web=web, upload_hook=expire_in_flight)
                self.assertEqual(calls, ["signin", "analyze", ("upload", token(1100)),
                                         "signin", ("upload", token(3000))])
                self.assertEqual(code, 0)

    def test_expiry_during_renewed_upload_fails_without_another_login(self):
        def expire_fresh_token(clock, jwt, calls):
            clock[0] = 4000
            try:
                raise urllib.error.HTTPError("https://dashboard.example", 401, "expired", {}, None)
            except urllib.error.HTTPError as exc:
                raise RuntimeError("upload failed (HTTP 401)") from exc
        for web in (False, True):
            with self.subTest(web=web):
                calls, _, _, code = self.run_pipeline(web=web, expires=True, upload_hook=expire_fresh_token)
                self.assertEqual(calls, ["signin", "analyze", "signin", ("upload", token(3000))])
                self.assertNotEqual(code, 0)

    def test_expiry_during_500_is_not_retried(self):
        def expire_in_flight(clock, jwt, calls):
            clock[0] = 1200
            try:
                raise urllib.error.HTTPError("https://dashboard.example", 500, "error", {}, None)
            except urllib.error.HTTPError as exc:
                raise RuntimeError("upload failed (HTTP 500)") from exc
        for web in (False, True):
            with self.subTest(web=web):
                calls, _, _, code = self.run_pipeline(web=web, upload_hook=expire_in_flight)
                self.assertEqual(calls, ["signin", "analyze", ("upload", token(1100))])
                self.assertNotEqual(code, 0)

    def test_renewed_batch_rechecks_each_token_and_fails_without_another_login(self):
        def slow_first_upload(clock, jwt, calls):
            clock[0] = 1400
        for web in (False, True):
            with self.subTest(web=web):
                calls, _, server, code = self.run_pipeline(web=web, expires=True, months=2,
                                                          renewed=[token(3000), token(1300)],
                                                          upload_hook=slow_first_upload)
                self.assertEqual(calls, ["signin", "analyze", "analyze", "signin", ("upload", token(3000))])
                self.assertNotEqual(code, 0)
                if web:
                    done = [c.args[1] for c in server.push_event.call_args_list if c.args[0] == "done"][-1]
                    self.assertEqual(done["failed"], 1)



class TestRenewalCallback(unittest.TestCase):
    def test_console_renewal_listens_before_opening_browser_and_rejects_stale_callback(self):
        events = []
        listener = []
        threads = []
        factory = http.server.HTTPServer

        def bind(*args, **kwargs):
            server = factory(*args, **kwargs)
            listener.append(server)
            events.append("bound")
            return server

        def open_browser(url):
            events.append("opened")
            if not listener:
                return False
            callback = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)["redirect_uri"][0]
            state = urllib.parse.parse_qs(urllib.parse.urlsplit(callback).query)["state"][0]
            base = "http://127.0.0.1:" + str(listener[0].server_port)

            def send():
                for query in ({"token": "stale"}, {"token": token(3000), "state": state}):
                    try:
                        with urllib.request.urlopen(base + "/callback?" + urllib.parse.urlencode(query)) as response:
                            response.read()
                    except urllib.error.HTTPError:
                        pass
            thread = threading.Thread(target=send)
            threads.append(thread)
            thread.start()
            return True

        with patch.object(auth.http.server, "HTTPServer", side_effect=bind), \
                patch.object(upload_pipeline.webbrowser, "open", side_effect=open_browser), \
                patch.object(upload_pipeline, "_DEFERRED_AUTH_TIMEOUT", 1), \
                contextlib.redirect_stdout(io.StringIO()):
            try:
                answer = upload_pipeline._console_sign_in("https://dashboard.example", 0, 1, None,
                                                         True, "gnomon", True)
            except SystemExit:
                answer = None
        for thread in threads:
            thread.join(timeout=2)
        self.assertEqual(events, ["bound", "opened"])
        self.assertEqual(answer[0], [token(3000)])

    def test_old_callback_cannot_satisfy_second_authentication(self):
        server = ProgressServer(port=0)
        base = "http://127.0.0.1:" + str(server._server.server_port)

        def callback(jwt, state=None):
            query = {"token": jwt}
            if state:
                query["state"] = state
            with urllib.request.urlopen(base + "/callback?" + urllib.parse.urlencode(query)) as response:
                response.read()

        try:
            callback("old")
            self.assertEqual(server.wait_for_auth(timeout=0), ["old"])
            server.begin_auth("new-state", "https://dashboard.example/cli-auth")
            callback("stale")
            self.assertIsNone(server.wait_for_auth(timeout=0))
            callback("fresh", "new-state")
            self.assertEqual(server.wait_for_auth(timeout=0), ["fresh"])
        finally:
            server.shutdown(delay=0)


if __name__ == "__main__":
    unittest.main()
