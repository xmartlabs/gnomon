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

## Population evidence for a target

Simulation shows what a change does to one corpus. Before moving a target, also check where people sit against it. Collect the uploaded `summary.json` payloads the dashboard stores (no transcripts) into one directory, one per person (the latest upload of each, so nobody counts twice), and run:

```bash
python3 skills/metrics-research/scripts/calibration_kit.py <payload-dir>
```

It replays each payload with `gnomon.scoring.replay` and prints three tables:

- **Population vs target**: p25, p50 and p75 of the signal each target is compared with, and how many people already clear it. The signals are the published values, rounded like the profile shows them, so someone just under a target can count as clearing it. Use it to set a target from real mass (for example the p40-50 the comment on `CONTEXT_INTELLIGENCE_TARGET` asks for) and to spot targets that everyone clears, which measure nothing.
- **Sensitivity**: each target's share of the AQ variance when all targets move between x0.5 and x2 at once. Calibrate first the targets that move scores. A control row that moves nothing shows what no effect looks like, and a target only counts in a person's top 3 when its share clears the noise threshold the script prints. The threshold covers all targets at once: a person whose targets have no effect has any of them above it in only 5% of cases (a per-target 95% cut would let one through for most people, since about 18 targets are tested). Every registered calibration constant is either moved or listed in `NOT_MOVED` with the reason, and a test keeps it that way.
- **Sampling noise**: each person's 95% AQ range from resampling their change sessions (tested and static-only sessions together, since both feed Verification). Two months of the same practice differ by less than about 0.7 times its width in 95% of cases, so a smaller move is not evidence of a change in practice. A payload with no session shares to resample gets no range and stays out of the median.

How to read them, with example rows:

| target | value | signal | n | p25 | p50 | p75 | at or past target |
|---|---|---|---|---|---|---|---|
| ORCHESTRATION_FREQUENCY_TARGET | 0.78 | Orchestration / frequency | 5 | 0.49 | 0.562 | 0.75 | 1/5 |
| CONTEXT_INTELLIGENCE_TARGET | 0.6 | Context Intelligence / coverage | 5 | 0.99 | 0.99 | 0.99 | 5/5 |

Half the people delegate in 56% of their orchestratable sessions and one in five reaches 78%, so the target sits above most of them. Everyone clears 60% Context Intelligence, so that target separates no one.

| target | mean share of AQ variance | in a person's top 3, above noise |
|---|---|---|
| OFFLOAD_SHARE_TARGET | 26.8% | 5/5 |
| PLANNING_PRACTICE_TARGET | 2.3% | 0/5 |

At 600 draws a target with no effect shows about 1.2% on average, and with 18 targets the threshold is about 3.6%; the control row shows the first number on real payloads.

The offload target moves everyone's AQ most, so it is the first to calibrate; the planning target sits under the noise threshold for these people, so it is not distinguishable from no effect.

| payload | AQ | 95% range |
|---|---|---|
| alice.json | 85.0 | 84.1 to 85.3 |

This 85.0 could have come out anywhere from 84.1 to 85.3 with the same practice. Two months of the same practice differ by less than about 0.7 times that width (0.85 points here) in 95% of cases, so a move from 85 to 85.5 next month is not evidence of a change. A move to 86 clears that bound, but the range is a floor (only the session shares are resampled), so it is not proof of a change either.

Payloads that `replay` refuses are counted and skipped. Multi-source payloads replay as approximate: their per-person AQ is not exact, and replay returns no per-axis signals for them, so they count in tables 2 and 3 but not in table 1. The first line of the output says how many. The tables say where people are, not where they should be: the target is still the user's decision (class B).

## Acceptance for class A fixes

Before committing a fix, measure it on a real month: count the affected records with the base code and with the fix, in-process, using a probe that patches nothing but the measurement. Report both counts. A fix with green synthetic tests and no real-data movement is not accepted.

## Questions a payload cannot answer

A `summary.json` holds per-session counts, not the sessions behind them. The review link check needs the transcripts themselves, so it can only run on each person's machine: of the change sessions with no review, how many had their pull request reviewed later in another session. Review credit is per session today.

Ask people to run, from a gnomon checkout, and send back the JSON it writes:

```bash
python3 skills/metrics-research/scripts/field_probe.py --since=2026-11-01 --until=2026-11-30
```

It reads only Claude Code transcripts, writes counts under fixed keys and refuses to write the file if any text got in. Add the counts across people before reading them: one person's month says little.

## Versioning

Any scoring change bumps the contract. Follow `CONTRIBUTING.md` and update `docs/metrics/scoring-reference.md`, `docs/data/metrics.json` and `docs/metrics/whats-new.md`.
