"""An Orca coordinator that plans and then dispatches a worker: the worker's change
session gets planning practice credit for the plan made before its dispatch (#125).

The link comes from the transcripts alone. The coordinator's `orca orchestration
worker-start` result names the dispatch (`"dispatchId": "ctx_..."`), and the worker's
first prompt carries `--dispatch-id ctx_...`."""
import json
import os
import tempfile
import unittest

from gnomon.cli.local import _accumulate

COORD, WORKER, CWD = "orca-coordinator", "orca-worker", "/repo"
DISPATCH = "ctx_8f80854125eb"
WORKER_START = "orca orchestration worker-start --task task_1 --worktree current --agent claude --json"


def _event(sid, ts, content, role="assistant"):
    message = {"role": role, "content": content}
    if role == "assistant":
        message["model"] = "claude-opus-4"
    return {"type": role, "sessionId": sid, "timestamp": ts, "cwd": CWD,
            "isSidechain": False, "message": message}


def _plan(ts):
    return _event(COORD, ts, [{"type": "tool_use", "id": f"plan-{ts}", "name": "Skill",
                               "input": {"skill": "sdd-propose"}}])


def _coordinator(plan_at="2026-06-01T12:00:01Z", dispatch_id=DISPATCH, command=WORKER_START):
    result = json.dumps({"ok": True, "result": {"runId": "run_1", "taskId": "task_1",
                                                "dispatchId": dispatch_id}}, indent=2)
    events = [
        _event(COORD, "2026-06-01T12:00:00Z", "build the export", role="user"),
        _event(COORD, "2026-06-01T12:00:02Z", [{"type": "tool_use", "id": "start-1",
                                                "name": "Bash", "input": {"command": command}}]),
        _event(COORD, "2026-06-01T12:00:03Z", [{"type": "tool_result", "tool_use_id": "start-1",
                                                "content": result}], role="user"),
    ]
    if plan_at:
        events.append(_plan(plan_at))
    return sorted(events, key=lambda e: e["timestamp"])


def _worker(dispatch_id=DISPATCH):
    prompt = ("You are working inside Orca, a multi-agent IDE. You are a dispatched worker.\n"
              f"When done: orca orchestration send --type worker_done --task-id task_1 "
              f"--dispatch-id {dispatch_id}")
    return [
        _event(WORKER, "2026-06-01T12:00:10Z", prompt, role="user"),
        _event(WORKER, "2026-06-01T12:00:11Z", [{"type": "tool_use", "id": "w-1", "name": "Write",
                                                 "input": {"file_path": "/repo/src/a.py",
                                                           "content": "x = 1\n"}}]),
        _event(WORKER, "2026-06-01T12:00:12Z", [{"type": "tool_use", "id": "w-2", "name": "Write",
                                                 "input": {"file_path": "/repo/src/b.py",
                                                           "content": "y = 2\n"}}]),
    ]


# An unrelated Codex session, so the run also builds the per-source slices.
_CODEX = [
    {"type": "session_meta", "timestamp": "2026-06-01T09:00:00Z",
     "payload": {"id": "codex-other", "cwd": "/elsewhere", "originator": "codex_cli_rs"}},
    {"type": "response_item", "timestamp": "2026-06-01T09:00:01Z",
     "payload": {"type": "message", "role": "user", "content": "hello"}},
]


class TestOrcaDispatchPlanning(unittest.TestCase):
    def _run(self, coordinator, worker):
        with tempfile.TemporaryDirectory() as root:
            sources = []
            for name, rows, source in (("coord", coordinator, "claude"),
                                       ("worker", worker, "claude"), ("codex", _CODEX, "codex")):
                path = os.path.join(root, name + ".jsonl")
                with open(path, "w", encoding="utf-8") as fh:
                    fh.writelines(json.dumps(row) + "\n" for row in rows)
                sources.append((source, path, source))
            return _accumulate(sources, None, None, None, False, verbose=False)

    def _practice(self, coordinator, worker):
        """(numerator, denominator) for the corpus, the claude slice and their month."""
        stats, narrative = self._run(coordinator, worker)
        claude = narrative["_per_source_stats"]["claude"]
        views = (stats["behavior"], claude["behavior"],
                 stats["_scoring_monthly_full"][0]["stats_full"]["behavior"],
                 claude["_scoring_monthly_full"][0]["stats_full"]["behavior"])
        return [(b["planning_skill_sessions"], b["planning_skill_eligible_sessions"]) for b in views]

    def test_a_plan_before_the_dispatch_credits_the_worker(self):
        self.assertEqual(self._practice(_coordinator(), _worker()), [(1, 1)] * 4)

    def test_a_plan_after_the_dispatch_does_not(self):
        practice = self._practice(_coordinator(plan_at="2026-06-01T12:05:00Z"), _worker())
        self.assertEqual(practice, [(0, 1)] * 4)

    def test_a_coordinator_that_never_planned_credits_nothing(self):
        self.assertEqual(self._practice(_coordinator(plan_at=None), _worker()), [(0, 1)] * 4)

    def test_a_worker_from_another_dispatch_is_not_linked(self):
        practice = self._practice(_coordinator(), _worker(dispatch_id="ctx_000000000000"))
        self.assertEqual(practice, [(0, 1)] * 4)

    def test_only_a_worker_start_result_names_the_dispatch(self):
        # The same id also comes back in worker_done messages the coordinator reads.
        reader = _coordinator(command="orca orchestration check --wait --types worker_done --json")
        self.assertEqual(self._practice(reader, _worker()), [(0, 1)] * 4)

    def test_a_dispatch_id_in_a_later_prompt_does_not_link(self):
        # Pasting a worker's instructions into a session that started on its own.
        worker = _worker()
        worker.insert(0, _event(WORKER, "2026-06-01T12:00:09Z", "fix the export", role="user"))
        self.assertEqual(self._practice(_coordinator(), worker), [(0, 1)] * 4)

    def test_a_command_that_only_prints_worker_start_is_no_dispatch(self):
        printer = _coordinator(command='echo "orca orchestration worker-start --task task_1"')
        self.assertEqual(self._practice(printer, _worker()), [(0, 1)] * 4)

    def test_a_dispatch_after_cd_counts(self):
        self.assertEqual(self._practice(_coordinator(command="cd /repo && " + WORKER_START),
                                        _worker()), [(1, 1)] * 4)

    def test_the_worker_used_no_planning_skill(self):
        stats, _narrative = self._run(_coordinator(), _worker())
        self.assertEqual(dict(stats["stack"]["skills_all"]), {"sdd-propose": 1})
        self.assertEqual(stats["behavior"]["plan_sessions"], 1)


if __name__ == "__main__":
    unittest.main()
