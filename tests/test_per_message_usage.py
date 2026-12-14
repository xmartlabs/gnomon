"""A Claude transcript writes one API message as several events, one per content block,
each repeating the same `message.id` and `message.usage`. Turns, model counts and tokens
count that message once; per-block counts (tool calls, thinking, text) stay per block (#86)."""
import json
import os
import tempfile
import unittest

from gnomon.cli.local import _accumulate

MODEL = "claude-opus-4"
USAGE = {"input_tokens": 10, "output_tokens": 300, "cache_read_input_tokens": 5000,
         "cache_creation_input_tokens": 200}


def _event(sid, ts, content, role="assistant", message_id=None, usage=None, model=MODEL):
    message = {"role": role, "content": content}
    if role == "assistant":
        message["model"] = model
        if message_id:
            message["id"] = message_id
        if usage:
            message["usage"] = dict(usage)
    return {"type": role, "sessionId": sid, "timestamp": ts, "cwd": "/repo",
            "isSidechain": False, "message": message}


def _one_message(sid, message_id="msg_01A", model=MODEL, minute=0):
    """One API response written as three events (thinking, text, tool_use)."""
    ts = f"2026-06-01T12:{minute:02d}:0"
    return [
        _event(sid, ts + "0Z", "go", role="user"),
        _event(sid, ts + "1Z", [{"type": "thinking", "thinking": "hm"}], message_id=message_id,
               usage=USAGE, model=model),
        _event(sid, ts + "2Z", [{"type": "text", "text": "ok"}], message_id=message_id,
               usage=USAGE, model=model),
        _event(sid, ts + "3Z", [{"type": "tool_use", "id": f"t-{sid}-{minute}", "name": "Read",
                                 "input": {"file_path": "/repo/a.py"}}],
               message_id=message_id, usage=USAGE, model=model),
    ]


# An unrelated Codex session, so the run also builds the per-source slices.
_CODEX = [
    {"type": "session_meta", "timestamp": "2026-06-01T09:00:00Z",
     "payload": {"id": "codex-other", "cwd": "/elsewhere", "originator": "codex_cli_rs"}},
    {"type": "response_item", "timestamp": "2026-06-01T09:00:01Z",
     "payload": {"type": "message", "role": "user", "content": "hello"}},
]


class TestPerMessageUsage(unittest.TestCase):
    def _run(self, *claude_files):
        with tempfile.TemporaryDirectory() as root:
            sources = []
            files = [(f"claude-{i}", rows, "claude") for i, rows in enumerate(claude_files)]
            for name, rows, source in files + [("codex", _CODEX, "codex")]:
                path = os.path.join(root, name + ".jsonl")
                with open(path, "w", encoding="utf-8") as fh:
                    fh.writelines(json.dumps(row) + "\n" for row in rows)
                sources.append((source, path, source))
            return _accumulate(sources, None, None, None, False, verbose=False)

    @staticmethod
    def _claude_views(stats, narrative):
        """(volume, stack, token_usage) for the corpus and the claude slice, and the
        corpus month's (volume, stack)."""
        claude = narrative["_per_source_stats"]["claude"]
        month = stats["_scoring_monthly_full"][0]["stats_full"]
        return stats, claude, month

    def test_one_message_over_three_events_is_one_turn(self):
        stats, claude, month = self._claude_views(*self._run(_one_message("s1")))
        for view in (stats, claude):
            self.assertEqual(view["volume"]["assistant_turns"], 1)
            self.assertEqual(dict(view["stack"]["models"]), {MODEL: 1})
            usage = view["token_usage"]
            self.assertEqual((usage["total_input"], usage["total_output"],
                              usage["total_cache_read"], usage["total_cache_creation"]),
                             (10, 300, 5000, 200))
        self.assertEqual(month["volume"]["assistant_turns"], 1)
        self.assertEqual(dict(month["stack"]["models"]), {MODEL: 1})
        monthly = stats["progression"]["monthly"][0]
        self.assertEqual((monthly["tokens_input"], monthly["tokens_output"]), (10, 300))

    def test_blocks_still_count_per_block(self):
        stats, _narrative = self._run(_one_message("s1"))
        self.assertEqual(stats["volume"]["tool_calls_total"], 1)
        self.assertEqual(stats["volume"]["thinking_blocks"], 1)

    def test_offload_share_counts_messages_not_blocks(self):
        # Default model: two messages of three blocks; other model: one message of three.
        rows = (_one_message("s1", "msg_A", minute=0) + _one_message("s1", "msg_B", minute=1)
                + _one_message("s1", "msg_C", model="claude-haiku-4", minute=2))
        stats, _narrative = self._run(rows)
        self.assertEqual(dict(stats["stack"]["models"]), {MODEL: 2, "claude-haiku-4": 1})

    def test_a_response_copied_into_a_resumed_session_counts_once(self):
        stats, _narrative = self._run(_one_message("s1"), _one_message("s2-resumed"))
        self.assertEqual(stats["volume"]["assistant_turns"], 1)
        self.assertEqual(stats["token_usage"]["total_output"], 300)

    def test_output_is_the_last_snapshot_not_the_first_or_the_sum(self):
        # Claude Code writes output_tokens as a running total: the last event holds it.
        rows = _one_message("s1")
        for event, output in zip(rows[1:], (8, 8, 614)):
            event["message"]["usage"]["output_tokens"] = output
        stats, narrative = self._run(rows)
        claude = narrative["_per_source_stats"]["claude"]
        for view in (stats, claude):
            self.assertEqual(view["token_usage"]["total_output"], 614)
            self.assertEqual(view["token_usage"]["by_model"][0]["output"], 614)
        self.assertEqual(stats["progression"]["monthly"][0]["tokens_output"], 614)
        self.assertEqual(stats["token_usage"]["total_cache_read"], 5000)

    def test_a_first_event_without_a_model_still_opens_the_message(self):
        rows = _one_message("s1")
        del rows[1]["message"]["model"]
        stats, _narrative = self._run(rows)
        self.assertEqual(stats["volume"]["assistant_turns"], 1)
        self.assertEqual(dict(stats["stack"]["models"]), {MODEL: 1})
        self.assertEqual(stats["token_usage"]["total_output"], 300)

    def test_growth_after_midnight_stays_in_the_first_events_month(self):
        rows = _one_message("s1")
        stamps = ("2026-06-30T23:59:58Z", "2026-06-30T23:59:59Z", "2026-07-01T00:00:01Z")
        for event, stamp, output in zip(rows[1:], stamps, (8, 8, 614)):
            event["timestamp"] = stamp
            event["message"]["usage"]["output_tokens"] = output
        rows[0]["timestamp"] = "2026-06-30T23:59:50Z"
        stats, _narrative = self._run(rows)
        monthly = {m["month"]: m["tokens_output"] for m in stats["progression"]["monthly"]}
        self.assertEqual(monthly.get("2026-06"), 614)
        self.assertEqual(monthly.get("2026-07", 0), 0)

    def test_events_without_a_message_id_count_per_event(self):
        rows = [_event("s1", f"2026-06-01T12:00:0{i}Z", [{"type": "text", "text": "x"}],
                       usage=USAGE) for i in range(2)]
        stats, _narrative = self._run(rows)
        self.assertEqual(stats["volume"]["assistant_turns"], 2)
        self.assertEqual(stats["token_usage"]["total_output"], 600)


if __name__ == "__main__":
    unittest.main()
