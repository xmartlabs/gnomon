import json
import os
import tempfile
import unittest

from gnomon.cli.accumulator import Accumulator
from gnomon.sources.codex import _codex_events

TS = "2026-12-01T12:00:00Z"


def _row(kind, payload=None, **extra):
    return {"type": kind, "timestamp": TS, "payload": payload or {}, **extra}


def _meta(sid, **extra):
    return _row("session_meta", {"id": sid, "cwd": "/repo", **extra})


def _message(role, content):
    return _row("response_item", {"type": "message", "role": role, "content": content})


def _call(name, arguments, call_id):
    return _row("response_item", {"type": "function_call", "name": name,
                                  "arguments": json.dumps(arguments), "call_id": call_id})


def _run(rows, links=None):
    with tempfile.NamedTemporaryFile(mode="w", suffix=".jsonl", delete=False) as fh:
        for row in rows:
            fh.write(json.dumps(row) + "\n")
        path = fh.name
    try:
        events = list(_codex_events(path, links))
        acc = Accumulator(codex_exec_links=links)
        acc.begin_file("codex", path)
        for event in events:
            acc.observe(event, None, None)
        acc.end_file()
        return events, acc
    finally:
        os.unlink(path)


def _exec(script):
    return _row("response_item", {"type": "custom_tool_call", "name": "exec",
                                   "call_id": "wrapper", "input": script})


class TestCodexAdapterMisreads(unittest.TestCase):
    def test_send_message_is_one_dispatch_like_send_input(self):
        rows = [_meta("sid"), _call("send_input", {"task": "a"}, "one"),
                _call("send_message", {"target": "worker", "message": "a"}, "two")]
        events, acc = _run(rows)
        agents = [b for e in events if e.get("type") == "assistant"
                  for b in (e.get("message") or {}).get("content", [])
                  if b.get("type") == "tool_use" and b.get("name") == "Agent"]
        self.assertEqual(len(agents), 2)
        self.assertEqual(acc.cat_counter["delegate"], 2)

    def test_unforked_rollout_keeps_last_meta_id(self):
        events, _ = _run([_meta("first"), _call("exec_command", {"cmd": "echo x"}, "x"),
                          _meta("last")])
        self.assertEqual({e.get("sessionId") for e in events}, {"last"})

    def test_exec_template_without_interpolation_is_parsed(self):
        events, acc = _run([_meta("sid"), _row("turn_context", {"turn_id": "t", "model": "gpt-5"}),
                            _exec("await tools.exec_command({cmd: `pytest`});")])
        self.assertEqual(acc.tool_use_total, 1)
        self.assertTrue(any(b.get("name") == "Bash" for e in events
                            for b in (e.get("message") or {}).get("content", [])))

    def test_exec_template_escapes_decode_to_the_command_codex_ran(self):
        # JS source `printf 'a\nb' \`x\`` is the command printf 'a<newline>b' `x`; the raw
        # source text would never equal the CommandExecution completion's command.
        events, _ = _run([_meta("sid"), _row("turn_context", {"turn_id": "t", "model": "gpt-5"}),
                          _exec("await tools.exec_command({cmd: `printf 'a\\nb' \\`x\\``});")])
        commands = [b["input"]["command"] for e in events
                    for b in (e.get("message") or {}).get("content", [])
                    if b.get("name") == "Bash"]
        self.assertEqual(commands, ["printf 'a\nb' `x`"])

    def test_exec_template_with_unknown_escape_stays_unparsed(self):
        _, acc = _run([_meta("sid"), _row("turn_context", {"turn_id": "t", "model": "gpt-5"}),
                       _exec("await tools.exec_command({cmd: `echo \\u00e9`});")])
        self.assertEqual(acc.tool_counter["Bash"], 0)

    def test_exec_interpolated_template_stays_unparsed(self):
        _, acc = _run([_meta("sid"), _row("turn_context", {"turn_id": "t", "model": "gpt-5"}),
                       _exec("await tools.exec_command({cmd: `pytest ${suite}`});")])
        self.assertEqual(acc.tool_use_total, 1)
        self.assertEqual(acc.tool_counter["Bash"], 0)


if __name__ == "__main__":
    unittest.main()
