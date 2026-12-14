# Cross-session review and planning credit by branch (#125)

Objective: credit a change session with a review or a plan done in another Claude session on the same non-base git branch.
Branch: `dhaka/cross-session-credit`. Delivery: single PR (`ask-on-risk`). Tests: `BROWSER=true python3 -m unittest discover -s tests`.

## Specs

- **S1 Link key.** User choice: "Branch, Claude only (Recommended)". Two sessions are linked when both worked on the same git branch, read from Claude's `gitBranch` event field. Base branches (`main`, `master`, `develop`, `development`, `dev`, `trunk`, `staging`, `production`, `prod`, `next`, `HEAD`, `release/*`, `release-*`; widened after tribunal nit on #173) and empty branches never link. Other sources keep same-session credit only.
- **S2 Review credit.** User choice: "Review and planning (Recommended)". A change session counts as reviewed (`review_covered_change_sessions`) when another session ran a review on the same branch after the change session's first code write. Same-session review is unchanged.
- **S3 Planning credit.** Same choice as S2. A change session counts toward planning practice when another session on the same branch showed a planning signal (a planning skill, or a write of `odd/tasks/*.md`) before the change session's first code write. Own-session planning and the Orca link (#169) are unchanged.
- **S4 Scope.** The credit applies to the corpus, each month (a review in a later month still covers the change session's month), and the Claude per-source slice. It never credits a session from its own signals twice, and the branch of a change session is the branch at its first code write.
- **S5 Contract.** User choice: "Same contract 21". No version bump; docs for v21 (whats-new, scoring reference, version-diff classification, Verification and Discipline pages) describe the new credit and drop the "does not count yet" limits.
- **S6 Issue.** #125's cases: a scheduled reviewer that reviews a PR branch written in other sessions, and a spec planned in one session and built in a fresh one. Known limit: the same branch name in two repositories links them (assumption: rare, since branch names carry workspace prefixes).

## Tasks

| ID | Specs | Route | Status | Evidence |
|---|---|---|---|---|
| T1 | S1-S4 | inline | done | d6d998f; RED 5/14 then GREEN 14/14; suite 2263 OK |
| T2 | S5-S6 | inline | done | d6d998f (whats-new, scoring reference, classification, metrics.json x2) |
| T3 | S2-S4 | inline | done | corpus differential, see L4 |

Route evidence: one behavior in one module (`gnomon/cli/accumulator.py`) plus its threading into `gnomon/scoring/inputs.py`; no parallel units, so no writer trigger.

## Log

- **L1 (2026-12-14, user):** "Ya mergie, sigamos con todo lo que falta usando odd"
- **L2 (2026-12-14, user answers):** link key "Branch, Claude only (Recommended)"; credit "Review and planning (Recommended)"; contract "Same contract 21".
- **L3 (2026-12-14, evidence):** the last 400 local Claude sessions all carry `gitBranch` (752 feature-branch values, 125 base; 156 sessions switch branch). Explorer: no other source exposes a branch; `aggregate_ordered` decides `reviewed` per session (accumulator.py:2721) and planning practice from `planning_session_keys` (accumulator.py:2834), which the Orca link already extends.
- **L4 (2026-12-14, evidence):** local corpus, main 420c3de vs head d6d998f (compare.py). November: review_covered 33 -> 34 of 61, planning practice 24 -> 25 of 61, Verification 33.9 -> 34.3, AQ 92 -> 92. August: review_covered 59 -> 61 of 255, planning practice 109 -> 115 of 255, Verification 12.3 -> 12.5, AQ 84 -> 84. Sessions, change sessions and every other axis unchanged. RDD assess on d6d998f: medium, under_budget (not auto-reviewed). Risk: none.
- **L5 (2026-12-14, review):** tribunal on #173: nit 1 (shared branches with other names link everything) fixed by widening the base set; nit 2 (one review credits every earlier change session on the branch) is the intended behavior: a PR review covers every session that wrote the branch.
- **L6 (2026-12-14, review):** tribunal on eeb045f, 3 nits, all fixed: plan mode (`PLAN_MODE_TOOLS`) now links like a planning skill (RED then GREEN); docs list every shared branch the code excludes; docs and docstrings say links cover the sessions a run reads, so the single-month scored window links only inside its month.
- **L7 (2026-12-14, review):** tribunal on 3a077d0: nit (a session spanning months got the link in every month) fixed: in a month a review must follow that month's first code write, and a linked plan counts only in the month of the first code write; nit (a branchless codex worker write first hid the branch) fixed: the branch is the first code write that names one. RED 3/18 on 3a077d0, GREEN on head. Important (branch name ignores the repository) needs a user decision.
- **L8 (2026-12-14, user):** tribunal important on 7f4414f (branch name ignores the repository); user chose "Add a time bound (Recommended)". Added `BRANCH_LINK_WINDOW` = 14 days (aq.py, registered calibration constant; v21 fingerprint 5c64ab879810f6e1 -> e3d11b03a38349bf, contract still unreleased). RED 2/22 then GREEN; suite OK. Same-name branches in two repos within 14 days still link (accepted).
- **L9 (2026-12-14, review):** RDD on 420c3de..9d6c593 (reliability, risk): approved and acknowledged, lineage review-10921c2209918e6f. Tribunal on 9d6c593: 0 important, 1 nit (a first write on a shared branch was skipped in favour of a later feature-branch write) fixed with a RED-then-GREEN test.
