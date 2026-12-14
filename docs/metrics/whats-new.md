<span class="gn-label">Metrics</span>

# What changed in scoring

<p class="gn-thesis">Newer models changed what a session looks like in the logs, and some metrics started scoring the model's habits instead of the developer's. Two score contracts fix that. Version 20 corrects what gets counted. Version 21 changes what gets scored.</p>

Scores from gnomon 0.5.0 carry contract `19:19:19`. This page describes contract `21:21:21`, and the two do not compare. Run gnomon again to get a score you can put next to your teammates'. The [scoring reference](scoring-reference.md) has the technical detail of every version.

## Version 21: score what the developer decides

### Reviews count per change session

Verification used to score review skills per tool call against a fixed rate. Newer models make many more tool calls per session, so the same review habit scored lower each time the models got busier.

Verification now asks a per-session question, the same way it already did for tests: of the sessions that changed code, how many had a review after their first code write? A review is a review skill, whether the agent calls it or you type it as a slash command such as `/code-review`, a review subagent, or a review lifecycle command such as `gentle-ai review`, `codex review`, `gh pr review` or `tribunal-engine run`. A review that leads to fixes still counts: what matters is that it came after code was written. Review skill names also changed: a plural `-reviews` name such as `responding-to-pr-reviews` now counts, and `ready-for-review`, which only lists PRs, no longer does. A review from another Claude Code session on the same git branch also counts when it comes after the change session's first code write and within two weeks of it, such as a scheduled reviewer that checks out your PR's branch. An Orca worker's change session also counts as tested or reviewed when the coordinator that dispatched it runs a passing test or browser check, or a review, after the worker's first code write. Sessions on a shared branch (`main`, `master`, `develop`, `development`, `dev`, `trunk`, `staging`, `uat`, `production`, `prod`, `next`, or a `release/` or `release-` branch) are never linked this way, and other tools record no branch, so for them only a review inside the session counts. Test runs also count when a monorepo filter or a flag comes first, such as `pnpm --filter web test`, `npm --prefix web test` or `cargo +nightly test`, and through `cargo insta test`, `cargo llvm-cov`, `cargo hack test` and `just test`. An e2e run counts as a test run: a `pnpm e2e` script (or npm, yarn, bun), `cypress run`, `detox test` and `maestro test`; setup scripts such as `pnpm e2e:stack up` do not. A runner only named in a command's text no longer counts: a commit message, an `echo`, a `grep` or a heredoc body that mentions `pytest` or `jest`, and a runner asked only for its version or help (`jest --version`). A runner behind a wrapper such as `bash -c "uv run pytest"` now counts. A browser or simulator check after the first code write also covers the session, when a Chrome, Playwright or mobile simulator tool reads the result back (a screenshot, a page snapshot, the console or network log) without an error; navigating or clicking alone does not. The same check run from the shell counts too when it succeeds: `agent-browser screenshot`, `snapshot`, `eval`, `console`, `errors`, `get` or `is` (not `console --clear`), `xcrun simctl io <device> screenshot`, `adb exec-out screencap` or `adb shell screencap`, and `playwright screenshot`, also inside a container (`docker exec`, `docker compose exec`, `podman exec`, `kubectl exec`) or a script handed to a shell (`bash -c`, a heredoc, a `$(...)` substitution). A typecheck or lint that passes after the first code write counts half a session when nothing else verified it, because it shows the code compiles, not that it behaves. Verification is half test coverage and half review coverage. See [Verification](craft/verification.md).

### Grounding is reported but no longer scored

Grounding compared exploring and planning, thinking included, with editing. A model that thinks more, or reads code through the shell, moved that ratio while the developer did nothing different.

The ratio is still reported, with and without thinking, but it no longer counts toward the AQ. Craft is now Verification, Context intelligence and Compounding. [Context intelligence](craft/context-intelligence.md) already scores the developer's part of grounding: reading the code before writing it, session by session.

### Planning counts only where there is something to plan

Planning practice used to divide by every session, so a quick question or a lookup without a plan counted against you.

Now only sessions that change code count. A session is planned when its root conversation used plan mode, a planning skill or a planning subagent, or when it wrote a task document under `odd/tasks/` before the first code write. Grooming skills such as `epic-groom` and `ticket-groom` now count as planning skills. Planning done in another Claude Code session on the same git branch (plan mode, a planning skill or subagent, or an `odd/tasks/` document) also counts for the session that builds, when it came in the two weeks before that session's first code write, such as a spec you write before starting a fresh session to build it. Planning on a shared branch (`main`, `master`, `develop`, `development`, `dev`, `trunk`, `staging`, `uat`, `production`, `prod`, `next`, or a `release/` or `release-` branch), or in a tool that records no branch, does not link, so a developer who plans that way can still see this axis go down. An Orca worker is linked another way: when the coordinator session planned before it dispatched the worker with `orca orchestration worker-start`, the worker's session counts as planned. gnomon links the two by the dispatch id that the `worker-start` result returns and the worker's first prompt repeats. A plan the coordinator makes after the dispatch does not count for the worker; the tests and reviews it runs on the worker's change count in Verification. Planning that happens inside a delegated session, such as a worker reading a planning skill on its own, does not count, because the developer did not ask for it. The target stays at 30%. Claude Code, Codex, OpenCode and Cursor can tell a root session from a delegated one. gnomon reports sessions from other tools as unmeasured, never as unplanned. See [Discipline](breadth/discipline.md).

### Workers are not developer sessions

An agent can run `codex exec` from a shell command, directly or through a script it wrote. That Codex session is the agent's worker. Its work counts toward the session that launched it, and it does not add a session or a developer prompt of its own.

When no launching session can be found, a `codex exec` session with a single prompt is still treated as a worker. It leaves the session counts, and its tool activity still counts toward volume. A single-prompt `codex exec` that you run by hand is treated the same way.

A subagent that Codex starts on its own (a spawned agent thread, or a guardian session) is treated the same way. Its tool calls and skills still count, as a Claude Code subagent's do, but it adds no session, which is how Claude Code subagents were already counted. It does not count as a planned, grounded or writing session either, and its length stays out of the average and median session minutes. Its code writes, test runs, reviews and `odd/tasks/*.md` plan documents belong to the session that spawned it (for an agent spawned by another agent or by a `codex exec` worker, the developer session that chain starts from), so a change it makes is its parent's change session for Verification and planning practice, the way a Claude Code subagent's change already was. Before, a spawned agent that wrote code was a change session of its own. With fewer Codex sessions, the per-session rates that the GStack scores divide by sessions go up: Focus (files edited more than 15 times per session) can drop, and reasoning depth and quality ceremony per session rise.

Codex keeps older rollouts compressed (`.jsonl.zst`) and moves some to `archived_sessions`. gnomon 0.5.0 and earlier skipped both without saying so, so a month of Codex work could be missing from your scores. Version 21 reads them. If you use Codex, your Codex sessions, tool calls and skills for those months can go up on their own when you compare against 0.5.0.

### Turns, models and tokens count once per message

Claude Code writes one model response as several transcript lines, one per block of the response (its thinking, its text, each tool call), and every line repeats the response's id and token usage (the output count is a running total, so the last line holds the full one). gnomon counted each line, so assistant turns, the turns per model and the token totals came out about twice as large for Claude, and more for some models than others. Each response now counts once. On one month of a real corpus, Claude turns fell from 126k to 93k and output and cache tokens by 1.7x to 2x; tool calls did not change. Model mix moves when your offload share sits below its 30% target: the share of turns off your default model is now measured in responses. Codex, OpenCode, Gemini and Cursor sessions are counted as before.

## Version 20: count the right things

Version 20 fixed attribution and classification. It changed no target or weight, so scores move only for transcripts that contain the affected activity.

- **Codex shell results resolve.** A shell command inside a Codex `exec` script now records whether it passed or failed. Test runs count toward Verification, and failed commands and the recoveries after them count toward Recovery. Before, every Codex command looked like a success.
- **Codex scripts in template literals are read.** An `exec` script written as a JavaScript template literal is now read like any other: its shell calls count as tool calls, its patches as code writes, and its skill reads and CLIs count too. A Codex session can become a change session, and Codex tool, skill and CLI counts can rise.
- **Delegation from Codex counts.** Codex workers launched from Claude Code, and Codex `send_message` dispatches, count as delegation.
- **Reading through the shell is exploring.** Newer models often read code with `cat`, `grep` or `git log` instead of a read tool. A shell command that only reads now counts as exploring, not executing.
- **Fable is a model tier.** Anthropic's Fable models rank above Opus when gnomon checks which model tier handled each piece of work.
- **Performance reviews are not code reviews.** Skills for HR performance reviews no longer count as review skills.
- **Skill reads count once.** In Codex, reading a skill's instructions through the shell counts once per session and skill, and only for a visible read command.

## Comparing scores

Every score carries its contract ID, and two scores compare only when the IDs match. gnomon also refuses to recompute a stored score from before version 21, because the old inputs lack what the new rules need, such as review coverage per session.
