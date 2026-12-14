# Lessons from earlier research rounds

## Claims

- A remembered vendor claim can be a paraphrase. "No need to plan" was never in the release post: all three vendors recommend less process planning, but still recommend planning complex or ambiguous work. Find the quote first.

## Model habits that look like developer skill

- Always-on thinking inflates any ratio that counts thinking as exploration.
- Models that start work quickly lower explore-to-edit ratios.
- Self-run tests, error recovery, to-do lists and automatic delegation can all come from the model, not the developer.
- Newer models read code through the shell (`cat`, `sed -n`, `rg`) instead of a read tool, so a classifier that treats all shell as execution drops exploration.

## Harness changes that move metrics

- A tool default changes (for example a plan tool becoming opt-in) and a planning count drops with no change in practice.
- A harness wraps every call in a new envelope (Codex `exec` with `custom_tool_call_output`), and outcome parsing silently finds nothing.

## Attribution before calibration

- Workers launched by an agent (`codex exec` from a Claude Bash call) were scored as developer sessions: most Codex rollouts in one month. Fix attribution before judging any target.
- A developer's own workflow can be invisible to gnomon (plans written as `odd/tasks/*.md` documents). A low score may be a blind spot, not a habit.
- gnomon runs several accumulators (corpus, per source, monthly). A join that works in one can miss another.

## Measurement

- Synthetic fixtures encode the author's assumptions. One fix passed every synthetic test and linked 0 of 199 real workers, because real launches ran in the background and quoted their directory. Cut fixtures from real records.
- Match the real event order. A pairing rule bounded to a wrapper span dropped real coverage, because most completions arrive after the wrapper output.
- A first estimate that counted pipeline segments overcounted by about 3.3 times. Count per command before an estimate drives a conclusion.
- A large score move after a fix is a suspect until sampled against transcripts. Report it as unverified until then.
- Simulate before recommending: removing one model-driven term alone would have dropped the user about 10 AQ for model behaviour.
