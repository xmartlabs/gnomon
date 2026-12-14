Count shell browser checks behind container and shell wrappers (#177; contract 21, unreleased, no bump).
Branch `dhaka/browser-check-wrappers` off main 6bfc5ae. Delivery: one PR. Runner: `BROWSER=true python3 -m unittest discover -s tests`.

## Specs

- S1. A shell browser check counts behind a container exec, from #177: "Also match the call after a `docker exec [-w <dir>] <container>` prefix and inside `sh -c`." Forms: `docker exec`, `docker container exec`, `podman exec`, `docker compose exec`, `docker-compose exec` (flags and their values skipped, then the container or service), `kubectl exec ... -- <cmd>`.
- S2. Also behind the wrappers shell tests already peel: `timeout`, `nohup`, `exec`, `stdbuf`, `watch`, `rtk`/`rtk proxy`, shell keywords, launchers; a script given to a shell (`bash -lc "..."`, `sh -c '...'`, `bash <<EOF` fed to a shell).
- S3. Still not a check (#177): "Do not count `open`, `click`, `fill`, `press` or `which agent-browser`", also behind a wrapper; a mention in text inside the container (`docker exec c echo agent-browser screenshot`) does not count.
- S4. Docs: whats-new v21 Verification paragraph, scoring-reference, metrics.json (both copies).
- Out of scope: static checks behind wrappers (left as #159 follow-up).

## Tasks

- T1 S1-S3 inline: wrapper peeling for `bash_inspects_result`. status: done, commit 548b7bc (RED: docker exec form False; GREEN 31 tests; suite OK)
- T2 S4 inline: docs. status: done

## Log

- L1 (2026-12-14) Nico (#177): 36 of 119 untested change sessions verify with agent-browser through Bash, "casi siempre adentro de docker exec". #175 counts agent-browser but not behind docker exec (tribunal nit N1 on #175, wontfixed then). User: "Listo, las atacas con ODD".
- L2 (2026-12-14) Differential of bash_inspects_result main vs branch over 101,614 local Bash commands (60 days): 1 difference, a `bash -c` agent-browser script now counted; no regressions. Added a fast path (no inspect tool named -> False) for #176.
- L3 (2026-12-14) RDD fixes: global flags before exec, compose flag test, docs aligned. PR #179.
- L4 (2026-12-14) Tribunal on 7faf3aa: 2 nits. Fixed N1: a text command (`echo bash -c "agent-browser screenshot"`) no longer counts its quoted script; RED test `test_a_shell_script_quoted_by_a_text_command_does_not`, suite OK. N2 (partial global flag list) kept: the list is hand-kept like the exec flags.
