Objective: find why `gnomon --local` is much slower on main than on 0.5.0 and remove the avoidable cost without changing any score (#176).
Branch: profile-176-local-scoring-slowdown. Delivery: ask-on-risk. Runner: `BROWSER=true python3 -m unittest discover -s tests`.

## Specs

- S1. Time both versions one after the other (not in parallel) on the same window, after warming each uv environment once, and report "the files and events each version read, not only wall time" (#176).
- S2. Profile main with `python -m cProfile -o run.prof` around `skills/metrics-version-diff/scripts/measure.py` on one window and name which of the issue's suspects dominates: shell command parsing (`_command_segments`, `bash_runs_tests`), per-message usage accounting (#171), typed review spans, branch-linked reviews and plans (`Accumulator._branch_links`), Design AQ (#99), worker linking through wrapper and parent-written scripts.
- S3. User (2026-12-14): "Medi tiempos tambien, asi haces un analisis. Tambien quiero que tires un agente a buscar posibles mejoras". One read-only agent searches the code for improvements; its findings are verified before use.
- S4. Fix the dominant avoidable costs. Scores and payload stay identical: same `measure.json` (and `stats.json`) before and after on the same window.

## Tasks

- T1 [S1, S2] inline: time v0.5.0 vs base (6bfc5ae) vs patched on 2026-11-01..07, sequentially, counting iter_events files and events; then cProfile base and patched. Status: done (L8-L10).
- T2 [S3] delegated (Opus, read-only): code search for performance improvements. Status: done (L5).
- T3 [S4] inline: fixes for the verified hot spots, with tests (tests/test_shell_parse_reuse.py, tests/test_codex_code_mode_parse.py). Status: in progress. T3a memoize shell parsing (RED 2/3 -> GREEN, suite 2310 OK). T3b skip the Claude re-read in the codex_exec link pre-scan when no codex_exec rollout is in range (RED on base, GREEN). T3c `_scan_codex` reads a rollout once, not twice (RED on base, GREEN). T3d Codex code-mode parsing: `_js_code_mask`, `_js_literal` string scans, `_js_template_text` and `_codex_call_is_unconditional` move from character loops to compiled regexes; equivalence pinned by fuzz tests against the replaced loops (no RED: behavior-preserving refactor). Suite 2314 OK.
- T4 [S4] inline: before/after differential on the real corpus (identical measure.json, wall time). Status: done (L13-L14). Commits 0f37d21 (shell parse + link reads), 5928ccf (Codex code-mode regexes).

## Log

- L1 (2026-12-14) user: "centrate en esta issue https://github.com/xmartlabs/gnomon/issues/176", then "usemos odd".
- L2 (2026-12-14) user: "Medi tiempos tambien, asi haces un analisis. Tambien quiero que tires un agente a buscar posibles mejoras".
- L3 (2026-12-14) user: "El que busque mejoras capaz que es opus no? El luna capaz que no las encuentra". Luna run cancelled; T2 runs on a native Opus agent.
- L4 corpus on this machine: ~/.claude/projects 6.1G, ~/.codex/sessions 1.8G.
- L5 Opus agent (synthetic, Bash-heavy stream): observe costs 218 us/event across the 9-accumulator fan-out on HEAD vs 54 on v0.5.0. Ranked: (1) each Bash command tokenized 6-7 times per accumulator (`classify_bash_tool`, `_fact_plan_skill`/`_shell_skill_reads`, `_is_review_call`, `bash_runs_tests` x2, `bash_inspects_result`, `bash_runs_static_check`); memoizing cuts 218 -> 88 us/event. (2) every event is fully observed by 2-3 accumulators (corpus, source, self-heal, trend month); `parse_ts` runs ~9 times per event. (3) the codex_exec link pre-scan re-parses every Claude file in the 6-7 month horizon (~10 ms/MB). (4) `derive_session_ordered_facts` runs twice per aggregate site. (5) quadratic exec-wrapper pairing in sources/codex.py, negligible today. Design AQ and per-message usage are ~1% or invisible. `_branch_links` cache holds.
- L6 first timing attempt discarded: `ps | grep` through rtk hid live runs, so four runs overlapped. Re-run sequentially from a clean state.
- L7 v0.5.0, 2026-11-01..07, alone: 128 s wall, 92 s user, 806 MB max RSS, 5,241 files found (claude 4,785, codex 319).
- L8 base 6bfc5ae alone, same week: 808 s wall, 607 s user, 161 s sys, 1.55 GB max RSS, 9,840 files found (codex 4,910). iter_events: v0.5.0 10,025 calls / 3.10M events; main 18,416 calls / 4.13M events. In the 6-month horizon 4,124 Codex rollouts are `.jsonl.zst` (1.5 GB compressed), unread by 0.5.0 (#138/#139).
- L9 base cProfile (1,409 s under the profiler): shlex `read_token` 386 s self (81M calls); `_source_session_ids` preflight 194 s (a full extra parse of every file); `_codex_events` 358 s across passes, of which `_codex_exec_tools` 219 s (`_js_code_mask` 68 s self, `_js_literal` ~33 s self); `build_codex_exec_link_index` 148 s; 17,898 subprocess forks (13.6k zstd decoders, 4.2k git) 99 s; git churn 80 s. Design AQ 9 s, per-message usage not visible: neither of those suspects dominates.
- L10 after T3a: 808 s -> 560 s wall, 607 -> 378 s user, measure.json identical. stats.json differs only in live git churn and timing (transcripts and repos moved between runs).
- L11 2026-12-14 machine load 27-73 from other apps during T3d; wall times from then are not comparable. Codex-only parse of 4,453 rollouts: 447M -> 204M function calls.
- L12 posix_spawn instead of fork for zstd/git saves ~0.9 ms per spawn at 1.5 GB RSS (~16 s/run): not taken.
- L13 final differential, same week, under machine load (load 4-26): base 1,583 s wall / 1,143 s user / 299 s sys; patched 1,100 s / 744 s / 253 s. measure.json identical. stats.json differs only in live git churn, files added today, and 2026-09 trend figures.
- L14 base2 parsed 3,928 Codex rollouts where base, patched and patched2 parsed 4,124-4,129, with no decode warning. Pre-existing and intermittent: `_codex_events` swallows any exception from `open_text` (`except Exception: return`), so a zstd decoder that fails to spawn under load drops the file silently. Separate follow-up, not part of this change.
- L15 RDD lineage review-f3fab0be7730b663 (resilience, reliability) approved and acknowledged on 5928ccf. Advisories R3-001/R4-001 (eager shell parse vs lazy on an unclosed quote) and R3-002 (empty index without a codex_exec rollout): base and patched give identical answers on those inputs (the parser catches the lexer error itself); pinned by a regression test that passes on both.
- L16 remaining, not done: the low-volume preflight `_source_session_ids` re-parses every file (~190 s of 1,409 s profiled); avoiding it needs the source admission restructured. Codex adapter still parses each rollout twice per run (preflight + main pass).
- L17 PR #183 opened (label review:tribunal) after rebasing onto 880c97b (conflict in taxonomy.py with #179's container-exec browser checks: kept both, cache decorator on the new bash_inspects_result). RDD lineage review-97499473f05de9e1 approved and acknowledged; advisory R3-001 (process-global caches make the parse-count test order dependent) fixed by clearing every cache in setUp.
