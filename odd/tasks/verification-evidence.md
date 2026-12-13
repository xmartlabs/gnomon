Count more kinds of verification in Verification's test coverage term (contract 21, unreleased, no bump).
Branch `dhaka/verification-evidence` off main 29deb6c. Delivery: one PR, one commit per task. Runner: `BROWSER=true python3 -m unittest discover -s tests`.

## Specs

- S1. e2e runners count as a test run: "pnpm e2e", "pnpm run e2e" (and npm/yarn/bun), `cypress run`, `detox test`, `maestro test`. `pnpm e2e:stack up` / `pnpm e2e:stack down` are setup and do not count. Project-specific scripts (`<tool> e2e run`) are not recognized.
- S2. A browser or simulator check after the first code write covers the change session like a test: an MCP tool of the `browser` subcategory whose tool name inspects the result (screenshot, snapshot, console or network read, evaluate/assert, page text). Navigating or clicking alone does not count. Matched by keywords in the tool name ("hacelo"). It must resolve without error, same rule as tests ("3 ok").
- S3. Typecheck and lint count, but less than a test: "Capaz que podemos contarlo menos, pero tendria que contar algo." A change session whose only verification is a static check counts 0.5 in the test coverage numerator.
- S4. Docs: metrics.json, whats-new, scoring-reference, the version-diff classification table.
- Out of scope: orca/worktree cross-session credit ("La incluimos en ottro pr", tracked in #125); the 100% target (discussed in #127 after re-measuring).

## Tasks

- T1 S1 inline: e2e runner forms in `_SHELL_TEST_RE`. status: done, commit b926c89
- T2 S2 inline: browser/simulator check fact, coverage, diagnostic count. status: done, commit d3ce55f
- T3 S3 inline: static check fact, half-credit numerator through corpus, per-source and monthly paths. status: done, commits 4548724, e282d73, 8237c78, ce58071, b689a9b, 3dfb286, 0062cd5, 809cc4e, cd71a4e, 403253b, 50b4b47
- T4 S4 inline: docs. status: done, commit 95ad61b

## Log

- L1 (2026-12-13) User: "Usando ODD arreglemos todo" after the triage of Nico's Verification report.
- L2 (2026-12-13) Decisions: browser "Inspect after write"; typecheck "Porque no cuenta? En realidad esta verificando, para mi tendria que contar", then "Capaz que podemos contarlo menos, pero tendria que contar algo"; target "Explicame mas" (explained, deferred to #127); orca "La incluimos en ottro pr"; inspect definition "Si, hacelo"; error rule "3 ok"; e2e list "4. ok".
- L3 Routing: all tasks inline (one unit of behavior per task, no parallel writer reason).
- L4 (2026-12-13) RED/GREEN per task; suite 2127 OK. MCP results omit is_error on success (1867/2003 Edit, ~all MCP in a 300-file sample; Bash 2/37430), so a seen result without the flag is recorded as None; shell tests still need explicit False.
- L5 RDD: branch review approved; R3-001 (static regex matched installs) fixed in e282d73; launcher follow-ups fixed in 8237c78, ce58071, b689a9b; last review clean. STATIC_CHECK_CREDIT registered, 21:21:21 fingerprint 060e95a0e111b665 -> 5c64ab879810f6e1 (unreleased).
- L6 (2026-12-13) Tribunal nits on #159 fixed in 3dfb286 (command -v, quotes/heredocs, tsc --init, pnpm <bin>). RDD on b3f44ff..3dfb286: R3 CRITICAL, shlex `#` commenter ate the newline and fired mid-word; one bounded correction 0062cd5 (quote-aware comment strip, RED observed), validator approved, acknowledged. Suite 2128 OK. Advisory follow-ups (non-blocking): heredoc regex drops the rest of the opener line and `<<<`/`<<-` edge cases; unbalanced quote drops later segments; newline inside quotes still splits (pre-existing); info flags match any word.
- L7 (2026-12-13) Whole-branch RDD (0dd133d..b9e87ae, readability+reliability) approved and acknowledged at user request. Tribunal on b9e87ae: 0 critical/important, 5 nits; 3 verified real and fixed in 809cc4e with RED first (browser trusts server name only; cypress:<script> counts again except cypress:open, regression vs main; heredoc keeps opener line, ignores <<< and shifts). Wontfix for now: compound shell forms (if/for) under-credit static checks; None entries in the error map grow memory. Suite OK. 809cc4e assessed medium/under_budget, pending review boundary.
- L8 (2026-12-13) User: "Hace el triage de los tribunales", then "SI" to fix F1/F2. Tribunal on 363c436: 3 nits. F1 quoted newline split (over-credit) and F2 cypress setup scripts fixed in cd71a4e, RED first; differential vs 363c436 shows only those two diffs; suite OK. F3 heredoc on `1<<N` or quoted `<<WORD` across lines left as under-credit follow-up. 809cc4e..cd71a4e assessed medium/under_budget.
- L9 (2026-12-13) User "Si" to N1-N3 from tribunal on 5d302cf. Fixed in 403253b, RED first: missing is_error is None only for the claude source (Codex omits it when the outcome is unread); scraper/crawl MCP servers are not browser checks; generator/update script suffixes and a lone -v/-V are not static checks (lint:fix kept). Differential vs cd71a4e: only those diffs. Suite OK. Known gap: `pnpm tsc -v` still counts (PM script path).
- L10 (2026-12-13) Tribunal on 026d60d: 2 nits. User "si dale" to M1. Fixed in 50b4b47, RED first: javascript_tool counts like evaluate, simulator/xcodebuild servers accepted for this check only, computer tool counts only for screenshot/zoom (input now passed from the fact build); docs updated. M2 (failing test + passing typecheck = half) wontfix: a failing test verified nothing, matches docs. Suite OK.
- L11 (2026-12-13) Tribunal on af97c40: 1 nit on unchanged code (miraudit fidelity-audit coverage equation ignores the static half credit). Fixed in 2720a57. Saturation bisect wontfix (re-scores through compute_aq). CI dashboard unit tests failed on auth/db timeouts with only a metrics.json string changed; failed job re-run.
- L12 (2026-12-13) CI 6/6 green on e7a7feb (dashboard failure was a flake). Tribunal on e7a7feb: 3 nits; user "Ok dale" to B1/B3. Fixed in ab023b7, RED first: bare `yarn check` (Yarn 1 lockfile check) is not static; browser tools with a state-changing name part (emulate, set, clear, reset, throttle, toggle, override) are not checks. B2 (loops, pnpm -r, timeout, uv run --with) wontfix, under-credit follow-up. Suite OK.
- L13 (2026-12-13) Tribunal on c6e5094: 3 under-credit nits; C1/C2 dups of F3/B2 (wontfix). User "ok dale" to C3: e2e:run/ci/headless/test count, fixed in 312311d, RED first; suite OK. dashboard CI failed again on one vitest 5 s timeout in visitor-database tests (sibling run passed); re-run. Proposed to stop iterating and merge.
- L14 (2026-12-13) User: "Si da todo bien mergea y continuamos, avisame cuando ete para compactar". Tribunal on 0471c3c: 3 nits; D1 (e2e/cypress second colon segment, over-credit from my allowlists) fixed in 77a651e, RED first; D2 bare `types` left (ambiguous), D3 whole-command exit status wontfix (pre-existing limit). Suite OK. Merge after CI green.
