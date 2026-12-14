"""S7(b): a codex exec rollout that no Claude call launched, with one machine-built prompt,
is a worker of an unknown parent. It leaves the per-session denominators while its tool
activity still counts in volume."""
import json
import os
import tempfile
import unittest

from gnomon.cli.accumulator import Accumulator
from gnomon.cli.local import _accumulate, _source_session_ids
from gnomon.sources.codex import _codex_events
from gnomon.sources.codex_exec_links import build_codex_exec_link_index


def _rollout(sid, prompts, originator="codex_exec"):
    ts = "2026-06-01T12:00:05Z"
    rows = [{"type": "session_meta", "timestamp": ts,
             "payload": {"id": sid, "cwd": "/repo", "originator": originator}}]
    for i, prompt in enumerate(prompts):
        rows.append({"type": "response_item", "timestamp": ts, "payload": {
            "type": "message", "role": "user", "content": prompt}})
        rows.append({"type": "turn_context", "timestamp": ts, "payload": {
            "turn_id": f"turn-{i}", "model": "gpt-5"}})
        for n, path in enumerate(("/repo/a.py", "/repo/b.py")):
            rows.append({"type": "response_item", "timestamp": ts, "payload": {
                "type": "custom_tool_call", "name": "apply_patch", "call_id": f"c-{i}-{n}",
                "input": f"*** Begin Patch\n*** Add File: {path}\n+x\n*** End Patch"}})
        rows.append({"type": "event_msg", "timestamp": ts, "payload": {
            "type": "task_complete", "turn_id": f"turn-{i}"}})
    return rows


def _write(root, rollouts):
    sources = []
    for sid, rows in rollouts.items():
        path = os.path.join(root, sid + ".jsonl")
        with open(path, "w", encoding="utf-8") as fh:
            fh.writelines(json.dumps(row) + "\n" for row in rows)
        sources.append(("codex", path, "codex"))
    return sources


class TestOrphanCodexExecWorkers(unittest.TestCase):
    def test_single_prompt_unlinked_exec_rollout_is_an_orphan(self):
        with tempfile.TemporaryDirectory() as root:
            sources = _write(root, {
                "worker": _rollout("worker", ["machine prompt"]),
                "chat": _rollout("chat", ["first ask", "follow-up"]),
                "human": _rollout("human", ["interactive"], originator="codex_cli_rs"),
            })
            links = build_codex_exec_link_index(sources)
        self.assertEqual(links.orphans, frozenset({"worker"}))
        self.assertEqual(dict(links.children), {})

    def test_injected_context_message_does_not_hide_an_orphan(self):
        rows = _rollout("worker", ["machine prompt"])
        rows.insert(1, {"type": "response_item", "timestamp": rows[0]["timestamp"],
                        "payload": {"type": "message", "role": "user",
                                    "content": "<environment_context>cwd</environment_context>"}})
        with tempfile.TemporaryDirectory() as root:
            links = build_codex_exec_link_index(_write(root, {"worker": rows}))
        self.assertEqual(links.orphans, frozenset({"worker"}))

    def test_orphans_leave_session_denominators_but_keep_volume(self):
        with tempfile.TemporaryDirectory() as root:
            sources = _write(root, {
                "worker": _rollout("worker", ["machine prompt"]),
                "chat": _rollout("chat", ["first ask", "follow-up"]),
            })
            preflight = _source_session_ids(sources, None, None, {})
            stats, _ = _accumulate(sources, None, None, {}, False, verbose=False)
        self.assertEqual(preflight["codex"], {"chat"})
        self.assertEqual(stats["volume"]["total_sessions"], 1)
        self.assertEqual(stats["corpus"]["sources"]["codex"]["sessions"], 1)
        self.assertEqual(stats["behavior"]["eligible_change_sessions"], 1)
        # Both rollouts' tool calls still count: 2 per prompt, 3 prompts.
        self.assertEqual(stats["volume"]["tool_calls_total"], 6)
        month = stats["_scoring_monthly_full"][0]["stats_full"]
        self.assertEqual(month["volume"]["total_sessions"], 1)
        self.assertEqual(month["behavior"]["eligible_change_sessions"], 1)

    def test_orphans_leave_the_source_slice_session_count(self):
        with tempfile.TemporaryDirectory() as root:
            sources = _write(root, {
                "worker": _rollout("worker", ["machine prompt"]),
                "chat": _rollout("chat", ["first ask", "follow-up"]),
            })
            links = build_codex_exec_link_index(sources)
            acc = Accumulator(codex_exec_links=links, partition_source="codex")
            for src, path, _fmt in sources:
                acc.begin_file(src, path)
                for event in _codex_events(path, links):
                    acc.observe(event, None, None)
                acc.end_file()
        source = acc.to_source_stats("codex", None, None)
        self.assertEqual(source["volume"]["total_sessions"], 1)
        self.assertEqual(source["behavior"]["eligible_change_sessions"], 1)

    def test_orphan_planning_skill_read_stays_out_of_planning_practice(self):
        def reads_planning_skill(rows, sid):
            rows.insert(2, {"type": "response_item", "timestamp": rows[0]["timestamp"],
                            "payload": {"type": "function_call", "name": "shell",
                                        "call_id": "plan-" + sid, "arguments": json.dumps(
                                            {"command": ["bash", "-lc",
                                                         "cat ~/.claude/skills/writing-plans/SKILL.md"]})}})
            return rows

        for reader, expected in (("worker", 0), ("chat", 1)):
            rollouts = {"worker": _rollout("worker", ["machine prompt"]),
                        "chat": _rollout("chat", ["first ask", "follow-up"])}
            reads_planning_skill(rollouts[reader], reader)
            with self.subTest(reader), tempfile.TemporaryDirectory() as root:
                stats, _ = _accumulate(_write(root, rollouts), None, None, {}, False,
                                       verbose=False)
                month = stats["_scoring_monthly_full"][0]["stats_full"]["behavior"]
                for behavior in (stats["behavior"], month):
                    self.assertEqual(behavior["planning_skill_sessions"], expected)
                    self.assertEqual(behavior["planning_skill_eligible_sessions"], 1)

    def test_empty_user_messages_are_not_genuine_prompts(self):
        with tempfile.TemporaryDirectory() as root:
            links = build_codex_exec_link_index(_write(root, {
                "worker": _rollout("worker", ["machine prompt", ""]),
                "silent": _rollout("silent", [""]),
            }))
        self.assertEqual(links.orphans, frozenset({"worker"}))

    def test_orphan_with_a_replayed_session_meta_still_leaves_the_counts(self):
        rows = _rollout("worker", ["machine prompt"])
        rows.insert(1, {"type": "session_meta", "timestamp": rows[0]["timestamp"],
                        "payload": {"id": "replayed-id", "cwd": "/repo",
                                    "originator": "codex_exec"}})
        with tempfile.TemporaryDirectory() as root:
            sources = _write(root, {"worker": rows,
                                    "chat": _rollout("chat", ["first ask", "follow-up"])})
            preflight = _source_session_ids(sources, None, None, {})
            stats, _ = _accumulate(sources, None, None, {}, False, verbose=False)
        self.assertEqual(preflight["codex"], {"chat"})
        self.assertEqual(stats["volume"]["total_sessions"], 1)
        self.assertEqual(stats["behavior"]["eligible_change_sessions"], 1)
        self.assertEqual(stats["volume"]["tool_calls_total"], 6)


if __name__ == "__main__":
    unittest.main()
