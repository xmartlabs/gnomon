import json
import os
import tempfile
import unittest
from unittest.mock import patch

from gnomon.sources import codex


SCRIPT = 'const cmd = "echo ok";\nawait tools.exec_command({cmd: cmd});'
UNSUPPORTED_SCRIPT = 'tools.exec_command({cmd: process.env.CMD});'
AGENT_SCRIPT = 'await tools.spawn_agent({target: "worker"});'

# Captured from _codex_events before compositor parse reuse was introduced.
EXPECTED_EVENTS = json.loads("""
[
  {
    "codexParentThreadId": "parent-thread",
    "cwd": "/repo",
    "isSidechain": true,
    "routing": {
      "aborted": false,
      "child_model": "gpt-5",
      "child_session": "child-rollout",
      "completed": true,
      "delegation_identity": "child-rollout",
      "lifecycle_known": true,
      "parent_session": "parent-thread",
      "provider": "openai",
      "substantive_calls": 3,
      "turn_id": "turn-1",
      "writes": 0
    },
    "sessionId": "child-rollout",
    "timestamp": "2026-11-01T12:00:01Z",
    "type": "routing_link"
  },
  {
    "codexParentThreadId": "parent-thread",
    "cwd": "/repo",
    "isSidechain": true,
    "message": {"content": "do the work", "role": "user"},
    "sessionId": "child-rollout",
    "timestamp": "2026-11-01T12:00:00Z",
    "type": "user"
  },
  {
    "codexParentThreadId": "parent-thread",
    "cwd": "/repo",
    "isSidechain": true,
    "message": {
      "content": [
        {"id": "exec-1", "input": {"command": "echo ok"},
         "name": "Bash", "type": "tool_use"}
      ],
      "model": "gpt-5",
      "role": "assistant"
    },
    "sessionId": "child-rollout",
    "timestamp": "2026-11-01T12:00:02Z",
    "type": "assistant"
  },
  {
    "codexParentThreadId": "parent-thread",
    "cwd": "/repo",
    "isSidechain": true,
    "message": {
      "content": [
        {"is_error": false, "tool_use_id": "exec-1", "type": "tool_result"}
      ],
      "role": "user"
    },
    "sessionId": "child-rollout",
    "timestamp": "2026-11-01T12:00:03Z",
    "type": "user"
  },
  {
    "codexParentThreadId": "parent-thread",
    "cwd": "/repo",
    "isSidechain": true,
    "message": {
      "content": [
        {"id": "exec-2", "input": {}, "name": "exec", "type": "tool_use"}
      ],
      "model": "gpt-5",
      "role": "assistant"
    },
    "sessionId": "child-rollout",
    "timestamp": "2026-11-01T12:00:05Z",
    "type": "assistant"
  },
  {
    "codexParentThreadId": "parent-thread",
    "cwd": "/repo",
    "isSidechain": true,
    "message": {
      "content": [
        {"id": "agent-1",
         "input": {"_routing_identity": "first-agent", "target": "worker"},
         "name": "Agent", "type": "tool_use"}
      ],
      "model": "gpt-5",
      "role": "assistant"
    },
    "sessionId": "child-rollout",
    "timestamp": "2026-11-01T12:00:07Z",
    "type": "assistant"
  },
  {
    "codexParentThreadId": "parent-thread",
    "cwd": "/repo",
    "isSidechain": true,
    "message": {
      "content": [
        {"id": "agent-2",
         "input": {"_routing_identity": "second-agent", "target": "worker"},
         "name": "Agent", "type": "tool_use"}
      ],
      "model": "gpt-5",
      "role": "assistant"
    },
    "sessionId": "child-rollout",
    "timestamp": "2026-11-01T12:00:08Z",
    "type": "assistant"
  },
  {
    "codexParentThreadId": "parent-thread",
    "cwd": "/repo",
    "isSidechain": true,
    "message": {
      "content": [{"tool_use_id": "agent-1", "type": "tool_result"}],
      "role": "user"
    },
    "sessionId": "child-rollout",
    "timestamp": "2026-11-01T12:00:09Z",
    "type": "user"
  },
  {
    "codexParentThreadId": "parent-thread",
    "cwd": "/repo",
    "isSidechain": true,
    "message": {
      "content": [{"tool_use_id": "agent-2", "type": "tool_result"}],
      "role": "user"
    },
    "sessionId": "child-rollout",
    "timestamp": "2026-11-01T12:00:10Z",
    "type": "user"
  }
]
""")


def _rollout_rows():
    return [
        {"type": "session_meta", "timestamp": "2026-11-01T12:00:00Z", "payload": {
            "id": "child-rollout", "cwd": "/repo", "originator": "codex_exec",
            "source": {"subagent": {"thread_spawn": {
                "parent_thread_id": "parent-thread"}}}}},
        {"type": "response_item", "timestamp": "2026-11-01T12:00:00Z", "payload": {
            "type": "message", "role": "user", "content": "do the work"}},
        {"type": "turn_context", "timestamp": "2026-11-01T12:00:01Z", "payload": {
            "turn_id": "turn-1", "model": "gpt-5"}},
        {"type": "response_item", "timestamp": "2026-11-01T12:00:02Z", "payload": {
            "type": "custom_tool_call", "name": "exec", "call_id": "exec-1",
            "input": SCRIPT}},
        {"type": "event_msg", "timestamp": "2026-11-01T12:00:03Z", "payload": {
            "type": "item_completed", "turn_id": "turn-1", "item": {
                "type": "CommandExecution", "command": ["/bin/zsh", "-lc", "echo ok"],
                "exit_code": 0}}},
        {"type": "response_item", "timestamp": "2026-11-01T12:00:04Z", "payload": {
            "type": "custom_tool_call_output", "call_id": "exec-1",
            "output": "Script completed"}},
        {"type": "response_item", "timestamp": "2026-11-01T12:00:05Z", "payload": {
            "type": "custom_tool_call", "name": "exec", "call_id": "exec-2",
            "input": UNSUPPORTED_SCRIPT}},
        {"type": "response_item", "timestamp": "2026-11-01T12:00:06Z", "payload": {
            "type": "custom_tool_call_output", "call_id": "exec-2",
            "output": "Script failed"}},
        {"type": "response_item", "timestamp": "2026-11-01T12:00:07Z", "payload": {
            "type": "custom_tool_call", "name": "exec", "call_id": "agent-1",
            "input": AGENT_SCRIPT}},
        {"type": "response_item", "timestamp": "2026-11-01T12:00:08Z", "payload": {
            "type": "custom_tool_call", "name": "exec", "call_id": "agent-2",
            "input": AGENT_SCRIPT}},
        {"type": "response_item", "timestamp": "2026-11-01T12:00:09Z", "payload": {
            "type": "function_call_output", "call_id": "agent-1",
            "output": {"task_name": "first-agent"}}},
        {"type": "response_item", "timestamp": "2026-11-01T12:00:10Z", "payload": {
            "type": "function_call_output", "call_id": "agent-2",
            "output": {"task_name": "second-agent"}}},
        {"type": "event_msg", "timestamp": "2026-11-01T12:00:11Z", "payload": {
            "type": "task_complete", "turn_id": "turn-1"}},
    ]


class TestCodexCompositorReuse(unittest.TestCase):
    def test_rollout_reuses_parses_and_preserves_all_emitted_events(self):
        with tempfile.TemporaryDirectory() as root:
            path = os.path.join(root, "rollout.jsonl")
            with open(path, "w", encoding="utf-8") as fh:
                fh.writelines(json.dumps(row) + "\n" for row in _rollout_rows())

            parser = codex._codex_exec_tools
            with patch.object(codex, "_codex_exec_tools", wraps=parser) as parse:
                events = list(codex._codex_events(path))

        self.assertEqual(events, EXPECTED_EVENTS)
        self.assertEqual([call.args[0] for call in parse.call_args_list],
                         [SCRIPT, UNSUPPORTED_SCRIPT, AGENT_SCRIPT])


if __name__ == "__main__":
    unittest.main()
