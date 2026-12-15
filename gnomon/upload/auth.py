import html
import http.server
import json
import time
import urllib.parse

from gnomon.upload.mirdash import _history_from_query


def _tokens_from_query(parsed_qs):
    """Extract a list of tokens from a parse_qs result dict.

    Looks for 'tokens' first (JSON array); falls back to single 'token'.
    Returns [] if neither is present.  Never raises.
    """
    # Try the batch key first
    raw_tokens = (parsed_qs.get("tokens") or [""])[0]
    if raw_tokens:
        try:
            tokens = json.loads(raw_tokens)
            if isinstance(tokens, list) and tokens:
                return [str(t) for t in tokens]
        except Exception:
            pass  # malformed JSON — fall through to single-token path

    # Fall back to single token
    token = (parsed_qs.get("token") or [""])[0]
    if token:
        return [token]
    return []


# How long _capture_cli_token waits for the browser auth callback before giving up.
_SHARE_AUTH_TIMEOUT = 120
# Web mode keeps a live progress page that offers in-page re-login, so the
# server must outlive a single missed callback. Give the user time to notice,
# close a stray tab, and sign in again without the callback landing on a dead
# port. The user can always Ctrl-C to abort sooner.
_WEB_AUTH_TIMEOUT = 600
# Expired upload tokens may need a browser round-trip after a long analysis.
# An active browser session completes it automatically; allow time to sign back in.
_DEFERRED_AUTH_TIMEOUT = 3600


_SUCCESS_PAGE_TEMPLATE = b"""\
<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__BRAND_TITLE__ \xe2\x80\x94 authenticated</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Space+Grotesk:wght@500;700&family=Outfit:wght@400;500;600&family=JetBrains+Mono:wght@500&display=swap" rel="stylesheet">
<style>
  :root{
    --bg-base:#1a1f27; --bg-surface:#222831; --bg-elev:#2a3038;
    --text-primary:#f0f0f0; --text-secondary:#c7cacf; --text-muted:#85888f;
    --border:rgba(255,255,255,.078); --accent:#ee1a64; --purple:#5d5fee;
  }
  *{box-sizing:border-box;margin:0;padding:0}
  html,body{height:100%}
  body{
    background:var(--bg-base);color:var(--text-primary);
    font-family:'Outfit',system-ui,sans-serif;min-height:100vh;
    display:flex;align-items:center;justify-content:center;
    position:relative;overflow:hidden;
  }
  body::before{content:"";position:absolute;top:-30%;right:-10%;width:60vw;height:60vw;
    border-radius:50%;background:radial-gradient(circle,rgba(238,26,100,.16),transparent 60%);
    filter:blur(40px);pointer-events:none}
  body::after{content:"";position:absolute;bottom:-30%;left:-10%;width:55vw;height:55vw;
    border-radius:50%;background:radial-gradient(circle,rgba(93,95,238,.14),transparent 60%);
    filter:blur(40px);pointer-events:none}
  .card{position:relative;z-index:1;width:100%;max-width:460px;margin:24px;
    background:var(--bg-surface);border:1px solid var(--border);border-radius:20px;
    padding:44px 40px;box-shadow:0 2px 8px rgba(0,0,0,.24),0 18px 42px rgba(0,0,0,.28);
    text-align:center}
  .brand{display:flex;align-items:center;justify-content:center;gap:9px;
    font-family:'Space Grotesk',sans-serif;font-weight:700;font-size:15px;
    letter-spacing:-.01em;color:var(--text-secondary);margin-bottom:30px}
  .brand .dot{width:9px;height:9px;border-radius:50%;
    background:linear-gradient(135deg,var(--accent),var(--purple))}
  .check{width:64px;height:64px;border-radius:50%;margin:0 auto 22px;
    display:flex;align-items:center;justify-content:center;
    background:rgba(238,26,100,.12);border:1px solid rgba(238,26,100,.25);
    box-shadow:0 0 0 6px rgba(238,26,100,.05)}
  .check svg{width:30px;height:30px;stroke:var(--accent);stroke-width:2.5;fill:none;
    stroke-linecap:round;stroke-linejoin:round}
  h1{font-family:'Space Grotesk',sans-serif;font-weight:700;font-size:26px;
    letter-spacing:-.02em;margin-bottom:12px}
  p.sub{font-size:14.5px;line-height:1.55;color:var(--text-secondary);margin-bottom:26px}
  .term{display:flex;align-items:center;justify-content:center;gap:10px;
    background:var(--bg-elev);border:1px solid var(--border);border-radius:12px;
    padding:13px 16px;font-size:13px;color:var(--text-secondary);
    font-family:'JetBrains Mono',monospace}
  .term svg{width:15px;height:15px;stroke:var(--purple);stroke-width:2;fill:none;
    stroke-linecap:round;stroke-linejoin:round;flex:none}
  .foot{margin-top:22px;font-size:12px;line-height:1.5;color:var(--text-muted)}
  .foot b{color:var(--text-secondary);font-weight:600}
</style>
</head>
<body>
  <div class="card">
    <div class="brand"><span class="dot"></span> __BRAND_LINE__</div>
    <div class="check"><svg viewBox="0 0 24 24"><path d="M20 6L9 17l-5-5"/></svg></div>
    <h1>You\xe2\x80\x99re authenticated</h1>
    <p class="sub">Signed in with your XL account. Close this tab and head back to your terminal \xe2\x80\x94 it\xe2\x80\x99s computing your build profile and sharing it now.</p>
    <div class="term"><svg viewBox="0 0 24 24"><polyline points="4 17 10 11 4 5"/><line x1="12" y1="19" x2="20" y2="19"/></svg> Return to your terminal</div>
    <div class="foot"><b>Prompts and file contents stay on your machine.</b> Only <code>summary.json</code>, a usage statistics summary, is uploaded.</div>
  </div>
</body>
</html>
"""


def _render_success_page(brand="xl-ai-insights"):
    """Render the authentication success page for a caller's brand."""
    brand = str(brand or "xl-ai-insights")
    escaped_brand = html.escape(brand)
    brand_line = f"{brand} · mirdash" if brand == "xl-ai-insights" else brand
    return (
        _SUCCESS_PAGE_TEMPLATE.replace(b"__BRAND_TITLE__", escaped_brand.encode("utf-8"))
        .replace(b"__BRAND_LINE__", html.escape(brand_line).encode("utf-8"))
    )


def _loopback_request_allowed(headers, port):
    """Keep the local UI and credential redirect out of foreign browser origins."""
    hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
    origin = headers.get("Origin")
    return (headers.get("Host") in hosts
            and (origin is None or origin in {f"http://{host}" for host in hosts}))


def _capture_cli_token(port=8799, timeout=_SHARE_AUTH_TIMEOUT, *, brand="xl-ai-insights",
                       expected_state=None, on_listening=None, signin_url=None):
    """Start a one-shot HTTP server on 127.0.0.1:<port>.

    Waits up to *timeout* seconds for a single GET /callback?token=<JWT>
    (and optionally tokens=<url-encoded JSON array>).

    Returns a tuple (tokens, history) where tokens is a list of token strings
    on success (at least one element) or None on timeout or error, and history
    has an explicit valid, unavailable, legacy, or malformed state.
    """
    import http.server

    captured = {}

    class _Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            if not _loopback_request_allowed(self.headers, self.server.server_port):
                self.send_error(403)
                return
            parsed = urllib.parse.urlparse(self.path)
            if parsed.path == "/signin" and signin_url:
                self.send_response(302)
                self.send_header("Location", signin_url)
                self.send_header("Cache-Control", "no-store")
                self.send_header("Referrer-Policy", "no-referrer")
                self.end_headers()
                return
            params = urllib.parse.parse_qs(parsed.query)
            tokens = _tokens_from_query(params)
            if (parsed.path == "/callback" and tokens
                    and (expected_state is None or params.get("state") == [expected_state])):
                captured["tokens"] = tokens
                captured["history"] = _history_from_query(params)
                body = _render_success_page(brand)
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            else:
                self.send_response(404)
                self.end_headers()

        def log_message(self, fmt, *args):  # noqa: suppress access log
            pass

    try:
        server = http.server.HTTPServer(("127.0.0.1", port), _Handler)
        server.timeout = 1  # poll interval for the outer loop
    except OSError as exc:
        print(f"  warning: could not bind localhost:{port} for auth callback: {exc}")
        return (None, {"state": "legacy", "months": []})

    deadline = time.time() + timeout
    try:
        if signin_url:
            print(f"  Sign in to upload: http://127.0.0.1:{server.server_port}/signin")
        if on_listening is not None:
            on_listening()
        while "tokens" not in captured:
            if time.time() > deadline:
                print(f"  warning: timed out waiting for auth callback after {timeout}s")
                return (None, {"state": "legacy", "months": []})
            server.handle_request()
    finally:
        server.server_close()

    return (
        captured.get("tokens"),
        captured.get("history") or {"state": "legacy", "months": []},
    )


_LEGACY_HISTORY = {"state": "legacy", "months": []}


def _request_cli_tokens(base_url, credentials, count):
    """Sign in with TEAM_TOKEN, a name and an email, without a browser.

    POSTs the same fields as the /cli-auth form to /api/cli-auth with
    ``Accept: application/json``, so the dashboard answers with the tokens and
    the upload history as JSON instead of redirecting to a loopback callback.

    Returns (tokens, history) like _capture_cli_token: tokens is None when the
    server refuses the sign-in or cannot be reached, after printing why. The
    team token is never printed.
    """
    import urllib.error
    import urllib.request

    body = urllib.parse.urlencode({
        "team_token": credentials["team_token"],
        "name": credentials["name"],
        "email": credentials["email"],
        "count": str(count),
    }).encode("utf-8")
    req = urllib.request.Request(
        f"{base_url}/api/cli-auth",
        data=body,
        headers={
            "Accept": "application/json",
            "Content-Type": "application/x-www-form-urlencoded",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        try:
            message = json.loads(exc.read().decode("utf-8", errors="replace")).get("error")
        except Exception:
            message = None
        print(f"  error: the dashboard refused the sign-in ({exc.code}): {message or exc.reason}")
        return (None, dict(_LEGACY_HISTORY))
    except Exception as exc:
        print(f"  error: could not reach the dashboard to sign in: {exc}")
        return (None, dict(_LEGACY_HISTORY))

    tokens = data.get("tokens") if isinstance(data, dict) else None
    if not isinstance(tokens, list) or not tokens:
        print("  error: the dashboard answered the sign-in without upload tokens")
        return (None, dict(_LEGACY_HISTORY))
    history = data.get("uploaded_history")
    parsed = {"uploaded_history": [json.dumps(history)]} if history is not None else {}
    return ([str(t) for t in tokens], _history_from_query(parsed))


_ORIGINAL_CAPTURE_CLI_TOKEN = _capture_cli_token


def _wait_for_auth_tokens(server, port, timeout=None):
    """Prefer progress-server auth, but keep legacy token mocks usable in tests.

    Always returns just the token list (not history) — the ProgressServer path
    stores history on the server; the mock path stashes it there too.
    """
    if _capture_cli_token is not _ORIGINAL_CAPTURE_CLI_TOKEN:
        result = _capture_cli_token(port=port, timeout=timeout or _SHARE_AUTH_TIMEOUT)
        # Normalize: updated mocks return (tokens, history); legacy mocks return list.
        if isinstance(result, tuple):
            tokens, history = result
            if isinstance(history, dict) and "state" in history:
                server._upload_history = history
                server._uploaded = (
                    history.get("months", []) if history.get("state") == "valid" else []
                )
            else:
                server._upload_history = {"state": "legacy", "months": []}
                server._uploaded = history if isinstance(history, list) else []
        else:
            tokens = result
            server._upload_history = {"state": "legacy", "months": []}
            server._uploaded = []
        return tokens
    return server.wait_for_auth(timeout=timeout or _WEB_AUTH_TIMEOUT)
