"""An Orca coordinator that tests, checks in a browser or reviews a worker's change after
the worker wrote it: the worker's change session gets that Verification credit (#178).

The worker links to its coordinator by the dispatch id, as planning does (#125)."""
import unittest

from tests import test_orca_dispatch_planning as planning
from gnomon.cli.accumulator import Accumulator
from tests.test_orca_dispatch_planning import COORD, _codex_worker, _coordinator, _event, _worker


def _shell(ts, call_id, command, is_error=False):
    return [
        _event(COORD, ts, [{"type": "tool_use", "id": call_id, "name": "Bash",
                            "input": {"command": command}}]),
        _event(COORD, ts.replace(":00Z", ":30Z"), [{"type": "tool_result", "tool_use_id": call_id,
                                                    "content": "ok", "is_error": is_error}],
               role="user"),
    ]


def _review(ts):
    return [_event(COORD, ts, [{"type": "tool_use", "id": "review-1", "name": "Skill",
                                "input": {"skill": "code-review"}}])]


class TestOrcaDispatchVerification(planning.TestOrcaDispatchPlanning):
    # Reuses the planning harness (`_run`); its tests run from their own module.

    def _coverage(self, coordinator, worker):
        """(test covered, reviewed, eligible) for the corpus, the claude slice and their month."""
        stats, narrative = self._run(coordinator, worker)
        claude = narrative["_per_source_stats"]["claude"]
        views = (stats["behavior"], claude["behavior"],
                 stats["_scoring_monthly_full"][0]["stats_full"]["behavior"],
                 claude["_scoring_monthly_full"][0]["stats_full"]["behavior"])
        return [(b["test_covered_change_sessions"], b["review_covered_change_sessions"],
                 b["eligible_change_sessions"]) for b in views]

    def test_a_passing_test_by_the_coordinator_after_the_write_covers_the_worker(self):
        coordinator = _coordinator() + _shell("2026-06-01T12:01:00Z", "t-1", "pnpm test")
        self.assertEqual(self._coverage(coordinator, _worker()), [(1, 0, 1)] * 4)

    def test_a_coordinator_browser_check_covers_the_worker(self):
        coordinator = _coordinator() + _shell("2026-06-01T12:01:00Z", "b-1",
                                              "agent-browser screenshot /tmp/a.png")
        self.assertEqual(self._coverage(coordinator, _worker()), [(1, 0, 1)] * 4)

    def test_a_coordinator_review_after_the_write_reviews_the_worker(self):
        coordinator = _coordinator() + _review("2026-06-01T12:02:00Z")
        self.assertEqual(self._coverage(coordinator, _worker()), [(0, 1, 1)] * 4)

    def test_a_check_before_the_worker_wrote_does_not(self):
        coordinator = (_coordinator() + _shell("2026-06-01T12:00:05Z", "t-1", "pnpm test")
                       + _review("2026-06-01T12:00:06Z"))
        self.assertEqual(self._coverage(coordinator, _worker()), [(0, 0, 1)] * 4)

    def test_a_failing_test_or_a_typecheck_does_not_cover_the_worker(self):
        failing = _coordinator() + _shell("2026-06-01T12:01:00Z", "t-1", "pnpm test", True)
        self.assertEqual(self._coverage(failing, _worker()), [(0, 0, 1)] * 4)
        typecheck = _coordinator() + _shell("2026-06-01T12:01:00Z", "t-1", "pnpm typecheck")
        self.assertEqual(self._coverage(typecheck, _worker()), [(0, 0, 1)] * 4)

    def test_a_worker_from_another_dispatch_gets_nothing(self):
        coordinator = (_coordinator() + _shell("2026-06-01T12:01:00Z", "t-1", "pnpm test")
                       + _review("2026-06-01T12:02:00Z"))
        self.assertEqual(self._coverage(coordinator, _worker(dispatch_id="ctx_000000000000")),
                         [(0, 0, 1)] * 4)

    def test_the_credit_counts_once_per_worker(self):
        coordinator = (_coordinator() + _shell("2026-06-01T12:01:00Z", "t-1", "pnpm test")
                       + _shell("2026-06-01T12:03:00Z", "t-2", "pytest")
                       + _review("2026-06-01T12:04:00Z") + _review("2026-06-01T12:05:00Z"))
        self.assertEqual(self._coverage(coordinator, _worker()), [(1, 1, 1)] * 4)

    def test_a_coordinator_mcp_check_without_an_error_flag_covers_the_worker(self):
        shot = [_event(COORD, "2026-06-01T12:01:00Z", [{
                    "type": "tool_use", "id": "m-1",
                    "name": "mcp__playwright__browser_take_screenshot", "input": {}}]),
                _event(COORD, "2026-06-01T12:01:30Z", [{
                    "type": "tool_result", "tool_use_id": "m-1", "content": "ok"}], role="user")]
        self.assertEqual(self._coverage(_coordinator() + shot, _worker()), [(1, 0, 1)] * 4)

    def test_a_coordinator_from_another_source_credits_the_corpus_not_the_slice(self):
        # Each source slice reads only its own files, so the Codex slice never sees the
        # Claude coordinator's test.
        coordinator = _coordinator() + _shell("2026-06-01T12:01:00Z", "t-1", "pnpm test")
        stats, narrative = self._run(coordinator, [], codex=_codex_worker())
        codex = narrative["_per_source_stats"]["codex"]["behavior"]
        self.assertEqual((stats["behavior"]["test_covered_change_sessions"],
                          stats["behavior"]["eligible_change_sessions"]), (1, 1))
        self.assertEqual((codex["test_covered_change_sessions"],
                          codex["eligible_change_sessions"]), (0, 1))

    def test_a_check_in_the_next_month_credits_the_month_the_worker_wrote_in(self):
        worker = [dict(e, timestamp=e["timestamp"].replace("2026-06-01T12:00", "2026-06-30T23:50"))
                  for e in _worker()]
        coordinator = (_coordinator() + _shell("2026-07-01T09:00:00Z", "t-1", "pnpm test")
                       + _review("2026-07-01T09:05:00Z"))
        stats, _narrative = self._run(coordinator, worker)
        self.assertEqual((stats["behavior"]["test_covered_change_sessions"],
                          stats["behavior"]["review_covered_change_sessions"]), (1, 1))
        months = {m["month"]: m["stats_full"]["behavior"] for m in stats["_scoring_monthly_full"]}
        june = months["2026-06"]
        self.assertEqual((june["test_covered_change_sessions"],
                          june["review_covered_change_sessions"],
                          june["eligible_change_sessions"]), (1, 1, 1))
        self.assertEqual(months.get("2026-07", {}).get("eligible_change_sessions", 0), 0)

    def test_a_result_that_arrives_after_a_read_still_counts(self):
        # The link is cached; a tool result changes it without adding an ordered fact.
        acc = Accumulator()
        test_call, test_result = _shell("2026-06-01T12:01:00Z", "t-1", "pnpm test")
        acc.begin_file("claude", "worker.jsonl")
        for event in _worker():
            acc.observe(event, None, None)
        acc.begin_file("claude", "coord.jsonl")
        for event in _coordinator() + [test_call]:
            acc.observe(event, None, None)
        self.assertEqual(acc._verified_session_keys(), set())
        acc.observe(test_result, None, None)
        self.assertEqual(acc._verified_session_keys(), {("claude", "orca-worker")})

    def test_a_repeated_result_that_fails_drops_the_credit_after_a_read(self):
        # An error is sticky for a repeated tool id; the cached link must see it even
        # though the result map keeps the same size.
        acc = Accumulator()
        test_call, test_result = _shell("2026-06-01T12:01:00Z", "t-1", "pnpm test")
        _call, failed_result = _shell("2026-06-01T12:02:00Z", "t-1", "pnpm test", is_error=True)
        acc.begin_file("claude", "worker.jsonl")
        for event in _worker():
            acc.observe(event, None, None)
        acc.begin_file("claude", "coord.jsonl")
        for event in _coordinator() + [test_call, test_result]:
            acc.observe(event, None, None)
        self.assertEqual(acc._verified_session_keys(), {("claude", "orca-worker")})
        acc.observe(failed_result, None, None)
        self.assertEqual(acc._verified_session_keys(), set())


# The inherited planning tests already run from their own module.
for _name in [n for n in vars(planning.TestOrcaDispatchPlanning) if n.startswith("test_")]:
    setattr(TestOrcaDispatchVerification, _name, None)


if __name__ == "__main__":
    unittest.main()
