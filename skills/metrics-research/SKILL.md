---
name: metrics-research
description: "Trigger: new model release, harness change, metric drift, recalibrate AQ. Research vendor trends and propose evidence-backed gnomon metric changes."
license: MIT
metadata:
  author: "xmartlabs"
  version: "1.0"
---

## Activation Contract

Load when a new model, agent harness or tool default may have changed what gnomon measures: a vendor release, an AQ that moved without a change in practice, or a request to recalibrate AQ or GStack. Run from a gnomon checkout. Not for auditing one published score (use `skills/miraudit`) or for advice on raising a score.

## Hard Rules

- Never propose a change because of the score it produces. Justify every change by what the metric measures in real transcripts.
- Never give score-raising advice. Report what moved and why.
- Quote vendor claims verbatim with URL and date. Label each one STATED or INFERENCE. Verify claims the user remembers before using them.
- Read the formula in `gnomon/scoring/` and `gnomon/cli/accumulator.py` before mapping a claim to it. Cite `file:line` only after opening it.
- Write your own proposal to a file before any blind agent runs.
- Give blind agents only the inputs their brief lists, never your conclusions (class, rationale, expected deltas).
- Split every corpus measurement by source and by originator before interpreting it.
- Measure each attribution or extraction fix on real transcripts (counts only) before acceptance. Build fixtures from real record shapes and real event order.
- Keep scratch runs outside the repo. Never commit personal corpus data.
- The user decides every design change (class B). Ask one decision at a time.

## Decision Gates

| Finding | Class | Action |
|---|---|---|
| gnomon misreads what happened (parse, attribution, classification) | A | Fix with a real-data acceptance number; contract bump with zero calibration delta |
| A model or harness habit is scored as developer practice | B | Propose alternatives with simulated deltas; user decides |
| Behaviour the metric is meant to reward | C | Leave it; document why |

## Execution Steps

1. Collect triggers: the user's URLs, else the latest Anthropic, OpenAI and Google developer posts and prompting guides.
2. Fan out one researcher per vendor in parallel with `assets/vendor-researcher-prompt.md`.
3. Map every AQ and GStack axis to its formula and the signals it reads. Write `.context/metrics-proposal-draft.md`.
4. Run blind agent 1 (proposal from code and sources only). Reconcile into `.context/metrics-proposal-v1.md`, keeping both views where they differ.
5. Measure drift per calendar month on the user's corpus, split by source and originator. See `references/workflow.md`.
6. Simulate each B proposal in a patched worktree of the checkout. Run blind agent 2 to audit the simulation and recompute one month independently.
7. Run blind agent 3 to classify every planned change as A, B or C with transcript evidence and versioning impact.
8. Present the result and wait for the user's decision on each B item.

## Output Contract

Write `.context/metrics-proposal-v<N>.md` using `assets/proposal-template.md`: a ranked change list, each with class, the claim and its quoted source, the affected formula (`file:line`), the per-month drift evidence, the simulated AQ delta per month, the blind verdicts and the contract impact. In chat, return the ranked list and the first decision the user must make.

## References

- `references/workflow.md` — commands, the drift run, the simulation method and the blind-agent briefs.
- `references/lessons.md` — failure modes seen in earlier research rounds.
- `scripts/field_probe.py`: run by each person on their own machine, it counts the unreviewed change sessions whose pull request was reviewed later, in another session. A payload cannot answer that.
- `assets/vendor-researcher-prompt.md` — the per-vendor research brief.
- `assets/proposal-template.md` — the proposal file layout.
- `docs/metrics/scoring-reference.md` — contract versions and replay rules.
- `CONTRIBUTING.md` — contract bump procedure.
- `scripts/cheap_gain_search.py`: before a scoring release, searches an invented month for low-effort calls that raise the AQ, to find gameable rules. Its output is an audit of the formula and is never passed on as score-raising advice. `tests/test_aq_properties.py` holds the properties that month must keep.
