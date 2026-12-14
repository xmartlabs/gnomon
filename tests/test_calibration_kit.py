"""skills/metrics-research/scripts/calibration_kit.py on payloads built from the committed
fixtures (tests/fixtures/), so no real person's payload is needed."""
import contextlib
import copy
import importlib.util
import io
import json
import math
import os
import random
import re
import shutil
import tempfile
import unittest
from unittest import mock

from gnomon.scoring import aq, calibration
from tests.test_recompute_replay import (
    _ONE_MONTH_OVER_THE_CLAUDE_FIXTURE, _declaring_the_live_window, _run_summary,
)

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_spec = importlib.util.spec_from_file_location(
    "calibration_kit", os.path.join(_ROOT, "skills", "metrics-research", "scripts", "calibration_kit.py"))
kit = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(kit)

NAMES = list(kit.TARGET_SIGNAL) + kit.EXTRA_TARGETS


def _behavior(payload):
    return payload["scoring_inputs_by_source"]["claude"]["window"]["behavior"]


class CalibrationKitTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        stats, cls.single = _run_summary(cls, ["claude"], _ONE_MONTH_OVER_THE_CLAUDE_FIXTURE)
        cls.profile_aq = cls.single["profile"]["aq"]["aq_0_100"]
        _, multi = _run_summary(cls, ["claude", "codex"])
        cls.multi = _declaring_the_live_window(multi)
        # The fixture has no change sessions, so give it some: tests covered in half, and
        # no review counter at all, which the scorer reads as "not measured".
        cls.covered = copy.deepcopy(cls.single)
        b = _behavior(cls.covered)
        b["eligible_change_sessions"], b["test_covered_change_sessions"] = 100, 50
        b.pop("review_covered_change_sessions")

    def run_main(self, files, *extra):
        d = tempfile.mkdtemp(prefix="calibration-kit-")
        self.addCleanup(shutil.rmtree, d, ignore_errors=True)
        for name, content in files.items():
            with open(os.path.join(d, name), "w", encoding="utf-8") as fh:
                fh.write(content if isinstance(content, str) else json.dumps(content))
        out, err = io.StringIO(), io.StringIO()
        with mock.patch("sys.argv", ["calibration_kit.py", d, "--mc", "50", "--boot", "40", *extra]), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            kit.main()
        return out.getvalue(), err.getvalue()

    def test_score_matches_the_published_aq(self):
        raw, r = kit.score(self.single)
        self.assertEqual(r["aq_0_100"], self.profile_aq)
        self.assertEqual(round(raw), self.profile_aq)

    def test_every_mapped_signal_exists_in_the_scorer(self):
        with open(aq.__file__, encoding="utf-8") as fh:
            source = fh.read()
        for target, (axis, key) in kit.TARGET_SIGNAL.items():
            self.assertTrue(hasattr(aq, target), target)
            self.assertIn(f'"{axis}"', source, target)
            # rate signals are built as f"{key}_per_call" (rate_facts), so the base key is what
            # appears literally in the scorer
            literal = key[:-len("_per_call")] if key.endswith("_per_call") else key
            self.assertIn(f'"{literal}"', source, target)

    def test_every_calibration_constant_is_moved_or_explained(self):
        moved = set(NAMES)
        self.assertFalse(moved & set(kit.NOT_MOVED), moved & set(kit.NOT_MOVED))
        self.assertEqual(moved | set(kit.NOT_MOVED), set(calibration.CALIBRATION_CONSTANT_NAMES))

    def test_signals_come_from_the_axes(self):
        self.assertIn(("Model mix", "distinct_models"), kit.signals(kit.score(self.single)[1]))
        self.assertEqual(kit.signals(kit.score(self.multi)[1]), {})

    def test_sensitivity_restores_every_target(self):
        before = {t: getattr(aq, t) for t in NAMES}
        kit.sensitivity(self.single, NAMES, 50, random.Random(1))
        self.assertEqual({t: getattr(aq, t) for t in NAMES}, before)

    def test_sensitivity_restores_every_target_when_scoring_fails(self):
        before = {t: getattr(aq, t) for t in NAMES}
        with mock.patch.object(kit, "score", side_effect=RuntimeError("boom")):
            with self.assertRaises(RuntimeError):
                kit.sensitivity(self.single, NAMES, 50, random.Random(1))
        self.assertEqual({t: getattr(aq, t) for t in NAMES}, before)

    def test_sensitivity_never_credits_a_partial_team_above_a_full_one(self):
        seen = []
        real = kit.score

        def spy(payload):
            seen.append(aq.HARNESS_BELOW_TEAM_CREDIT)
            return real(payload)

        with mock.patch.object(kit, "score", spy):
            kit.sensitivity(self.single, NAMES, 200, random.Random(1))
        self.assertLessEqual(max(seen), 1.0)
        self.assertGreater(max(seen), aq.HARNESS_BELOW_TEAM_CREDIT)

    def test_sensitivity_moves_the_static_check_credit_and_caps_it(self):
        seen = []
        real = kit.score

        def spy(payload):
            seen.append(aq.STATIC_CHECK_CREDIT)
            return real(payload)

        with mock.patch.object(kit, "score", spy):
            kit.sensitivity(self.covered, NAMES, 200, random.Random(1))
        self.assertLessEqual(max(seen), 1.0)
        self.assertLess(min(seen), aq.STATIC_CHECK_CREDIT)
        self.assertGreater(max(seen), aq.STATIC_CHECK_CREDIT)

    def test_the_threshold_is_the_chi_squared_quantile_for_all_targets_at_once(self):
        self.assertAlmostEqual(kit.chi2_7_quantile(0.95), 14.067, places=2)
        self.assertAlmostEqual(kit.noise_threshold(600, 1), 14.067 / 600, places=5)
        self.assertAlmostEqual(kit.noise_threshold(600, 18) * 600, kit.chi2_7_quantile(0.95 ** (1 / 18)), places=9)
        self.assertGreater(kit.noise_threshold(600, 18), kit.noise_threshold(600, 1))

    def test_a_person_with_no_effect_has_no_target_above_the_threshold_in_95_percent(self):
        n, runs, any_over, total = 200, 300, 0, 0.0
        noise = random.Random(3)
        with mock.patch.object(kit, "score", lambda p: (noise.gauss(0, 1), {})):
            for seed in range(runs):
                s = kit.sensitivity(self.single, NAMES, n, random.Random(seed))
                any_over += any(s[t] > kit.noise_threshold(n, len(NAMES)) for t in NAMES)
                total += s[kit.CONTROL]
        self.assertAlmostEqual(total / runs, (kit.BINS - 1) / n, delta=0.25 * (kit.BINS - 1) / n)
        self.assertLess(any_over / runs, 0.1)

    def test_sensitivity_skips_a_payload_no_target_moves(self):
        with mock.patch.object(kit, "score", return_value=(50.0, {})):
            self.assertIsNone(kit.sensitivity(self.single, NAMES, 50, random.Random(1)))

    def test_sensitivity_shares_are_fractions(self):
        s = kit.sensitivity(self.single, NAMES, 200, random.Random(1))
        self.assertTrue(all(0 <= v <= 1 for v in s.values()), s)
        self.assertGreater(max(s.values()), 0)

    def test_sensitivity_shares_do_not_depend_on_the_score_scale(self):
        real = kit.score
        plain = kit.sensitivity(self.single, NAMES, 200, random.Random(1))
        with mock.patch.object(kit, "score", lambda p: (10 * real(p)[0], real(p)[1])):
            scaled = kit.sensitivity(self.single, NAMES, 200, random.Random(1))
        for t in NAMES:
            self.assertAlmostEqual(plain[t], scaled[t], places=9, msg=t)

    def test_bootstrap_range_brackets_the_aq(self):
        point = kit.score(self.covered)[0]
        lo, hi = kit.bootstrap(self.covered, 100, random.Random(1))
        self.assertLessEqual(lo, point)
        self.assertGreaterEqual(hi, point)
        self.assertGreater(hi - lo, 0)

    def test_bootstrap_resamples_tested_and_static_only_sessions_together(self):
        payload = copy.deepcopy(self.covered)
        _behavior(payload)["static_only_change_sessions"] = 40
        seen = []
        real = kit.score

        def spy(p):
            b = _behavior(p)
            seen.append((b["test_covered_change_sessions"], b["static_only_change_sessions"]))
            return real(p)

        with mock.patch.object(kit, "score", spy):
            kit.bootstrap(payload, 200, random.Random(1))
        self.assertTrue(all(t + s <= 100 for t, s in seen), max(t + s for t, s in seen))
        self.assertGreater(len({s for _, s in seen}), 1)
        self.assertAlmostEqual(sum(s for _, s in seen) / len(seen), 40, delta=3)

    def test_bootstrap_keeps_an_absent_static_only_counter_absent(self):
        payload = copy.deepcopy(self.covered)  # an upload from before the counter existed
        _behavior(payload).pop("static_only_change_sessions", None)
        seen = []
        real = kit.score

        def spy(p):
            seen.append("static_only_change_sessions" in _behavior(p))
            return real(p)

        with mock.patch.object(kit, "score", spy):
            kit.bootstrap(payload, 40, random.Random(1))
        self.assertEqual(len(seen), 40)
        self.assertNotIn(True, seen)

    def test_bootstrap_leaves_static_only_alone_when_tested_is_absent(self):
        # The scorer ignores static-only sessions without a test-covered count, so there is
        # nothing to resample and the counter must reach the score unchanged.
        payload = copy.deepcopy(self.covered)
        _behavior(payload).pop("test_covered_change_sessions")
        _behavior(payload)["static_only_change_sessions"] = 40
        _behavior(payload)["review_covered_change_sessions"] = 30
        seen = []
        real = kit.score

        def spy(p):
            b = _behavior(p)
            seen.append((b.get("test_covered_change_sessions"), b["static_only_change_sessions"]))
            return real(p)

        with mock.patch.object(kit, "score", spy):
            kit.bootstrap(payload, 40, random.Random(1))
        self.assertEqual(set(seen), {(None, 40)})

    def test_bootstrap_caps_static_only_at_the_sessions_tested_leaves(self):
        # Malformed counts (tested + static-only above eligible) cannot both be drawn from one
        # set of sessions: static-only gets what tested leaves. (The scorer clamps the
        # weighted sum instead; this pins the kit's own rule.)
        payload = copy.deepcopy(self.covered)
        b = _behavior(payload)
        b["test_covered_change_sessions"], b["static_only_change_sessions"] = 80, 40
        seen = []
        real = kit.score

        def spy(p):
            c = _behavior(p)
            seen.append((c["test_covered_change_sessions"], c["static_only_change_sessions"]))
            return real(p)

        with mock.patch.object(kit, "score", spy):
            kit.bootstrap(payload, 200, random.Random(1))
        self.assertTrue(all(t + s <= 100 for t, s in seen))
        self.assertAlmostEqual(sum(s for _, s in seen) / len(seen), 20, delta=2)

    def test_the_month_to_month_ratio_is_the_95_percent_bound_of_a_difference(self):
        # A 95% range is 3.92 sd wide; two independent months differ by under 1.96 * sqrt(2) sd.
        self.assertAlmostEqual(kit.MONTH_DIFF_RATIO, 1.96 * math.sqrt(2) / 3.92)

    def test_the_workflow_doc_counts_the_targets_the_kit_moves(self):
        path = os.path.join(_ROOT, "skills", "metrics-research", "references", "workflow.md")
        with open(path) as fh:
            counts = [int(n) for n in re.findall(r"(\d+) targets", fh.read())]
        self.assertTrue(counts)
        self.assertEqual(set(counts), {len([t for t in NAMES if hasattr(aq, t)])})

    def test_bootstrap_has_no_range_without_session_shares(self):
        self.assertIsNone(kit.bootstrap(self.single, 40, random.Random(1)))

    def test_bootstrap_does_not_touch_the_payload(self):
        before = json.dumps(self.covered, sort_keys=True)
        kit.bootstrap(self.covered, 20, random.Random(1))
        self.assertEqual(json.dumps(self.covered, sort_keys=True), before)

    def test_main_skips_unreadable_files_and_keeps_multi_source(self):
        out, err = self.run_main({"a.json": self.single, "b.json": self.multi,
                                  "list.json": "[]", "broken.json": "{"})
        self.assertIn("payloads replayed: 2  refused: 2", out)
        self.assertIn("left out of table 1): 1", out)
        self.assertIn("skipped list.json: AttributeError", err)
        self.assertIn("skipped broken.json", err)
        self.assertIn(f"| a.json | {kit.score(self.single)[0]:.1f} | no session shares to resample |", out)
        self.assertIn("| b.json |", out)

    def test_main_prints_the_control_row_and_the_month_to_month_threshold(self):
        out, _ = self.run_main({"a.json": self.covered})
        self.assertIn(f"| {kit.CONTROL} |", out)
        self.assertIn(f"all {len(NAMES)} of a person's targets stay under", out)
        self.assertIn("less than about 0.7 times that width", out)
        self.assertIn("together in 95% of people at 50 draws", out)
        self.assertNotIn("1.4 times", out)

    def test_main_rejects_a_directory_with_no_payloads(self):
        with self.assertRaises(SystemExit) as cm, contextlib.redirect_stderr(io.StringIO()):
            self.run_main({})
        self.assertEqual(cm.exception.code, 2)

    def test_main_rejects_too_few_draws(self):
        with self.assertRaises(SystemExit) as cm, contextlib.redirect_stderr(io.StringIO()):
            self.run_main({"a.json": self.single}, "--mc", "0")
        self.assertEqual(cm.exception.code, 2)


if __name__ == "__main__":
    unittest.main()
