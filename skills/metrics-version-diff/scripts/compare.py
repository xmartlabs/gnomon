"""Score the same local corpus with two gnomon versions and diff the results.

    python3 compare.py --base gnomon-cli==0.5.0 --head dhaka/my-branch \\
        --since 2026-11-01 --until 2026-11-30 --out "$(mktemp -d)"

A version is anything `uv --with` accepts: a PyPI pin (`gnomon-cli==0.5.0`), a git URL, a
local checkout path, or a bare branch, tag or commit of github.com/xmartlabs/gnomon. Each
version runs `measure.py` in its own environment, so it scores with its own code. Writes
base/measure.json, head/measure.json, diff.json and diff.md under --out. Standard library
only; nothing is uploaded.
"""
import argparse
import json
import os
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from urllib.parse import urlsplit, urlunsplit

REPO_URL = "https://github.com/xmartlabs/gnomon"
MEASURE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "measure.py")


_DISTRIBUTIONS = (".whl", ".tar.gz", ".zip")
_URL_RE = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*://\S*")


def _is_local_version(spec):
    """A built distribution or a project directory. A plain directory is not, so a ref
    named like one in the cwd (`docs`, `gnomon`) stays a ref."""
    if os.path.isfile(spec):
        return spec.endswith(_DISTRIBUTIONS)
    return any(os.path.isfile(os.path.join(spec, name)) for name in ("pyproject.toml", "setup.py"))


def resolve_spec(spec):
    """A `uv --with` requirement for one gnomon version."""
    if "://" in spec or "==" in spec or spec.startswith("git+"):
        return spec
    if _is_local_version(spec):
        # uv runs in a per-version workdir, so a relative path must not stay relative.
        return os.path.abspath(spec)
    return "git+{}@{}".format(REPO_URL, spec)


def public_spec(spec):
    """How diff.json names a resolved version: no local path, no URL credentials."""
    if "://" in spec:
        # A PEP 508 direct reference (`name @ git+https://...`) puts the URL after a prefix.
        match = _URL_RE.search(spec)
        if not match:
            return "URL"
        parts = urlsplit(match.group(0))
        if parts.scheme.lower().endswith("file"):
            return "local file"
        # Only scheme, host and path survive: userinfo, query and fragment can hold a token.
        host = parts.netloc.rpartition("@")[2]
        return spec[:match.start()] + urlunsplit((parts.scheme, host, parts.path, "", ""))
    if "==" in spec:
        return spec
    if os.path.isfile(spec):
        return "local distribution"
    return "local checkout"


def check_window(since, until, today=None):
    """Refuse a window that is reversed or still open: sessions landing between the two
    runs would show up as a version delta."""
    start, end = date.fromisoformat(since), date.fromisoformat(until)
    if start > end:
        raise ValueError("--since {} is after --until {}".format(since, until))
    if end >= (today or date.today()):
        raise ValueError("--until {} must be before today, so both versions read the same "
                         "sessions".format(until))


def _delta(base, head):
    if isinstance(base, (int, float)) and isinstance(head, (int, float)):
        return round(head - base, 4)
    return None


def _pair(base, head):
    return {"base": base, "head": head, "delta": _delta(base, head)}


def _signals(base, head):
    changed, added, removed = {}, {}, {}
    for key in sorted(set(base) | set(head)):
        if key not in base:
            added[key] = head[key]
        elif key not in head:
            removed[key] = base[key]
        elif base[key] != head[key]:
            changed[key] = [base[key], head[key]]
    return {"changed": changed, "added": added, "removed": removed}


def _axis_rows(measure):
    rows = {}
    for pillar in measure.get("pillars") or []:
        for axis in pillar.get("axes") or []:
            rows[(pillar["name"], axis["name"])] = (pillar.get("weight") or 0, axis)
    return rows


def _pair_source_sessions(base, head):
    b, h = base.get("source_sessions") or {}, head.get("source_sessions") or {}
    return {src: {field: _pair((b.get(src) or {}).get(field), (h.get(src) or {}).get(field))
                  for field in ("sessions", "change_sessions")}
            for src in sorted(set(b) | set(h))}


def diff_measures(base, head):
    """Line two measure.json results up by pillar and axis name."""
    base_axes, head_axes = _axis_rows(base), _axis_rows(head)
    axes = []
    for key in list(base_axes) + [k for k in head_axes if k not in base_axes]:
        b_pillar_weight, b_axis = base_axes.get(key, (0, {}))
        h_pillar_weight, h_axis = head_axes.get(key, (0, {}))
        b_score, h_score = b_axis.get("score"), h_axis.get("score")
        # A signal can move while the score stays put (a saturated term, or a denominator
        # that moved with no effect). That is worth reading, but it is not an axis move.
        status = ("removed" if key not in head_axes else "added" if key not in base_axes
                  else "changed" if b_score != h_score
                  else "signals" if b_axis.get("signals") != h_axis.get("signals")
                  else "same")
        axes.append({
            "pillar": key[0], "name": key[1], "status": status,
            "base_score": b_score, "head_score": h_score,
            # The score is weight x normalized value. Removing an axis reweights its
            # siblings, so a score can rise while the measured value falls.
            "weight": _pair(b_axis.get("weight"), h_axis.get("weight")),
            "normalized": _pair(b_axis.get("normalized"), h_axis.get("normalized")),
            "delta": _delta(b_score or 0, h_score or 0),
            # Pillar weights are percentages of the AQ, and an axis score is points of its
            # pillar's 0-100 score, so score x pillar weight / 100 is AQ points.
            "aq_impact": round((h_score or 0) * h_pillar_weight / 100
                               - (b_score or 0) * b_pillar_weight / 100, 4),
            "signals": _signals(b_axis.get("signals") or {}, h_axis.get("signals") or {}),
        })
    axes.sort(key=lambda a: -abs(a["aq_impact"]))

    base_pillars = {p["name"]: p.get("score") for p in base.get("pillars") or []}
    head_pillars = {p["name"]: p.get("score") for p in head.get("pillars") or []}
    pillars = [dict(name=name, **_pair(base_pillars.get(name), head_pillars.get(name)))
               for name in list(base_pillars) + [n for n in head_pillars if n not in base_pillars]]

    def keyed(field):
        b, h = base.get(field) or {}, head.get(field) or {}
        return {k: _pair(b.get(k), h.get(k)) for k in sorted(set(b) | set(h))}

    return {
        "window": head.get("window") or base.get("window"),
        "contract": {"base": base.get("contract"), "head": head.get("contract")},
        "commit": {"base": base.get("commit"), "head": head.get("commit")},
        "aq": _pair(base.get("aq"), head.get("aq")),
        "tier": {"base": base.get("tier"), "head": head.get("tier")},
        "sessions": _pair(base.get("sessions"), head.get("sessions")),
        "pillars": pillars,
        "axes": axes,
        "gstack": keyed("gstack"),
        "by_source": keyed("by_source"),
        "source_sessions": _pair_source_sessions(base, head),
    }


def _signed(value):
    return "-" if value is None else "{:+g}".format(value)


def _short(value):
    return "-" if value is None else "{:.3g}".format(value) if isinstance(value, float) else str(value)


def _arrow(pair):
    return "{} -> {}".format(_short(pair.get("base")), _short(pair.get("head")))


def render_markdown(diff):
    aq, tier, contract = diff["aq"], diff["tier"], diff["contract"]
    window = diff.get("window") or {}
    lines = [
        "# gnomon version diff",
        "",
        "Window {} to {}. Contract {} -> {}.".format(
            window.get("since"), window.get("until"), contract["base"], contract["head"]),
        "",
    ]
    commit = diff.get("commit") or {}
    if commit.get("base") or commit.get("head"):
        lines += ["Commit {} -> {}.".format(*((commit.get(side) or "-")[:12] for side in ("base", "head"))),
                  ""]
    lines += [
        "AQ {} -> {} ({}), {} -> {}. Sessions {} -> {}.".format(
            aq["base"], aq["head"], _signed(aq["delta"]), tier["base"], tier["head"],
            diff["sessions"]["base"], diff["sessions"]["head"]),
        "",
        "## Pillars",
        "",
        "| Pillar | Base | Head | Delta |",
        "|---|---|---|---|",
    ]
    lines += ["| {} | {} | {} | {} |".format(p["name"], p["base"], p["head"], _signed(p["delta"]))
              for p in diff["pillars"]]
    lines += ["", "## Axes that moved", "",
              "| Pillar | Axis | Status | Weight | Normalized | Score | AQ impact |",
              "|---|---|---|---|---|---|---|"]
    moved = [a for a in diff["axes"] if a["status"] in ("changed", "added", "removed")]
    lines += ["| {} | {} | {} | {} | {} | {} | {} |".format(
        a["pillar"], a["name"], a["status"], _arrow(a["weight"]), _arrow(a["normalized"]),
        _arrow({"base": a["base_score"], "head": a["head_score"]}), _signed(a["aq_impact"]))
        for a in moved]
    lines += ["", "## Signals", ""]
    for axis in [a for a in diff["axes"] if a["status"] != "same"]:
        suffix = " (score unchanged)" if axis["status"] == "signals" else ""
        signals = axis["signals"]
        parts = (["{}: {} -> {}".format(k, v[0], v[1]) for k, v in signals["changed"].items()]
                 + ["{}: new {}".format(k, v) for k, v in signals["added"].items()]
                 + ["{}: gone (was {})".format(k, v) for k, v in signals["removed"].items()])
        lines.append("- **{} / {}**: {}{}".format(axis["pillar"], axis["name"],
                                                   "; ".join(parts) or "no signal change", suffix))
    lines += ["", "## GStack", "", "| Name | Base | Head | Delta |", "|---|---|---|---|"]
    lines += ["| {} | {} | {} | {} |".format(k, v["base"], v["head"], _signed(v["delta"]))
              for k, v in diff["gstack"].items()]
    sessions = diff.get("source_sessions") or {}
    lines += ["", "## By source", "",
              "| Source | AQ | AQ delta | Sessions | Change sessions |", "|---|---|---|---|---|"]
    for src in sorted(set(diff["by_source"]) | set(sessions)):
        aq_pair, counts = diff["by_source"].get(src) or {}, sessions.get(src) or {}
        lines.append("| {} | {} | {} | {} | {} |".format(
            src, _arrow(aq_pair), _signed(aq_pair.get("delta")),
            _arrow(counts.get("sessions") or {}), _arrow(counts.get("change_sessions") or {})))
    return "\n".join(lines) + "\n"


def _measure(label, spec, since, until, out, runner):
    workdir = os.path.join(out, label)
    os.makedirs(workdir, exist_ok=True)
    command = ["uv", "run", "--no-project", "--refresh", "--with", spec,
               "python", "-I", MEASURE, "--since", since, "--until", until, "--out", workdir]
    try:
        done = runner(command, cwd=workdir, capture_output=True, text=True)
    except FileNotFoundError:
        raise RuntimeError("metrics-version-diff needs uv on PATH: https://docs.astral.sh/uv/")
    if done.returncode != 0:
        raise RuntimeError("{} run of {} failed (exit {}):\n{}".format(
            label, spec, done.returncode, (done.stderr or done.stdout or "")[-2000:]))
    with open(os.path.join(workdir, "measure.json"), encoding="utf-8") as fh:
        return json.load(fh)


def run(base, head, since, until, out, runner=subprocess.run):
    out = os.path.abspath(out)
    specs = {"base": resolve_spec(base), "head": resolve_spec(head)}
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = {label: pool.submit(_measure, label, spec, since, until, out, runner)
                   for label, spec in specs.items()}
        measures = {label: future.result() for label, future in futures.items()}
    diff = diff_measures(measures["base"], measures["head"])
    diff["specs"] = {label: public_spec(spec) for label, spec in specs.items()}
    with open(os.path.join(out, "diff.json"), "w", encoding="utf-8") as fh:
        json.dump(diff, fh, indent=2, sort_keys=True)
    with open(os.path.join(out, "diff.md"), "w", encoding="utf-8") as fh:
        fh.write(render_markdown(diff))
    return diff


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--base", required=True, help="the older gnomon version")
    parser.add_argument("--head", required=True, help="the newer gnomon version")
    parser.add_argument("--since", required=True)
    parser.add_argument("--until", required=True)
    parser.add_argument("--out", required=True, help="a directory outside any repository")
    args = parser.parse_args(argv)
    try:
        check_window(args.since, args.until)
    except ValueError as exc:
        parser.error(str(exc))
    diff = run(args.base, args.head, args.since, args.until, args.out)
    sys.stdout.write(render_markdown(diff))
    return 0


if __name__ == "__main__":
    sys.exit(main())
