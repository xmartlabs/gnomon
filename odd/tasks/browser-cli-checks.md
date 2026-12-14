Count browser and simulator checks run from the shell in Verification (contract 21, unreleased, no bump).
Branch `dhaka/browser-cli-checks` off main ab77b66. Delivery: one PR. Runner: `BROWSER=true python3 -m unittest discover -s tests`.

## Specs

- S1. A shell command that reads a browser or simulator back after the first code write covers the change session, like the MCP browser check: "lo del clis? Eso no habria que arreglarlo antes de salir?". Forms: `agent-browser` screenshot, snapshot, eval, console, errors, get, is (after `--session`/`--session-name` and other global flags); `xcrun simctl io <device> screenshot`; `adb exec-out|shell screencap`; `playwright screenshot`. Through launchers (`npx`, `pnpm exec`, ...) like the static check.
- S2. Not a check: navigating or acting (`open`, `click`, `wait`, `set`, `reload`), `console --clear`/`errors --clear`, `agent-browser skills ...`, `--help`/`--version`, or a mention in text (echo, grep, heredoc).
- S3. Same result rule as other browser checks: an errored command does not count.
- S4. Docs: whats-new v21 Verification paragraph, craft/verification.md, scoring-reference, metrics.json (docs and dashboard copies identical).

## Tasks

- T1 S1-S3 inline: `bash_inspects_result` in taxonomy, `browser_check` fact accepts it. status: done, commit 790a3b1 (RED: ImportError; GREEN 28 tests; suite 2306 OK)
- T2 S4 inline: docs. status: done, commit f8d0d29 (craft/verification.md does not list evidence kinds; left unchanged)

## Log

- L1 (2026-12-14) Triage of Nico's 0.5.0 -> main report: browser_checked 2 vs ~30 in his probe. Only MCP browser tools count; shell CLIs never do. Local 60 days: 7 of 218 change sessions use them, 2 would gain coverage. User: "Lo de la lentitud podemos ponerlo en el isu pero lo del clis? Eso no habria que arreglarlo antes de salir?" then "Si" to fix it with ODD before the release.
- L2 Real forms seen locally (90 days): `agent-browser --session X <verb>`, `--session-name X`, `screenshot --full`, `snapshot -i`, `console --clear`, `skills get core`, `get url`.
- L3 (2026-12-14) T1/T2 done. Static-check launcher peeling factored into `_segment_runs` and reused. RDD assess ab77b66..f8d0d29: high (process_boundary, shell parsing), review due.
- L4 (2026-12-14) RDD ab77b66..9c198f2 (readability, reliability) approved and acknowledged; 5 advisory findings. Fixed in ff51690, RED first: a Bash browser check needs an explicit success like a shell test (MCP keeps None as success); pinned `--flag=value`, boolean and unlisted value flags; comments on the hand-kept flag list and xcrun layout; docs name the same adb forms and `--clear`. Suite OK.
- L5 (2026-12-14) RDD 9c198f2..ff51690 (reliability) approved and acknowledged. Advisory R3-001 (non-"Bash" shell names with None) does not apply: the shell fact is built only for `name == "Bash"`, and non-Claude results without a flag are never None.
