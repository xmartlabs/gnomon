"""Local auth fallback never exposes credential-bearing URLs to progress readers."""

import contextlib
import http.server
import io
import json
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
from unittest.mock import patch

from gnomon.cli import upload_pipeline
from gnomon.upload import auth
from gnomon.upload.progress_server import ProgressServer

PRIVATE_URL = "https://dashboard.example/cli-auth?team_token=dummyteamsecret&redirect_uri=http%3A%2F%2F127.0.0.1%3A8799%2Fcallback%3Fstate%3Dprivate-nonce"


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, msg, headers, newurl):
        return None


def redirect_location(url, headers=None):
    request = urllib.request.Request(url, headers=headers or {})
    try:
        urllib.request.build_opener(NoRedirect).open(request, timeout=3)
    except urllib.error.HTTPError as exc:
        return exc.code, exc.headers.get("Location")
    raise AssertionError("Expected a redirect or denial")


class TestProgressAuthBoundary(unittest.TestCase):
    def setUp(self):
        self.server = ProgressServer(port=0, auth_url=PRIVATE_URL)
        self.port = self.server._server.server_port
        self.base = f"http://127.0.0.1:{self.port}"

    def tearDown(self):
        self.server.shutdown(delay=0)

    def test_html_only_exposes_local_signin_link_and_fallback_preserves_prefill(self):
        with urllib.request.urlopen(self.base + "/callback", timeout=3) as response:
            page = response.read().decode()
        self.assertNotIn("dummyteamsecret", page)
        self.assertNotIn("private-nonce", page)
        self.assertIn('href="/signin"', page)
        self.assertEqual(redirect_location(self.base + "/signin"), (302, PRIVATE_URL))

    def test_renewal_uses_private_redirect_without_putting_url_in_event_history(self):
        renewed = PRIVATE_URL + "&count=2"
        self.server.begin_auth("private-nonce", renewed)
        self.server.push_event("signin_needed", {"authUrl": "/signin"})
        self.assertEqual(redirect_location(self.base + "/signin"), (302, renewed))
        events = json.dumps(self.server._history)
        self.assertNotIn("private-nonce", events)
        self.assertNotIn("dummyteamsecret", events)

    def test_foreign_origins_and_hosts_are_denied_but_loopback_origins_work(self):
        for path in ("/events", "/signin"):
            with self.subTest(path=path):
                request = urllib.request.Request(self.base + path, headers={"Origin": "https://attacker.example"})
                with self.assertRaises(urllib.error.HTTPError) as error:
                    urllib.request.urlopen(request, timeout=3)
                self.assertEqual(error.exception.code, 403)
        self.assertEqual(redirect_location(self.base + "/signin", {"Host": "attacker.example"})[0], 403)
        for hostname in ("localhost", "127.0.0.1"):
            self.assertEqual(redirect_location(self.base + "/signin", {"Origin": f"http://{hostname}:{self.port}"}),
                             (302, PRIVATE_URL))
        self.assertEqual(redirect_location(self.base + "/signin", {"Origin": "null"})[0], 403)

    def test_same_origin_events_have_no_wildcard_cors(self):
        self.server.push_event("plan", {})
        request = urllib.request.Request(self.base + "/events", headers={"Origin": self.base})
        with urllib.request.urlopen(request, timeout=3) as response:
            self.assertIsNone(response.headers.get("Access-Control-Allow-Origin"))
            self.assertEqual(response.readline(), b"event: plan\n")
            self.assertEqual(response.readline(), b"data: {}\n")


class TestConsoleAuthBoundary(unittest.TestCase):
    def test_local_fallback_redirect_preserves_private_auth_url_without_logging_it(self):
        listeners, threads, results, errors, opened_urls = [], [], [], [], []
        factory = http.server.HTTPServer
        output = io.StringIO()

        def bind(*args, **kwargs):
            listener = factory(*args, **kwargs)
            listeners.append(listener)
            return listener

        def browser_open(url):
            opened_urls.append(url)
            port = listeners[0].server_port
            base = f"http://127.0.0.1:{port}"
            callback = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)["redirect_uri"][0]
            state = urllib.parse.parse_qs(urllib.parse.urlsplit(callback).query)["state"][0]

            def send():
                try:
                    results.append(redirect_location(base + "/signin"))
                    results.append(redirect_location(base + "/signin", {"Origin": "https://attacker.example"}))
                except Exception as exc:
                    errors.append(exc)
                finally:
                    try:
                        with urllib.request.urlopen(base + "/callback?" + urllib.parse.urlencode({"token": "fresh", "state": state}), timeout=3) as response:
                            response.read()
                    except Exception as exc:
                        errors.append(exc)
            thread = threading.Thread(target=send)
            threads.append(thread)
            thread.start()
            return True

        with patch.object(auth.http.server, "HTTPServer", side_effect=bind), \
                patch.object(upload_pipeline.webbrowser, "open", side_effect=browser_open), \
                patch.object(upload_pipeline.secrets, "token_urlsafe", return_value="private-nonce"), \
                patch.object(upload_pipeline, "_DEFERRED_AUTH_TIMEOUT", 2), \
                contextlib.redirect_stdout(output):
            answer = upload_pipeline._console_sign_in("https://dashboard.example", 0, 1,
                                                     {"team_token": "dummyteamsecret"}, True, "gnomon", True)
        for thread in threads:
            thread.join(timeout=3)
            self.assertFalse(thread.is_alive())
        self.assertEqual(errors, [])
        self.assertIn("team_token=dummyteamsecret", opened_urls[0])
        self.assertEqual(answer[0], ["fresh"])
        self.assertEqual(results[0][0], 302)
        self.assertIn("team_token=dummyteamsecret", results[0][1])
        self.assertEqual(results[1][0], 403)
        self.assertNotIn("dummyteamsecret", output.getvalue())
        self.assertNotIn("private-nonce", output.getvalue())
        self.assertIn("/signin", output.getvalue())
        self.assertIn(str(listeners[0].server_port), output.getvalue())


if __name__ == "__main__":
    unittest.main()
