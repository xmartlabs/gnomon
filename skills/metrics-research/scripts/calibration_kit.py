"""Calibration evidence for gnomon's AQ targets, from uploaded summary.json payloads.

Reads a directory of payloads (the summary.json files the dashboard already stores, one per
person: the latest upload of each), replays
each one with gnomon.scoring.replay, and prints three tables:

  1. Population: for each target, where people actually sit (p25/p50/p75) and how many are
     already at or past the target. A target everyone clears measures nothing; a target nobody
     reaches may be set by taste rather than data.
  2. Sensitivity: how much of each person's AQ variance comes from each target when all targets
     move together between x0.5 and x2 (Monte Carlo). Calibrate first the ones that move scores.
  3. Sampling noise: per person, the AQ range (95%) from resampling their change sessions. A
     month-over-month change inside that range is not evidence of anything.

It needs no transcripts and makes no network calls. Standard library only. Run it from a
gnomon checkout, so the replay uses the formula under review:

    python3 skills/metrics-research/scripts/calibration_kit.py <dir-with-payload-json-files> \
        [--mc 600] [--boot 200]
"""
import argparse, copy, glob, json, math, os, random, statistics, sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..")))
from gnomon.scoring import aq, replay  # noqa: E402

# target constant -> (axis name, signal key) whose value the target is compared against
TARGET_SIGNAL = {
    "PLANNING_PRACTICE_TARGET": ("Discipline", "planning_practice_share"),
    "ORCHESTRATION_FREQUENCY_TARGET": ("Orchestration", "frequency"),
    "OFFLOAD_SHARE_TARGET": ("Model mix", "offload_share"),
    "CLI_SHARE_TARGET": ("Token economy", "cli_share"),
    "CONTEXT_INTELLIGENCE_TARGET": ("Context Intelligence", "coverage"),
    "CLIS_DISTINCT_CEILING": ("Tool command (MCP + CLI)", "clis"),
    "MCP_SERVERS_DISTINCT_CEILING": ("Tool command (MCP + CLI)", "mcp_servers"),
    "SKILLS_DISTINCT_CEILING": ("Skill fluency", "skills_distinct"),
    "SKILLS_TOTAL_PER_CALL_TARGET": ("Skill fluency", "skills_total_per_call"),
    "COMPOUNDING_WRITES_PER_CALL_TARGET": ("Compounding", "compounding_writes_per_call"),
    "FANOUT_CEILING": ("Orchestration", "fanout_median"),
    "SUBAGENT_TYPES_DISTINCT_CEILING": ("Orchestration", "subagent_types"),
    "MODELS_DISTINCT_CEILING": ("Model mix", "distinct_models"),
}
# targets with no single published signal: moved in the sensitivity table only
EXTRA_TARGETS = ["PLANNING_TARGET", "LINKED_ROUTING_SUCCESS_RATE_TARGET",
                 "API_RETRIES_PER_100_TOOLS_TARGET", "HARNESS_BELOW_TEAM_CREDIT"]
SESSION_SHARES = [("test_covered_change_sessions", "eligible_change_sessions"),
                  ("review_covered_change_sessions", "eligible_change_sessions"),
                  ("delegated_orchestratable_sessions", "orchestratable_sessions")]


def score(payload):
    r = replay.replay(payload)["aq"]
    return sum(p["weight"] / 100 * p["score"] for p in r["pillars"]), r


def signals(r):
    out = {}
    for p in r["pillars"]:
        for a in p.get("axes", []):
            for k, v in (a.get("signals") or {}).items():
                if isinstance(v, (int, float)) and not isinstance(v, bool):
                    out[(a["name"], k)] = v
    return out


def pct(xs, q):
    xs = sorted(xs)
    if not xs:
        return None
    i = (len(xs) - 1) * q
    lo, hi = math.floor(i), math.ceil(i)
    return xs[lo] + (xs[hi] - xs[lo]) * (i - lo)


def sensitivity(payload, names, n, rng):
    orig = {t: getattr(aq, t) for t in names}
    draws, ys = [], []
    try:
        for _ in range(n):
            d = {}
            for t, v in orig.items():
                f = 2 ** rng.uniform(-1, 1)
                x = max(1, round(v * f)) if isinstance(v, int) else v * f
                setattr(aq, t, min(x, 1.0) if t == "HARNESS_BELOW_TEAM_CREDIT" else x)
                d[t] = f
            draws.append(d)
            ys.append(score(payload)[0])
    finally:
        for t, v in orig.items():
            setattr(aq, t, v)
    tv = statistics.pvariance(ys)
    if not tv:
        return None
    res = {}
    for t in names:
        bins = [[] for _ in range(8)]
        for d, y in zip(draws, ys):
            bins[min(7, int((0.5 + 0.5 * math.log2(d[t])) * 8))].append(y)
        res[t] = statistics.pvariance([statistics.mean(b) for b in bins if b]) / tv
    return res


def bootstrap(payload, n, rng):
    windows = [s["window"]["behavior"] for s in (payload.get("scoring_inputs_by_source") or {}).values()
               if isinstance(s, dict) and isinstance(s.get("window"), dict) and "behavior" in s["window"]]
    ys = []
    for _ in range(n):
        c = copy.deepcopy(payload)
        cw = [s["window"]["behavior"] for s in c["scoring_inputs_by_source"].values()
              if isinstance(s, dict) and isinstance(s.get("window"), dict) and "behavior" in s["window"]]
        for w, cwb in zip(windows, cw):
            for num, den in SESSION_SHARES:
                tot = w.get(den) or 0
                if tot and w.get(num) is not None:  # absent means unmeasured; keep it absent
                    p = (w.get(num) or 0) / tot
                    cwb[num] = sum(rng.random() < p for _ in range(tot))
        ys.append(score(c)[0])
    ys.sort()
    return ys[int(.025 * n)], ys[int(.975 * n)]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("payload_dir")
    ap.add_argument("--mc", type=int, default=600)
    ap.add_argument("--boot", type=int, default=200)
    args = ap.parse_args()
    if args.mc < 50 or args.boot < 40:
        ap.error("--mc must be at least 50 and --boot at least 40")
    rng = random.Random(7)
    names = [t for t in list(TARGET_SIGNAL) + EXTRA_TARGETS if hasattr(aq, t)]

    files = sorted(glob.glob(os.path.join(args.payload_dir, "*.json")))
    if not files:
        ap.error(f"no *.json files in {args.payload_dir}")
    people, refused = [], 0
    for f in files:
        try:
            with open(f) as fh:
                payload = json.load(fh)
            raw, r = score(payload)
        except Exception as e:  # one bad file must not lose the rest of the population
            print(f"skipped {os.path.basename(f)}: {type(e).__name__}: {e}", file=sys.stderr)
            refused += 1
            continue
        people.append({"file": os.path.basename(f), "payload": payload, "raw": raw, "aq": r["aq_0_100"], "sig": signals(r)})
    without = sum(not p["sig"] for p in people)
    print(f"payloads replayed: {len(people)}  refused: {refused}  "
          f"multi-source (approximate AQ, no per-axis signals, left out of table 1): {without}")
    if not people:
        sys.exit(1)

    print("\n## 1. Population vs target\n")
    print("| target | value | signal | n | p25 | p50 | p75 | at or past target |")
    print("|---|---|---|---|---|---|---|---|")
    for t, (axis, key) in TARGET_SIGNAL.items():
        if not hasattr(aq, t):
            continue
        vals = [p["sig"][(axis, key)] for p in people if (axis, key) in p["sig"]]
        tv = getattr(aq, t)
        at = sum(v >= tv for v in vals)
        fmt = lambda x: "-" if x is None else (f"{x:.3g}")
        print(f"| `{t}` | {tv} | {axis} / `{key}` | {len(vals)} | {fmt(pct(vals, .25))} | {fmt(pct(vals, .5))} | "
              f"{fmt(pct(vals, .75))} | {at}/{len(vals)} |")

    print(f"\n## 2. Sensitivity (all targets x0.5 to x2 at once, {args.mc} draws per person)\n")
    shares = {t: [] for t in names}
    top3 = {t: 0 for t in names}
    for p in people:
        s = sensitivity(p["payload"], names, args.mc, rng)
        if s is None:  # no target moves this AQ; counting it would only dilute the means
            continue
        for t in names:
            shares[t].append(s[t])
        for t in sorted(s, key=lambda k: -s[k])[:3]:
            top3[t] += 1
    print("| target | mean share of AQ variance | in a person's top 3 |")
    print("|---|---|---|")
    moved = len(shares[names[0]])
    for t in sorted(names, key=lambda k: -statistics.mean(shares[k] or [0])):
        print(f"| `{t}` | {100 * statistics.mean(shares[t] or [0]):.1f}% | {top3[t]}/{moved} |")
    if moved < len(people):
        print(f"\n{len(people) - moved} payload(s) left out: no target moved their AQ.")
    print(f"\nNoise floor: a target with no effect still shows about {100 * 7 / args.mc:.1f}% "
          f"(8 bins over {args.mc} draws). Read anything near it as zero; raise --mc to lower it.")

    print(f"\n## 3. Sampling noise per person ({args.boot} resamples of change sessions)\n")
    widths = []
    print("| payload | AQ | 95% range |")
    print("|---|---|---|")
    for p in people:
        lo, hi = bootstrap(p["payload"], args.boot, rng)
        widths.append(hi - lo)
        print(f"| {p['file']} | {p['aq']} | {lo:.1f} to {hi:.1f} |")
    print(f"\nmedian width: {statistics.median(widths):.1f} AQ points. Two months of the same practice can "
          "differ by about 1.4 times that width. It is a floor: only the three "
          "session-share terms are resampled, and they are treated as independent.")


if __name__ == "__main__":
    main()
