"""Per-source and aggregate scoring on top of the per-source raw scoring inputs.

The whole-corpus `profile` (gnomon/output/summary.py::_build_profile) pools every
source into one stats dict and scores it once, with capabilities = UNION of sources.
That dilutes a high-signal source (e.g. Claude) when a low-capability source (e.g.
Cursor, which can't record skills/toolsearch/tasktool) is mixed in.

This module recomputes scores PER SOURCE — each from its OWN single-source slice, so
compute_aq keys its capability set off that one source (SOURCE_CAPS) and drops +
renormalizes the terms that source can't record (no penalty, no dilution). It then
combines the per-source SCORES into an aggregate.

AGGREGATE RULE (documented contract — mirdash mirrors this in TS):
    Do NOT pool the raw inputs (pooling re-introduces the union-capability dilution and
    lets a noisy source drown a precise one). Instead combine the per-source SCORES with
    a tool-volume activity weight:

        aggregate_score = Σ_s (w_s · score_s) / Σ_s w_s

    Live runs pass no blend components, so w_s is the window's
    tool_calls_total(s). A REPLAY of a payload captured before v11 can still supply
    per-source recency buckets (see `_blend_profiles`), and then w_s is the sum of
    configured component weight multiplied by that component's tool calls.

    Applied to the AQ total, each AQ pillar, and the Execution/Engineering
    gstack axes. Aggregate Planning is recomputed from synthesized corpus stats
    so unavailable source identity removes and renormalizes its skill-practice
    term instead of being hidden by an average of already-scored source axes.
    A source with zero effective tool activity contributes zero weight. When
    every source has zero weight the aggregate falls back to a simple unweighted mean so a
    degenerate corpus still yields a well-formed (zero-ish) profile rather than a
    divide-by-zero.

    The aggregate's non-numeric fields (tier, archetype, steering, growth_edges,
    signature_moves) are derived from the WEIGHTED-MEAN numbers via the same vocabulary /
    selection logic the single-source path uses, so they stay internally consistent with
    the combined score (e.g. tier is the band the aggregate aq_diagnostic lands in).

ONE CANONICAL COMBINED AQ:
    The aggregate AQ is a DIAGNOSTIC (`aggregate.aq_diagnostic`), not a published score.
    `profile.aq` is the canonical combined AQ that gets PUBLISHED, and since v11 it IS the
    `compute_aq` output over the merged corpus, unmodified: `gnomon/cli/local.py` scores the
    merged corpus once and publishes that. Distinct counts being UNIONS is the reason the
    merged corpus is preferred over combining per-source SCORES. Measured on a real
    three-source corpus: the merged stats see
    7 MCP servers where the Claude slice alone sees 6, and 42 CLIs where it sees 41, so merged
    Tool command scores 22.5/28 against 21.5/28 for Claude alone. A user who commands 7 MCP
    servers spread across three tools genuinely commands 7; blending per-source SCORES
    systematically under-counts breadth of tooling, and no post-hoc weighting recovers a union
    from already-collapsed numbers. Publishing two combined numbers also forced every consumer
    to pick one, which is a scoring decision no dashboard should be making.

    The two numbers do NOT converge, and that is the argument for picking the merged one:
    distinct counts are unions. Measured on a real three-source corpus, the merged stats
    carried 24 MCP servers against 19 for Claude alone and 6 for Codex, and 95 distinct
    skills against 65 and 66 — a user who commands 24 servers spread across three tools
    genuinely commands 24, and a mean of already-scored per-source numbers cannot recover
    that. The gap stays around 5 points; publishing one answer is what retires the choice.
"""

# The MODULE is imported, not the two Model mix constants by name, and
# `blend_model_mix_components` reads them as attributes at call time. Binding the names
# here would give this module a SEPARATE binding, which tracks a source edit but not a
# runtime patch -- and a runtime patch is exactly how the per-constant sensitivity tests
# prove the coupling holds. Reading through the module is the technique
# calibration.py's `_registered_value` already uses, for the same stated reason.
#
# The blend is REPLAY-ONLY since v11 (see `_blend_profiles` below: a live run supplies no
# bucket components). That lowers the stakes but does not remove them -- it still scores
# pre-v11 payloads, so a private copy of a registered target would publish numbers that
# disagree with the live scorer after any retune.
from gnomon.scoring import aq as _aq
from gnomon.scoring.aq import compute_aq
from gnomon.scoring.gstack import compute_scores, score_breakdown, _axis_verdict
from gnomon.scoring.planning_evidence import _nonnegative_integral_count, _planning_skill_evidence
from gnomon.scoring.archetype import pick_archetype
from gnomon.scoring.insights import (
    steering_reading, growth_edges_structured, signature_moves_structured,
)
from gnomon.scoring.profiles import build_profile, stats_from_scoring_block
from gnomon.scoring.versioning import SCORE_CONTRACT_ID, IncompatibleScoreContract


# ---- The recency blend: REMOVED as a producer in v11, kept as a reader ---------------
# Until v11 the published AQ was `0.65 * recent_30d + 0.35 * full_window`, applied axis by
# axis (`_blend_aq`). The blend was written when the default scoring window was SIX
# calendar months: `recent_30d` was a short, reactive reading and `full_window` a genuinely
# longer baseline, so 65/35 damped one unusual month against five stable ones. v10 narrowed
# the scoring window to ONE calendar month (aq.DEFAULT_SCORING_WINDOW_MONTHS) and that
# stopped being true. Both components ended at the same anchor, `full_window` spanned the
# calendar month (28-31 days) and `recent_30d` the trailing 30, so their intersection was
# 28-30 days -- 93.3% of their union for a 28-day February, 96.7% for a 29-day one, 96.8%
# for a 31-day month and exactly 100% for any 30-day month. The blend was no longer damping
# anything: it read one month twice and averaged it with itself.
#
# Measured before removing it, on a real 8-source corpus over 2026-07 (31 days, the worst
# overlap case at 96.8%): the two components' per-axis normalized scores agreed to within
# 0.006, the blended published AQ was 92 against an unblended 92 -- a 0.0 point difference
# -- and the largest per-axis movement was 0.2 points on Orchestration
# (.context/blend-degeneracy-measure.py). Removing it is therefore a near-zero-movement
# change, shipped as its own contract bump (11:11:11) anyway so that any movement stays
# attributable to exactly one cause.
#
# It also removed a real defect. `_blend_aq` copies each axis's `signals` verbatim from the
# highest-effective-weight component, i.e. `recent_30d`, while `stats["volume"]` stayed
# full-window. Anything reading a count out of the published AQ and dividing it by a
# full-window denominator was mixing two spans -- `gnomon/cli/local.py::tools_diagnostic`
# (the `--tools` table) did exactly that, and under-reported every count for any month
# whose first day fell outside the trailing 30 days.
#
# WHAT STAYS, AND WHY. Everything below that READS a blend is still here: `_blend_aq`,
# `_blend_partial_terms`, `_blend_profiles` and `HISTORY_WEIGHT`. `gnomon/scoring/replay.py`
# recomputes payloads captured BEFORE v11, and those carry `bucket_scoring_inputs` blocks
# that must still be replayable -- dropping the composition would silently retire data this
# code already published. What is gone is everything that PRODUCED a blend: the bucket
# definitions (`AQ_BUCKETS`, `RECENT_WEIGHT`, `RECENT_WINDOW_DAYS`), the enable flag, and
# `gnomon/cli/local.py`'s bucket windows and bucket accumulators.
#
# `HISTORY_WEIGHT` is the weight replay gives the `full_window` component when it
# reconstructs one of those historical blends. It is not applied to any live score.
HISTORY_WEIGHT = 0.35


def blend_model_mix_components(components):
    """Blend Model Mix while treating unavailable routing as N/A, never as zero."""
    if not components:
        return 0.0
    total = sum(weight for weight, _ in components) or 1.0
    distinct = sum(weight * min(1.0, signals.get("distinct_models", 0)
                                / _aq.MODELS_DISTINCT_CEILING)
                   for weight, signals in components) / total
    offload = sum(weight * min(1.0, signals.get("offload_share", 0)
                               / _aq.OFFLOAD_SHARE_TARGET)
                  for weight, signals in components) / total
    measured = [(weight, (signals.get("routing") or {}).get("score"))
                for weight, signals in components
                if (signals.get("routing") or {}).get("state") == "measured"
                and (signals.get("routing") or {}).get("score") is not None]
    if not measured:
        return 0.5 * distinct + 0.5 * offload
    routing_weight = sum(weight for weight, _ in measured) or 1.0
    routing = sum(weight * score for weight, score in measured) / routing_weight
    return 0.35 * distinct + 0.35 * offload + 0.30 * routing


def _aq_tier_for(total):
    """The single AQ→tier vocabulary, kept identical to compute_aq's banding."""
    return ("Elite" if total >= 88 else "Advanced" if total >= 75 else "Proficient" if total >= 60
            else "Adequate" if total >= 45 else "Apprentice" if total >= 25 else "Novice")


def _slice_to_stats(block):
    """A scoring-input block is already stats-shaped (corpus.sources + volume/velocity/
    behavior/stack/tools). The scoring fns also read a few optional keys via .get(); this
    fills the ones that matter so single-source scoring matches the whole-corpus path."""
    return stats_from_scoring_block(block)


def _profile_from_block(block):
    """Run the existing scoring fns over a single source's scoring-input slice and return
    a profile dict in the SAME shape build_summary's `profile` produces."""
    stats = _slice_to_stats(block)
    stats["agentic"] = compute_aq(stats)
    return build_profile(stats, model_usage=[])


def _weighted_mean(pairs):
    """Σ(w·v)/Σw over (weight, value) pairs; unweighted mean when all weights are 0."""
    tot_w = sum(w for w, _ in pairs)
    if tot_w:
        return sum(w * v for w, v in pairs) / tot_w
    vals = [v for _, v in pairs]
    return (sum(vals) / len(vals)) if vals else 0.0


def _aggregate_profile(per_source):
    """Combine per-source profiles into the aggregate profile (weighted by tool volume).
    See module docstring for the rule. Pillars/axes are matched by name across sources so
    a source that dropped an N/A pillar simply contributes nothing to that pillar's mean.
    """
    items = list(per_source.items())  # [(source, {weight, profile}), ...]

    def W(entry):
        return entry["weight"]

    # ---- AQ total + tier ----
    aq_total = round(_weighted_mean([(W(e), e["profile"]["aq"]["aq_0_100"]) for _, e in items]))
    # ---- AQ pillars (by name) ----
    pillar_names, pillar_meta = [], {}
    for _, e in items:
        for p in e["profile"]["aq"].get("pillars", []):
            if p["name"] not in pillar_meta:
                pillar_names.append(p["name"])
                pillar_meta[p["name"]] = p.get("weight", 0)
    agg_pillars = []
    for name in pillar_names:
        pairs = [(W(e), p["score"]) for _, e in items
                 for p in e["profile"]["aq"].get("pillars", []) if p["name"] == name]
        agg_pillars.append({"name": name, "weight": pillar_meta[name],
                            "score": round(_weighted_mean(pairs), 1)})
    agg_aq = {
        "aq_0_100": aq_total,
        "tier": _aq_tier_for(aq_total),
        "pillars": agg_pillars,
        "score_contract_id": SCORE_CONTRACT_ID,
    }

    # Synthesize corpus stats before assembling axes. Planning must be scored
    # from pooled qualified numerator/denominator, not averaged from source
    # scores (which could hide an unmeasured contributor).
    synth = _synth_stats_for_aggregate(items, agg_aq)

    # ---- gstack axes (Execution/Planning/Engineering) ----
    def axis_mean(axis):
        return round(_weighted_mean(
            [(W(e), e["profile"]["scores"][axis]["value"]) for _, e in items]), 1)
    agg_scores = {
        "execution": {"value": axis_mean("execution")},
        "planning": {"value": compute_scores(synth)["Planning"]},
        "engineering": {"value": axis_mean("engineering")},
    }

    # ---- non-numeric fields derived from the AGGREGATE numbers (internally consistent) ----
    arch_scores = {"Execution": agg_scores["execution"]["value"],
                   "Planning": agg_scores["planning"]["value"],
                   "Engineering": agg_scores["engineering"]["value"]}
    # Build a minimal stats dict carrying the aggregate AQ so insight pickers that read
    # stats["agentic"].pillars stay consistent with the combined score. The archetype /
    # steering / growth / signature pickers read behavior+volume — use the tool-volume
    # weighted means of those so the narrative matches the combined numbers.
    arch_title, arch_quote = pick_archetype(synth, arch_scores)
    return {
        # NOT `aq`: the canonical combined AQ is `profile.aq`, scored from the merged corpus
        # so distinct counts stay unions (see the module docstring). This weighted mean of
        # per-source scores remains as an auditable per-source diagnostic and as the input the
        # aggregate's own Planning axis and narratives are derived from — it is deliberately
        # NOT a second published score.
        "aq_diagnostic": agg_aq,
        "canonical_aq": "profile.aq",
        "archetype": {"title": arch_title, "quote": arch_quote},
        "scores": _expand_axes(agg_scores, synth),
        "steering": steering_reading(synth),
        "growth_edges": growth_edges_structured(synth, arch_scores),
        "signature_moves": signature_moves_structured(synth),
        "model_usage": [],
        "combination": {
            "rule": "weighted_mean_except_synthesized_planning",
            "weight": "tool_calls_total",
            # Declared rather than left implicit: `weight` above is the rule mirdash mirrors in
            # TS, and one field genuinely departs from it. `behavior.actions_per_prompt` is
            # pooled on its own denominator so the result is the POOLED ratio instead of a
            # tool-volume average of per-source ratios (see _synth_stats_for_aggregate).
            "weight_exceptions": {"behavior.actions_per_prompt": "total_instructions"},
            "weights": {src: e["weight"] for src, e in items},
            "axes": {
                "execution": "tool_volume_weighted_mean",
                "planning": "recomputed_from_synthesized_corpus",
                "engineering": "tool_volume_weighted_mean",
            },
        },
    }


def _expand_axes(agg_scores, synth):
    """The aggregate axis VALUE is the weighted mean of the per-source axis values (the
    documented rule), NOT the synth-pooled breakdown. We keep the full score_breakdown
    shape (subs are the tool-volume synth blend — a descriptive breakdown), but every
    axis-level field that quotes the score is recomputed from the weighted-mean value so
    the axis VALUE, verdict, and narrative agree (no `value=8.3` next to a `7.7/10`
    narrative). The per-sub percentages remain the synth blend (supporting detail)."""
    sb = score_breakdown(synth)
    for ax in ("execution", "planning", "engineering"):
        v = agg_scores[ax]["value"]
        av = _axis_verdict(v)
        sb[ax]["value"] = v
        sb[ax]["score_out_of_10"] = f"{v} / 10"
        sb[ax]["axis_verdict"] = av
        subs = sb[ax].get("subs") or []
        live_subs = [sub for sub in subs if sub.get("pct") is not None]
        if live_subs:
            best = max(live_subs, key=lambda s: s.get("pct", 0))
            drag = next((s for s in live_subs if s.get("is_drag")), live_subs[-1])
            sb[ax]["axis_narrative"] = (
                f"{ax.capitalize()} scores {v}/10 ({av}). "
                f"Strongest: {best['label']} ({best['score_pct']}%); "
                f"weakest: {drag['label']} ({drag['score_pct']}%).")
    return sb


def _synth_stats_for_aggregate(items, agg_aq):
    """Tool-volume-weighted blend of the per-source behavior/volume/velocity/stack/tools
    fields, so the narrative pickers (archetype/steering/growth/signature) read numbers
    consistent with the combined score. AQ is the already-combined aggregate AQ."""
    def wmean(path_get, weight_get=None):
        """Tool-volume-weighted mean, or weighted by `weight_get(block)` when supplied.

        `weight_get` exists for ONE field, `behavior.actions_per_prompt`. Every other field
        pooled here is a per-tool-call quantity, so `e["weight"]` (the source's
        `tool_calls_total`, see score_by_source) is genuinely its population. That field's
        population is its own denominator, and since v12 the two are not even close: its
        numerator counts TOP-LEVEL calls while `tool_calls_total` stays deliberately
        sidechain-inclusive, so a delegation-heavy source arrives with a large weight and a
        small value at once and drags the mean far below the truth.
        """
        pairs = []
        for _, e in items:
            w = e["weight"] if weight_get is None else weight_get(e["block"])
            v = path_get(e["block"])
            if v is not None:
                pairs.append((w, v))
        return _weighted_mean(pairs) if pairs else 0

    def _instructions(blk):
        """The denominator `behavior.actions_per_prompt` was divided by, per source.

        Weighting a mean of ratios by each ratio's own denominator is what makes the result
        the POOLED ratio rather than an average of ratios:
            sum_i d_i * (n_i / d_i) / sum_i d_i  ==  sum_i n_i / sum_i d_i
        so this is exact, not a closer approximation. Falls back to `total_prompts` for a
        pre-v12 block, which is the denominator that block's own ratio was built with;
        falling back to 0 would drop the source out of the pool entirely.
        """
        vol = blk.get("volume") or {}
        return vol.get("total_instructions", vol.get("total_prompts", 0)) or 0

    def wsum(path_get):
        return sum(int(path_get(e["block"]) or 0) for _, e in items)

    # Planning is a session-rate metric, so every active source participates even
    # when it emitted zero tools. Other aggregate axes retain tool-volume weights.
    planning_items = [
        (src, entry) for src, entry in items
        if _nonnegative_integral_count(
            (entry["block"].get("volume") or {}).get("total_sessions")) not in (None, 0)
    ]

    def planning_sum(field):
        total = 0
        valid = True
        for _, entry in planning_items:
            raw = (entry["block"].get("behavior") or {}).get(field, 0)
            value = _nonnegative_integral_count(raw)
            if value is None:
                valid = False
                continue
            total += value
        return total, valid

    b = lambda blk: blk.get("behavior") or {}
    v = lambda blk: blk.get("volume") or {}
    vel = lambda blk: blk.get("velocity") or {}
    st = lambda blk: blk.get("stack") or {}
    t = lambda blk: blk.get("tools") or {}

    merged_skills = {}
    merged_models = {}
    for _, e in items:
        # skills_all (cap 200), NOT top_skills (cap 15): the narrative pickers
        # (archetype/steering/growth/signature) match needle skills by substring, so a
        # 15-item view could silently drop a needle ranked past 15. Same reason local.py
        # caps skills_all high.
        for k, n in (st(e["block"]).get("skills_all") or []):
            merged_skills[k] = merged_skills.get(k, 0) + n
        for k, n in (st(e["block"]).get("models") or []):
            merged_models[k] = merged_models.get(k, 0) + n

    _planning_evidence = [
        _planning_skill_evidence(
            b(entry["block"]), v(entry["block"]).get("total_sessions"))
        for _, entry in planning_items
    ]
    _planning_all_legacy = bool(_planning_evidence) and all(
        evidence["legacy"] for evidence in _planning_evidence)
    _planning_all_new = bool(_planning_evidence) and all(
        not evidence["legacy"] for evidence in _planning_evidence)
    _planning_new_valid = _planning_all_new and all(
        evidence["planning_sessions"] is not None
        and evidence["eligible_sessions"] is not None
        and evidence["unmeasured_sessions"] is not None
        for evidence in _planning_evidence)
    _planning_numerator = sum(
        evidence["planning_sessions"] or 0 for evidence in _planning_evidence)
    _planning_denominator = sum(
        evidence["eligible_sessions"] or 0 for evidence in _planning_evidence)
    _planning_unmeasured = sum(
        evidence["unmeasured_sessions"] or 0 for evidence in _planning_evidence)

    synth = {
        "corpus": {"sources": {src: {} for src, _ in planning_items}},
        "agentic": agg_aq,
        "volume": {
            "total_sessions": sum(int(v(e["block"]).get("total_sessions") or 0)
                                  for _, e in planning_items),
            "total_prompts": wsum(lambda blk: v(blk).get("total_prompts")),
            "tool_calls_total": wsum(lambda blk: v(blk).get("tool_calls_total")),
            "thinking_blocks": sum(int(v(e["block"]).get("thinking_blocks") or 0)
                                   for _, e in planning_items),
        },
        "velocity": {
            "tool_churn_edit_write": wsum(lambda blk: vel(blk).get("tool_churn_edit_write")),
            "shell_authored_lines_est": wsum(lambda blk: vel(blk).get("shell_authored_lines_est")),
            "active_hours": round(sum(vel(e["block"]).get("active_hours") or 0 for _, e in items), 1),
        },
        "behavior": {
            "planning_ratio_explore_to_doing": round(wmean(lambda blk: b(blk).get("planning_ratio_explore_to_doing")), 2),
            # Weighted by the ratio's OWN denominator, not by tool volume -- see wmean /
            # _instructions above. Worked example that motivated it: source A (10
            # instructions, 100 top-level, 0 sidechain -> 10.0) and source B (10 instructions,
            # 10 top-level, 990 sidechain -> 1.0) pooled to 1.8 under a tool-volume weight
            # against a true pooled ratio of 5.5, a 3x understatement pushing the reading onto
            # the Steering band's low-end ramp.
            "actions_per_prompt": round(
                wmean(lambda blk: b(blk).get("actions_per_prompt"), _instructions), 1),
            "questions_asked": wsum(lambda blk: b(blk).get("questions_asked")),
            "delegate_actions": wsum(lambda blk: b(blk).get("delegate_actions")),
            "background_tasks": wsum(lambda blk: b(blk).get("background_tasks")),
            "shell_test_runs": wsum(lambda blk: b(blk).get("shell_test_runs")),
            "plan_sessions": wsum(lambda blk: b(blk).get("plan_sessions")),
            "planning_skill_sessions": _planning_numerator,
            "eligible_change_sessions": planning_sum("eligible_change_sessions")[0],
            "planned_eligible_sessions": planning_sum("planned_eligible_sessions")[0],
            "ordered_facts_state": (
                "measured" if planning_items and all(
                    b(e["block"]).get("ordered_facts_state") == "measured"
                    for _, e in planning_items)
                else "unmeasured"),
            "fanout_median": wmean(lambda blk: b(blk).get("fanout_median")),
            "max_session_fanout": max((b(e["block"]).get("max_session_fanout") or 0) for _, e in items) if items else 0,
            "parallel_dispatch_turns": wsum(lambda blk: b(blk).get("parallel_dispatch_turns")),
            "delegating_sessions": wsum(lambda blk: b(blk).get("delegating_sessions")),
            "parallel_session_share": wmean(lambda blk: b(blk).get("parallel_session_share")),
            "iteration_depth_mean": wmean(lambda blk: b(blk).get("iteration_depth_mean")),
            "iteration_depth_p90": wmean(lambda blk: b(blk).get("iteration_depth_p90")),
            "iteration_depth_max": max((b(e["block"]).get("iteration_depth_max") or 0) for _, e in items) if items else 0,
            "files_hammered_over_15x": wsum(lambda blk: b(blk).get("files_hammered_over_15x")),
            "error_rate_per_100_tools": wmean(lambda blk: b(blk).get("error_rate_per_100_tools")),
            "error_recovery_ratio": wmean(lambda blk: b(blk).get("error_recovery_ratio")),
            "api_errors_retries": wsum(lambda blk: b(blk).get("api_errors_retries")),
            "orchestratable_sessions": wsum(lambda blk: b(blk).get("orchestratable_sessions")),
            "delegated_orchestratable_sessions": wsum(lambda blk: b(blk).get("delegated_orchestratable_sessions")),
        },
        "stack": {
            "top_skills": sorted(merged_skills.items(), key=lambda kv: -kv[1]),
            "skills_all": sorted(merged_skills.items(), key=lambda kv: -kv[1]),
            "models": sorted(merged_models.items(), key=lambda kv: -kv[1]),
            "compounding_writes": wsum(lambda blk: st(blk).get("compounding_writes")),
            "skills_distinct": wsum(lambda blk: st(blk).get("skills_distinct")),
            "skills_total": wsum(lambda blk: st(blk).get("skills_total")),
            "subagent_types_distinct": max((st(e["block"]).get("subagent_types_distinct") or 0) for _, e in items) if items else 0,
            "max_session_subagent_types": max((st(e["block"]).get("max_session_subagent_types") or 0) for _, e in items) if items else 0,
            "subagent_types": [],
        },
        "tools": {
            "top_tools": [],
            "mcp_servers_distinct": max((t(e["block"]).get("mcp_servers_distinct") or 0) for _, e in items) if items else 0,
            "clis_distinct": max((t(e["block"]).get("clis_distinct") or 0) for _, e in items) if items else 0,
            "cli_calls": wsum(lambda blk: t(blk).get("cli_calls")),
            "mcp_calls": wsum(lambda blk: t(blk).get("mcp_calls")),
            "toolsearch_calls": wsum(lambda blk: t(blk).get("toolsearch_calls")),
            "tool_diversity": max((t(e["block"]).get("tool_diversity") or 0) for _, e in items) if items else 0,
            "tool_entropy_normalized": wmean(lambda blk: t(blk).get("tool_entropy_normalized")),
            "mcp_knowledge_calls": wsum(lambda blk: t(blk).get("mcp_knowledge_calls")),
            # UNION of distinct knowledge-server NAMES across sources — CodeGraph in one source
            # and Context7 in another is 2 distinct servers, not max(1,1)=1. Combined PER SOURCE:
            # union the distinct names from blocks that HAVE them, PLUS add the raw counts from
            # legacy blocks that only have the count (best-effort — a bare count can't be deduped
            # against a named server). The old GLOBAL `any(names)` guard chose the union branch
            # for ALL blocks, silently dropping a legacy sibling's count to 0.
            "mcp_knowledge_servers": (
                len(set().union(*(set(t(e["block"]).get("mcp_knowledge_server_names") or [])
                                  for _, e in items)))
                + sum(int(t(e["block"]).get("mcp_knowledge_servers") or 0)
                      for _, e in items
                      if not t(e["block"]).get("mcp_knowledge_server_names"))),
            # UNION of grounded session IDs across sources — the same session appearing in
            # two source exports (e.g. re-exported logs) must count once, not twice. Combined
            # PER SOURCE: union the distinct session IDs from blocks that HAVE names, PLUS add
            # the raw counts from legacy blocks that only have the count (best-effort — a bare
            # count can't be deduped against a shared sid). The old GLOBAL `any(names)` guard
            # chose the union branch for ALL blocks, silently dropping a legacy sibling's count.
            # total_sessions stays the existing SUMMED denominator (line 198) — sessions are
            # source-scoped, so summing the denominator is correct; only the numerator needs
            # de-duplication against a shared sid.
            "mcp_grounded_sessions": (
                len(set().union(*(set(t(e["block"]).get("mcp_grounded_session_names") or [])
                                  for _, e in items)))
                + sum(int(t(e["block"]).get("mcp_grounded_sessions") or 0)
                      for _, e in items
                      if not t(e["block"]).get("mcp_grounded_session_names"))),
            "mcp_subcategory_breakdown": {},
        },
    }
    if _planning_all_legacy:
        # Keep historical payloads historical: omitting both selector fields is
        # what activates the old all-session denominator in gstack.
        return synth

    if not _planning_new_valid or _planning_numerator > _planning_denominator:
        _planning_numerator = 0
        _planning_denominator = 0
        _planning_unmeasured = 0
    _planning_state = (
        "measured" if _planning_denominator > 0 and _planning_unmeasured == 0
        else "partial" if _planning_denominator > 0 and _planning_unmeasured > 0
        else "unmeasured")
    synth["behavior"].update({
        "planning_skill_sessions": _planning_numerator,
        "planning_skill_eligible_sessions": _planning_denominator,
        "planning_skill_unmeasured_sessions": _planning_unmeasured,
        "planning_skill_session_scope_state": _planning_state,
        "planning_skill_session_share": (
            _planning_numerator / _planning_denominator
            if _planning_state in {"measured", "partial"}
            else None),
        "planning_skill_session_coverage": (
            _planning_denominator / (
                _planning_denominator + _planning_unmeasured)
            if _planning_state in {"measured", "partial"}
            else None),
    })
    return synth


def _blend_partial_terms(axis_components, axis_weight_total):
    """Blend the per-component `partial_terms` disclosures into one axis-level statement,
    or None when every contributing component measured all of its terms.

    Everything else about an axis is taken from the highest-weight component (see
    `primary`), and for `signals` that is fine -- they are that component's raw numbers and
    the payload also ships every component's own. `partial_terms` cannot follow that rule:
    it is a statement about the axis the reader is looking at, and copying it from the
    primary would publish "fully measured" for an axis a third of whose score came from a
    component that could only measure one term. Measured on a real corpus at a thin scoring
    window: recent_30d spans more days than the window, keeps its Compounding rate term and
    reports nothing, while the full-window component drops that term -- so the disclosure
    disappeared exactly where it mattered.

    `weight_scored` blends with the SAME effective weights the score does, treating a
    silent component as a fully scored 1.0, so it reads as "this fraction of the axis's
    configured weight was actually measured, across the blend".

    `scored`/`total` are counts, and averaging counts is meaningless, so they report the
    WORST component -- the one that measured fewest terms. `total` comes from that same
    component so the pair stays internally consistent (it is the same term list for every
    component of one axis anyway).
    """
    disclosures = [(component, axis.get("partial_terms"))
                   for component, axis in axis_components]
    if not any(partial for _, partial in disclosures):
        return None
    weighted = 0.0
    worst = None
    for component, partial in disclosures:
        share = component["effective_weight"] / axis_weight_total
        scored_fraction = 1.0 if not partial else partial.get("weight_scored", 1.0)
        weighted += share * scored_fraction
        if partial is not None and (worst is None
                                    or partial.get("weight_scored", 1.0)
                                    < worst.get("weight_scored", 1.0)):
            worst = partial
    return {"scored": worst.get("scored"), "total": worst.get("total"),
            "weight_scored": round(weighted, 4)}


def _blend_aq(full_aq, components):
    """Blend named, weighted AQ components axis-by-axis.

    ``full_aq`` remains the compatibility/fallback score. It is intentionally not a
    weighted component. Components with no AQ are omitted and the configured weights
    of the remaining components are renormalized to one.

    This function is generic over any set of named, weighted components and stays
    correct whatever they span. Since v11 NOTHING in the live scoring path calls it: the
    published AQ is the merged-corpus ``compute_aq`` result and carries no ``blend`` block.
    Its remaining callers all replay a payload captured BEFORE v11, whose
    ``bucket_scoring_inputs`` block still describes the ``recent_30d`` / ``full_window``
    pair (see ``gnomon/scoring/replay.py``). Read the recency-blend block at the top of
    this module before reintroducing a caller.

    Note for anyone tempted to reuse it: ``signals`` on the returned axis are copied
    verbatim from the highest-effective-weight component, so they describe THAT
    component's span, not the union of the components'. Dividing one of those counts by a
    corpus-wide denominator mixes two windows -- that was a live bug until v11.
    """
    contracts = {component.get("aq", {}).get("score_contract_id")
                 for component in components if component.get("aq")}
    contracts.add(full_aq.get("score_contract_id"))
    if contracts != {SCORE_CONTRACT_ID}:
        raise IncompatibleScoreContract(f"cannot blend score contracts: {sorted(map(str, contracts))}")
    available = [dict(component) for component in components
                 if component.get("aq") and component.get("configured_weight", 0) > 0]
    if not available:
        return full_aq

    configured_total = sum(component["configured_weight"] for component in available)
    for component in available:
        component["effective_weight"] = component["configured_weight"] / configured_total

    # The highest-effective-weight component provides compatibility fields such as
    # axis signals and not_applicable. Scores are always recomputed from all components.
    primary = max(enumerate(available), key=lambda item: (item[1]["effective_weight"], -item[0]))[1]

    pillar_order = []
    pillar_weights = {}
    for component in available:
        for pillar in component["aq"].get("pillars", []):
            if pillar["name"] not in pillar_weights:
                pillar_order.append(pillar["name"])
                pillar_weights[pillar["name"]] = pillar.get("weight", 0)

    blended_pillars = []
    for pillar_name in pillar_order:
        axis_order = []
        for component in available:
            pillar = next((p for p in component["aq"].get("pillars", [])
                           if p["name"] == pillar_name), None)
            for axis in (pillar or {}).get("axes", []):
                if axis["name"] not in axis_order:
                    axis_order.append(axis["name"])

        blended_axes = []
        for axis_name in axis_order:
            axis_components = []
            for component in available:
                pillar = next((p for p in component["aq"].get("pillars", [])
                               if p["name"] == pillar_name), None)
                axis = next((a for a in (pillar or {}).get("axes", [])
                             if a["name"] == axis_name), None)
                if axis is not None:
                    axis_components.append((component, axis))
            if not axis_components:
                continue

            axis_weight_total = sum(component["effective_weight"]
                                    for component, _ in axis_components)
            if axis_name == "Model mix":
                normalized_score = blend_model_mix_components([
                    (component["effective_weight"], axis.get("signals", {}))
                    for component, axis in axis_components
                ])
            else:
                normalized_score = sum(
                    component["effective_weight"] * axis.get(
                        "normalized_score",
                        axis["score"] / (axis.get("weight") or 1),
                    )
                    for component, axis in axis_components
                ) / axis_weight_total
            _, source_axis = max(
                axis_components,
                key=lambda item: item[0]["effective_weight"],
            )
            blended_axis = dict(source_axis)
            blended_axis["base_weight"] = source_axis.get(
                "base_weight", source_axis.get("weight", 0))
            blended_axis["normalized_score"] = min(1.0, max(0.0, normalized_score))
            blended_axis["signals"] = source_axis.get("signals", {})
            blended_axis["components"] = [
                {
                    "id": component["id"],
                    "score": axis["score"],
                    "normalized_score": axis.get(
                        "normalized_score",
                        axis["score"] / (axis.get("weight") or 1),
                    ),
                    "signals": axis.get("signals", {}),
                    # Per-component partial-term disclosure. Always present (None when
                    # that component measured every term) so a reader never has to tell
                    # "fully measured" apart from "an older component that predates the
                    # field" by the absence of a key inside a component list.
                    "partial_terms": axis.get("partial_terms"),
                    "effective_weight": component["effective_weight"] / axis_weight_total,
                }
                for component, axis in axis_components
            ]
            blended_partial = _blend_partial_terms(axis_components, axis_weight_total)
            if blended_partial is None:
                blended_axis.pop("partial_terms", None)
            else:
                blended_axis["partial_terms"] = blended_partial
            blended_axes.append(blended_axis)

        # Axis scores arriving from compute_aq are contributions that already include
        # capability renormalization. Reusing those contributions would renormalize a
        # second time when availability differs by window. Blend only each axis's
        # normalized 0..1 score above, then derive effective weights once from its stable
        # base weight across the union of measurable axes.
        base_weight_total = sum(axis["base_weight"] for axis in blended_axes) or 1
        effective_weights = [
            round(100 * axis["base_weight"] / base_weight_total)
            for axis in blended_axes
        ]
        if effective_weights:
            effective_weights[-1] += 100 - sum(effective_weights)
        for axis, effective_weight in zip(blended_axes, effective_weights):
            axis["weight"] = effective_weight
            axis["score"] = round(effective_weight * axis["normalized_score"], 1)

        primary_pillar = next(
            (p for p in primary["aq"].get("pillars", []) if p["name"] == pillar_name),
            None,
        )
        pillar = dict(primary_pillar or {"name": pillar_name})
        pillar["weight"] = pillar_weights[pillar_name]
        pillar["axes"] = blended_axes
        pillar["score"] = round(sum(axis["score"] for axis in blended_axes), 1)
        component_pillars = [
            next((p for p in component["aq"].get("pillars", [])
                  if p["name"] == pillar_name), None)
            for component in available
        ]
        not_applicable_sets = [set(p.get("not_applicable", []))
                               for p in component_pillars if p is not None]
        not_applicable = (set.intersection(*not_applicable_sets)
                          if not_applicable_sets else set())
        if not_applicable:
            pillar["not_applicable"] = sorted(not_applicable)
        else:
            pillar.pop("not_applicable", None)
        blended_pillars.append(pillar)

    total = round(sum(pillar.get("weight", 0) / 100 * pillar["score"]
                      for pillar in blended_pillars))
    result = dict(full_aq)
    result["aq_0_100"] = total
    result["tier"] = _aq_tier_for(total)
    result["pillars"] = blended_pillars
    result["score_contract_id"] = SCORE_CONTRACT_ID
    result["blend"] = {
        "full_aq": full_aq.get("aq_0_100", 0),
        "buckets": [
            {
                "id": component["id"],
                "configured_weight": component["configured_weight"],
                "effective_weight": component["effective_weight"],
                "day_bounds": component.get("day_bounds"),
                "component_aq": component["aq"].get("aq_0_100", 0),
            }
            for component in available
        ],
    }
    return result


def _blend_profiles(full_profile, components, full_block):
    """Apply bucketed AQ while keeping non-AQ profile fields full-window scoped.

    REPLAY-ONLY since v11: a live run supplies no bucket components, so `score_by_source`
    never reaches this function. It stays because `gnomon/scoring/replay.py` can be handed
    a pre-v11 payload whose `bucket_scoring_inputs.by_source` breakdown is intact, and
    reproducing what that payload published means reproducing this split."""
    aq_components = [dict(component, aq=component["profile"]["aq"])
                     for component in components]
    aq_components.append({
        "id": "full_window",
        "configured_weight": HISTORY_WEIGHT,
        "aq": full_profile["aq"],
    })
    blended_aq = _blend_aq(full_profile["aq"], aq_components)
    blended = dict(full_profile)
    blended["aq"] = blended_aq
    # Growth edges are the one narrative surface that reads AQ axes. Recompute
    # those against the blended AQ, but retain full-window gstack/archetype/
    # steering/signature fields copied above.
    stats = _slice_to_stats(full_block)
    stats["agentic"] = blended_aq
    scores = {
        "Execution": full_profile["scores"]["execution"]["value"],
        "Planning": full_profile["scores"]["planning"]["value"],
        "Engineering": full_profile["scores"]["engineering"]["value"],
    }
    blended["growth_edges"] = growth_edges_structured(stats, scores)
    return blended


def score_by_source(scoring_inputs_by_source, bucket_scoring_inputs_by_source=None,
                    bucket_metadata=None):
    """Given build_summary's scoring_inputs_by_source, return:
        {"by_source": {<source>: <profile>}, "aggregate": <diagnostic>}

    `aggregate` is deliberately NOT the same shape as a per-source `<profile>`: its combined
    score is published as `aq_diagnostic` (plus a `canonical_aq` pointer to `profile.aq`),
    not as `aq`, so exactly one combined AQ ships in the payload. See the module docstring.

    Each per-source profile is computed from that source's WINDOW slice using that
    source's own caps (single-source → no union dilution). The aggregate combines the
    per-source SCORES per the module's documented weighted-mean rule.

    Bucket inputs are a REPLAY-ONLY path since v11 (no live caller supplies them; see the
    recency-blend block at the top of this module). When a pre-v11 payload does provide
    them, each source's AQ is blended from the recent rolling bucket plus the full window
    (65/35), full-window gstack and narratives stay full-window scoped, and AQ-derived
    growth edges are refreshed from the blended AQ.
    """
    metadata_by_id = {entry["id"]: entry for entry in (bucket_metadata or [])}
    by_source = {}
    per_source_meta = {}
    for src, blocks in scoring_inputs_by_source.items():
        window = blocks.get("window") or {}
        full_profile = _profile_from_block(window)

        components = []
        for bucket_id, bucket_sources in (bucket_scoring_inputs_by_source or {}).items():
            bucket_window = ((bucket_sources.get(src) or {}).get("window") or {})
            sessions = (bucket_window.get("volume") or {}).get("total_sessions", 0)
            if sessions <= 0:
                continue
            metadata = metadata_by_id.get(bucket_id, {})
            configured_weight = metadata.get("configured_weight", 0)
            if (not isinstance(configured_weight, (int, float))
                    or configured_weight <= 0):
                continue
            components.append({
                "id": bucket_id,
                "configured_weight": configured_weight,
                "day_bounds": metadata.get("day_bounds"),
                "tool_calls_total": (bucket_window.get("volume") or {}).get(
                    "tool_calls_total", 0),
                "profile": _profile_from_block(bucket_window),
            })
        profile = (_blend_profiles(full_profile, components, window)
                   if components else full_profile)

        by_source[src] = profile
        weight = (sum(component["configured_weight"] * component["tool_calls_total"]
                      for component in components)
                  if components
                  else (window.get("volume") or {}).get("tool_calls_total", 0))
        per_source_meta[src] = {
            "profile": profile,
            "block": window,
            "weight": weight,
        }
    aggregate = _aggregate_profile(per_source_meta) if per_source_meta else None
    return {"by_source": by_source, "aggregate": aggregate}
