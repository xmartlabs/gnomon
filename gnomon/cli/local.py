#!/usr/bin/env python3
"""Local analysis engine (formerly paxel.py's main function)."""

import contextlib
import json
import os
import re
import sys
import time
from collections import Counter, defaultdict
from datetime import datetime, timedelta

from gnomon.config import BASE, OUT_DIR, LOW_VOLUME_FILE, parse_ts, line_count, strip_injections, pctile, _open_in_browser
from gnomon.sources import iter_events
from gnomon.sources.codex import CodexSessionRoles
from gnomon.sources.codex_exec_links import build_codex_exec_link_index
from gnomon.sources.discovery import (
    ALL_SOURCES, _DIR_FLAGS,
    discover_sources, parse_window, _resolve_source_dir,
)
from gnomon.sources.cursor import _cursor_dedup
from gnomon.sources.antigravity import antigravity_summary, export_antigravity_ide, ide_window_overlaps
from gnomon.analysis.churn import git_churn, git_churn_run
from gnomon.sources.event_cache import event_cache_run
from gnomon.analysis.quotes import _safe_quote, _cryptic_score, _crashout_score, _RAGE_RE, _FILLER
from gnomon.scoring.gstack import compute_scores
from gnomon.analysis.metrics import _review_skill_uses
from gnomon.scoring.aq import (
    COMPOUNDING_WRITES_PER_CALL_TARGET, REVIEW_SKILLS_PER_CALL_TARGET,
    SKILLS_TOTAL_PER_CALL_TARGET, compute_aq,
)
from gnomon.scoring.archetype import pick_archetype
from gnomon.scoring.inputs import SCORING_INPUTS_VERSION, build_scoring_inputs
from gnomon.scoring.trend import build_aq_trend, month_bounds, trend_months
from gnomon.cli.accumulator import Accumulator, event_in_window
from gnomon.cli import period as _period
from gnomon.cli.period import resolve_period
from gnomon.coverage import month_index as _coverage_month_index, coverage_for as _coverage_for
from gnomon.output.summary import build_summary
from gnomon.scoring.design import build_design_block
from gnomon.output.report import write_report
from gnomon.output.narrative import write_narrative_input
from gnomon.output.profile_html import write_profile_html


# Tool metrics surfaced by --tools: (label, signal key in stats['agentic'], target, is_rate).
# The rate-scored metrics import scoring/aq.py's PER-TOOL-CALL targets rather than restating
# them, and are divided by the same tool-call denominator AQ divides by, so the % column is
# the number AQ actually scored — not a parallel reading that can drift from it. ToolSearch
# is no longer scored: v17 removed its rate term from AQ. task_tool_calls and shell_test_runs
# are likewise no longer scored: v18 dropped the Discipline task-tool rate term and replaced
# the Verification test-run density with a per-session coverage fraction. knowledge_calls is
# a self-check diagnostic only (it feeds the Research signature move, not an AQ axis) and
# orchestratable is a session count, so both are reported absolute (is_rate=False).
#
# F10 — target=None marks a NON-SCORED diagnostic row: the count is still published (the
# accumulator still emits it, and aq.py still republishes it on an axis's `signals`, see
# Tool command / Discipline), but the row renders a plain count with no target/% column
# instead of implying a scored rate that no longer exists.
_TOOLS_DIAG = [
    ("skills_total", "skills_total", SKILLS_TOTAL_PER_CALL_TARGET, True),
    ("review_skills", "review_skills", REVIEW_SKILLS_PER_CALL_TARGET, True),
    ("compounding_writes", "compounding_writes", COMPOUNDING_WRITES_PER_CALL_TARGET, True),
    ("orchestratable", "orchestratable_sessions", 1.0, False),
    ("knowledge_calls", "knowledge_calls", 200, False),  # gated, absolute (not a rate)
    ("toolsearch_calls", "toolsearch_calls", None, False),  # F10: diagnostic only, not scored
    ("task_tool_calls", "task_tool_calls", None, False),    # F10: diagnostic only, not scored
]


# How many trailing calendar months the per-calendar-month EVIDENCE block is shaped over.
# This is NOT the scoring window (that is aq.DEFAULT_SCORING_WINDOW_MONTHS = 1, and it is
# the only one published as `context.window_months`). Nothing here is ever scored.
#
# Why the two must differ. mirdash stores one `buildMetricMonthlyStats` row per entry of
# `noticed_stats_monthly`, keyed (userEmail, monthKey, anchorMonthKey), and every read
# dedupes per monthKey keeping the GREATEST anchorMonthKey (`dedupeMonthlyStats` in
# apps/web/convex/buildMetrics.ts). A trailing N-month block therefore lets each upload
# re-state the previous N-1 months and win that dedupe -- that is the self-heal: a counting
# fix, a re-scored month, or a month whose transcripts were thin at the time gets corrected
# by the next upload instead of being frozen forever. Shipping the one-month scoring block
# here would leave each month writable only by its own anchor and end the self-heal
# silently, with no test failing.
#
# Why 6. The reach is bounded by what is still on disk to re-read, not by taste:
# gnomon/cli/insights.py offers `cleanupPeriodDays = 180` (_SUGGESTED_RETENTION_DAYS), so
# ~6 months is the deepest history gnomon itself asks users to keep. Reaching further back
# would re-state months from whatever fragment survived retention and, because that
# re-statement carries the newest anchor, it would WIN the dedupe and degrade a stored row
# that was written when the transcripts were complete -- the same degradation the ingest
# guard exists to stop, arriving through the door the guard does not watch. 6 also equals
# the window that was in force before the 1-month change, so the healed depth does not
# shrink relative to what shipped: what changes is that the SCORE narrows to one month
# while the evidence stays six.
#
# Cost, MEASURED on a real 2,596-file 8-source corpus at anchor 2026-07, not estimated:
#   pre-2.A, 6-month SCORING window (what shipped)      accumulate 126.9 s
#   post-2.A, 1-month score + this 6-month self-heal    accumulate  73.7 s   (-42%)
#   1-month score with this accumulator disabled        accumulate  37.8 s   (+95%)
# A large net win against what actually shipped -- the per-source accumulators now span one
# month while a single corpus-only accumulator covers the six -- but it is NOT free, and an
# earlier plan calling it "~0 extra parse" was wrong. (Those figures were taken while the
# recency blend still ran two more accumulator sets per source; v11 removed them, so the
# real cost today is lower than measured here, never higher.) The event fan-out really
# is nearly free (the stream is already materialized and `observe` is reentrant, taking its
# window as a parameter), but `file_scan_since` has to widen to this window, which re-admits
# every file the one-month mtime pre-filter would have skipped. That re-admitted parse is
# the whole +95%.
MONTHLY_SELF_HEAL_MONTHS = 6
LOW_VOLUME_SESSION_THRESHOLD = 10

# Test mode: GNOMON_WINDOW_ONLY=1 scores the requested window and nothing else. It skips the
# six trend months and the six-month self-heal window, which together are most of a run's
# parse time, and leaves the scored window untouched. It writes no summary.json, because the
# monthly block in it would hold one month where an upload must restate six, and every upload
# path refuses to run. For tests and local measurement only.
WINDOW_ONLY_ENV = "GNOMON_WINDOW_ONLY"


def window_only():
    return os.environ.get(WINDOW_ONLY_ENV) == "1"


def refuse_upload_in_window_only():
    if window_only():
        raise SystemExit(f"{WINDOW_ONLY_ENV}=1 is a test mode that skips the trend and "
                         "self-heal months, so it cannot upload. Unset it, or run with --local.")


def _self_heal_since(since_dt, months=None):
    """Start of the trailing self-heal window, or None when no second accumulator is needed.

    Rolls `since_dt` back to the first instant of the calendar month `months - 1` months
    before it, so the window is a whole number of calendar months ending where the scoring
    window ends -- the same trailing-window shape `_anchor_window` produces.

    None means "the scoring accumulator already reads everything the self-heal would":
    an open-ended run (no `--since`) has no lower bound to widen, and a `months <= 1`
    configuration asks for exactly the scoring window. Returning None rather than a
    redundant window is what keeps the second accumulator off the hot path for a plain
    `--local` run.

    `months` defaults to None and is resolved from the module constant HERE, not bound as
    a default argument value: a default is evaluated once at import, so
    `MONTHLY_SELF_HEAL_MONTHS` would be frozen into the signature and overriding the module
    attribute -- the obvious way to test or tune the reach -- would silently do nothing.
    """
    if months is None:
        months = 1 if window_only() else MONTHLY_SELF_HEAL_MONTHS
    if since_dt is None or months <= 1:
        return None
    total = since_dt.year * 12 + (since_dt.month - 1) - (months - 1)
    return since_dt.replace(year=total // 12, month=total % 12 + 1, day=1,
                            hour=0, minute=0, second=0, microsecond=0)


def _file_scan_since(since_dt):
    """Return the earliest mtime cutoff needed by the scoring and self-heal windows."""
    self_heal_since = _self_heal_since(since_dt)
    if since_dt is not None and self_heal_since is not None:
        return min(since_dt, self_heal_since)
    return since_dt


def _has_genuine_codex_prompt(events):
    """Match the codex empty-seed guard used by the final accumulator."""
    return any(
        e.get("type") == "user"
        and isinstance((e.get("message") or {}).get("content"), str)
        and (e.get("message") or {}).get("content", "").strip()
        for e in events
    )


def _scan_since_with_trends(since_dt, trend_windows):
    """The file-scan horizon, widened to reach the trend months.

    An unbounded scan (None) already reads every file and stays unbounded. Shared by the
    link index and `_accumulate` so both read the same file set.
    """
    scan_since = _file_scan_since(since_dt)
    if trend_windows and scan_since is not None:
        scan_since = min(scan_since,
                         min(window_since for _, window_since, _ in trend_windows))
    return scan_since


def _source_session_ids(sources, since_dt, until_dt, cursor_twins, codex_exec_links=None):
    """Count unique admitted session IDs per source from the canonical event stream.

    This is deliberately a lightweight preflight: it uses the same event adapter,
    timestamp admission helper, mtime reach, and Codex empty-seed guard as
    ``_accumulate`` but does not build any scoring statistics for sources that may be
    discarded.
    """
    ids_by_source = defaultdict(set)
    codex_roles = CodexSessionRoles()
    scan_since = _file_scan_since(since_dt)
    if codex_exec_links is None:
        codex_exec_links = build_codex_exec_link_index(sources, scan_since)
    for cur_src, fp, fmt in sources:
        # Only in-window ids count here, and a Claude transcript last written before the
        # window starts holds none, so it need not be re-read for the self-heal and trend
        # months. Codex keeps the whole scan reach because `codex_roles` needs old root
        # rollouts, and single-file databases (Cursor, OpenCode) keep it because their
        # recent writes can sit in a -wal file while the main file's mtime stays old.
        reach = since_dt if fmt == "claude" else scan_since
        if reach is not None:
            try:
                if datetime.fromtimestamp(os.path.getmtime(fp)).astimezone() < reach:
                    continue
            except OSError:
                pass
        try:
            events = list(iter_events(fp, fmt, cursor_twins=cursor_twins,
                                      codex_exec_links=codex_exec_links))
        except Exception:
            continue
        if fmt == "codex" and not _has_genuine_codex_prompt(events):
            continue
        for ev in events:
            # Every event of an admitted file, as the scoring accumulator observes them
            # (it also skips malformed lines), so both drop the same subagent-only ids.
            codex_roles.observe(cur_src, ev)
            # Linked codex exec workers fold into their parent and orphan workers are
            # not the developer's sessions, exactly as the scoring accumulator counts them.
            if (ev.get("__bad__") or ev.get("sessionId") in codex_exec_links.children
                    or ev.get("sessionId") in codex_exec_links.orphans):
                continue
            admitted, _dt = event_in_window(ev, since_dt, until_dt)
            if admitted and ev.get("sessionId"):
                ids_by_source[cur_src].add(ev["sessionId"])
    # Ids seen only in native Codex subagent rollouts are not the developer's sessions.
    if "codex" in ids_by_source:
        ids_by_source["codex"] -= codex_roles.subagent_only()
    return dict(ids_by_source)


def _admit_sources(sources, since_dt, until_dt, cursor_twins, include_low_volume=False,
                   codex_exec_links=None):
    """Split sources into (admitted entries, low-volume drops).

    The drops map each source that HAD in-window sessions but fell below the threshold
    to its session count, so callers can tell "filtered out" apart from "nothing there".
    Sources with no in-window activity at all are dropped without being reported.
    """
    ids_by_source = _source_session_ids(sources, since_dt, until_dt, cursor_twins,
                                        codex_exec_links)
    if include_low_volume:
        eligible = set(ids_by_source)
    else:
        eligible = {
            src for src, session_ids in ids_by_source.items()
            if len(session_ids) >= LOW_VOLUME_SESSION_THRESHOLD
        }
    dropped = {src: len(session_ids) for src, session_ids in sorted(ids_by_source.items())
               if src not in eligible}
    return [entry for entry in sources if entry[0] in eligible], dropped


def _filter_low_volume_sources(sources, since_dt, until_dt, cursor_twins,
                               include_low_volume=False, codex_exec_links=None):
    """Drop sources without in-window activity or below the session threshold."""
    return _admit_sources(sources, since_dt, until_dt, cursor_twins,
                          include_low_volume=include_low_volume,
                          codex_exec_links=codex_exec_links)[0]


def _claude_history_preflight(argv, default_window=None):
    """Return whether admitted Claude history exists for the requested window.

    This deliberately uses the same source discovery and admission helpers as the
    local scorer.  It is only a preflight for the parent retention offer: the real
    local/upload analysis still performs its normal discovery and accumulation.
    """
    selected = [a.lower() for a in argv if not a.startswith("-")] or list(ALL_SOURCES)
    if "claude" not in selected:
        return False

    include_low_volume = "--include-low-volume" in argv
    since_dt, until_dt = parse_window(argv)
    if since_dt is None and until_dt is None and default_window is not None:
        since_dt, until_dt = default_window

    import gnomon.config as _cfg
    import gnomon.sources.discovery as _disc

    previous_discovery_base = _disc.BASE
    previous_config_base = _cfg.BASE
    try:
        for arg in argv:
            match = re.match(r"--([a-z]+(?:-[a-z]+)*)-dir=(.+)$", arg)
            if not match or match.group(1) != "claude":
                continue
            gname, inner = _DIR_FLAGS["claude"]
            resolved = _resolve_source_dir(match.group(2), inner)
            setattr(_disc, gname, resolved)
            if gname == "BASE":
                setattr(_cfg, "BASE", resolved)

        sources = discover_sources(selected)
    except Exception:
        return False
    finally:
        _disc.BASE = previous_discovery_base
        _cfg.BASE = previous_config_base

    sources, cursor_twins = _cursor_dedup(sources)
    claude_sources = [entry for entry in sources if entry[0] == "claude"]
    admitted = _filter_low_volume_sources(
        claude_sources, since_dt, until_dt, cursor_twins,
        include_low_volume=include_low_volume)
    return bool(admitted)


def tools_diagnostic(stats):
    """Return (table_lines, json_record) reporting per-TOOL-CALL tool usage. The % column
    matches AQ's scoring because it uses AQ's own denominator and targets: rate metrics score
    count/tool_call against a per-tool-call target, absolutes score the raw count. A self-check
    for the user and the calibration sample for those targets. Reads the already-computed
    signals in stats['agentic']; no recomputation.

    ONE WINDOW, both sides of the ratio. The numerators come out of `stats['agentic']` and
    the denominator out of `stats['volume']`, so the two must describe the same corpus.
    They did not until v11: the published AQ was a recency blend, and `_blend_aq` copies
    each axis's `signals` from its highest-weight component (`recent_30d`, the trailing 30
    days) while `volume.tool_calls_total` stayed scoped to the whole scoring window. Every
    count in this table silently dropped any day of the scored month that fell outside
    those 30 days -- measured on a 31-day month with 140 of 200 test runs on the 1st, the
    table printed 60/200 = 0.30 for a habit whose real rate was 1.00. Removing the blend
    fixed it by construction; `tests/test_recency_blend_removed.py` pins it.

    A zero tool-call corpus reports 0.000, matching aq.rate's fail-closed: clamping the
    denominator to 1 would print a saturated rate for a corpus that did no tool work."""
    vol = stats.get("volume", {}) or {}
    sessions = vol.get("total_sessions", 0) or 0
    tool_calls = vol.get("tool_calls_total", 0) or 0
    sig = {}
    for p in (stats.get("agentic", {}) or {}).get("pillars", []):
        for a in p.get("axes", []):
            sig.update(a.get("signals", {}) or {})
    if "review_skills" not in sig:
        # Review volume is a diagnostic even when Verification is not scored (no eligible
        # change session); count it from the same skills list AQ reads.
        _st = stats.get("stack", {}) or {}
        sig["review_skills"] = _review_skill_uses(
            _st.get("skills_all") or _st.get("top_skills", []))
    rates, counts = {}, {}
    lines = [f"{'metric':<20}{'count':>8}{'/call':>10}{'target':>10}{'%':>6}"]
    for label, key, target, is_rate in _TOOLS_DIAG:
        c = sig.get(key, 0) or 0
        per_call = (c / tool_calls) if tool_calls else 0.0
        rates[label] = round(per_call, 6)
        counts[label] = c
        if target is None:
            # F10: non-scored diagnostic -- plain count, no target/% column.
            lines.append(f"{label:<20}{c:>8}{'':>10}{'n/a':>10}{'n/a':>6}")
            continue
        # % against the SAME basis AQ uses: per-tool-call rate for rate metrics, absolute otherwise
        scored = per_call if is_rate else c
        pct = min(100, round(100 * scored / target)) if target else 0
        tgt = f"{target:g}/c" if is_rate else f"{target:g}"
        lines.append(f"{label:<20}{c:>8}{per_call:>10.4f}{tgt:>10}{pct:>5}%")
    record = {"sessions": sessions, "tool_calls": tool_calls,
              "prompts": vol.get("total_prompts", 0),
              "active_hours": (stats.get("velocity", {}) or {}).get("active_hours", 0),
              "rates": rates, "counts": counts}
    return lines, record


@git_churn_run()
@event_cache_run()
def main(argv=None, output_dir=None):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
        sys.stderr.reconfigure(errors="replace")

    if argv is None:
        argv = sys.argv[1:]

    include_low_volume = "--include-low-volume" in argv

    if output_dir:
        _out_dir = os.path.abspath(os.path.expanduser(output_dir))
        os.makedirs(_out_dir, exist_ok=True)
    else:
        _out_dir = OUT_DIR

    _t_main_start = time.monotonic()
    period = resolve_period(argv)

    # The current calendar month is scored by the main accumulator.  The trend
    # accumulators cover the preceding months, or all six months for a custom /
    # all-history window whose end is not the current default month.
    if period.month_key:
        trend_end_month = period.month_key
    elif period.until is not None:
        trend_end_month = (period.until - timedelta(microseconds=1)).strftime("%Y-%m")
    else:
        trend_end_month = _period.now_local().strftime("%Y-%m")
    trend_keys = [] if window_only() else trend_months(trend_end_month)
    if period.kind == "current_month":
        trend_keys = [month for month in trend_keys if month != trend_end_month]
    trend_windows = [(month, *month_bounds(month)) for month in trend_keys]

    # Sources to analyze: pass names as args (e.g. `python3 paxel.py claude`) to
    # restrict; default is every detected source. ("claude" keeps it to your own
    # Claude Code work; omit args to fold in Codex + Gemini too.)
    selected = [a.lower() for a in argv if not a.startswith("-")] or list(ALL_SOURCES)
    unknown = [s for s in selected if s not in ALL_SOURCES]
    if unknown:
        print(f"  warning: unknown source(s) {unknown} ignored; valid: {', '.join(ALL_SOURCES)}")
    # --<source>-dir=PATH overrides for sandbox / self-hosted / copied histories
    # (e.g. --claude-dir=/mnt/sandbox-home/.claude). Env vars CLAUDE_CONFIG_DIR and
    # CODEX_HOME are honored too (applied at import; flags win).
    import gnomon.sources.discovery as _disc
    import gnomon.config as _cfg
    for a in argv:
        m = re.match(r"--([a-z]+(?:-[a-z]+)*)-dir=(.+)$", a)
        if not m:
            continue
        src, path = m.group(1), m.group(2)
        if src not in _DIR_FLAGS:
            print(f"  warning: unknown flag {a} ignored; valid: "
                  + ", ".join(f"--{s}-dir=PATH" for s in _DIR_FLAGS))
            continue
        gname, inner = _DIR_FLAGS[src]
        resolved = _resolve_source_dir(path, inner)
        setattr(_disc, gname, resolved)
        if gname == "BASE":
            setattr(_cfg, 'BASE', resolved)
        if not os.path.isdir(resolved):
            print(f"  warning: --{src}-dir path not found: {resolved}")
    _ide_dir_override = any(a.startswith("--antigravity-dir=") for a in argv)
    _ide_dir_explicit = any(a.startswith("--antigravity-ide-dir=") for a in argv)
    if _ide_dir_override and not _ide_dir_explicit:
        selected = [s for s in selected if s != "antigravity-ide"]
    _t0_disc = time.monotonic()
    sources = discover_sources(selected)
    since_dt, until_dt = period.since, period.until
    # Apply the source-volume policy to every scoring run. With no explicit window,
    # the preflight counts the complete available history; --include-low-volume bypasses
    # only the threshold while still requiring in-window activity.
    if since_dt or until_dt:
        print(f"  window: {since_dt.date() if since_dt else '...'} -> "
              f"{(until_dt - timedelta(days=1)).date() if until_dt else 'now'}")
    antigravity = (None if (_ide_dir_override or _ide_dir_explicit)
                   else antigravity_summary(since_dt, until_dt))
    # Antigravity IDE fallback: if no IDE SQLite DBs were discovered (older Antigravity
    # versions that only expose data via the Language Server), try the LS CORTEX export.
    # The LS path masks model identity but still captures volume/tools/timestamps.
    # The volume gate runs here, before _admit_sources, so an in-window drop is recorded
    # now and merged into the low-volume report below.
    _ide_dbs_found = any(s == "antigravity-ide" for s, _, _ in sources)
    _ide_conversations = antigravity.get("conversations", 0) if antigravity else 0
    antigravity_dropped = {}
    if (not _ide_dbs_found and not _ide_dir_override
            and "antigravity-ide" in selected and _ide_conversations > 0
            and ide_window_overlaps(antigravity, since_dt, until_dt)):
        if include_low_volume or _ide_conversations >= LOW_VOLUME_SESSION_THRESHOLD:
            export_path = export_antigravity_ide(os.path.join(_out_dir, "_antigravity_ide"))
            if export_path:
                sources.append(("antigravity-ide", export_path, "antigravity-ide-export"))
                print(f"  Antigravity IDE history folded in via LS ({antigravity['conversations']} conversations)")
        else:
            antigravity_dropped["antigravity-ide"] = _ide_conversations
    by_src = Counter(s for s, _, _ in sources)
    print(f"Found {len(sources)} transcript files across "
          f"{', '.join(f'{k}:{v}' for k, v in by_src.items()) or 'no sources'}")
    sources, cursor_twins = _cursor_dedup(sources)
    _t_discovery = time.monotonic() - _t0_disc
    discovered_source_activity = bool(sources) or bool(
        "antigravity-ide" in selected and antigravity is not None)
    if not sources and not discovered_source_activity:
        print("\n  No transcripts found in ~/.claude/projects, ~/.codex/sessions, "
              "~/.gemini/tmp, ~/.gemini/antigravity*/..., ~/.pi/agent/sessions, "
              "~/.local/share/opencode/(opencode.db or storage), or ~/.cursor/projects.")
        print("  Nothing to analyze -- run this where you've actually used a coding agent.")
        return

    # Source admission is decided before the final corpus accumulator is built so every
    # published aggregate, AQ signal, per-source slice, and payload share one source set.
    codex_exec_links = build_codex_exec_link_index(
        sources, _scan_since_with_trends(since_dt, trend_windows))
    sources, low_volume_dropped = _admit_sources(
        sources, since_dt, until_dt, cursor_twins,
        include_low_volume=include_low_volume, codex_exec_links=codex_exec_links)
    low_volume_dropped = dict(sorted({**low_volume_dropped, **antigravity_dropped}.items()))
    if low_volume_dropped:
        detail = ", ".join(f"{src} ({n} session{'' if n == 1 else 's'})"
                           for src, n in low_volume_dropped.items())
        print(f"  low-volume: left out {detail} -- fewer than "
              f"{LOW_VOLUME_SESSION_THRESHOLD} sessions in this window; "
              "pass --include-low-volume to include them")
    # The read-only IDE summary is shareable metadata only when the corresponding
    # source survived admission; otherwise it would leak omitted Antigravity activity
    # into an otherwise empty or CLI-only payload.
    admitted_antigravity = (
        antigravity if any(src == "antigravity-ide" for src, _, _ in sources) else None
    )

    # Whole-corpus accumulation (all sources pooled, capabilities = union) — this is
    # the legacy/primary stats dict that drives the report, HTML and `profile`.
    _t0_acc = time.monotonic()
    stats, narrative = _accumulate(
        sources, since_dt, until_dt, cursor_twins, admitted_antigravity,
        total_file_count=len(sources), verbose=True, trend_windows=trend_windows,
        codex_exec_links=codex_exec_links)
    _t_accumulate_corpus = time.monotonic() - _t0_acc
    opening_prompts = narrative["opening_prompts"]
    longest_prompts = narrative["longest_prompts"]
    phrase_counts = narrative["phrase_counts"]
    phrase_repr = narrative["phrase_repr"]
    phrase_sess = narrative["phrase_sess"]
    cryptic_cands = narrative["cryptic_cands"]
    crashout_cands = narrative["crashout_cands"]
    total_sessions = stats["volume"]["total_sessions"]
    prompts_count = stats["volume"]["total_prompts"]
    tool_use_total = stats["volume"]["tool_calls_total"]
    gc = narrative["gc"]
    total_churn = stats["velocity"]["tool_churn_edit_write"]
    git_velocity = stats["velocity"]["git_velocity_lines_per_hour"]
    iteration_mean = stats["behavior"]["iteration_depth_mean"]
    iteration_max = stats["behavior"]["iteration_depth_max"]
    heavy_files = stats["behavior"]["files_hammered_over_15x"]
    error_rate_per_100_tools = stats["behavior"]["error_rate_per_100_tools"]
    tool_errors = stats["behavior"]["tool_errors"]
    autonomy_score = stats["autonomy"]["autonomy_score_0_100"]
    planning_ratio = stats["behavior"]["planning_ratio_explore_to_doing"]
    source_files = narrative["source_files"]
    source_sessions = narrative["source_sessions"]

    # ---- coverage-index (honest-aq-series): NEW, isolated observability lane --
    # Never a scoring input -- composed outside scoring_inputs* entirely (real
    # per-month session sets from this run, not the mtime-estimated pre-check
    # gnomon.coverage.probe_month uses before a full accumulator run).
    _history_idx = _coverage_month_index()
    stats["coverage"] = {
        mkey: _coverage_for(_history_idx.get(mkey), sids)
        for mkey, sids in sorted(narrative.get("month_sessions", {}).items())
    }

    # ---- per-calendar-month evidence: the SELF-HEAL window, not the scoring window ---
    # The scored corpus is one calendar month, so its monthly block has one entry --
    # enough to score, not enough to keep mirdash's per-month self-heal alive (see
    # MONTHLY_SELF_HEAL_MONTHS). Replace it with the trailing multi-month block before
    # anything reads it: write_report, stats.json and build_summary all publish this key,
    # and nothing scores off it (grep monthly_noticed_stats -- summary.py's
    # `noticed_stats_monthly` is its only consumer, and it is evidence, not an input).
    _self_heal_monthly = narrative.get("_self_heal_monthly_noticed_stats")
    if _self_heal_monthly is not None:
        stats["monthly_noticed_stats"] = _self_heal_monthly

    # ---- per-source scoring inputs (single-pass, from _accumulate) ----------
    # The per-source accumulators were tracked during the corpus _accumulate() run,
    # so we can build scoring_inputs without re-running _accumulate per source.
    stats["scoring_inputs_version"] = SCORING_INPUTS_VERSION
    _t0_si = time.monotonic()
    _per_source_stats = narrative.get("_per_source_stats", {})
    scoring_by_source = {}
    srcs_present = sorted(_per_source_stats.keys())
    single_source = len(srcs_present) == 1
    for src in srcs_present:
        if single_source:
            s_stats = stats  # same as legacy single_source optimization
        else:
            s_stats = _per_source_stats[src]
        window = build_scoring_inputs(s_stats)
        monthly = [
            dict(build_scoring_inputs(entry["stats_full"]), month=entry["month"])
            for entry in s_stats.get("_scoring_monthly_full", [])
        ]
        scoring_by_source[src] = {"window": window, "monthly": monthly}
    stats["scoring_inputs_by_source"] = scoring_by_source

    # ---- merged-corpus scoring-input block: DROPPED (persist-recompute-grade-inputs
    # scope relaxation) ---------------------------------------------------------
    # An earlier revision of this capability shipped a full merged-corpus
    # scoring-input block (`scoring_inputs_corpus`) here so a future recompute job
    # could reproduce `profile.aq` EXACTLY from the payload alone, with zero access
    # to local transcripts. Measured on real 8-source data that block's `.window`
    # alone cost ~487 KB, pushing the payload from ~89% to ~149% of the mirdash
    # 900 KB ingest cap -- and the exactness it bought was its ONLY value (see
    # gnomon/scoring/replay.py's module docstring for the relaxed contract). The
    # user relaxed the requirement: recompute no longer needs to be exact for
    # multi-source corpora, only approximate, so this block is no longer emitted at
    # all (not even for multi-source). `profile.aq` itself is UNCHANGED -- it is
    # still computed live below from the full merged corpus; only the raw inputs
    # needed to later RE-derive that exact value from a persisted payload are gone.
    _payload_omitted = []

    # The public corpus AQ, scored once over the merged corpus now that source capability
    # boundaries are available. Since v11 this is FINAL -- it is what `profile.aq`
    # publishes. Until v11 a recency blend overwrote it here with
    # `0.65 * recent_30d + 0.35 * this`, which at a one-month scoring window averaged the
    # month against itself (93.3-100% day overlap, measured 0.0-point effect) while
    # replacing every axis's `signals` with the 30-day bucket's -- see the recency-blend
    # block at the top of gnomon/scoring/aggregate.py.
    stats["agentic"] = compute_aq(stats)

    trend_month_stats = narrative.get("_trend_month_stats", {})
    trend_month_results = {}
    for month, month_stats in trend_month_stats.items():
        month_score = _score_trend_month(month_stats)
        trend_month_results[month] = {
            "aq": month_score,
            "stats": month_stats,
            "sources": sorted(
                source for source, values in
                (month_stats.get("corpus", {}).get("sources", {}) or {}).items()
                if (values or {}).get("sessions", 0) > 0
            ),
        }
    trend = build_aq_trend(
        trend_end_month,
        trend_month_results,
        current_month=period.month_key if period.kind == "current_month" else None,
        current_stats=stats if period.kind == "current_month" else None,
        now=_period.now_local(),
    )

    # No bucket_scoring_inputs block ships any more: nothing computes a recency blend, so
    # there is no bucket to persist for a later replay. Named in `omitted` rather than
    # silently absent, so a reader branching on `omitted` alone (as
    # docs/metrics/scoring-reference.md documents) can tell "this runtime no longer blends" apart
    # from "budget-trimmed" or "older client that never had the capability".
    _payload_omitted.append({"feature": "bucket_scoring_inputs",
                             "reason": "recency_blend_removed"})

    # NOTE: payload_features is an internal-only working field on `stats`, kept
    # underscore-prefixed on purpose -- see the stats_for_disk filter below and the
    # narrative-input filter just above write_narrative_input(). summary.py's
    # build_summary() reads it via its underscored name and publishes it under its real
    # (non-underscored) name in summary.json only; it must never reach stats.json or the
    # archetype/traits LLM prompt (narrative_input.md).
    #
    # `bucket_scoring_inputs` stays in `supported`: replay() still understands the block,
    # and a payload store full of pre-v11 payloads that carry one is exactly what that
    # capability list describes. `recency_blend.enabled` is kept as an explicit False
    # rather than dropped -- a consumer must be able to tell "this runtime does not blend"
    # from "older client, marker never existed". Its `history_weight` sibling is gone with
    # the blend: reporting a weight no live score applies would be a fiction.
    stats["_payload_features"] = {
        "version": 1,
        "supported": ["bucket_scoring_inputs", "upload_size_guard"],
        "emitted": [],
        "omitted": _payload_omitted,
        "recency_blend": {"enabled": False},
    }

    _t_scoring_inputs = time.monotonic() - _t0_si
    # internal-only working field (per-month full stats slices); not part of the payload
    stats.pop("_scoring_monthly_full", None)

    write_report(stats, output_dir=_out_dir)
    # payload_features is a summary.json-only marker (see build_summary()) -- it must not
    # inflate the archetype/traits LLM prompt with data the narrative pass never reads.
    _narrative_stats = {
        key: value for key, value in stats.items()
        if key != "_payload_features"
    }
    write_narrative_input(_narrative_stats, opening_prompts, longest_prompts, output_dir=_out_dir)
    _t0_scores = time.monotonic()
    scores = compute_scores(stats)
    _t_compute_scores = time.monotonic() - _t0_scores
    # `stats["agentic"]` IS the full-window AQ since v11 (nothing overwrites it with a
    # blend), so the archetype reads it directly -- there is no second, unblended copy to
    # swap back in.
    archetype, quote = pick_archetype(stats, scores)

    # ---- assemble timing metadata ------------------------------------------
    _t_compute_aq = stats.pop("_timing_compute_aq_s", 0)
    _timing_per_source = stats.pop("_timing_per_source", {})
    stats["timing"] = {
        "wall_clock_total_s": round(time.monotonic() - _t_main_start, 3),
        "discovery_s": round(_t_discovery, 3),
        "accumulate_corpus_s": round(_t_accumulate_corpus, 3),
        "accumulate_per_source_s": {k: round(v, 3) for k, v in _timing_per_source.items()},
        "scoring_inputs_by_source_s": round(_t_scoring_inputs, 3),
        "compute_aq_s": round(_t_compute_aq, 3),
        "compute_scores_s": round(_t_compute_scores, 3),
    }

    stats_for_disk = {key: value for key, value in stats.items()
                      if key != "_payload_features"}
    with open(os.path.join(_out_dir, "stats.json"), "w", encoding="utf-8") as f:
        json.dump(stats_for_disk, f, indent=2, default=str)

    if "--summary" in argv and window_only():
        print(f"  skipped summary.json ({WINDOW_ONLY_ENV}=1: test mode, nothing to upload)")
    elif "--summary" in argv:
        _t0_summ = time.monotonic()
        summary = build_summary(stats)
        # Design AQ: re-reads only the window's Claude Code transcripts (see
        # gnomon/scoring/design.py); numbers only, like the rest of the summary.
        summary["design"] = build_design_block(
            [fp for src, fp, _fmt in sources if src == "claude"], since_dt, until_dt)
        stats["timing"]["build_summary_s"] = round(time.monotonic() - _t0_summ, 3)
        summary["timing"] = stats["timing"]
        with open(os.path.join(_out_dir, "summary.json"), "w", encoding="utf-8") as f:
            json.dump(summary, f, indent=2, default=str)
        print("  wrote summary.json (shareable subset -- measured metrics + monthly progression)")
        # Local-only sidecar (never uploaded): lets the upload wrapper explain an empty
        # window as "filtered by volume" instead of "no sessions found".
        with open(os.path.join(_out_dir, LOW_VOLUME_FILE), "w", encoding="utf-8") as f:
            json.dump({"threshold": LOW_VOLUME_SESSION_THRESHOLD,
                       "dropped": low_volume_dropped}, f)
    # "In your own words" — pick the go-to phrase (most-repeated short prompt seen in >=2
    # sessions), most cryptic, biggest crash-out. VERBATIM, never stored in stats.json.
    goto = None
    for ph, cnt in phrase_counts.most_common(25):
        if cnt >= 3 and len(phrase_sess.get(ph, ())) >= 2:
            goto = (phrase_repr[ph], cnt, len(phrase_sess[ph]))
            break
    def _dedup_rank(cands):   # keep highest score per unique prompt, ranked (deterministic)
        best = {}
        for sc, tx in cands:
            k = tx.lower()
            if k not in best or sc > best[k][0]:
                best[k] = (sc, tx)
        return sorted(best.values(), key=lambda x: (-x[0], x[1]))   # tie-break on text -> reproducible
    cryptic_cands = _dedup_rank(cryptic_cands)
    crashout_cands = _dedup_rank(crashout_cands)
    # Each card shows the SINGLE best quote; a reroll button rerolls through this small pool
    # (top few within striking distance of #1 — quality only, no weak tail).
    def _quote_pool(cands, n=6, floor=0.5):
        if not cands:
            return []
        top = cands[0][0]
        return [tx for sc, tx in cands if sc >= top * floor][:n]
    rage_pool = _quote_pool([(sc, tx) for sc, tx in crashout_cands if len(tx.split()) <= 9])
    cuff_pool = _quote_pool(cryptic_cands)
    voice = {"goto": goto, "crashouts": rage_pool, "cryptics": cuff_pool}
    write_profile_html(stats, archetype, quote, scores, voice, output_dir=_out_dir,
                       period=period, trend=trend)
    print("\nWrote stats.json, report.md, narrative_input.md, profile.html to", _out_dir)
    if "--no-open" not in argv:
        _open_in_browser(os.path.join(_out_dir, "profile.html"))
    print(f"  archetype: {archetype}  scores: {scores}")
    _published_source_sessions = stats.get("corpus", {}).get("sources", {})
    print(f"  sources: " + ", ".join(
        f"{s}({source_files[s]}f/{(_published_source_sessions.get(s) or {}).get('sessions', 0)}s)"
        for s in sorted(source_files)))
    print(f"  sessions={total_sessions}  prompts={prompts_count}  tool_calls={tool_use_total}")
    print(f"  git churn={gc['churn']:,} lines (gold std, {gc['repos_with_commits']}/{gc['repos_seen']} repos)  "
          f"vs tool-only={total_churn:,}  git velocity={git_velocity:.0f} ln/hr")
    _idm_str = f"{iteration_mean:.1f}" if iteration_mean is not None else "-"
    _erp_str = f"{error_rate_per_100_tools:.1f}" if error_rate_per_100_tools is not None else "-"
    print(f"  iteration depth: mean {_idm_str} / max {iteration_max} ({heavy_files} files >15x)  "
          f"errors={tool_errors} ({_erp_str}/100 tools)")
    print(f"  autonomy={autonomy_score}/100  planning_ratio={planning_ratio:.2f}")
    if "--tools" in argv:
        _tlines, _trec = tools_diagnostic(stats)
        print("\n  tool usage (per session, for self-check and rate calibration):")
        for _l in _tlines:
            print("    " + _l)
        print("  json: " + json.dumps(_trec))


def _score_trend_month(m_stats):
    """Score a monthly corpus, preserving exactness for single-source months."""
    sources = sorted(
        source for source, values in
        (m_stats.get("corpus", {}).get("sources", {}) or {}).items()
        if (values or {}).get("sessions", 0) > 0
    )
    scored = dict(m_stats)
    scored_corpus = dict(m_stats.get("corpus", {}))
    scored_corpus["sources"] = {
        source: (m_stats.get("corpus", {}).get("sources", {}) or {})[source]
        for source in sources
    }
    scored["corpus"] = scored_corpus
    if len(sources) == 1:
        scored["scoring_inputs_by_source"] = {
            sources[0]: {"window": build_scoring_inputs(scored), "monthly": []}
        }
    return compute_aq(scored)


def _accumulate(sources, since_dt, until_dt, cursor_twins, antigravity,
                total_file_count=None, verbose=True, trend_windows=None,
                codex_exec_links=None):
    """Accumulate every per-event signal over `sources` and return (stats, narrative).

    Feeds each event to the corpus Accumulator AND to its source's Accumulator, so
    the whole-corpus stats and the per-source scoring-input slices are produced in a
    single pass over the files and can never drift (they run identical observe code).
    Per-source stats let main() build scoring inputs without re-running _accumulate
    per source partition.

    `narrative` carries the verbatim-quote candidates and opening/longest prompts that
    main() needs for the local HTML page (never serialized into stats.json). They are
    corpus-only, so they're collected here from each genuine prompt observe() surfaces.
    """
    if total_file_count is None:
        total_file_count = len(sources)

    file_scan_since = _scan_since_with_trends(since_dt, trend_windows)
    # Codex exec links are decided once, over the same file set the main loop reads, so
    # every partition below sees the same parent/child decision.
    if codex_exec_links is None:
        codex_exec_links = build_codex_exec_link_index(sources, file_scan_since)

    corpus = Accumulator(codex_exec_links=codex_exec_links)
    _srcs_present = sorted({s for s, _, _ in sources})
    src_accums = {s: Accumulator(codex_exec_links=codex_exec_links, partition_source=s)
                  for s in _srcs_present}

    # ---- self-heal accumulator (corpus-only, trailing multi-month) --------------
    # Same events, wider window, shaped ONLY into the per-calendar-month evidence block
    # (see MONTHLY_SELF_HEAL_MONTHS, which carries the measured cost). The FAN-OUT itself
    # is nearly free -- the event stream is already materialized below and `observe` is
    # reentrant, taking its window as a parameter and never writing to the event -- so this
    # is one more target alongside the 2 + 2·N_sources that already run. The real cost is
    # the widened `file_scan_since` above. None when the scoring window is already
    # open-ended, in which case the corpus accumulator IS the self-heal corpus.
    self_heal_since = _self_heal_since(since_dt)
    self_heal_corpus = (Accumulator(codex_exec_links=codex_exec_links)
                        if self_heal_since is not None else None)

    trend_accums = {month: Accumulator(codex_exec_links=codex_exec_links)
                    for month, _, _ in (trend_windows or [])}

    # ---- narrative quote candidates (corpus-only, never serialized) ----------
    phrase_counts = Counter()      # normalized short prompt -> times seen
    phrase_repr = {}               # normalized -> first original spelling
    phrase_sess = defaultdict(set)  # normalized -> session ids it appeared in
    cryptic_cands = []             # [(score, verbatim text)] — ranked at the end
    crashout_cands = []            # [(score, verbatim text)]
    opening_prompts = []           # (dt, project, text) first genuine prompt per session
    longest_prompts = []           # kept small via periodic trim
    seen_session_open = set()

    for cur_src, fp, fmt in sources:
        # mtime pre-filter: a file last written before the window start can't contain
        # in-window events — skip the parse entirely (big win on ~38k codex seeds).
        # No mtime skip for --until: old events can live in recently-written files.
        if file_scan_since is not None:
            try:
                if datetime.fromtimestamp(os.path.getmtime(fp)).astimezone() < file_scan_since:
                    continue
            except OSError:
                pass
        sa = src_accums[cur_src]
        corpus.begin_file(cur_src, fp)
        sa.begin_file(cur_src, fp)
        if self_heal_corpus is not None:
            self_heal_corpus.begin_file(cur_src, fp)
        for trend_accum in trend_accums.values():
            trend_accum.begin_file(cur_src, fp)
        if verbose and corpus.files_parsed % 300 == 0:
            print(f"  ...{corpus.files_parsed}/{total_file_count}")

        # iter_events() yields Claude-shaped event dicts for every source format,
        # so the per-event logic (Accumulator.observe) is identical across sources.
        with contextlib.nullcontext(
                iter_events(fp, fmt, cursor_twins=cursor_twins,
                            codex_exec_links=codex_exec_links)) as _evs:
            _ev_list = list(_evs)
            # Codex emits ~37k empty "seed" sessions (only injected wrappers + a 2+2 probe).
            # If a codex file has no genuine human prompt after filtering, skip it entirely so
            # it doesn't inflate session counts and drag the scores.
            if fmt == "codex" and not _has_genuine_codex_prompt(_ev_list):
                corpus.skip_file()
                sa.skip_file()
                if self_heal_corpus is not None:
                    self_heal_corpus.skip_file()
                for trend_accum in trend_accums.values():
                    trend_accum.skip_file()
                continue
            for ev in _ev_list:
                info = corpus.observe(ev, since_dt, until_dt)
                sa.observe(ev, since_dt, until_dt)
                if (cur_src == "codex" and ev.get("type") == "routing_link"
                        and "claude" in src_accums and codex_exec_links is not None
                        and (ev.get("routing") or {}).get("child_session")
                        in codex_exec_links.children):
                    # The linked worker's parent spawn is in the Claude partition.
                    _admitted, _link_dt = event_in_window(ev, since_dt, until_dt)
                    if _admitted:
                        src_accums["claude"].record_routing_link(ev, _link_dt)
                if self_heal_corpus is not None:
                    self_heal_corpus.observe(ev, self_heal_since, until_dt)
                for month, window_since, window_until in trend_windows or []:
                    trend_accums[month].observe(ev, window_since, window_until)
                if info is None:
                    continue
                # ---- narrative: verbatim-quote candidates from a genuine prompt ----
                cleaned, dt, sid, cwd = info
                _wc = len(cleaned.split())
                # "In your own words" cards — go-to phrase / most cryptic / biggest
                # crash-out. Pulled VERBATIM, only if safe to surface.
                if _safe_quote(cleaned) and 1 <= _wc <= 6:
                    _norm = re.sub(r"\s+", " ", cleaned.strip().lower()).strip("?.!,. ")
                    if len(_norm) >= 2:
                        phrase_counts[_norm] += 1
                        phrase_repr.setdefault(_norm, cleaned.strip())
                        phrase_sess[_norm].add(sid)
                if _safe_quote(cleaned):
                    if 3 <= _wc <= 14:
                        _words = re.findall(r"[a-z']+", cleaned.lower())
                        if _words and not all(w in _FILLER for w in _words):
                            _csc = _cryptic_score(cleaned)
                            if _csc >= 1.8:
                                cryptic_cands.append((round(_csc, 2), cleaned.strip()))
                    if sum(c.isalpha() for c in cleaned) >= 6 and _wc <= 16:
                        _bangs = cleaned.count("!") + cleaned.count("?")
                        # gate: must read NEGATIVE (frustration word or !!-level
                        # punctuation) — caps alone is excitement, not a crash-out
                        if _RAGE_RE.search(cleaned) or _bangs >= 2:
                            _xsc = _crashout_score(cleaned, hour=dt.hour if dt else None)
                            # daytime gate; at 2-6am the witching bonus (+1.8) in
                            # _crashout_score lowers the effective bar (intended)
                            if _xsc >= 2.0:
                                crashout_cands.append((round(_xsc, 2), cleaned.strip()))
                proj = os.path.basename(cwd) if cwd else "?"
                if sid and sid not in seen_session_open:
                    seen_session_open.add(sid)
                    opening_prompts.append((dt, proj, cleaned[:600]))
                longest_prompts.append((len(cleaned), proj, cleaned[:600]))
                if len(longest_prompts) > 400:
                    longest_prompts.sort(key=lambda x: -x[0])
                    del longest_prompts[120:]
        corpus.end_file()
        sa.end_file()
        if self_heal_corpus is not None:
            self_heal_corpus.end_file()
        for trend_accum in trend_accums.values():
            trend_accum.end_file()

    # ---- whole-corpus stats (also stashes corpus gc window + null-honesty flag) --
    stats = corpus.to_corpus_stats(since_dt, until_dt, antigravity)

    # Linked codex exec workers belong to their Claude parent, but their events were
    # observed by the Codex partition; hand that work to the Claude partition before
    # any source slice is shaped (see Accumulator.adopt_linked_worker_facts).
    if "claude" in src_accums and "codex" in src_accums and codex_exec_links is not None:
        src_accums["claude"].adopt_linked_worker_facts(src_accums["codex"])

    # ---- per-source stats (single-pass scoring inputs) -------------------------
    # When there's only a single source, main() uses the full corpus stats directly,
    # so we just register the source name (skip the extra git_churn calls). The fast
    # path keys off the DISCOVERED source count so it stays consistent with main()'s
    # `len(_per_source_stats) == 1` decision — keying off the *active* count would let
    # main() take the multi-source path while every entry is None (→ build_scoring_inputs(None)).
    # Each source is shaped fully from its own accumulator (mirrors a per-slice _accumulate).
    _per_source_stats = {}
    _single_source = len(src_accums) == 1
    for _src_name, _sa in src_accums.items():
        if _single_source:
            _per_source_stats[_src_name] = None
            continue
        _per_source_stats[_src_name] = _sa.to_source_stats(_src_name, since_dt, until_dt)

    trend_month_stats = {}
    for month, window_since, window_until in trend_windows or []:
        month_stats = trend_accums[month].to_corpus_stats(window_since, window_until, None)
        if month_stats.get("volume", {}).get("total_sessions", 0) > 0:
            trend_month_stats[month] = month_stats

    narrative = {
        "opening_prompts": opening_prompts,
        "longest_prompts": longest_prompts,
        "phrase_counts": phrase_counts,
        "phrase_repr": phrase_repr,
        "phrase_sess": phrase_sess,
        "cryptic_cands": cryptic_cands,
        "crashout_cands": crashout_cands,
        "gc": corpus.gc,
        "source_files": corpus.source_files,
        "source_sessions": corpus.source_sessions,
        # coverage-index capability: real (not mtime-estimated) per-month
        # session-id sets, composed against history.jsonl's month_index() by
        # main() into stats["coverage"] -- see gnomon/coverage.py.
        # The developer's sessions per month, the same ids the session counts keep.
        "month_sessions": corpus._developer_month_sessions(),
        "_per_source_stats": _per_source_stats,
        # Trailing multi-month per-calendar-month evidence, or None when the scoring
        # window already covers everything the self-heal would read. Shaped by the
        # monthly builder DIRECTLY, never through to_corpus_stats: that would run a
        # second windowed git_churn, a second compute_aq and a second to_monthly, all
        # of which this block throws away.
        "_self_heal_monthly_noticed_stats": (
            self_heal_corpus.to_monthly_noticed_stats()
            if self_heal_corpus is not None else None),
        "_trend_month_stats": trend_month_stats,
    }
    return stats, narrative


# Re-export public API for backwards compatibility
from gnomon.config import parse_ts, line_count, strip_injections, pctile, _pretty_model, _client_version, _open_in_browser, BASE, OUT_DIR  # noqa: E402,F811
from gnomon.taxonomy import *  # noqa: E402,F403
from gnomon.sources import iter_events, _texts  # noqa: E402,F811
from gnomon.sources.discovery import *  # noqa: E402,F403
from gnomon.sources.codex import _codex_events, _patch_files, _patch_churn  # noqa: E402
from gnomon.sources.gemini import _gemini_events  # noqa: E402
from gnomon.sources.pi import _pi_events  # noqa: E402
from gnomon.sources.opencode import _opencode_events  # noqa: E402
from gnomon.sources.cursor import _cursor_dedup, _cursor_sqlite_events, _cursor_jsonl_events  # noqa: E402,F811
from gnomon.sources.antigravity import antigravity_summary  # noqa: E402,F811
from gnomon.analysis.churn import git_churn  # noqa: E402,F811
from gnomon.analysis.metrics import *  # noqa: E402,F403
from gnomon.analysis.quotes import *  # noqa: E402,F403
from gnomon.scoring.gstack import compute_scores, score_breakdown  # noqa: E402,F811
from gnomon.scoring.aq import compute_aq  # noqa: E402,F811
from gnomon.scoring.archetype import pick_archetype  # noqa: E402,F811
from gnomon.scoring.insights import *  # noqa: E402,F403
from gnomon.output.summary import build_summary  # noqa: E402,F811
from gnomon.output.report import write_report, bar  # noqa: E402,F811
from gnomon.output.narrative import write_narrative_input  # noqa: E402,F811
from gnomon.output.profile_html import write_profile_html  # noqa: E402,F811
