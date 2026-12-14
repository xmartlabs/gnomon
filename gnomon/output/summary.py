import statistics
from collections import Counter
from datetime import datetime, timedelta

from gnomon.config import _pretty_model, _client_version
from gnomon.analysis.churn import git_churn
from gnomon.analysis.metrics import (
    _error_rate_per_100, _error_recovery_ratio, _iteration_depth_stats,
    _fanout_median, _peak_hours, _preferred_days, _active_hours_and_longest_run,
    _token_usage_block,
)
from gnomon.scoring.inputs import (
    SCORING_INPUTS_VERSION,
    build_scoring_inputs as _build_scoring_inputs,
    build_monthly_scoring_stats as _build_monthly_scoring_stats,
)
from gnomon.scoring.profiles import (
    build_profile as _build_profile,
    model_usage_from_models as _model_usage_from_models,
)
from gnomon.scoring.aggregate import score_by_source
from gnomon.scoring.versioning import (
    AQ_VERSION, GSTACK_VERSION, SCORE_CONTRACT_ID, COMPARISON_POLICY,
)
from gnomon.output.source_usage import (
    build_source_usage as _build_source_usage,
    build_source_usage_monthly as _build_source_usage_monthly,
)


def _build_monthly_noticed_stats(
    months, month_prompts, month_tools_count, month_churn, month_models,
    month_model_tokens, month_sessions, month_dates, month_assistant_turns,
    month_thinking_blocks, month_prompt_lengths, month_bash_write_calls,
    month_bash_authored_lines, month_tool_errors, month_recovered_errors,
    month_edits_per_file, month_polite, month_questions, month_delegate,
    month_background, month_scheduled, month_fanouts, month_hour_hist,
    month_weekday_hist, month_tool_counter, month_skill_counter,
    month_mcp_server_counter, month_session_ts,
    no_tool_activity, all_sources_no_agent, cwds, gap_cap_s, burst_gap_s, dow,
    month_words=None,
):
    """Build stats['monthly_noticed_stats'] — one entry per calendar month present
    in the window, chronological. Each entry's `stats` is shaped by the SAME
    `_build_noticed_stats` used for the window block (single shaper → no drift),
    and every derived value reuses the shared anti-drift helpers.

    git_churn is called ONCE per month with that month's [start, next_month_start)
    range — never the window total.
    """
    out = []
    for mk in months:
        year, mon = int(mk[:4]), int(mk[5:7])
        month_start = datetime(year, mon, 1).date()
        next_month_start = (datetime(year + 1, 1, 1) if mon == 12
                            else datetime(year, mon + 1, 1)).date()
        # per-month git churn over the SAME repos as the window call, restricted
        # to this month's range (one call per month).
        gc_m = git_churn(cwds, month_start.isoformat(), next_month_start.isoformat())

        lengths = month_prompt_lengths.get(mk, [])
        avg_len = statistics.mean(lengths) if lengths else 0
        med_len = statistics.median(lengths) if lengths else 0

        active_hours_m, longest_run_m = _active_hours_and_longest_run(
            month_session_ts.get(mk, {}), gap_cap_s, burst_gap_s)

        m_tool_total = month_tools_count.get(mk, 0)
        # Per-month null-honesty: a month with zero tool calls is not measurable
        # even if the surrounding window has tool activity.
        m_no_tool = (m_tool_total == 0)
        ids = _iteration_depth_stats(month_edits_per_file.get(mk, []), m_no_tool)
        err_rate = _error_rate_per_100(
            month_tool_errors.get(mk, 0), m_tool_total, m_no_tool)
        recov = _error_recovery_ratio(
            month_recovered_errors.get(mk, 0), month_tool_errors.get(mk, 0), m_no_tool)
        fanouts = [n for n in month_fanouts.get(mk, {}).values() if n > 0]
        # NOTE: all_sources_no_agent is still window-level (per-month source tracking
        # not available); m_no_tool already forces None for tool-less months, covering
        # the primary case.  Residual: an all-agent-incapable month inside an
        # agent-capable window still returns 0 (not None) for fanout_median.
        fan_med = _fanout_median(fanouts, m_no_tool, all_sources_no_agent)

        partial = {
            "volume": {
                "total_sessions": len(month_sessions.get(mk, ())),
                "total_prompts": month_prompts.get(mk, 0),
                "tool_calls_total": m_tool_total,
                "assistant_turns": month_assistant_turns.get(mk, 0),
                "thinking_blocks": month_thinking_blocks.get(mk, 0),
                "avg_prompt_length_chars": round(avg_len, 1),
                "median_prompt_length_chars": round(med_len, 1),
            },
            "velocity": {
                "git_churn_total": gc_m["churn"],
                "tool_churn_edit_write": month_churn.get(mk, 0),
                "shell_authored_lines_est": month_bash_authored_lines.get(mk, 0),
                "git_repos_seen": gc_m["repos_seen"],
                "git_repos_with_commits": gc_m["repos_with_commits"],
                "active_hours": round(active_hours_m, 1),
            },
            "behavior": {
                "iteration_depth_mean": round(ids["mean"], 2) if ids["mean"] is not None else None,
                "iteration_depth_median": round(ids["median"], 2) if ids["median"] is not None else None,
                "iteration_depth_p90": ids["p90"],
                "iteration_depth_max": ids["max"],
                "files_hammered_over_15x": ids["heavy_files"],
                "tool_errors": month_tool_errors.get(mk, 0),
                "error_rate_per_100_tools": round(err_rate, 1) if err_rate is not None else None,
                "error_recovery_ratio": round(recov, 3) if recov is not None else None,
                "polite_prompts": month_polite.get(mk, 0),
                "questions_asked": month_questions.get(mk, 0),
                "top_words": (month_words or {}).get(mk, Counter()).most_common(20),
                "delegate_actions": month_delegate.get(mk, 0),
                "background_tasks": month_background.get(mk, 0),
                "scheduled_actions": month_scheduled.get(mk, 0),
                "fanout_median": fan_med,
                "longest_run_minutes": round(longest_run_m, 1),
            },
            "stack": {
                "models": month_models.get(mk, Counter()).most_common(),
            },
            "rhythm": {
                "hour_histogram_local": {str(h): month_hour_hist.get(mk, {}).get(h, 0) for h in range(24)},
                "weekday_histogram": {dow[d]: month_weekday_hist.get(mk, {}).get(d, 0) for d in range(7)},
                "peak_hours_local": _peak_hours(month_hour_hist.get(mk, Counter())),
                "preferred_days": _preferred_days(month_weekday_hist.get(mk, Counter()), dow),
            },
            "tools": {
                "top_tools": month_tool_counter.get(mk, Counter()).most_common(100),
            },
            "skills": {
                "top_skills": month_skill_counter.get(mk, Counter()).most_common(100),
            },
            "mcp_servers": {
                "top_mcp_servers": month_mcp_server_counter.get(mk, Counter()).most_common(100),
            },
        }
        out.append({
            "month": mk,
            "range_start": month_start.isoformat(),
            "range_end": (next_month_start - timedelta(days=1)).isoformat(),
            "stats": _build_noticed_stats(partial),
            "token_usage": _token_usage_block(dict(month_model_tokens.get(mk, {}))),
        })
    return out


def _build_noticed_stats(stats):
    """Share-safe evidence slice for the local "What we noticed" cards.

    Count-only / derived values, no prompts, quotes, paths, project names, or raw
    transcript text. Mirdash can store this inside summaryRaw and decide later
    whether to render cards or inspect the evidence.
    """
    v = stats.get("volume") or {}
    b = stats.get("behavior") or {}
    vel = stats.get("velocity") or {}
    st = stats.get("stack") or {}
    t = stats.get("tools") or {}
    sk = stats.get("skills") or {}
    mcps = stats.get("mcp_servers") or {}
    r = stats.get("rhythm") or {}

    models = st.get("models") or []
    model_total = sum(n for _, n in models) or 0
    top_models = [
        {
            "model_id": model_id,
            "label": _pretty_model(model_id),
            "turns": int(turns),
            "pct": round(turns / model_total, 3) if model_total else 0,
        }
        for model_id, turns in models
    ]

    weekday_raw = r.get("weekday_histogram") or {}
    weekday_histogram = {
        day: int(weekday_raw.get(day, 0))
        for day in ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
    }

    return {
        "volume": {
            "total_sessions": v.get("total_sessions", 0),
            "total_prompts": v.get("total_prompts", 0),
            "tool_calls_total": v.get("tool_calls_total", 0),
            "assistant_turns": v.get("assistant_turns", 0),
            "thinking_blocks": v.get("thinking_blocks", 0),
        },
        "shipping": {
            "git_churn_total": vel.get("git_churn_total", 0),
            "tool_churn_edit_write": vel.get("tool_churn_edit_write", 0),
            "shell_authored_lines_est": vel.get("shell_authored_lines_est", 0),
            "git_repos_seen": vel.get("git_repos_seen", 0),
            "git_repos_with_commits": vel.get("git_repos_with_commits", 0),
            "active_hours": vel.get("active_hours", 0),
        },
        "iteration": {
            "depth_mean": b.get("iteration_depth_mean"),
            "depth_median": b.get("iteration_depth_median"),
            "depth_p90": b.get("iteration_depth_p90"),
            "depth_max": b.get("iteration_depth_max"),
            "files_over_15x": b.get("files_hammered_over_15x", 0),
        },
        "errors": {
            "tool_errors": b.get("tool_errors", 0),
            "error_rate_per_100_tools": b.get("error_rate_per_100_tools"),
            "error_recovery_ratio": b.get("error_recovery_ratio"),
        },
        "models": {
            "top_models": top_models,
        },
        "rhythm": {
            "peak_hours_local": list(r.get("peak_hours_local") or []),
            "weekday_histogram": weekday_histogram,
            "preferred_days": list(r.get("preferred_days") or []),
        },
        "prompts": {
            "avg_length_chars": v.get("avg_prompt_length_chars", 0),
            "median_length_chars": v.get("median_prompt_length_chars", 0),
            "polite_prompts": b.get("polite_prompts", 0),
            "questions_asked": b.get("questions_asked", 0),
            **({"top_words": [{"word": w, "count": int(c)} for w, c in b["top_words"]]}
               if b.get("top_words") else {}),
        },
        "agents": {
            "delegate_actions": b.get("delegate_actions", 0),
            "background_tasks": b.get("background_tasks", 0),
            "scheduled_actions": b.get("scheduled_actions", 0),
            "fanout_median": b.get("fanout_median"),
        },
        "sessions": {
            "longest_run_minutes": b.get("longest_run_minutes", 0),
        },
        "tools": {
            "top_tools": [
                {"name": str(name), "calls": int(calls)}
                for name, calls in (t.get("top_tools") or [])
            ],
        },
        "skills": {
            "top_skills": [
                {"name": str(name), "calls": int(calls)}
                for name, calls in (sk.get("top_skills") or [])
            ],
        },
        "mcp_servers": {
            "top_mcp_servers": [
                {"server": str(server), "calls": int(calls)}
                for server, calls in (mcps.get("top_mcp_servers") or [])
            ],
        },
    }

def _profiles_by_source(scoring_inputs_by_source, bucket_scoring_inputs_by_source=None,
                        bucket_metadata=None):
    """Precompute per-source + aggregate profiles (so mirdash just displays them — no
    recompute). Each per-source profile's model_usage is populated from that source's own
    stack.models (score_by_source leaves it empty); tokens are 0 there (token usage is only
    tracked corpus-wide). The aggregate keeps model_usage empty (it's a score blend).

    The two bucket arguments are a REPLAY-ONLY path since v11: `build_summary` no longer
    passes them (nothing produces a recency bucket), but `gnomon/scoring/replay.py`
    mirrors this function and DOES pass them when a pre-v11 payload carries a bucket
    breakdown. Dropping the parameters here would silently break that mirror."""
    sbs = score_by_source(
        scoring_inputs_by_source or {},
        bucket_scoring_inputs_by_source=bucket_scoring_inputs_by_source,
        bucket_metadata=bucket_metadata,
    )
    for src, profile in (sbs.get("by_source") or {}).items():
        window = (scoring_inputs_by_source.get(src) or {}).get("window") or {}
        models = (window.get("stack") or {}).get("models") or []
        tok_by_model = {e["model_id"]: e
                        for e in ((window.get("token_usage") or {}).get("by_model") or [])}
        profile["model_usage"] = _model_usage_from_models(models, tok_by_model)
    return sbs


def _scoring_window_months(corpus):
    """How many whole calendar months of corpus this run pooled, or None when the run
    cannot state a number -- published as `context.window_months`.

    This is the payload's own declaration of its CORPUS SCALE, and the only thing
    `gnomon/scoring/replay.py::_require_comparable_scoring_window` is allowed to trust
    when deciding whether a persisted payload may be re-scored into the live cohort. It
    matters because `DEFAULT_SCORING_WINDOW_MONTHS` is a calibration constant: every
    absolute ceiling and both session-count floors in `gnomon/scoring/aq.py` are judged
    against the corpus one window produces, so a six-month payload and a one-month payload
    are not comparable even though they are byte-identical in shape.

    It is derived from the bounds the run genuinely had (`corpus.window`, i.e. the
    `--since`/`--until` pair `gnomon/sources/discovery.py::parse_window` resolved), NOT
    from a flag: `--window=N` is a flag on the UPLOAD wrapper that a locally invoked
    paxel never sees, so a payload that echoed it would say nothing about the corpus it
    actually covered. Deriving it here is what lets replay() refuse a laundered payload
    instead of guessing from `score_contract_id`, which `build_summary` stamps
    unconditionally whatever the span.

    Two returns, and the None one is deliberate:

      * an INT when both bounds land on the first instant of a calendar month, which is
        the only shape that can honestly be counted in months. It is also exactly what
        `gnomon/upload/mirdash.py::_anchor_window` requests for every monthly upload, so
        every uploaded payload declares an integer and it always equals the `--window=N`
        that produced it (pinned in tests/test_window_flag.py).
      * None -- "this corpus has no statable month count" -- for everything else: an
        UNBOUNDED run (no `--since`, no `--until`, so the span is whatever survived
        transcript retention rather than anything the run chose), a half-bounded run, and
        rolling/ad-hoc windows like `--last=30d` that do not land on calendar boundaries.
        None is a DECLARATION, not an absence: the key is still present, and replay()
        refuses it. Reading an unbounded run as one month is precisely the failure this
        function exists to prevent, and rounding a 30-day rolling window to "1" would
        re-introduce it for every corpus that straddles a month boundary.

    The observed EVENT range is deliberately not used as a fallback bound. It would make
    the declaration depend on where a corpus happens to fall relative to a month boundary
    (two sessions on Jun 30 and Jul 1 would read as a two-month corpus; the same two
    sessions a week later as a one-month one) and would give the field two meanings
    depending on how the run was invoked.
    """
    window = (corpus or {}).get("window") or {}
    since, until = window.get("since"), window.get("until")
    if not since or not until:
        return None
    try:
        start, end = datetime.fromisoformat(since), datetime.fromisoformat(until)
    except (TypeError, ValueError):
        return None
    if not (_is_month_start(start) and _is_month_start(end)):
        return None
    months = (end.year - start.year) * 12 + (end.month - start.month)
    return months if months >= 1 else None


def _is_month_start(dt):
    """True when `dt` is the first instant of a calendar month. `until` is the EXCLUSIVE
    next-midnight parse_window derives from the inclusive `--until` day, so a window that
    covers whole calendar months has BOTH bounds sitting exactly here."""
    return (dt.day == 1 and dt.hour == 0 and dt.minute == 0
            and dt.second == 0 and dt.microsecond == 0)


def build_summary(stats):
    """The shareable subset for the low-cost feedback loop (docs/get-started/usage.md):
    the 8 high-signal MEASURED metrics + monthly progression + rubric profile block.
    The profile sub-dict carries scores/level/archetype/steering; all values are computed
    or count-based — no prompts, verbatim quotes, file paths, or file contents.
    Includes raw tool, skill, and MCP server names; user-chosen identifiers can
    therefore contain project/customer/environment names.
    No `bucket_scoring_inputs` block is emitted since v11 removed the recency blend that
    produced it; `payload_features.omitted` says so. See gnomon/scoring/replay.py for the
    recompute contract the shipped per-source blocks support (exact for single-source,
    approximate for multi-source) and for how a pre-v11 payload's bucket block is still
    read back."""
    v, b, vel, st, t, c = (stats["volume"], stats["behavior"], stats["velocity"],
                           stats["stack"], stats["tools"], stats["corpus"])
    result = {
        "context": {
            "date_range": c.get("date_range"),
            "window": c.get("window"),
            # The corpus SCALE this payload was pooled over, derived from the bounds
            # above -- see _scoring_window_months. Stamped unconditionally (null when the
            # run cannot state a month count) so a payload never leaves here without
            # saying what span its counters cover; replay() refuses anything that is not
            # the live DEFAULT_SCORING_WINDOW_MONTHS. This is the SCORING window only --
            # `noticed_stats_monthly` is deliberately wider (gnomon/cli/local.py's
            # MONTHLY_SELF_HEAL_MONTHS) and is never published here.
            "window_months": _scoring_window_months(c),
            "sources": sorted((c.get("sources") or {}).keys()),
            "total_sessions": v["total_sessions"],
            "total_prompts": v["total_prompts"],
            "client_version": _client_version(),
            # The ACTUAL observed span of events (always all_min_dt/all_max_dt),
            # independent of date_range above (which reports the *requested*
            # window verbatim when one is given) -- see coverage-index capability.
            "observed_range": c.get("observed_range") or [None, None],
        },
        "planning_ratio_explore_to_doing": b["planning_ratio_explore_to_doing"],
        **({"plan_sessions_degraded": True} if b.get("plan_sessions_degraded") else {}),
        "errors": {
            "error_recovery_ratio": b["error_recovery_ratio"],
            "error_rate_per_100_tools": b["error_rate_per_100_tools"],
        },
        "iteration_depth": {
            "mean": b["iteration_depth_mean"], "median": b["iteration_depth_median"],
            "p90": b["iteration_depth_p90"], "max": b["iteration_depth_max"],
            "files_over_15x": b["files_hammered_over_15x"],
        },
        "churn": {
            "git_churn_total": vel["git_churn_total"],
            "tool_churn_edit_write": vel["tool_churn_edit_write"],
            "active_hours": vel["active_hours"],
            "actions_per_prompt": b["actions_per_prompt"],
            **({"git_coverage_warning": (
                "Tool-authored churn is high but no git repos were resolved. "
                "Run locally with access to your project directories and .git folders."
            )} if vel.get("tool_churn_edit_write", 0) > 0 and vel.get("git_repos_seen", 0) == 0 else {}),
        },
        "orchestration": {
            "fanout_median": b["fanout_median"],
            "max_session_fanout": b.get("max_session_fanout"),
            "parallel_dispatch_turns": b.get("parallel_dispatch_turns", 0),
            "parallel_session_share": b.get("parallel_session_share"),
            "delegating_sessions": b.get("delegating_sessions", 0),
            "delegate_actions": b["delegate_actions"],
            "orchestratable_sessions": b.get("orchestratable_sessions", 0),
            "delegated_orchestratable_sessions": b.get("delegated_orchestratable_sessions", 0),
        },
        "compounding_writes": st["compounding_writes"],
        "ecosystem": {
            "skills_distinct": st["skills_distinct"],
            "skills_total": st["skills_total"],
            **({"model_signal_missing": True} if st.get("model_signal_missing") else {}),
            "top_skills": [
                {"name": str(name), "calls": int(calls)}
                for name, calls in (st.get("top_skills") or [])
            ],
            "mcp_servers_distinct": t["mcp_servers_distinct"],
            "mcp_knowledge_calls": t.get("mcp_knowledge_calls", 0),
            "mcp_knowledge_servers": t.get("mcp_knowledge_servers", 0),
            "top_mcp_servers": [
                {"server": str(server), "calls": int(calls)}
                for server, calls in (t.get("top_mcp_servers") or [])
            ],
        },
        "progression_monthly": (stats.get("progression") or {}).get("monthly", []),
        "noticed_stats_monthly": stats.get("monthly_noticed_stats", []),
        # Coverage-index capability (honest-aq-series): per-month
        # {flag, indexed_interactive_sessions, available_transcripts,
        #  interactive_coverage, transcript_only_sessions}, composed in
        # gnomon/cli/local.py from gnomon/coverage.py -- outside
        # scoring_inputs_by_source, so replay()/rate denominators are
        # unaffected. Never a scoring input (history.jsonl carries no tool/
        # model/token data). Advisory ratio only -- never asserted as an
        # exact percentage.
        "coverage": stats.get("coverage") or {},
        "profile": _build_profile(stats),
        "scoring_inputs_version": stats.get("scoring_inputs_version", SCORING_INPUTS_VERSION),
        "aq_version": AQ_VERSION,
        "gstack_version": GSTACK_VERSION,
        "score_contract_id": SCORE_CONTRACT_ID,
        "comparison_policy": COMPARISON_POLICY,
        "scoring_inputs_by_source": stats.get("scoring_inputs_by_source", {}),
        # No bucket arguments since v11: nothing produces a recency bucket any more, so
        # every per-source profile is scored from that source's own window block alone.
        "profiles_by_source": _profiles_by_source(
            stats.get("scoring_inputs_by_source") or {}),
        "source_usage": _build_source_usage(stats.get("scoring_inputs_by_source") or {}),
        "source_usage_monthly": _build_source_usage_monthly(stats.get("scoring_inputs_by_source") or {}),
        "token_usage": stats.get("token_usage") or {
            "total_input": 0, "total_output": 0,
            "total_cache_read": 0, "total_cache_creation": 0,
            "by_model": [],
        },
    }
    # ---- recompute-grade-payload ------------------------------------------------
    # A recompute job re-derives profile.aq from `scoring_inputs_by_source` alone, with no
    # access to local transcripts. See gnomon/scoring/replay.py for the exactness
    # contract: single-source is exact (the per-source window block IS the corpus block);
    # multi-source is approximate (weighted mean of per-source scores) -- an earlier
    # revision also shipped a `scoring_inputs_corpus` merged-corpus block for EXACT
    # multi-source recompute, but it cost ~487 KB on real 8-source data and pushed the
    # payload over the mirdash ingest cap; the requirement was relaxed to
    # approximate-is-acceptable and that block was dropped entirely.
    #
    # No `bucket_scoring_inputs` block is emitted either, for any run: v11 removed the
    # recency blend, so there is no bucket to persist. `payload_features.omitted` names
    # that, and replay.py still READS the block on payloads captured before v11.
    result["payload_features"] = stats.get("_payload_features") or {
        "version": 1,
        "supported": ["bucket_scoring_inputs", "upload_size_guard"],
        "emitted": [],
        "omitted": [],
        # NOTE: no `recency_blend` marker here -- this fallback branch means
        # `stats` never went through local.py's real _payload_features
        # computation (e.g. build_summary() called directly on a hand-built
        # stats dict), so build_summary() has no basis to assert whether a
        # blend was enabled/computed for it. Asserting a confident "disabled"
        # marker here would be a guess, not a fact.
    }
    timing = stats.get("timing")
    if timing:
        result["timing"] = timing
    return result
