"""Calibration evidence for gnomon's AQ targets, from uploaded summary.json payloads.

Reads a directory of payloads (the summary.json files the dashboard already stores, one per
person: the latest upload of each), replays
each one with gnomon.scoring.replay, and prints three tables:

  1. Population: for each target, where people actually sit (p25/p50/p75) and how many are
     already at or past the target. A target everyone clears measures nothing; a target nobody
     reaches may be set by taste rather than data.
  2. Sensitivity: how much of each person's AQ variance comes from each target when all targets
     move together between x0.5 and x2 (Monte Carlo, first-order variance share). A control
     row that moves nothing shows what no effect looks like, and a target only counts in a
     person's top 3 when its share clears a noise threshold that a person with no effect
     anywhere passes for any target in only 5% of cases.
  3. Sampling noise: per person, the AQ range (95%) from resampling their change sessions. Two
     months of the same practice differ by less than about 0.7 times that width (95%), so a
     smaller month-over-month change is not evidence of anything.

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
                 "API_RETRIES_PER_100_TOOLS_TARGET", "HARNESS_BELOW_TEAM_CREDIT", "STATIC_CHECK_CREDIT"]
# credits are a fraction of full credit, so a draw never takes them past 1
CREDITS = {"HARNESS_BELOW_TEAM_CREDIT", "STATIC_CHECK_CREDIT"}
# Registered calibration the kit does not move, with the reason. A test demands every
# calibration constant be moved or listed here, so a new one cannot be missed silently.
NOT_MOVED = {
    "DEFAULT_SCORING_WINDOW_MONTHS": "selects the corpus; a stored payload cannot be re-windowed",
    "CHURN_MIN": "applied while reading transcripts; the payload already holds the counts",
    "WINDOW": "applied while reading transcripts; the payload already holds the counts",
    "BRANCH_LINK_WINDOW": "applied while reading transcripts; the payload already holds the counts",
    "PLAN_MIN_LINES": "applied while reading transcripts; the payload already holds the counts",
    "PLAN_MIN_STEPS": "applied while reading transcripts; the payload already holds the counts",
    "ORCHESTRATABLE_CODE_FILES": "applied while reading transcripts; the payload already holds the counts",
    "ORCHESTRATABLE_SUBSTANTIVE": "applied while reading transcripts; the payload already holds the counts",
    "STEERING_LEVERAGE_BAND_MIN": "the steering term is withheld from the score",
    "STEERING_LEVERAGE_BAND_MAX": "the steering term is withheld from the score",
    "STEERING_LEVERAGE_DECAY_SPAN": "the steering term is withheld from the score",
    "STEERING_LEVERAGE_BAND_VALIDATED": "the steering term is withheld from the score",
    "RATE_MIN_EXPECTED_AT_TARGET": "an evidence floor (when a term counts), not a target",
    "MIN_ELIGIBLE_SESSIONS": "an evidence floor (when a term counts), not a target",
    "ORCHESTRATION_FULL_CONFIDENCE_SESSIONS": "an evidence floor (when a term counts), not a target",
    "HARNESS_TEAM_SESSION_TYPES": "defines a full team, not a target",
}
# Verification's numerator is test-covered sessions plus STATIC_CHECK_CREDIT times the
# static-only ones; the two are disjoint, so they are resampled together (one multinomial).
VERIFICATION = ("test_covered_change_sessions", "static_only_change_sessions", "eligible_change_sessions")
SESSION_SHARES = [("review_covered_change_sessions", "eligible_change_sessions"),
                  ("delegated_orchestratable_sessions", "orchestratable_sessions")]
BINS = 8
CONTROL = "(control: moves nothing)"
FAMILY_RATE = 0.05
# Each month's 95% range is about 3.92 sd wide; the difference of two independent months has
# sd sqrt(2) times one month's, so 95% of differences stay under 1.96 * sqrt(2) sd.
MONTH_DIFF_RATIO = 1.96 * math.sqrt(2) / 3.92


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


def _chi2_7_cdf(x):
    # closed form for 7 degrees of freedom (odd), so the kit needs no scipy
    return math.erf(math.sqrt(x / 2)) - math.sqrt(2 * x / math.pi) * math.exp(-x / 2) * (1 + x / 3 + x * x / 15)


def chi2_7_quantile(p):
    lo, hi = 0.0, 200.0
    for _ in range(100):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if _chi2_7_cdf(mid) < p else (lo, mid)
    return lo


def noise_threshold(n, targets):
    """Share that, at n draws, a person whose targets all have no effect exceeds with any of
    them in only FAMILY_RATE of cases. Under no effect, n times a target's share is about
    chi-squared with BINS - 1 = 7 degrees of freedom; testing every target at once needs its
    (1 - FAMILY_RATE) ** (1 / targets) quantile, not the 95th."""
    return chi2_7_quantile((1 - FAMILY_RATE) ** (1 / targets)) / n


def sensitivity(payload, names, n, rng):
    """First-order variance share of each target, plus CONTROL: a factor drawn like the
    others but never applied, so its share is what no effect looks like.

    It sets aq's module globals while it runs (restored on exit), so it is not safe to call
    from more than one thread."""
    orig = {t: getattr(aq, t) for t in names}
    draws, ys = [], []
    try:
        for _ in range(n):
            d = {}
            for t, v in orig.items():
                f = 2 ** rng.uniform(-1, 1)
                x = max(1, round(v * f)) if isinstance(v, int) else v * f
                setattr(aq, t, min(x, 1.0) if t in CREDITS else x)
                d[t] = f
            d[CONTROL] = 2 ** rng.uniform(-1, 1)
            draws.append(d)
            ys.append(score(payload)[0])
    finally:
        for t, v in orig.items():
            setattr(aq, t, v)
    tv = statistics.pvariance(ys)
    if not tv:
        return None
    res = {}
    for t in list(names) + [CONTROL]:
        bins = [[] for _ in range(BINS)]
        for d, y in zip(draws, ys):
            bins[min(BINS - 1, int((0.5 + 0.5 * math.log2(d[t])) * BINS))].append(y)
        res[t] = statistics.pvariance([statistics.mean(b) for b in bins if b]) / tv
    return res


def _behaviors(payload):
    return [s["window"]["behavior"] for s in (payload.get("scoring_inputs_by_source") or {}).values()
            if isinstance(s, dict) and isinstance(s.get("window"), dict) and "behavior" in s["window"]]


def resampled(w):
    """True when the payload has any session share the bootstrap can resample."""
    tested, _, eligible = VERIFICATION
    pairs = [(tested, eligible)] + SESSION_SHARES
    return any(b.get(den) and b.get(num) is not None for b in w for num, den in pairs)


def bootstrap(payload, n, rng):
    """95% AQ range from resampling the session-share counters, or None when the payload has
    none to resample. Absent counters mean unmeasured, so they stay absent."""
    windows = _behaviors(payload)
    if not resampled(windows):
        return None
    tested, static, eligible = VERIFICATION
    ys = []
    for _ in range(n):
        c = copy.deepcopy(payload)
        for w, cwb in zip(windows, _behaviors(c)):
            tot = w.get(eligible) or 0
            # Without a tested count the scorer ignores static-only, so neither is resampled.
            if tot and w.get(tested) is not None:
                p_t = (w.get(tested) or 0) / tot
                # Static-only sessions are the ones tested does not cover, so malformed counts
                # (tested + static-only above eligible) leave static-only what tested leaves.
                # The scorer clamps the weighted sum instead, so for such a payload the range
                # can sit below the printed AQ; the input is malformed either way.
                p_s = min((w.get(static) or 0) / tot, max(0.0, 1 - p_t))
                draws = [rng.random() for _ in range(tot)]
                cwb[tested] = sum(u < p_t for u in draws)
                if w.get(static) is not None:
                    cwb[static] = sum(p_t <= u < p_t + p_s for u in draws)
            for num, den in SESSION_SHARES:
                tot = w.get(den) or 0
                if tot and w.get(num) is not None:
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
    shares = {t: [] for t in list(names) + [CONTROL]}
    top3 = {t: 0 for t in names}
    for p in people:
        s = sensitivity(p["payload"], names, args.mc, rng)
        if s is None:  # no target moves this AQ; counting it would only dilute the means
            continue
        for t in shares:
            shares[t].append(s[t])
        above = [t for t in names if s[t] > noise_threshold(args.mc, len(names))]
        for t in sorted(above, key=lambda k: -s[k])[:3]:
            top3[t] += 1
    print("| target | mean share of AQ variance | in a person's top 3, above noise |")
    print("|---|---|---|")
    moved = len(shares[CONTROL])
    for t in sorted(names, key=lambda k: -statistics.mean(shares[k] or [0])) + [CONTROL]:
        label = t if t == CONTROL else f"`{t}`"
        top = "-" if t == CONTROL else f"{top3[t]}/{moved}"
        print(f"| {label} | {100 * statistics.mean(shares[t] or [0]):.1f}% | {top} |")
    if moved < len(people):
        print(f"\n{len(people) - moved} payload(s) left out: no target moved their AQ.")
    print(f"\nNoise: a target with no effect shows about {100 * (BINS - 1) / args.mc:.1f}% on average "
          f"(the control row is one such target). With no effect anywhere, all {len(names)} of a person's "
          f"targets stay under {100 * noise_threshold(args.mc, len(names)):.1f}% together in 95% of people "
          f"at {args.mc} draws. A target counts in a person's top 3 only above that; raise --mc to lower both.")

    print(f"\n## 3. Sampling noise per person ({args.boot} resamples of change sessions)\n")
    widths = []
    print("| payload | AQ | 95% range |")
    print("|---|---|---|")
    for p in people:
        band = bootstrap(p["payload"], args.boot, rng)
        if band is None:
            print(f"| {p['file']} | {p['raw']:.1f} | no session shares to resample |")
            continue
        lo, hi = band
        widths.append(hi - lo)
        print(f"| {p['file']} | {p['raw']:.1f} | {lo:.1f} to {hi:.1f} |")
    if not widths:
        print("\nNo payload has session shares to resample.")
        return
    w = statistics.median(widths)
    print(f"\nmedian width: {w:.1f} AQ points, over the {len(widths)} payload(s) with session shares. "
          f"Two months of the same practice differ by less than about 0.7 times that width "
          f"({MONTH_DIFF_RATIO * w:.1f} points) in 95% of cases, so a smaller move is not evidence of a change. "
          "It is a floor: only the session-share terms are resampled (Verification's tested and "
          "static-only sessions together), and review and delegation are treated as independent.")


if __name__ == "__main__":
    main()
