Credit an Orca worker with the tests, browser checks and reviews its coordinator runs (#178; contract 21, unreleased, no bump).
Branch `dhaka/orca-worker-verification` off main 6bfc5ae. Delivery: one PR. Runner: `BROWSER=true python3 -m unittest discover -s tests`.

## Specs

- S1. From #178: "Use the dispatch-id link that planning uses (`orca orchestration worker-start`)."
- S2. From #178: "Credit the worker session with a test, browser check or review that its coordinator runs after the worker's first code write." A test or browser check must succeed under the same rule the worker's own would (shell: explicit success; Claude MCP: no error).
- S3. From #178: "Count the credit once per worker session."
- S4. Same scopes as the rest of Verification: corpus, per source (a worker is credited only in a slice that also read its coordinator, as planning does), and per month (the check came after the worker's first code write of that month).
- S5. Docs: whats-new v21 Verification paragraph, scoring-reference, metrics.json (both copies).
- Out of scope: a coordinator's typecheck/lint (not asked); coordinators linked by worktree path instead of dispatch id.

## Tasks

- T1 S1-S4 inline: Orca-linked verification and review keys, `aggregate_ordered` verified keys, month and source paths. status: done
- T2 S5 inline: docs. status: done

## Log

- L1 (2026-12-14) Nico (#178): of 69 Orca worker change sessions, 25 have no test credit and in 20 a coordinator ran a passing test after the worker's first code write; 26 have no review credit and in 25 a coordinator reviewed after it. Branch credit (#173) does not cover it: each worker has its own branch. User: "Listo, las atacas con ODD".
- L2 (2026-12-14) T1 dae6c63 (RED 4 positives failing; GREEN 7; suite OK). Success rule for tests/static/browser moved to `_check_passed` (one rule, both paths). Link cached by fact count and skipped without Orca workers (#176). Differential on the 11 local Orca files, main vs branch: test-covered 4 -> 5 of 5, review 3 = 3, planning 5 = 5. T2 docs done.
- L3 (2026-12-14) RDD on dae6c63 (reliability, resilience): cache key missed results arriving after a read; fixed in 989cdc7 with RED tests for MCP without flag, a Codex worker, next month, and a late result. PR #180.
- L4 (2026-12-14) RDD on 989cdc7 approved, warning R3-001: a repeated tool id that turns into an error keeps the map size, so the cached link stayed stale. Fixed with a write counter as the cache key; RED test `test_a_repeated_result_that_fails_drops_the_credit_after_a_read`, suite 2319 OK.
