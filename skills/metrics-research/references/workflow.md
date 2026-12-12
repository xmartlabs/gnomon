# metrics-research workflow detail

Run everything from the root of a gnomon checkout. `$REPO` is that root and `$SCRATCH` a directory outside it (`SCRATCH=$(mktemp -d)`).

## Vendor research

Launch one researcher per vendor at the same time, each with `assets/vendor-researcher-prompt.md` filled in. Give the vendor that the user's corpus uses most a deeper pass. Keep every returned quote with its URL and date. Reject a claim that has no source, and mark it as a gap.

## Formula map

For each pillar and axis, record: the formula (`gnomon/scoring/aq.py`, `gnomon/scoring/gstack.py`), the counters it reads (`gnomon/cli/accumulator.py`), the classification it relies on (`gnomon/taxonomy.py`), and which sources can measure it (`docs/data/metrics.json`). Then list every vendor claim that touches one of those counters. Save it as `.context/metrics-proposal-draft.md` before any blind agent runs.

## Blind agents

A blind agent is a fresh subagent with no access to this conversation. Give it only what each brief lists, and never your class, rationale or expected deltas. Agent 2 is an auditor, so it gets the spec it audits but not your results.

| Agent | Input | Returns |
|---|---|---|
| 1, proposal | code paths from the formula map, the source URLs | its own list of metrics a model or harness habit now drives, with formula and evidence |
| 2, simulation audit | the written simulation spec, the patched worktree path, one month's `stats.json` | whether the simulation matches the spec, plus an independent recomputation of that month |
| 3, classification | each planned change as a code diff with no rationale, the code, local paths to transcript samples | class A, B or C with evidence, and whether it needs a contract bump |

Transcript samples stay on the machine in `$SCRATCH`: pass paths, never paste personal data into a shared place.

Diff agent 1 against the draft. Where they disagree, keep both views in `.context/metrics-proposal-v1.md` and say which evidence decides.

## Drift per month

Run gnomon once per calendar month:

```bash
python3 -c "import sys; sys.path.insert(0, '$REPO'); from gnomon.cli.gnomon_cli import main; sys.argv = ['gnomon', '--local', '--since=2026-11-01', '--until=2026-11-30', '--no-open', '--quiet', '--include-low-volume', '--output-dir=$SCRATCH/2026-11']; main()"
```

`--include-low-volume` keeps sources with fewer than 10 sessions in the month, which gnomon drops by default; record each source's session count next to its numbers so a small month is read as small. `--quiet` skips the retention offer.

Read per month:

- the overall AQ: `gnomon.scoring.aq.compute_aq(json.load(open('stats.json')))`;
- AQ per source: `summary.json` → `profiles_by_source.by_source.<source>.aq.aq_0_100` (the `aq` object also holds the pillars and axes);
- volume, models and tokens per month: `summary.json` → `progression_monthly`.

Split Codex rollouts by `session_meta.payload.originator` (`codex_exec` is a non-interactive run; anything else is interactive, such as `codex_cli_rs`, `codex_vscode` or `Codex Desktop`) before reading any Codex trend. gnomon does not output it; count it for the month directly:

```bash
python3 -c "import json, glob, os, collections; c = collections.Counter(json.loads(open(f, errors='replace').readline()).get('payload', {}).get('originator') for f in glob.glob(os.path.expanduser('~/.codex/sessions/2026/11/*/*.jsonl'))); print(c.most_common())"
```

For signals per originator, filter the same files by originator and count the records the signal reads. A metric that moves with the model mix and not with the developer's sessions is a class B suspect.

## Simulation

Apply each proposal in a `git worktree` of the checkout under `$SCRATCH`, with exact-match replacements that assert the old text exists once. A whole worktree keeps `gstack.py` importing the patched `aq.py`; copied single modules would not. Score every month's `stats.json` with `compute_aq` and `gnomon.scoring.gstack.compute_scores` from the base checkout and from the worktree, and tabulate the AQ, pillar, axis and GStack deltas. Write the spec of each patch before running it; blind agent 2 audits against that spec.

That gives corpus-level deltas only. For deltas per source, rerun the month command from the worktree and compare `profiles_by_source` with the unpatched run. Originator is not a scoring partition, so report it as drift evidence (session and signal counts per originator), not as a simulated delta.

## Acceptance for class A fixes

Before committing a fix, measure it on a real month: count the affected records with the base code and with the fix, in-process, using a probe that patches nothing but the measurement. Report both counts. A fix with green synthetic tests and no real-data movement is not accepted.

## Questions a payload cannot answer

A `summary.json` holds per-session counts, not the sessions behind them. Two checks need the transcripts themselves, so they can only run on each person's machine:

- **test detection**: of the change sessions credited with a test, how many never ran a test runner. Their credit comes from a match elsewhere in a command, such as a commit message or a grep that names `pytest`.
- **review link**: of the change sessions with no review, how many had their pull request reviewed later in another session. Review credit is per session today.

Ask people to run, from a gnomon checkout, and send back the JSON it writes:

```bash
python3 skills/metrics-research/scripts/field_probe.py --since=2026-11-01 --until=2026-11-30
```

It reads only Claude Code transcripts, writes counts under fixed keys and refuses to write the file if any text got in. Add the counts across people before reading them: one person's month says little about either check.

## Versioning

Any scoring change bumps the contract. Follow `CONTRIBUTING.md` and update `docs/metrics/scoring-reference.md`, `docs/data/metrics.json` and `docs/metrics/whats-new.md`.
