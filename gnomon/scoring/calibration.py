"""Bind score-affecting calibration to append-only contract fingerprints.

Any calibration change requires a new contract ID and fingerprint entry. Never
rewrite an existing entry: it records the values published by that contract.
"""
import hashlib
import importlib

from gnomon.scoring import aq

# Score-affecting calibration. Order is irrelevant (the fingerprint sorts), but keep the
# grouping so a reviewer can see which axis each constant feeds.
CALIBRATION_CONSTANT_NAMES = (
    # scoring window: it determines the corpus all window-sensitive inputs score.
    "DEFAULT_SCORING_WINDOW_MONTHS",
    # rate targets -- the three that share the tool_calls_total denominator. (v17 removed
    # TOOLSEARCH_PER_CALL_TARGET, TASK_CALLS_PER_CALL_TARGET (whose Discipline rate term was
    # dropped as trivially saturated), and TEST_RUNS_PER_CALL_TARGET (whose Verification
    # density term was replaced by a no-target per-session coverage fraction) -- all three
    # constants left this set, the source of 17:17:17's genuinely new fingerprint.)
    "SKILLS_TOTAL_PER_CALL_TARGET",
    # v21 review coverage is a per-change-session fraction, not a per-call rate.
    "COMPOUNDING_WRITES_PER_CALL_TARGET",
    # the evidence floor those rate terms are scored through (occurrences implied by target)
    "RATE_MIN_EXPECTED_AT_TARGET",
    # absolute count ceilings -- the window-sensitive ones
    "SUBAGENT_TYPES_DISTINCT_CEILING",
    "FANOUT_CEILING",
    "SKILLS_DISTINCT_CEILING",
    "MCP_SERVERS_DISTINCT_CEILING",
    "CLIS_DISTINCT_CEILING",
    # steering leverage and whether the term is currently applicable.
    "STEERING_LEVERAGE_BAND_MIN",
    "STEERING_LEVERAGE_BAND_MAX",
    "STEERING_LEVERAGE_DECAY_SPAN",
    # False withholds an unvalidated steering term. A later flip must bump the contract.
    "STEERING_LEVERAGE_BAND_VALIDATED",
    # planning / context intelligence
    "PLANNING_TARGET",
    "PLANNING_PRACTICE_TARGET",
    "CONTEXT_INTELLIGENCE_TARGET",
    "LINKED_ROUTING_SUCCESS_RATE_TARGET",
    "API_RETRIES_PER_100_TOOLS_TARGET",
    "MODELS_DISTINCT_CEILING",
    "OFFLOAD_SHARE_TARGET",
    "CLI_SHARE_TARGET",
    "CHURN_MIN",
    "STATIC_CHECK_CREDIT",
    "WINDOW",
    "BRANCH_LINK_WINDOW",
    "PLAN_MIN_LINES",
    "PLAN_MIN_STEPS",
    "MIN_ELIGIBLE_SESSIONS",
    # orchestration
    "ORCHESTRATABLE_CODE_FILES",
    "ORCHESTRATABLE_SUBSTANTIVE",
    "ORCHESTRATION_FREQUENCY_TARGET",
    "ORCHESTRATION_FULL_CONFIDENCE_SESSIONS",
    # harness taxonomy (v13)
    "HARNESS_TEAM_SESSION_TYPES",
    "HARNESS_BELOW_TEAM_CREDIT",
)

# Numeric constants in aq.py that do NOT affect a score, with the reason. The drift test
# demands every numeric constant be in one list or the other, so an unclassified addition
# fails rather than slipping through as uncovered.
NON_CALIBRATION_CONSTANT_NAMES = (
    # v21 uses review coverage per eligible change session; this --tools-only rate
    # is diagnostic and no longer contributes to any score.
    "REVIEW_SKILLS_PER_CALL_TARGET",
)

# Score-affecting calibration outside aq.py. Registered absence is fingerprinted,
# preserving compatibility for replayed payloads that use historical blend inputs.
EXTERNAL_CALIBRATION_CONSTANT_NAMES = (
    ("DELEGATION_RUNS_PER_PROMPT_TARGET", "gnomon.scoring.gstack"),
    ("ERROR_RATE_PER_100_TOOLS_TARGET", "gnomon.scoring.gstack"),
    ("EVIDENCE_SATURATION_TOOL_CALLS", "gnomon.scoring.gstack"),
    ("EXECUTION_OUTPUT_LINES_PER_HOUR_TARGET", "gnomon.scoring.gstack"),
    ("FILES_HAMMERED_PER_SESSION_TARGET", "gnomon.scoring.gstack"),
    ("ITERATION_DEPTH_MEAN_DECAY_SPAN", "gnomon.scoring.gstack"),
    ("ITERATION_DEPTH_MEAN_TARGET", "gnomon.scoring.gstack"),
    ("ITERATION_DEPTH_P90_DECAY_SPAN", "gnomon.scoring.gstack"),
    ("ITERATION_DEPTH_P90_TARGET", "gnomon.scoring.gstack"),
    ("PLANNING_EXPLORE_RATIO_TARGET", "gnomon.scoring.gstack"),
    ("QUALITY_CEREMONY_PER_SESSION_TARGET", "gnomon.scoring.gstack"),
    ("THINKING_BLOCKS_PER_SESSION_TARGET", "gnomon.scoring.gstack"),
    ("RECENT_WEIGHT", "gnomon.scoring.aggregate"),
    ("HISTORY_WEIGHT", "gnomon.scoring.aggregate"),
)

# What the fingerprint hashes in place of a registered constant that does not exist. A
# sentinel object rather than a value any constant could legitimately hold, so "deleted"
# can never collide with "set to None"/"set to 0".
_ABSENT = "<absent>"


def _registered_value(module, name):
    """The repr the fingerprint hashes for one registered constant, or `_ABSENT`.

    Registered absence is a distinct fingerprint value, so replay compatibility
    remains visible and accidental removal narrows neither the digest nor its coverage.
    """
    sentinel = object()
    value = getattr(module, name, sentinel)
    return _ABSENT if value is sentinel else repr(value)


def calibration_fingerprint():
    """Stable 16-hex-char digest of every registered calibration constant's VALUE.

    Read through `getattr` at call time, not captured at import, so the fingerprint tracks
    the live modules (which is also what makes the per-constant sensitivity tests
    possible). `repr` rather than `str` so 0.25 and "0.25" cannot collide.

    Out-of-module constants are namespaced by their module path, so `aggregate.RECENT_WEIGHT`
    can never collide with a same-named constant added to aq.py later.
    """
    lines = [f"{name}={getattr(aq, name)!r}"
             for name in sorted(CALIBRATION_CONSTANT_NAMES)]
    lines += [
        f"{module_path}.{name}={_registered_value(importlib.import_module(module_path), name)}"
        for name, module_path in sorted(EXTERNAL_CALIBRATION_CONSTANT_NAMES)
    ]
    return hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest()[:16]


# contract ID -> the calibration it published. Append-only.
CALIBRATION_FINGERPRINTS = {
    # Append-only audit trail: each digest is the calibration published by its contract.
    "8:8:8": "38bf1d623bea1517",
    "9:9:9": "2e7638d58c2b26e4",
    "10:10:10": "7a2c444ff5c26f06",
    "11:11:11": "888bec08099b6fbc",
    "12:12:12": "43f4a19179acc3a0",
    "13:13:13": "94f38d0963b1b195",
    # v14 (H10 active_hours union + WU4 ORCHESTRATION_TOOLS taxonomy): neither change
    # touches a registered CALIBRATION_CONSTANT_NAMES value, so the digest is unchanged
    # from 13:13:13 -- see versioning.py's v14 note and design's calibration-blind-spot
    # risk (the fingerprint hashes constant VALUES, not derivation/taxonomy logic).
    "14:14:14": "94f38d0963b1b195",
    # v15 (Workflow fan-out under-credit fix): sources Workflow fan-out from real
    # dispatched-agent transcripts instead of the per-call tool_use increment. A real
    # score delta (fanout_median/Orchestration/Breadth/AQ move), but no registered
    # CALIBRATION_CONSTANT_NAMES value changed -- FANOUT_CEILING stays 5 and no rate
    # target/weight/denominator moved -- so the digest is unchanged from 13:13:13/14:14:14.
    "15:15:15": "94f38d0963b1b195",
    # v16 (MCP knowledge-write compounding numerator): credits Compounding for
    # mem0/engram persistence writes gated by taxonomy.is_mcp_knowledge_write, with
    # a corpus-lifetime per-(session, distinct-target) dedup set. A real score
    # delta (compounding_writes/Compounding/AQ move for MCP-write-bearing corpora),
    # but no registered CALIBRATION_CONSTANT_NAMES value changed -- no
    # PER_CALL_TARGET (COMPOUNDING_WRITES_PER_CALL_TARGET stays 0.0018), weight, or
    # denominator moved -- so the digest is unchanged from 13:13:13/14:14:14/15:15:15.
    "16:16:16": "94f38d0963b1b195",
    # v17 (scratchpad writes excluded from change-session eligibility; toolsearch rate term
    # dropped from Tool command + Token economy; Verification per-call density -> pure-fraction
    # per-session coverage; Discipline task-tool rate term dropped as trivially saturated): a
    # REAL score delta (Tool command and Token economy renormalize; Verification renormalizes
    # when coverage is N/A and reads a fraction otherwise; Discipline renormalizes to
    # .667/.333) AND a REAL calibration delta -- TOOLSEARCH_PER_CALL_TARGET,
    # TEST_RUNS_PER_CALL_TARGET, and TASK_CALLS_PER_CALL_TARGET were ALL removed from
    # CALIBRATION_CONSTANT_NAMES, so three registered constants genuinely left the
    # fingerprinted set. The digest therefore CHANGES (a unique new value), and 17:17:17 is
    # deliberately NOT in ZERO_CALIBRATION_DELTA_CONTRACT_IDS.
    "17:17:17": "7fd9a230f7fb2264",
    # v18 (PowerShell admitted to the shell taxonomy): `PowerShell` joins EXEC_TOOLS and the
    # accumulator's CLI accounting is keyed on taxonomy.SHELL_TOOLS instead of the literal
    # `name == "Bash"`. A real score delta (Grounding, Tool command, Token economy and AQ
    # move for any corpus with PowerShell calls -- see versioning.py's v18 note on why Token
    # economy was an active penalty, not a neutral gap), but no registered
    # CALIBRATION_CONSTANT_NAMES value changed: CLIS_DISTINCT_CEILING stays 40 and no rate
    # target, weight, or denominator moved. The digest is therefore unchanged from 17:17:17,
    # the same documented-duplicate template as 14/15/16 against 13:13:13.
    "18:18:18": "7fd9a230f7fb2264",
    # v19 names the previously inline gstack and AQ score-affecting targets. Formula values
    # remain unchanged, but the governed calibration surface is genuinely new and therefore
    # gets a unique fingerprint rather than a documented zero-delta duplicate.
    "19:19:19": "8359e20e5f0fce17",
    # v20 (Codex test-outcome pairing; linked codex_exec worker attribution and dispatch;
    # send_message dispatches; template-literal parsing; read-only Bash explore with monthly
    # category accounting; Fable routing tier): real score deltas for corpora with those
    # shapes, but no registered CALIBRATION_CONSTANT_NAMES value changed. `_MODEL_TIERS` is
    # intentionally not a registered calibration constant; registering it is a separate
    # calibration-governance decision. The digest therefore equals v19's, following v18.
    "20:20:20": "8359e20e5f0fce17",
    # v21 changes Verification to per-change-session review coverage; this target no longer
    # affects a score and leaves the registered calibration surface. STATIC_CHECK_CREDIT
    # (a typecheck- or lint-only change session counts half) joins it before 21 ships, and
    # so does BRANCH_LINK_WINDOW (review and plan credit from another session on the same
    # branch, #125).
    "21:21:21": "e3d11b03a38349bf",
}

# Contract IDs whose fingerprint is a DOCUMENTED, deliberate duplicate of the contract
# they immediately followed: the bump was score-affecting through a derivation/taxonomy
# change (H10 active_hours union, WU4 ORCHESTRATION_TOOLS gate, v18's PowerShell shell
# taxonomy, v20's attribution/classification corrections and routing-tier addition), not a
# registered CALIBRATION_CONSTANT_NAMES value, so no constant moved and the digest is
# legitimately unchanged. `_MODEL_TIERS` remains unregistered. test_calibration_contract.py's
# injectivity guard excludes exactly these IDs; any OTHER duplicate fingerprint remains the
# accidental-drift failure mode it exists to catch.
ZERO_CALIBRATION_DELTA_CONTRACT_IDS = frozenset(
    {"14:14:14", "15:15:15", "16:16:16", "18:18:18", "20:20:20"})
