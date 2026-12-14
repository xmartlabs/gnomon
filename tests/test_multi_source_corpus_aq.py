"""End-to-end coverage of the MULTI-SOURCE corpus AQ, driven through the CLI.

The golden vectors (tests/fixtures/scoring_vectors.json) cannot cover this. They enter at
`score_by_source`, which scores each source's slice through `stats_from_scoring_block` — a
shaper that reconstructs one source at a time and never assembles a merged corpus. So every
vector case is single-source by construction, however many sources the input carries.

The merged corpus is assembled in exactly one place: `gnomon/cli/local.py`, which pools every
source's accumulator into one stats dict and calls `compute_aq` on it (and again per rolling
bucket). That is the only path where a rate's numerator and denominator are summed across
sources, which is precisely where the cross-source denominator bug lived — and it had no test.
These run the real CLI over two real transcript corpora with deliberately opposite session
shapes (few dense Claude sessions, many one-shot Codex sessions) and pin the merged reading.
"""
import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock
from tests._clock import legacy_all_history

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import paxel


def _claude_rows(sessions, calls_per_session, review_calls_in_first_session, day=10):
    """`sessions` dense Claude sessions, each running `calls_per_session` tools. The first
    `review_calls_in_first_session` calls of session 0 invoke a review Skill
    (`verify-changes`, recognised by `_is_review_skill_name`) instead of a plain Read, so
    Verification's review-skill rate term (its only remaining per-tool-call rate as of v18 --
    the test-run half is a per-session coverage fraction now, not a rate) has a real
    numerator while every other call stays inert."""
    rows = []
    for s in range(sessions):
        sid = f"claude-{s}"
        cwd = "/Users/demo/proj"
        for i in range(calls_per_session):
            # One call per minute, rolled over into hours: a bare `{i:02d}` minute field
            # silently emitted invalid timestamps (and dropped the calls) past i=59, which
            # capped this fixture at 60 calls/session however many were requested.
            minute_of_day = s * calls_per_session + i
            ts = (f"2026-03-{day:02d}T{minute_of_day // 60:02d}:"
                  f"{minute_of_day % 60:02d}:00.000Z")
            tool, tool_input = "Read", {"file_path": "/Users/demo/proj/a.py"}
            if s == 0 and i < review_calls_in_first_session:
                tool, tool_input = "Skill", {"skill": "verify-changes"}
            rows.append({"type": "user", "sessionId": sid, "cwd": cwd, "timestamp": ts,
                         "message": {"role": "user", "content": "please keep going"}})
            rows.append({"type": "assistant", "sessionId": sid, "cwd": cwd, "timestamp": ts,
                         "message": {"role": "assistant", "model": "claude-opus-4-8",
                                     "content": [{"type": "tool_use", "name": tool,
                                                  "input": tool_input}]}})
            rows.append({"type": "user", "sessionId": sid, "cwd": cwd, "timestamp": ts,
                         "message": {"role": "user", "content": [
                             {"type": "tool_result", "content": "ok", "is_error": False}]}})
    return rows


def _codex_rows(index, calls):
    """One short `codex exec`-shaped session: a handful of tool calls, no test runs."""
    rows = [
        {"type": "session_meta", "timestamp": f"2026-03-12T{index % 24:02d}:00:00Z",
         "payload": {"id": f"codex-{index}", "cwd": "/x"}},
        {"type": "turn_context", "timestamp": f"2026-03-12T{index % 24:02d}:00:01Z",
         "payload": {"model": "gpt-5.4"}},
        {"type": "response_item", "timestamp": f"2026-03-12T{index % 24:02d}:00:02Z",
         "payload": {"type": "message", "role": "user",
                     "content": [{"type": "input_text", "text": "one shot please"}]}},
    ]
    for i in range(calls):
        ts = f"2026-03-12T{index % 24:02d}:{i + 3:02d}:00Z"
        rows.append({"type": "response_item", "timestamp": ts,
                     "payload": {"type": "function_call", "name": "shell",
                                 "call_id": f"c{index}-{i}",
                                 "arguments": json.dumps({"command": ["ls", "-la"]})}})
        rows.append({"type": "response_item", "timestamp": ts,
                     "payload": {"type": "function_call_output", "call_id": f"c{index}-{i}",
                                 "output": "ok"}})
    return rows


class TestMultiSourceCorpusAq(unittest.TestCase):
    """Both sources merged into ONE corpus, scored by the real CLI."""

    @classmethod
    def setUpClass(cls):
        cls._tmp = []
        claude_dir = cls._mkdtemp("claude-")
        sess_dir = os.path.join(claude_dir, "proj-x")
        os.makedirs(sess_dir, exist_ok=True)
        with open(os.path.join(sess_dir, "session.jsonl"), "w", encoding="utf-8") as fh:
            # v18 moved Verification's test half from a per-CALL rate to a per-SESSION
            # coverage fraction (no rate term left to pool by tool-call volume at all --
            # this fixture has no Edit/Write anywhere, so eligible_change_sessions stays 0
            # and coverage is N/A for both sources). review_skills is Verification's only
            # remaining per-tool-call rate, so it is what this fixture now exercises: 2
            # review-Skill invocations in 700 Claude tool calls keeps Claude's own rate
            # (2/700 ≈ 0.00286) BELOW REVIEW_SKILLS_PER_CALL_TARGET (0.004), so the merged
            # reading is an unsaturated number and the arithmetic stays visible.
            #
            # Both sources are sized so every slice clears aq.py's rate evidence floor
            # (RATE_MIN_EXPECTED_AT_TARGET): the review-skill target implies >250 tool calls,
            # and the earlier fixture gave Claude only 200, so its (measured zero) review
            # term was dropped on the slice while the pooled corpus kept it -- comparing a
            # one-term slice against a two-term merged axis. Rates are unchanged (still one
            # unsaturated Claude review-skill rate, still no codex review skills); only the
            # denominators grew, to 175 and 10 calls/session against the 39-179
            # calls/session real corpora span documented in aq.py.
            for r in _claude_rows(sessions=4, calls_per_session=175,
                                  review_calls_in_first_session=2):
                fh.write(json.dumps(r) + "\n")
        codex_dir = cls._mkdtemp("codex-")
        for i in range(30):
            with open(os.path.join(codex_dir, f"s{i}.jsonl"), "w", encoding="utf-8") as fh:
                for r in _codex_rows(i, calls=10):
                    fh.write(json.dumps(r) + "\n")
        cls.stats, cls.summary = cls._run(claude_dir, codex_dir)

    @classmethod
    def tearDownClass(cls):
        for path in cls._tmp:
            shutil.rmtree(path, ignore_errors=True)

    @classmethod
    def _mkdtemp(cls, prefix):
        path = tempfile.mkdtemp(prefix="gnomon-multisource-" + prefix)
        cls._tmp.append(path)
        return path

    @classmethod
    def _run(cls, claude_dir, codex_dir):
        empty = cls._mkdtemp("empty-")
        out = cls._mkdtemp("out-")
        overrides = dict(
            BASE=claude_dir, CODEX_DIR=codex_dir, GEMINI_DIR=empty, PI_DIR=empty,
            ANTIGRAVITY_CLI_DIR=empty, ANTIGRAVITY_IDE_DIR=empty,
            ANTIGRAVITY_DB=os.path.join(empty, "nope.vscdb"),
            OPENCODE_DIR=empty, CURSOR_DIR=empty,
            CURSOR_DB=os.path.join(empty, "nope.vscdb"),
        )
        # The window is pinned in the past so the rolling recent-30d bucket is empty and the
        # published AQ is the raw full-window compute_aq, not a 65/35 blend of two of them.
        argv = ["paxel.py", "--include-low-volume", "--no-open", "--summary",
                "--since=2026-03-01", "--until=2026-03-31"]
        with legacy_all_history(), \
                mock.patch.multiple(paxel, OUT_DIR=out, **overrides), \
                mock.patch.object(sys, "argv", argv), \
                contextlib.redirect_stdout(io.StringIO()):
            paxel.main()
        with open(os.path.join(out, "stats.json"), encoding="utf-8") as fh:
            stats = json.load(fh)
        with open(os.path.join(out, "summary.json"), encoding="utf-8") as fh:
            summary = json.load(fh)
        return stats, summary

    def _axis(self, aq, pillar, axis):
        p = next(p for p in aq["pillars"] if p["name"] == pillar)
        return next(a for a in p["axes"] if a["name"] == axis)

    def test_the_corpus_really_is_two_sources_with_opposite_session_shapes(self):
        """Guard the fixture itself: if either source stopped landing in the corpus these
        assertions would keep passing against a single-source run and prove nothing."""
        by_source = self.stats["scoring_inputs_by_source"]
        self.assertEqual({"claude", "codex"}, {s for s, b in by_source.items()
                                               if (b["window"]["volume"]["total_sessions"])})
        claude = by_source["claude"]["window"]["volume"]
        codex = by_source["codex"]["window"]["volume"]
        self.assertGreater(claude["tool_calls_total"] / claude["total_sessions"],
                           5 * codex["tool_calls_total"] / codex["total_sessions"])
        self.assertGreater(codex["total_sessions"], claude["total_sessions"])

    def test_verification_is_not_scored_without_eligible_change_sessions(self):
        """S8 replaced the pooled per-call review rate with per-session coverage, so the
        dilution the old tests guarded (Codex one-shots inflating a pooled denominator) can
        no longer happen: one-shot sessions are not eligible change sessions and never
        enter the coverage denominator. This fixture has no eligible change session at
        all, so Verification is not applicable rather than scored from review volume."""
        self.assertEqual(self.stats["behavior"]["eligible_change_sessions"], 0)
        craft = next(p for p in self.stats["agentic"]["pillars"] if p["name"] == "Craft")
        self.assertIn("Verification", craft.get("not_applicable", []))

    def test_summary_publishes_per_source_and_aggregate_profiles(self):
        """score_by_source's multi-source branch, exercised from a real two-source run —
        the golden vectors only ever reach its single-source shaper."""
        profiles = self.summary["profiles_by_source"]
        self.assertEqual(set(profiles["by_source"]), {"claude", "codex"})
        self.assertIn("aq_diagnostic", profiles["aggregate"])
        self.assertEqual(profiles["aggregate"]["canonical_aq"], "profile.aq")
        self.assertEqual(set(profiles["aggregate"]["combination"]["weights"]),
                         {"claude", "codex"})


if __name__ == "__main__":
    unittest.main()
