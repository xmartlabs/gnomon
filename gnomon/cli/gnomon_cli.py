"""Standalone CLI entry point for the generic Gnomon client."""

import os
import sys
import urllib.parse
from importlib import metadata as importlib_metadata

from gnomon.cli import freshness, local
from gnomon.cli.period import resolve_period
from gnomon.cli.upload_pipeline import (
    _has_full_credentials,
    _main_console,
    _main_web,
    _maybe_offer_retention,
    _print_static_dry_run_plan,
    _upload_retention_window,
)
from gnomon.upload.mirdash import (
    _absolutize_dir_flags,
    _cli_option_value,
    _resolve_output_dir,
    decide_mode,
    parse_window,
    resolve_dashboard_url,
)


_HELP_TEXT = """Usage:
    gnomon [source ...] [--local] [--dashboard-url=URL] [--window=N]
           [--team-token=TOKEN] [--name=NAME] [--email=EMAIL]
           [--no-open] [--quiet] [--verbose] [--console] [--output-dir=PATH]
           [--allow-stale-cli]
    gnomon --force | --dry-run | --backfill=N
    gnomon --help

    source        e.g. claude, codex, gemini -- same as paxel.py (default: all)
    --local       run local analysis only (no login, no upload; default: current calendar month)
    --since=DATE  local profile start (use without --until for full history from DATE)
    --until=DATE  local profile end day (inclusive)
    --last=SPAN   local profile rolling window (for example: 30d, 2w, 1m)
    --include-low-volume
                  include sources with fewer than 10 in-window sessions
    --dashboard-url=URL
                  dashboard URL used for authentication and upload
    --team-token=TOKEN
                  the team token (TEAM_TOKEN) to sign in with; env GNOMON_TEAM_TOKEN.
                  With --name and --email it uploads without opening a browser;
                  alone it prefills the browser sign-in form
    --name=NAME   your name for the sign-in; env GNOMON_NAME
    --email=EMAIL your email for the sign-in; env GNOMON_EMAIL
    --backfill[=N]
                  upload the last N months (default 6, max 12)
    --force       re-upload all months (ignores what has already been uploaded)
    --dry-run     show what would be uploaded (and why) without uploading anything
    --window=N    trailing window size in months for each uploaded point (default 1;
                  upload only, ignored with --local)
    --no-open     skip redirecting to the dashboard report at the end
    --quiet       only print errors and the final report URL
    --verbose     also show paxel's full stdout/stderr
    --console     show progress in the terminal instead of the browser
    --output-dir=PATH
                  copy final artifacts into PATH
    --allow-stale-cli
                  upload even when a newer gnomon release is published. Without it,
                  an installed gnomon that is not the latest release stops before
                  uploading and prints the command to update (--local runs and
                  runs from a checkout skip the check)
"""

# URL options also accept their value as the next token (see _cli_option_value).
# The removed --mirdash-base stays here so one that --dashboard-url outranks, or
# one with no value, is still dropped rather than forwarded to paxel.
_URL_OPTIONS = ("--dashboard-url", "--mirdash-base")
# Sign-in options and the environment variables behind them. They take a value
# like the URL options, and are never forwarded to paxel.
_CREDENTIAL_OPTIONS = {
    "team_token": ("--team-token", "GNOMON_TEAM_TOKEN"),
    "name": ("--name", "GNOMON_NAME"),
    "email": ("--email", "GNOMON_EMAIL"),
}
_VALUE_OPTIONS = _URL_OPTIONS + tuple(flag for flag, _ in _CREDENTIAL_OPTIONS.values())
# Wrapper options whose bare form is valid on its own (parse_backfill, parse_window,
# _resolve_output_dir), so only the flag itself is removed, never the next token.
_WRAPPER_VALUE_OPTIONS = ("--window", "--output-dir", "--backfill")
# Release-check override, shared with xl-ai-insights. A wrapper flag: never
# forwarded to paxel.
_ALLOW_STALE_FLAG = freshness.ALLOW_STALE_CLI_FLAG
_CLI_REFRESH_COMMAND = "uvx --refresh gnomon-cli"


def _without_options(argv, *, remove_flags=(), remove_options=()):
    """Remove wrapper flags and options from argv.

    ``--option=value`` and a bare ``--option`` are dropped for every option in
    ``remove_options``. Only URL and sign-in options also drop a separate value,
    and only when it does not start with ``--``, matching how
    ``_cli_option_value`` reads them.
    """
    result = []
    skip_value = False
    for index, arg in enumerate(argv):
        if skip_value:
            skip_value = False
            continue
        if arg in remove_flags:
            continue
        if any(arg.startswith(option + "=") for option in remove_options):
            continue
        if arg in remove_options:
            following = argv[index + 1] if index + 1 < len(argv) else None
            skip_value = (arg in _VALUE_OPTIONS and following is not None
                          and not str(following).startswith("--"))
            continue
        result.append(arg)
    return result


def _without_url_options(argv):
    """Drop every URL option form resolve_dashboard_url reads, value included."""
    return _without_options(argv, remove_options=_URL_OPTIONS)


def _local_argv(argv):
    local_argv = _without_options(
        argv,
        remove_flags={"--local", "--console", "--force", "--dry-run", _ALLOW_STALE_FLAG},
        remove_options=_VALUE_OPTIONS + _WRAPPER_VALUE_OPTIONS,
    )
    if "--summary" not in local_argv:
        local_argv.append("--summary")
    return local_argv


def _pipeline_argv(argv):
    wrapper_flags = {
        "--local", "--no-open", "--quiet", "--verbose", "--console",
        "--force", "--dry-run", "--summary", _ALLOW_STALE_FLAG,
    }
    forwarded = _without_options(
        argv,
        remove_flags=wrapper_flags,
        remove_options=_VALUE_OPTIONS + _WRAPPER_VALUE_OPTIONS,
    )
    return _absolutize_dir_flags(forwarded)


def _cli_version():
    try:
        return importlib_metadata.version("gnomon-cli")
    except importlib_metadata.PackageNotFoundError:
        return "dev"


def _announce_start(quiet, action):
    """Print one line before any slow work, so a long start never looks frozen."""
    if not quiet:
        print(f"  gnomon {_cli_version()} -- {action}", flush=True)


def _enforce_release(argv):
    """Stop an upload from an installed gnomon that is not the published release.

    Only uploads reach this: --local promises no network calls. Runs from a
    checkout are development runs and skip the check. An offline or failed
    lookup never blocks.
    """
    if not freshness.running_installed_release():
        return
    freshness.enforce_cli_freshness(
        freshness.check_latest_pypi_release(),
        command="gnomon",
        refresh_command=_CLI_REFRESH_COMMAND,
        # uvx users have no `gnomon` on PATH; same form as the refresh command.
        override_command="uvx gnomon-cli",
        purpose="before uploading metrics",
        abort_note="Aborted before auth/upload.",
        allow_stale=_ALLOW_STALE_FLAG in argv,
    )


def _resolve_credentials(argv):
    """Sign-in values from flags, else the environment; None without a team token.

    Each flag beats its environment variable. Name and email may be empty: then
    the token only prefills the browser form.
    """
    values = {}
    for key, (flag, env) in _CREDENTIAL_OPTIONS.items():
        values[key] = _cli_option_value(argv, flag) or os.environ.get(env, "").strip()
    return values if values["team_token"] else None


def main(argv=None):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(errors="replace")

    if argv is None:
        argv = sys.argv[1:]
    else:
        argv = list(argv)

    if "--help" in argv or "-h" in argv:
        print(_HELP_TEXT)
        raise SystemExit(0)

    quiet = "--quiet" in argv
    dry_run = "--dry-run" in argv
    output_dir = _resolve_output_dir(argv)

    if "--local" in argv:
        local_argv = _local_argv(argv)
        period = resolve_period(local_argv)
        _announce_start(quiet, "analyzing your AI sessions locally")
        _maybe_offer_retention(dry_run, quiet, local_argv,
                               default_window=(period.since, period.until))
        local.main(argv=local_argv, output_dir=output_dir)
        return

    window_months = parse_window(argv)
    mode, token_count = decide_mode(argv)

    if dry_run and mode in ("force", "backfill"):
        _print_static_dry_run_plan(mode, token_count, window_months)
        raise SystemExit(0)

    dashboard_url = resolve_dashboard_url(argv)
    if not dashboard_url:
        # Without a URL a normal run still produces the local report; --dry-run
        # promises no side effects, so it only reports the missing URL.
        if not dry_run:
            _announce_start(quiet, "analyzing your AI sessions locally")
            local.main(argv=_local_argv(argv), output_dir=output_dir)
        print(
            "dashboard URL required to upload; use --local or --dashboard-url=URL",
            file=sys.stderr,
        )
        raise SystemExit(1)

    _enforce_release(argv)
    _announce_start(quiet, "uploading to "
                    + (urllib.parse.urlparse(dashboard_url).netloc or dashboard_url))
    no_open = "--no-open" in argv
    verbose = "--verbose" in argv
    console = "--console" in argv
    credentials = _resolve_credentials(argv)
    # With every sign-in value known there is nothing to do in a browser.
    runner = _main_console if console or _has_full_credentials(credentials) else _main_web

    _maybe_offer_retention(dry_run, quiet, argv,
                           default_window=_upload_retention_window(token_count, window_months))
    return runner(
        argv=argv,
        mode=mode,
        token_count=token_count,
        paxel_forward=_pipeline_argv(argv),
        no_open=no_open,
        quiet=quiet,
        verbose=verbose,
        output_dir=output_dir,
        window_months=window_months,
        dry_run=dry_run,
        brand="gnomon",
        dashboard_url=dashboard_url,
        credentials=credentials,
    )


if __name__ == "__main__":
    main()
