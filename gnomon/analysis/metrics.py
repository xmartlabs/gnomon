import statistics

from gnomon.config import _pretty_model, pctile


def _error_rate_per_100(tool_errors, tool_use_total, no_tool_activity):
    """tool_errors / tool_use_total * 100, with the null-honesty guard."""
    if no_tool_activity:
        return None
    return (tool_errors / tool_use_total * 100) if tool_use_total else 0


def _error_recovery_ratio(recovered_errors, tool_errors, no_tool_activity):
    """recovered_errors / tool_errors, with the null-honesty guard."""
    if no_tool_activity:
        return None
    return (recovered_errors / tool_errors) if tool_errors else 0


def _iteration_depth_stats(depths, no_tool_activity):
    """mean / median / p90 / max / files_over_15x over per-file edit-run counts.
    `depths` need not be pre-sorted. Returns a dict with None values when the
    corpus had no tool activity at all (null honesty)."""
    if no_tool_activity:
        return {"mean": None, "median": None, "p90": None, "max": None, "heavy_files": None}
    d = sorted(depths)
    return {
        "mean": statistics.mean(d) if d else 0,
        "median": statistics.median(d) if d else 0,
        "p90": pctile(d, 90),
        "max": max(d) if d else 0,
        "heavy_files": sum(1 for x in d if x > 15),
    }


def _fanout_median(fanout_counts, no_tool_activity, all_sources_no_agent):
    """Median team-size among agent-dispatching sessions, with null-honesty guards.
    `fanout_counts` is the per-session agent-dispatch count for sessions that
    dispatched at least one agent (already filtered to n > 0)."""
    if no_tool_activity or (all_sources_no_agent and not fanout_counts):
        return None
    return statistics.median(fanout_counts) if fanout_counts else 0


def _peak_hours(hour_hist):
    """Top-3 local hours by event count (Counter.most_common(3) order)."""
    return [h for h, _ in hour_hist.most_common(3)]


def _preferred_days(weekday_hist, dow):
    """Top-3 weekday names by event count (Counter.most_common(3) order)."""
    return [dow[d] for d, _ in weekday_hist.most_common(3)]


def _active_hours_and_longest_run(session_ts, gap_cap_s, burst_gap_s):
    """Active hours (UNION of per-session active wall-clock intervals, each
    inter-event gap capped) and longest contiguous burst (minutes) over a
    {sessionId: [epoch_seconds]} mapping. Concurrent/overlapping sessions are
    merged so real engaged wall-clock time is never double-counted: summing
    independently-capped per-session durations would count two fully-overlapping
    sessions twice (H10). Per-session longest_run (burst detection) is unchanged --
    it stays the max single-session burst, not a merged one. Mirrors the window
    derivation exactly so per-month subsets reuse identical rules (both the window
    path and the per-month path call this same helper)."""
    intervals = []
    longest_burst_s = 0.0
    for ts_list in session_ts.values():
        ts_list = sorted(ts_list)
        for a, bnext in zip(ts_list, ts_list[1:]):
            intervals.append((a, a + min(bnext - a, gap_cap_s)))
        bstart = bprev = None
        for t in ts_list:
            if bprev is None:
                bstart = bprev = t
            elif t - bprev > burst_gap_s:
                longest_burst_s = max(longest_burst_s, bprev - bstart)
                bstart = bprev = t
            else:
                bprev = t
        if bstart is not None:
            longest_burst_s = max(longest_burst_s, bprev - bstart)
    intervals.sort()
    merged_s = 0.0
    cur_start = cur_end = None
    for start, end in intervals:
        if cur_start is None:
            cur_start, cur_end = start, end
        elif start <= cur_end:
            cur_end = max(cur_end, end)
        else:
            merged_s += cur_end - cur_start
            cur_start, cur_end = start, end
    if cur_start is not None:
        merged_s += cur_end - cur_start
    return merged_s / 3600.0, longest_burst_s / 60.0


def _token_usage_block(tokens_by_model, zero_tok=None):
    """Shape a {raw_model_id: {input,output,cache_read,cache_creation}} mapping
    into the stats['token_usage'] payload (totals + by_model, sorted desc).
    Single shaper so window + per-month token blocks never drift."""
    all_input = sum(v["input"] for v in tokens_by_model.values())
    all_output = sum(v["output"] for v in tokens_by_model.values())
    all_cr = sum(v["cache_read"] for v in tokens_by_model.values())
    all_cc = sum(v["cache_creation"] for v in tokens_by_model.values())
    by_model = sorted(
        tokens_by_model.items(),
        key=lambda kv: kv[1]["input"] + kv[1]["output"] + kv[1]["cache_read"] + kv[1]["cache_creation"],
        reverse=True,
    )
    return {
        "total_input": all_input,
        "total_output": all_output,
        "total_cache_read": all_cr,
        "total_cache_creation": all_cc,
        "by_model": [
            {
                "model_id": m,
                "model": _pretty_model(m),
                "input": tok["input"],
                "output": tok["output"],
                "cache_read": tok["cache_read"],
                "cache_creation": tok["cache_creation"],
            }
            for m, tok in by_model
        ],
    }


def _usage_int(usage, k):
    """Return usage[k] as int; handles str/float coercion; missing/None/bad -> 0."""
    v = usage.get(k)
    if v is None:
        return 0
    try:
        return int(v)
    except (TypeError, ValueError):
        return 0


# Skills whose terminal name ends in "-review" but are PLANNING ceremonies, not
# verification -- they mark a planning session (plan_sessions) for the Planning pillar.
# Counting them as review would inflate Verification and fire the review-reflex edge for planners.
_PLANNING_REVIEW_TAILS = frozenset((
    "ceo-review", "eng-review", "design-review",
    "plan-eng-review", "plan-ceo-review", "plan-design-review",
))


# S11 — the performance-reviews HR skills share the `review-*` prefix with code review
# skills but evaluate people, not code. A session gate (count `review-*` only beside a code
# write) was measured and rejected: it dropped ~90% of these AND ~90% of real code reviews,
# because reviewing a PR or triaging findings rarely edits code in the same session.
# `ready-for-review` only lists PRs waiting for review; it reviews nothing.
_NON_CODE_REVIEW_TAILS = frozenset((
    "review-comments", "review-finalization", "review-ingest", "review-plan",
    "review-reading", "review-retro", "review-walkthrough",
    "performance-reviews", "ready-for-review",
))


def _is_review_skill_name(name):
    """True for actual review/verification skills, false for planning-review ceremonies.

    We want `code-review`, `requesting-code-review`, `verify`, `cerberus`, a bare
    terminal `review`, and any other `*-review` verification skill (e.g.
    `caveman-review`, `security-review`, `hand-review`) -- but NOT planning ceremonies
    like `plan-eng-review` or `ceo-review`, which are planning rather than verification.

    Also matches `review-*` prefixed skills (e.g. `review-readability`, `review-risk`,
    `review-reliability`, `review-resilience`) and adversarial review protocols
    (`judgment-day`, `jd-judge-*`), except the HR performance-review skills in
    `_NON_CODE_REVIEW_TAILS`."""
    s = str(name or "").lower()
    if any(k in s for k in ("code-review", "requesting-code-review", "cerberus")):
        return True
    tail = s.split(":")[-1].split("/")[-1]
    if tail in _PLANNING_REVIEW_TAILS or tail.startswith("plan") or tail in _NON_CODE_REVIEW_TAILS:
        return False
    if tail.startswith("review-") or tail.startswith("judgment") or tail.startswith("jd-judge"):
        return True
    # The plural counts too: `responding-to-pr-reviews` works through a PR's review.
    if tail in ("review", "reviews") or tail.endswith(("-review", "-reviews")):
        return True
    # `verif*` must LEAD the tail, or terminate it as `-verify`. That admits every real
    # verification skill measured in production -- `verify`, `sdd-verify`,
    # `verify-frontend`, `verify-backend`, `verify_changes`,
    # `superpowers:verification-before-completion` -- while still rejecting
    # `email-verify-flow`, where the word merely appears mid-name (the false positive the
    # v8 narrowing was written for, and the only one it should ever have removed).
    #
    # v8 narrowed this from a bare substring to `tail == "verify" or -verify`, which ALSO
    # dropped the prefix forms: measured on the mirdash upload archive that cost 2.2% of
    # the pooled review numerator across 16 users and up to 59.5% for one of them
    # (`verify_changes`), 10.5% for another (`verify-frontend`). Note that the noun form
    # `verification-before-completion` was missed by BOTH the pre-v8 substring rule and
    # v8's tail rule -- "verification" does not contain the substring "verify" -- so
    # admitting it here is a NEW fix, not a restoration. It is worth 357 invocations
    # (37% of the review numerator) on the corpus measured for the v9 re-fit.
    return tail.startswith("verif") or tail.endswith("-verify")


def _review_skill_uses(skills):
    """Count only true review/verification skill invocations from a skills list."""
    return sum(n for k, n in skills if _is_review_skill_name(k))


_TASK_SKILL_NAMES = frozenset({"sdd-tasks", "sdd-ff"})


def _is_task_skill_name(name):
    """True for skills that produce structured task breakdowns (SDD task planning)."""
    tail = str(name or "").lower().split(":")[-1].split("/")[-1]
    return tail in _TASK_SKILL_NAMES


def _task_skill_uses(skills):
    """Count task-planning skill invocations from a skills list."""
    return sum(n for k, n in skills if _is_task_skill_name(k))
