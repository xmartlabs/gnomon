"""Score the local corpus with ONE installed gnomon version and write measure.json.

Runs inside that version's environment, so the version scores with its own code:

    uv run --no-project --with <spec> python -I measure.py --since S --until U --out DIR

`-I` keeps the working directory and this script's directory off sys.path, so a gnomon
checkout in the current directory can never shadow the installed version.
"""
import argparse
import json
import os
import re
import sys


_SHA = re.compile(r"[0-9a-f]{7,64}")


def commit_from_direct_url(text):
    """The commit a git install resolved to, from PEP 610 direct_url.json. Only the SHA
    leaves: the URL of a local install is a path on this machine."""
    try:
        data = json.loads(text or "")
    except ValueError:
        return None
    vcs = data.get("vcs_info") if isinstance(data, dict) else None
    commit = vcs.get("commit_id") if isinstance(vcs, dict) else None
    return commit if isinstance(commit, str) and _SHA.fullmatch(commit) else None


def installed_commit():
    """The commit of the gnomon this script runs under, so a moving ref like `main` still
    names the exact code it scored with. None for a PyPI or local install."""
    from importlib import metadata
    try:
        return commit_from_direct_url(metadata.distribution("gnomon-cli").read_text("direct_url.json"))
    except metadata.PackageNotFoundError:
        return None


def _axes(pillar):
    return [{
        "name": axis.get("name"),
        "weight": axis.get("weight"),
        "score": axis.get("score"),
        "normalized": axis.get("normalized_score"),
        "signals": axis.get("signals") or {},
    } for axis in pillar.get("axes") or []]


def _by_source(summary):
    profiles = (summary.get("profiles_by_source") or {}).get("by_source") or {}
    result = {}
    for source, profile in profiles.items():
        aq = (profile or {}).get("aq") or {}
        result[source] = aq.get("aq_0_100")
    return result


def _source_sessions(stats):
    """Sessions and change sessions per source: a version change that drops sessions
    (workers leaving the count) shows up in the source it came from."""
    result = {}
    for source, inputs in (stats.get("scoring_inputs_by_source") or {}).items():
        window = (inputs or {}).get("window") or {}
        result[source] = {
            "sessions": (window.get("volume") or {}).get("total_sessions"),
            "change_sessions": (window.get("behavior") or {}).get("eligible_change_sessions"),
        }
    return result


def release_check_override():
    """Skip the release check in versions that have one.

    The measured version is rarely the latest release (a branch, a tag, an old
    pin), and this run is unattended, so the check must not stop it. Versions
    before the check do not know the flag and would forward it to paxel.
    """
    import importlib.util
    try:
        has_check = importlib.util.find_spec("gnomon.cli.freshness") is not None
    except ImportError:
        has_check = False
    return ["--allow-stale-cli"] if has_check else []


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--since", required=True)
    parser.add_argument("--until", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args(argv)
    out = os.path.abspath(args.out)
    os.makedirs(out, exist_ok=True)

    # Never let a run open a browser or prompt: this runs unattended, twice.
    # Never read an earlier run's files as this version's output.
    for name in ("stats.json", "summary.json", "measure.json"):
        if os.path.exists(os.path.join(out, name)):
            os.remove(os.path.join(out, name))

    os.environ["BROWSER"] = "true"
    from gnomon.cli.gnomon_cli import main as gnomon_main
    sys.argv = ["gnomon", "--local", "--since=" + args.since, "--until=" + args.until,
                "--no-open", "--quiet", "--include-low-volume", "--output-dir=" + out]
    sys.argv += release_check_override()
    try:
        gnomon_main()
    except SystemExit as exc:
        if exc.code not in (0, None):
            raise

    stats_path = os.path.join(out, "stats.json")
    if not os.path.exists(stats_path):
        raise SystemExit("gnomon wrote no stats.json: no transcripts in {} to {} for this "
                         "version".format(args.since, args.until))
    with open(stats_path, encoding="utf-8") as fh:
        stats = json.load(fh)
    summary = {}
    summary_path = os.path.join(out, "summary.json")
    if os.path.exists(summary_path):
        with open(summary_path, encoding="utf-8") as fh:
            summary = json.load(fh)

    result = build(stats, summary, args.since, args.until)
    with open(os.path.join(out, "measure.json"), "w", encoding="utf-8") as fh:
        json.dump(result, fh, indent=2, sort_keys=True)
    return 0


def build(stats, summary, since, until):
    """The measure.json document for one version's gnomon output."""
    from gnomon.scoring.aq import compute_aq
    from gnomon.scoring.gstack import compute_scores
    from gnomon.scoring import versioning
    aq = compute_aq(stats)
    return {
        "contract": aq.get("score_contract_id") or getattr(versioning, "SCORE_CONTRACT_ID", None),
        "commit": installed_commit(),
        "window": {"since": since, "until": until},
        "aq": aq.get("aq_0_100"),
        "tier": aq.get("tier"),
        "pillars": [{
            "name": pillar.get("name"),
            "weight": pillar.get("weight"),
            "score": pillar.get("score"),
            "not_applicable": pillar.get("not_applicable") or [],
            "axes": _axes(pillar),
        } for pillar in aq.get("pillars") or []],
        "gstack": compute_scores(stats),
        "by_source": _by_source(summary),
        "source_sessions": _source_sessions(stats),
        "sessions": (stats.get("volume") or {}).get("total_sessions"),
    }


if __name__ == "__main__":
    sys.exit(main())
