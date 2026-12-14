# Current scoring contract (21:21:21).
#
# v21 makes Grounding descriptive-only, scores Verification from test and review coverage
# across eligible change sessions, and measures planning practice over planning-capable
# change sessions with an explicit unmeasured-source split. These changes produce real score
# deltas; removing REVIEW_SKILLS_PER_CALL_TARGET from the fingerprinted calibration set is
# also a real calibration delta. v20 payloads lack review coverage, the revised planning
# numerator/denominator, and descriptive grounding inputs, so replay must refuse them rather
# than stamp v21 on counters that cannot reproduce these scores.
#
#
# v20 corrects score inputs and attribution across S5-S9: paired Codex shell-test outcomes
# now resolve Verification; linked codex_exec rollouts count as delegated child work and
# their launching Bash as one dispatch; send_message is a dispatch; non-interpolated and
# escaped template literals are parsed; read-only Bash is explore, with monthly planning
# ratios using per-month categories; Anthropic fable is tiered above opus; performance-review
# HR skills are not review skills; and Codex shell skill reads count once per session and
# skill, only for visible read commands, which moves skill counts and planning. These are
# measurement corrections, not score optimization: corpora containing these shapes have
# real score deltas (Verification, Grounding/planning ratio, Orchestration, routing and AQ).
# Historical v19 payloads lack monthly category counts and linked codex_exec attribution, so
# replay must reject them rather than label v19-derived numbers with this contract.
#
# v19 names and fingerprints every score-affecting gstack target and five AQ targets that
# were previously inline and unregistered. The formulas and values are unchanged; the
# contract bump records the newly governed calibration surface and makes future retunes
# comparison-incompatible instead of silently pooling old and new semantics.
#
# v18 admits `PowerShell` to the shell taxonomy. It is the shell tool Claude Code emits on
# Windows and it was absent from the codebase entirely (issue #72), so `classify_tool` fell
# through to `other` -- a category on NEITHER side of planning_ratio_explore_to_doing -- and
# the accumulator's CLI accounting branch was gated on the literal `name == "Bash"`. Three
# axes therefore read a Windows developer's shell work as if it had not happened: Grounding
# (the call reached neither side of the ratio), Tool command (`clis_distinct`), and Token
# economy, where the omission is an active PENALTY rather than a neutral gap -- `cli_share =
# cli_calls / (cli_calls + mcp_calls)` dropped those calls from BOTH sides of the fraction,
# so a developer whose primary shell is PowerShell scored as if they used no CLI at all.
# `is_substantive_tool` (actions_per_prompt, currently feeding the withheld Steering term)
# was blind to it for the same reason.
#
# `PowerShell` joins EXEC_TOOLS, and the accounting branch is keyed on the new
# `taxonomy.SHELL_TOOLS` ({"Bash", "PowerShell"} -- the shell tools that carry a real command
# line; BashOutput/KillShell are control tools with none). SCOPE IS DELIBERATELY NARROW: only
# the KNOWN_CLIS-allowlisted CLI extraction is shell-agnostic. `bash_writes_file`,
# `bash_runs_tests`, `bash_runs_knowledge` and the shell SKILL.md read are bash-SYNTAX
# heuristics (POSIX redirection, heredocs, `sed -i`, `tee`), so they stay Bash-gated and
# Verification coverage remains Bash-only pending PowerShell-aware predicates -- see
# tests/test_accumulator.py's TestPowerShellShellAccounting, which pins that limit.
#
# This is a REAL score delta (Grounding, Tool command, Token economy, and AQ move for any
# corpus containing PowerShell calls) but a ZERO calibration delta: no registered
# CALIBRATION_CONSTANT_NAMES value moved -- CLIS_DISTINCT_CEILING stays 40 and no rate target,
# weight, or denominator changed -- exactly the v14/v15/v16 template. 18:18:18 therefore
# reuses 17:17:17's digest and IS listed in ZERO_CALIBRATION_DELTA_CONTRACT_IDS -- see
# calibration.py's CALIBRATION_FINGERPRINTS.
#
# v17 makes FOUR anti-gaming term redesigns in this single combined bump, each dropping or
# reshaping a term whose signal is confounded, trivially saturated, or not a developer virtue:
#  - Change-session eligibility: writes under a harness-assigned `scratchpad/` directory
#    (under an OS temp root) are excluded from code-change classification regardless of file
#    extension -- a scratchpad write is discardable by construction, not a real code change,
#    so it must not make a session eligible (see taxonomy.py's `_EPHEMERAL_PATH_RX` and
#    `classify_change_target`).
#  - Tool command / Token economy: the `toolsearch_calls` per-tool-call rate term is removed
#    from BOTH scoring axes it fed -- Tool command (weight .20) and Token economy (weight
#    .50). ToolSearch is a Claude-Code-only signal that is ~94% `select:`-prefixed
#    deterministic tool-loading the deferred-tool harness forces (not a developer virtue),
#    and its deliberate remainder is too sparse to calibrate as a per-tool-call rate. The
#    existing wsum renormalization absorbs the dropped weight (Tool command -> mcp .5 / cli
#    .5; Token economy -> cli_share at full weight), exactly as it already does for
#    non-Claude sources that cannot record ToolSearch. The raw `toolsearch_calls` field stays
#    emitted by the accumulator (unchanged) and is republished as a non-scored diagnostic on
#    the Tool command axis.
#  - Verification: the test half switches from a per-CALL DENSITY (shell_test_runs /
#    tool_calls) to a per-SESSION COVERAGE fraction = (eligible change-sessions that also ran
#    a shell test) / eligible_change_sessions, scored as a PURE FRACTION with NO fitted target
#    (sat(coverage, 1.0), like Grounding). The density was confounded by delegation (sidechain
#    tool calls inflate the denominator) so it did not measure whether the developer verified.
#    The coverage numerator (`test_covered_change_sessions`) is emitted beside
#    `eligible_change_sessions` from aggregate_ordered. TEST_RUNS_PER_CALL_TARGET is removed.
#    The term is N/A (renormalized onto review skills) when ordered facts are not measured.
#  - Discipline: the (.40) task-tool rate term is DROPPED. task_calls ran at ~3.2x its target
#    so rate()'s sat() pinned it at 1.0 for virtually everyone -- todo-tool ceremony that did
#    not discriminate and rewarded TaskUpdate spam. wsum renormalizes the survivors
#    (planning_habit .40 + ordered_planning .20) to .667 / .333. TASK_CALLS_PER_CALL_TARGET
#    is removed. task_tool_calls stays a published diagnostic, not scored.
# This is a REAL score delta (Tool command, Token economy, Verification, and Discipline all
# renormalize -> AQ moves) AND a REAL calibration delta: THREE registered calibration
# constants -- TOOLSEARCH_PER_CALL_TARGET, TEST_RUNS_PER_CALL_TARGET, and
# TASK_CALLS_PER_CALL_TARGET -- leave CALIBRATION_CONSTANT_NAMES, so the fingerprint
# genuinely changes. 17:17:17 therefore carries a NEW fingerprint and is deliberately NOT in
# ZERO_CALIBRATION_DELTA_CONTRACT_IDS -- see calibration.py's CALIBRATION_FINGERPRINTS.
#
# v16 credits the Compounding axis for MCP knowledge-write persistence calls
# (mem0 add_memory/update_memory, engram mem_save/mem_update) that were
# previously invisible to `compounding_counter` -- only filesystem writes
# matching `_COMPOUNDING_RX` credited before this change, even though the SAME
# MCP call already arms Context Intelligence grounding (accumulator.py's
# knowledge-subcategory arm fires unconditionally). Gated by an explicit
# positive write-verb predicate, `taxonomy.is_mcp_knowledge_write`
# (knowledge-subcategory AND not a fetch-only server AND no read-hint match AND
# a write-hint match), so reads/deletes/context7-class fetchers stay at zero.
# Anti-saturation is a corpus-lifetime per-(session, distinct-target) dedup set
# (`_mcp_compounding_credited`), mirroring `_fanout_credited_agents`: target-less
# or same-target repeat calls within a session collapse to one credit, while
# genuinely distinct persisted targets each still earn their own credit. This is
# a REAL score delta (compounding_writes / Compounding axis / AQ move for
# corpora with MCP knowledge-writes) but a ZERO calibration delta: no
# `PER_CALL_TARGET` (including `COMPOUNDING_WRITES_PER_CALL_TARGET`), weight, or
# denominator moved, and `tool_calls_total`/`tool_use_total` are unaffected --
# see calibration.py's `CALIBRATION_FINGERPRINTS["16:16:16"]` and
# `ZERO_CALIBRATION_DELTA_CONTRACT_IDS`.
#
# v15 fixes the Workflow fan-out under-credit that v14 introduced: `ORCHESTRATION_TOOLS`
# membership (Agent/Task/Workflow) still drives agents_per_session/_fanouts/
# delegating_sessions/o_frequency, but a `Workflow` tool_use event no longer increments
# agents_per_session/month_fanouts directly -- one Workflow call can dispatch anywhere from
# one to dozens of real agents, so counting the call itself under-counted real dispatch.
# Fan-out for Workflow is instead sourced from the real dispatched-agent transcripts under
# `.../subagents/workflows/wf_*/agent-*.jsonl` that the walker already visits: one distinct
# `(parent_session, agentId)` transcript = one credited dispatch to the parent session,
# deduped so a `resumeFromRunId` resume never double-counts. Agent/Task calls are unchanged
# (1 call == 1 agent). Workflow-only sessions still count as delegating sessions because the
# transcript attribution increments the SAME accumulators that used to be fed by the per-call
# increment -- no separate membership special-case. This is a REAL score delta (fanout_median,
# Orchestration, Breadth, AQ move) but a ZERO calibration delta: no rate target,
# `PER_CALL_TARGET`, axis weight, cross-source weight, or denominator moved, and
# `FANOUT_CEILING` stays 5 -- see calibration.py's `CALIBRATION_FINGERPRINTS["15:15:15"]`
# and `ZERO_CALIBRATION_DELTA_CONTRACT_IDS`.
#
# v14 unions active_hours across concurrent/overlapping sessions instead of summing
# independently-capped per-session durations (H10) -- summed hours over-counted engaged
# wall-clock time whenever two sessions ran concurrently. active_hours feeds gstack
# Execution's out_rate denominator (out_rate = tool_churn_edit_write / active_hours);
# `_EXECUTION_OUTPUT_TARGET` (1000, absolute tool-authored-lines/active-hour) is
# untouched -- it was never fitted against summed hours (absent from
# CALIBRATION_CONSTANT_NAMES), so union is the correct yardstick with no re-fit needed.
#
# v14 also replaces the literal `name == "Agent"` orchestration gate with membership in
# `taxonomy.ORCHESTRATION_TOOLS` ({"Agent", "Task", "Workflow"}), so bare Task/Workflow
# dispatches now feed agents_per_session / _delegated_orchestratable / o_frequency the
# same way Agent dispatches always did. Fanout stays behind the existing
# `sat(fanout, FANOUT_CEILING)` saturation -- no raw fanout ever reaches a score.
#
# v13 distinguishes unmeasured delegation from a measured zero in the harness
# taxonomy. Unmeasured harness terms drop and renormalize; measured zero remains
# 0.0. `HARNESS_TEAM_SESSION_TYPES` and `HARNESS_BELOW_TEAM_CREDIT` name existing
# values so the calibration fingerprint covers them.
#
# `actions_per_prompt` uses top-level calls over `total_instructions`; sidechain
# calls remain observable in `volume.sidechain_tool_calls`. Steering is withheld
# while its band is unvalidated, and an observed unlabelled delegation also drops
# the term. `TOP_LEVEL_ACTIONS_INPUTS_VERSION` is a replay boundary because stored
# ratios before that version have a different basis.
#
# Contract IDs are comparison boundaries. Calibration fingerprints are append-only:
# a score-affecting change requires a new ID and fingerprint entry.
SCORING_INPUTS_VERSION = 21
AQ_VERSION = 21
GSTACK_VERSION = 21
# First input version with deduplicated per-session skill counters. Earlier
# payloads use different persisted quantities and cannot be replayed against these targets.
SKILL_DEDUP_INPUTS_VERSION = 8
# First input version whose `actions_per_prompt` is top-level-only over
# `total_instructions`. Earlier payloads lack the sidechain breakdown required to
# reconstruct that ratio, so replay rejects them at this boundary.
TOP_LEVEL_ACTIONS_INPUTS_VERSION = 12
# First input version with per-month categories and linked Codex worker attribution, both
# required to reproduce the v20 monthly planning ratio and delegation counters.
MONTHLY_CATEGORIES_AND_LINKED_WORKERS_INPUTS_VERSION = 20
# First input version with change-session review coverage, planning practice's measured /
# unmeasured split, and descriptive grounding inputs.
CHANGE_SESSION_COVERAGE_INPUTS_VERSION = 21
SCORE_CONTRACT_ID = f"{SCORING_INPUTS_VERSION}:{AQ_VERSION}:{GSTACK_VERSION}"
COMPARISON_POLICY = "same_score_contract_id_only"


class IncompatibleScoreContract(ValueError):
    pass
