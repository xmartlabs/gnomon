Objective: count assistant turns, model use and token usage once per API message, not once per transcript event (#86).
Branch: dhaka/per-message-usage. Delivery: single PR (ask-on-risk). Runner: `BROWSER=true python3 -m unittest discover -s tests`.

## Specs

- S1. A Claude transcript writes one assistant message as several events, one per content block, each repeating the same `message.id` and `message.usage`. `assistant_turns`, the per-model turn counts (`stack.models`, monthly `models`) and token usage (`token_usage`, monthly tokens, per-model tokens) count that message once.
- S2. Each usage field counts its largest value across the message's events. Input and cache fields repeat identically; `output_tokens` is a cumulative stream snapshot that only grows (e.g. 8, 8, 614), so the message's output is its last, largest value. Issue #86 reads output as per block and would keep summing it; the first event alone would undercount it.
- S3. The key is (source, `message.id`), across sessions: a resumed or forked session that copies a response counts it once.
- S4. Events without a `message.id` (Codex usage events, OpenCode, Gemini, Cursor, older transcripts) count per event, as today.
- S5. Per-block counts stay per block: tool calls, thinking and text blocks.
- S6. Corpus, per-source and per-month figures all apply S1. Model mix `offload_share` follows from the corrected model counts.
- S7. Docs: scoring-reference and whats-new under v21 (unreleased, no contract bump).

## Tasks

- T1 [S1-S6] inline: dedupe the per-message counters in Accumulator.observe. Status: done (RED 3/5 then 1/6 for cumulative output; GREEN 6/6; suite 2235 OK; miraudit verify-per-line-message-accounting re-pinned: green on head, 7 cases red on base).
- T2 [S7] inline: docs. Status: done (scoring-reference v21 paragraph, whats-new v21 section).
- T3 [S1-S6] inline: real-corpus differential (base vs head, one month). Status: done (Nov and Aug, see L5-L6).

## Log

- L1 (2026-12-14) user: "Dale usemos ODD", after the triage recommending #86 first ("¿Arranco con #86?").
- L2 evidence: 13,256 of 13,256 multi-event messages in the last 60 files repeat all four usage fields; same in every month July to December. 113 of 174,139 message ids appear in two sessions (resume/fork copies).
- L3 only `model_counter` is scored (Model mix `offload_share`, aq.py:630); tokens and assistant_turns are payload and dashboard figures.
- L4 full corpus (4,779 files): 22,971 of 116,881 multi-event messages differ, only in output_tokens, never decreasing, last == max in all. Output over multi-event messages: per-event sum 219.4M, max 96.3M, first event 76.8M. First implementation (first event only) undercounted; switched to max per field.
- L5 Nov 2026 all sources: assistant_turns 126,279 -> 92,520; tool calls and thinking blocks unchanged; output 1.69x, cache_read 1.74x, cache_creation 2.02x lower; Codex model counts unchanged; offload_share 0.4884 -> 0.5932; AQ 92 -> 92 (above the 0.30 target both ways); behavior identical.
- L6 Aug 2026 (CC 2.1.220, growing output lines): assistant_turns 187,537 -> 159,412; output 1.20x and cache_read 1.26x lower; offload_share 0.4077 -> 0.3032 (non-default models had more blocks per message, as #86 reported); AQ 84 -> 84.
- L7 Risk: none. Requested fix; payload values change, not its shape; Codex and other sources without message.id are unchanged.
- L8 (2026-12-14) user, on 0.6.0 publishing contract 21: "Lo voy a borrar, no quiero liverar solo eso, asi que dejalo como 21, ya borro el relase". Contract stays 21; docs stay under v21. Branch rebased onto 427fa35 (5116514); first RDD lineage review-994447228cc946b4 flagged a version downgrade that came only from the stale base.
- L9 RDD lineage review-c7d453da001abe74 approved and acknowledged on 2190b88 (reliability). Advisories R3-001 (a message whose first event has no model was never registered) and R3-002 (no test of growth landing in the first event month) fixed in a follow-up with tests.
