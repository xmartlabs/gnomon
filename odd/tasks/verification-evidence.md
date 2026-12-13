Count more kinds of verification in Verification's test coverage term (contract 21, unreleased, no bump).
Branch `dhaka/verification-evidence` off main 29deb6c. Delivery: one PR, one commit per task. Runner: `BROWSER=true python3 -m unittest discover -s tests`.

## Specs

- S1. e2e runners count as a test run: "pnpm e2e", "pnpm run e2e" (and npm/yarn/bun), `cypress run`, `detox test`, `maestro test`. `pnpm e2e:stack up` / `pnpm e2e:stack down` are setup and do not count. Project-specific scripts (`<tool> e2e run`) are not recognized.
- S2. A browser or simulator check after the first code write covers the change session like a test: an MCP tool of the `browser` subcategory whose tool name inspects the result (screenshot, snapshot, console or network read, evaluate/assert, page text). Navigating or clicking alone does not count. Matched by keywords in the tool name ("hacelo"). It must resolve without error, same rule as tests ("3 ok").
- S3. Typecheck and lint count, but less than a test: "Capaz que podemos contarlo menos, pero tendria que contar algo." A change session whose only verification is a static check counts 0.5 in the test coverage numerator.
- S4. Docs: metrics.json, whats-new, scoring-reference, the version-diff classification table.
- Out of scope: orca/worktree cross-session credit ("La incluimos en ottro pr", tracked in #125); the 100% target (discussed in #127 after re-measuring).

## Tasks

- T1 S1 inline: e2e runner forms in `_SHELL_TEST_RE`. status: pending
- T2 S2 inline: browser/simulator check fact, coverage, diagnostic count. status: pending
- T3 S3 inline: static check fact, half-credit numerator through corpus, per-source and monthly paths. status: pending
- T4 S4 inline: docs. status: pending

## Log

- L1 (2026-12-13) User: "Usando ODD arreglemos todo" after the triage of Nico's Verification report.
- L2 (2026-12-13) Decisions: browser "Inspect after write"; typecheck "Porque no cuenta? En realidad esta verificando, para mi tendria que contar", then "Capaz que podemos contarlo menos, pero tendria que contar algo"; target "Explicame mas" (explained, deferred to #127); orca "La incluimos en ottro pr"; inspect definition "Si, hacelo"; error rule "3 ok"; e2e list "4. ok".
- L3 Routing: all tasks inline (one unit of behavior per task, no parallel writer reason).
