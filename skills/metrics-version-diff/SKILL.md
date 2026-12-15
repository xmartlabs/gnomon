---
name: metrics-version-diff
description: "Trigger: score changed after upgrade, compare gnomon versions, AQ dropped between versions. Diff two gnomon versions on one corpus and explain each axis move."
license: MIT
metadata:
  author: "xmartlabs"
  version: "1.0"
---

## Activation Contract

Load when a developer's AQ or GStack moved after a gnomon upgrade, or before shipping a scoring change, to tell a measurement change from a practice gap. Run from a gnomon checkout of the newer version, on the developer's own machine. Not for auditing one published score (use `skills/miraudit`) or for proposing a recalibration (use `skills/metrics-research`).

## Hard Rules

- Score both versions on the same corpus and the same closed window (`--until` before today). Then every delta is measurement, never practice.
- Explain each moved axis by a documented change, or flag it. Never call a move "expected" without the note that predicts it.
- Read the formula in `gnomon/scoring/` before explaining a signal. Cite `file:line` only after opening it.
- Never give advice whose only effect is a higher number. Advice comes from the axis "How to improve" text and names a real habit.
- Never report a number the scripts did not produce in this run.
- Keep `--out` outside the repository. Only `version-diff-report.md` may leave the machine, apart from an approved issue (`references/publishing.md`); it ends with the full `diff.json`, so nothing else needs sharing. Both files hold contract IDs, the git commit each version installed from, the two version names (a local path becomes `local checkout`, URL credentials are dropped), the window, scores, axis and signal names with their numbers, and per-source AQ and session counts, never text from a session. Never quote a prompt, a project or a file name in the report. Everything else under `--out` holds gnomon's full local output, prompts and quotes included. A new field in `diff.json` must keep that promise.
- Never publish an issue or comment without the user's yes to its exact text.

## Decision Gates

| Axis move | Class | Action |
|---|---|---|
| A whats-new or scoring-reference note predicts the direction, and the signals that moved are the ones it names | Measurement change | Explain it with the note |
| No note covers it, the direction contradicts the note, or a signal moved that no note names | Suspect measurement | Hand off to `skills/miraudit` with the axis, both values and the moved signals |
| Head value is faithful, below target, and no documented axis limit can explain the shortfall | Practice gap | Quote the habit from the axis "How to improve" text |
| Head value is below target and the corpus holds sessions the axis cannot credit, by a limit its docs record | Practice gap or documented limit | Name the limit and the check that would decide it; give the habit only as a conditional |

An axis can carry two classes: the delta is a measurement change and the new level is a practice gap or documented limit. Check documented limits before giving practice advice. When the corpus can include sessions the axis cannot credit, name the limit and its documentation, and say which check would tell the limit from a practice gap; the report cannot split sessions by how they started, so never estimate that split. Give the habit only as a conditional, and never recommend more of a practice when interactive sessions already meet its target. See `references/classification.md`.

## Execution Steps

1. Pick the versions: base is what the developer had (for example `gnomon-cli==0.5.0`), head is the new one (a branch, tag, pin or path).
2. Run `python3 skills/metrics-version-diff/scripts/compare.py --base <base> --head <head> --since <date> --until <date> --out "$(mktemp -d)"`.
3. Read `<out>/diff.md`, then `diff.json` for exact signals. Start with the "By source" table: check that sessions moved only where a note explains it, and in which source.
4. Classify every moved axis with `references/classification.md`, largest `aq_impact` first.
5. For each practice gap or documented limit, read the axis `improve` text in `docs/data/metrics.json` and its formula. Name the documented limit and the check that would decide between them.
6. Write the report to `<out>/version-diff-report.md` with `assets/report-template.md`, ending with the full `diff.json`.
7. If any axis is a suspect measurement, offer the audit and an issue draft as `references/publishing.md` describes.

## Output Contract

Write the full report in the user's language to `<out>/version-diff-report.md`: headline (AQ and tier, base to head, contract IDs and commits), one row per moved axis with class, AQ impact, the moved signals and the note or audit handoff that explains it, practice gaps or documented limits with one concrete habit only where applicable, the miraudit handoffs, then `diff.json`. In chat, return at most five lines, plus the offer line from step 7: AQ and tier base to head, the change that moved it most, the top practice gap (a documented limit says so and gives no habit), the number of axes left for an audit, and the absolute path of the report with the line "Share this file; nothing else from that folder."

## References

- `references/classification.md` — what each contract change moves, and the signals to check.
- `references/publishing.md` — offering an audit and an issue for a suspect axis.
- `assets/report-template.md` — report layout.
- `docs/metrics/whats-new.md` — changes per contract, in plain words.
- `docs/metrics/scoring-reference.md` — contract versions, replay rules, signal notes.
- `docs/data/metrics.json` — axis targets and "How to improve" text.
- `skills/miraudit/SKILL.md` — audit for a suspect axis.
