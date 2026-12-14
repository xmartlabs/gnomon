Objective: credit an Orca coordinator's planning before a dispatch as planning practice for the worker session it dispatched (#125).
Branch: dhaka/orca-cross-session-credit. Delivery: single PR (ask-on-risk). Runner: `BROWSER=true python3 -m unittest discover -s tests`.

## Specs

- S1. "Plan antes del dispatch": when a coordinator session shows a planning signal (the same signal that puts it in `planning_skill_sessions`) before it dispatches a worker with `orca orchestration worker-start`, the dispatched worker's eligible change session counts toward `planning_practice`.
- S2. The link is read from transcripts only: the coordinator's `worker-start` tool_result carries `"dispatchId": "ctx_<hex>"`; the worker's first prompt carries `--dispatch-id ctx_<hex>`. Later mentions of the same id (`worker_done` payloads, docs text) do not move the dispatch time.
- S3. Not credited: a coordinator planning signal after the dispatch; review or tests the coordinator runs ("Review and tests by the coordinator are NOT to be credited").
- S4. The credit only adds the worker to the planning practice numerator (the `planning_skill_sessions` output field); skill counts (`skills_all`) and `plan_sessions` stay unchanged: the worker invoked no planning skill.
- S5. Corpus, per-source and per-month planning practice all apply the same credit.
- S6. Docs: scoring-reference and whats-new describe the rule; contract 21 stays unreleased (no bump).

## Tasks

- T1 [S1-S5] inline: record dispatches, dispatched workers and first planning-signal order in Accumulator; widen the planning keys passed to aggregate_ordered. Status: done (RED 1 failing of 6, GREEN 6/6, suite 2220 OK).
- T2 [S6] inline: docs. Status: done (whats-new, scoring-reference; metrics.json only names the term).
- T3 [S1-S5] inline: real-corpus check on the local Orca pair (coordinator 8b16f933, workers d9c3eeee, 4d6deed7). Status: done.

## Log

- L1 (2026-12-14) user: "Pero yo he usado orca, no podemos revisar aca?" then "Ok dale"; choice: "Plan antes del dispatch (Recommended)" only. Review and tests by the coordinator are not credited.
- L2 local data: coordinator plans (sdd-propose/spec/design, Agent Plan) before dispatches at 18:12 and 18:18 on 2026-08-07; workers write the code.
- L3 T3 evidence (GNOMON_WINDOW_ONLY=1, local corpus): Aug 2026 claude planning practice 63/93 -> 64/93. Worker 4d6deed7 (eligible, no own plan) credited: coordinator first plan 17:41, dispatch 18:18. Worker d9c3eeee linked but not a change session. 18aa0e8a names a dispatch whose coordinator transcript is gone: not linked. Nov 2026 all sources: behavior, volume, tools identical.
- L4 Risk: none. Credit is additive and gated on Orca markers; the non-Orca month is identical.
- L5 tribunal on 18cae6d, 4 nits: N2 (any prompt links) and N4 (printed worker-start counts, None tool id) fixed with tests; N1 (cross-source per-source slice) documented as a limit; N3 (plan and dispatch in different trend months) wontfix, same edge as C4 plan artifacts and own signals. Real pair still links both workers.
- L6 tribunal on 3861140, 3 nits: N7 (only first dispatchId) fixed; N5 false positive (each source slice observes only its own files), pinned with a mixed-source test; N6 window-edge wontfix.
