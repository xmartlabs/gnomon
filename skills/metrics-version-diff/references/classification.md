# Classifying an axis move

On one corpus and one closed window, the developer's practice is fixed. A delta between two versions can only come from what the versions measure. The question per axis is whether a documented change explains that delta.

## Checks before classifying

- **Same corpus.** `sessions` should match, or move only by the worker change in version 21 (orphan `codex_exec` workers leave the session count). Any other session change is a suspect measurement: the two versions read different transcripts.
- **Same window.** `window` in both `measure.json` files must match, and `--until` must be in the past, or new sessions land between the two runs.
- **Contract IDs.** If both IDs match, the versions should score the same. Any axis move is a suspect measurement.
- **Reweighting.** An axis score is its weight times its normalized value. When a version removes an axis, its siblings take the weight, so a score rises with no change in what was measured. Read the `Normalized` column before the `Score` column: a reweighted axis whose normalized value held is explained by the removal note alone.
- **Signal-only moves.** Status `signals` means the inputs moved and the score did not, usually because the term is saturated. Use them as evidence for other axes (a shared denominator), not as moves of their own.
- **Dropped terms.** A signal listed under `removed` with no note that removes it usually means the term lost its evidence floor (`partial_terms`, `RATE_MIN_EXPECTED_AT_TARGET`, `MIN_ELIGIBLE_SESSIONS`). Read `docs/metrics/scoring-reference.md`, "Dropped terms and evidence floors", before calling it a bug.

## What each contract change moves

Source: `docs/metrics/whats-new.md` and the version notes in `docs/metrics/scoring-reference.md`. Read them again for versions after 21.

| From to | Axis | Expected signal move | Direction |
|---|---|---|---|
| 19 to 20 | Verification | Codex shell test runs now resolve: `test_coverage` up for Codex users | Up |
| 19 to 20 | Recovery, GStack Engineering | Codex shell failures now resolve: the Codex `error_rate_per_100_tools` goes from 0 to its real value, and the Recovery signal `recovery_ratio` (stats field `error_recovery_ratio`) counts its recoveries | Either, usually small |
| 19 to 20 | Every axis with a per-call rate (Skill fluency, Compounding, Tool command, Token economy) | Calls inside template-literal `exec` scripts now count, so the shared `tool_calls` signal rises for Codex users | `tool_calls`: up; per-call rates on those axes: slightly down |
| 19 to 20 | Session-share axes (Verification, Context intelligence, Orchestration, Discipline), Skill fluency, Tool command | Patches inside those scripts are code writes, so Codex change sessions and `orchestratable_sessions` can rise; their skill reads and CLIs raise `skills_distinct` and `clis` | Change-session denominators: up for Codex sessions the developer runs. The 20 to 21 worker row then removes orphan `codex exec` workers from the same denominators, so the net direction depends on how much Codex work is the developer's own versus delegated workers; `skills_distinct`, `clis`: up |
| 19 to 20 | Orchestration | Codex workers and `send_message` count as delegation | Up |
| 19 to 20 | Grounding | Read-only shell commands count as explore: `planning_ratio` up | Up |
| 19 to 20 | Skill fluency, Discipline | HR review skills stop counting; Codex shell skill reads count once per session and skill | Down for heavy Codex skill readers |
| 19 to 20 | Model mix | Fable ranks above Opus in linked routing | Either |
| 20 to 21 | Verification | `review_skills_per_call` removed; `review_coverage` added (sessions with a review after the first code write, in the session or in another Claude session on the same non-base git branch) | Either: up for developers who review each change, including from a separate reviewer session on the PR branch, down for those who review rarely |
| 20 to 21 | Grounding | Axis removed from Craft; Craft renormalizes over the rest | Either: down if Grounding was high, up if it was low |
| 20 to 21 | Discipline | Planning share uses change sessions only; `odd/tasks/*.md` and grooming skills count as a plan | Usually up. Down for developers who plan in separate sessions that write no code, unless the plan and the build share a non-base Claude git branch, which credits the session that builds; planning on `main` or in a tool without a branch still credits nothing |
| 20 to 21 | Discipline, GStack Planning, Grounding (descriptive) | Grooming skills (`epic-groom`, `ticket-groom`; needle `groom`) are planning skills everywhere a planning skill counts: planning share, planned changes (`planned_eligible_sessions`, a planning skill before the first code write is enough on its own) and `plan_sessions`. A groom called through the Skill or Agent tool is also a planning dispatch: it adds to `planning_dispatch_actions` and leaves the `doing` denominator of `planning_ratio` | Up for developers who groom before they build; planned changes rise less than planning share, since only grooming before the first code write counts. `planning_dispatch_actions` and `planning_ratio` move only when the groom is a Skill or Agent call, not a typed slash command or a shell read of its SKILL.md. None otherwise |
| 20 to 21 | Verification | Test runs match after a monorepo filter or flag (`pnpm --filter web test`, `npm --prefix web test`, `cargo +nightly test`) and through `cargo insta test`, `cargo llvm-cov`, `cargo hack test`, `just test` | `test_covered_change_sessions` and `shell_test_runs` up for monorepo and Rust users; none otherwise |
| 20 to 21 | Verification | Test coverage also counts e2e runs (`pnpm e2e`, `cypress run`, `detox test`, `maestro test`) and browser or simulator checks that read the result back (`browser_checked_change_sessions`); a session verified only by a typecheck or lint counts half (`static_only_change_sessions`, `STATIC_CHECK_CREDIT` 0.5) | `test_coverage` up for developers who check UI in a browser or simulator, run e2e suites, or typecheck without tests; `test_covered_change_sessions` up only for e2e runs and browser checks. None otherwise |
| 20 to 21 | Verification (`review_skills` diagnostic only) | Review skill names: plural `-reviews` counts, `ready-for-review` and `performance-reviews` do not; `tribunal-engine run` counts as a review command, and every review command matches its first token by basename (a full-path `gh pr review` counts) | `review_skills` up for users of `responding-to-pr-reviews`, down slightly for `ready-for-review`; `review_coverage` up for unattended tribunal runs and full-path review commands |
| 20 to 21 | Every session-share axis (Verification, Discipline, Orchestration, Context intelligence) | Orphan single-prompt `codex_exec` workers leave the session counts and the change-session denominators | Size scales with how much work the developer sends to `codex exec`: none for a developer who never does, most of the Codex sessions for one who delegates through it. Usually up, since workers rarely test or review |

## Telling the classes apart

- **Measurement change.** The note names the axis, the signals that moved are the ones it names, and the direction fits. Say which note.
- **Suspect measurement.** One of: no note names the axis; the direction contradicts the note; a signal moved that no note names; or the size is implausible for the activity in the corpus (for example `test_coverage` jumps for a developer with no Codex sessions). Hand off to `skills/miraudit` with the axis, both values, the moved signals and the window. Do not explain it away.
- **Practice gap.** Independent of the delta: the head value sits below the axis target, the head measurement looks faithful (no open suspect on that axis), and the shortfall cannot come from a limit documented for that axis. Check the axis's documented limits before advising. Advice comes from the axis `improve` text in `docs/data/metrics.json` and names one habit, such as reviewing a change before ending the session. Never advise an action whose only effect is the number, such as loading a review skill without reviewing.
- **Practice gap or documented limit.** Use this class when the corpus can hold change sessions the axis cannot credit under a limit the docs record. For Discipline and review coverage, a plan or review done in another session credits a change session only through the links `docs/metrics/scoring-reference.md` lists: the same non-base Claude git branch within `BRANCH_LINK_WINDOW`, or an Orca dispatch id. For planned changes, a plan file from an earlier session also counts when it was written in the same project folder (`docs/data/metrics.json`). Planning on a base branch, or in a tool without a branch, gets no branch link. A `/goal` or other unattended run started from a planning or grooming session, or a review-and-fix session on work planned elsewhere, can be such a session. The report cannot tell these sessions apart: gnomon splits sessions by source, not by how they started. Name the limit and where it is documented, and say that comparing the share of the developer's interactive change sessions with the target would decide it; leave that check to the developer and never estimate the shares. Give the habit only as a conditional ("if your interactive sessions plan less than 30% of the time, ..."). Never tell a developer to do more of a practice when their interactive sessions already meet the target.

## Per-source moves

Read the "By source" table before any axis. It lines up AQ, sessions and change sessions per source. When one source loses sessions and another keeps its counts, the drop is that source's attribution change (for example Codex workers leaving the count), and the moves of every session-share axis come from that same denominator.

A source left below the eligible-session floor (`MIN_ELIGIBLE_SESSIONS` in `gnomon/scoring/aq.py`) drops its session-share terms and renormalizes the rest, so its per-source AQ can jump without describing real use of that tool. Say so instead of reading it as a gain.

`by_source` compares per-source AQ. A source present on one side only means one version could not read it or dropped it under its volume floor; `measure.py` passes `--include-low-volume`, so a missing source is a suspect measurement. A source that moved far more than the combined AQ points at that source's parser: check the version notes for that source first.

## GStack

GStack (Execution, Planning, Engineering) reads the same inputs. A GStack move without an AQ note on the same signals is a suspect measurement.
