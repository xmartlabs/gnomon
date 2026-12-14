"""Published-release check shared by the gnomon and xl-ai-insights entry points."""

import importlib.metadata
import json
import re
import urllib.request

from gnomon.config import _DISTRIBUTION_NAMES, installed_version

LATEST_CLI_RELEASE_URL = "https://api.github.com/repos/xmartlabs/gnomon/releases/latest"
# What `uvx gnomon-cli` installs. The release workflow creates the GitHub Release
# before it publishes to PyPI, so GitHub can name a version uvx cannot get yet.
PYPI_RELEASE_URL = "https://pypi.org/pypi/gnomon-cli/json"
_STABLE_VERSION = r"v?((?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*))"
ALLOW_STALE_CLI_FLAG = "--allow-stale-cli"


def release_result(status, current=None, latest=None, reason=None):
    return {"status": status, "current": current, "latest": latest, "reason": reason}


def parse_stable_release_tag(release_text):
    """Return normalized X.Y.Z from a stable GitHub Release tag, else None."""
    try:
        tag_name = json.loads(release_text).get("tag_name")
    except (AttributeError, json.JSONDecodeError, TypeError):
        return None
    if not isinstance(tag_name, str):
        return None
    match = re.fullmatch(_STABLE_VERSION, tag_name)
    return match.group(1) if match else None


def parse_pypi_version(project_text):
    """Return normalized X.Y.Z from PyPI's project JSON, else None."""
    try:
        version = json.loads(project_text).get("info", {}).get("version")
    except (AttributeError, json.JSONDecodeError, TypeError):
        return None
    if not isinstance(version, str):
        return None
    match = re.fullmatch(_STABLE_VERSION, version)
    return match.group(1) if match else None


def check_latest_pypi_release(timeout=1.5):
    return check_latest_cli_release(timeout, url=PYPI_RELEASE_URL, parse=parse_pypi_version)


def check_latest_cli_release(timeout=1.5, *, url=LATEST_CLI_RELEASE_URL, parse=parse_stable_release_tag):
    try:
        current = installed_version()
    except Exception as exc:
        return release_result("unknown", reason=f"current-version:{exc.__class__.__name__}")

    if not isinstance(current, str) or not current:
        return release_result("unknown", reason="current-version-missing")

    try:
        with urllib.request.urlopen(url, timeout=timeout) as response:
            latest_text = response.read().decode("utf-8")
    except Exception as exc:
        return release_result("unknown", current=current, reason=f"latest-fetch:{exc.__class__.__name__}")

    latest = parse(latest_text)
    if not latest:
        return release_result("unknown", current=current, reason="latest-version-missing")

    if current != latest:
        return release_result("mismatch", current=current, latest=latest)
    return release_result("current", current=current, latest=latest)


def running_installed_release():
    """True when the CLI runs from an installed package, not from a local checkout.

    A checkout run has no package metadata, or only a `*.egg-info` that a build
    left in the source tree (found because the checkout is on sys.path). A
    `pip install -e .` or `pip install .` of a local directory records `dir_info`
    in direct_url.json. All of these are development runs, so the release check
    leaves them alone. Installs from PyPI (what `uvx gnomon-cli` runs) or from a
    git tag write a `*.dist-info` and count as releases.
    """
    for name in _DISTRIBUTION_NAMES:
        try:
            distribution = importlib.metadata.distribution(name)
        except importlib.metadata.PackageNotFoundError:
            continue
        if not str(getattr(distribution, "_path", "")).endswith(".dist-info"):
            return False
        try:
            direct_url = json.loads(distribution.read_text("direct_url.json") or "{}")
        except (OSError, ValueError):
            direct_url = {}
        return not (isinstance(direct_url, dict) and "dir_info" in direct_url)
    return False


def enforce_cli_freshness(release, *, command, refresh_command, purpose, abort_note, allow_stale,
                          override_command=None):
    """Abort when `release` is a confirmed mismatch, unless `allow_stale` is set."""
    if release.get("status") != "mismatch":
        return

    print(f"\n  ! {command} is not running the published release\n")
    print(f"    Installed:        {release.get('current')}")
    print(f"    Published latest: {release.get('latest')}")
    print(f"\n  Use the latest stable release {purpose}.")
    print("\n  Run latest version:")
    print(f"      {refresh_command}")
    if allow_stale:
        print(f"\n  Continuing because {ALLOW_STALE_CLI_FLAG} was provided.")
        return
    print("\n  Override:")
    print(f"      {override_command or command} {ALLOW_STALE_CLI_FLAG} ...")
    print(f"\n  {abort_note}\n")
    raise SystemExit(1)
