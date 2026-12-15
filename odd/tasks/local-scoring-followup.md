Objective: cut more of the `gnomon --local` slowdown left after #183 (#176) without changing the scored result.
Branches: perf/176-git-churn-cache (T1) and perf/176-codex-compositor-reuse (T2), both from main 75de5ce; each unit ships as its own PR. Strategy: ask-on-risk.
Test runner: `uv run --frozen python -m unittest discover -s tests`; benchmark: skills/metrics-version-diff/scripts/measure.py on 2026-11-01..07.

## Specs

- S1 Git churn: `gnomon/analysis/churn.py` stops repeating repository discovery (`rev-parse --show-toplevel`, `rev-list --max-parents=0 HEAD`, `config remote.origin.url`, `config user.email`) and identical `git log` queries within one run. Profile of bc37499: 22 `git_churn` calls cost 91.9 s and launch 4,237 git processes. The churn numbers, repository dedupe (first-seen clone per identity), ordering, author filtering and failure behavior stay the same. A later run sees fresh repository state.
- S2 Codex compositor: `_codex_exec_tools` parses each compositor script once per rollout instead of at each of its call sites in `gnomon/sources/codex.py` (411, 523, 714, 845). Profile: 68.8 s across 801,784 calls. Recovered tools, event order and fallback for unsupported scripts stay the same; callers never share a mutable result.
- S3 Equivalence: for each unit, measure.json from the benchmark week is byte-identical before and after (same corpus, same machine state).

## Tasks

- T1 S1, S3: git churn cache. Route: delegated (Luna max, parallel with T2, disjoint surface). Status: done; RED query-count assertion, GREEN churn tests + full suite; 530 -> 462 s.
- T2 S2, S3: Codex compositor parse reuse. Route: delegated (Luna max, parallel with T1, disjoint surface). Status: done; RED 13 parses for 3 scripts, GREEN focused Codex tests + full suite; 530 -> 488 s.

## Log

- L1 (2026-12-14) user: "Ok como segumos? hay algo que pdoemos hacer para arreglarlo? Que optimizacion se te ocurre? O ya lo damos por bueno?" then "Si pero tenes que usar sol en vez de opus y luna max en vez de sonnet o haiku tomando /lunax", "usa el 6.1 sol", and for items 1 and 2 of the Sol ranking: "Si, usa odd delegando todo en sol y luna. Se pueden hacer en paralelo? Porque puedo abrir otra session en paralelo si no tocan cosas iguales".
- L2 measurements (same week, sequential): 0.5.0 134 s, main before #183 772 s, after #183 531 s; without Codex 130 / 298 / 177 s. Posted on #183.
- L3 cProfile of bc37499: 738 s, 1.92 GB max RSS. Sol 6.1 ranked: git discovery cache (est. 40-65 s), compositor parse reuse (25-40 s), admission-only preflight (70-110 s, medium risk: Codex subagent IDs are subtracted after all files), in-process zstd (60-90 s, needs Python 3.14 or a new dependency; pyproject has `dependencies = []`), shared per-event facts (18-30 s), fun_words once per prompt (8-16 s). Estimates overlap. Parent verified the four `_codex_exec_tools` call sites, churn rediscovery per call, and the preflight running even with --include-low-volume.
- L4 Routing: T1 and T2 run as parallel Luna max writers in this tree with disjoint edit surfaces; parent owns git, commits each unit on its own branch from main.
- L5 Writers: T1 found a cwd listed twice repeats discovery even inside one git_churn call; cache is a ContextVar scoped by `git_churn_run()` around `local.main`, so threads started elsewhere and later runs query git fresh. A git failure is cached for the rest of the run (before, a later call retried). T2 found event emission mutates Agent tool inputs, so the rollout-local cache returns a deep copy per access. Inside the Codex sandbox 16 progress-server/GPG tests cannot run; the parent ran the full suite outside it: OK (expected failures=2).
- L6 Benchmark on bc37499, same week, sequential, load < 7 at each start: base 530.4 s wall / 348.9 user / 165.2 sys; T1 462.4 / 325.3 / 125.7; T2 487.8 / 311.7 / 163.8. measure.json byte-identical for both; summary.json differs only in /timing.
- L7 (2026-12-15) user: "Revisa lo que esta en main, entiendo que fede trabajo sobre puntos, quiero entender si ya hizo esto que estabamos haciendo" and "Ok dale, y revisa el pr abierto, no sea cosa que traiga otras cosa". Main gained #187 (git log bounded by whole days), #188 (link index skips Claude files that cannot hold a parent), #189 (own shell lexer instead of shlex); none does T1 or T2. Open #190 (preflight reads only window-touched non-Codex files) is one commit, local.py + its test, no overlap with T1/T2. Rebased onto 75de5ce: churn.py conflict with #187 resolved by keeping the day bounds and caching through _git_for_run; test_churn_cache expectations updated to the bounded args.
