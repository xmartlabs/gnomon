"""skills/metrics-version-diff: score one corpus with two gnomon versions and diff them."""
import importlib.util
import json
import os
import sys
import tempfile
import unittest
from datetime import date
from unittest import mock
from pathlib import Path

# Run directly, the measure tests still import this checkout's gnomon.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

SCRIPTS = Path(__file__).resolve().parent.parent / "skills" / "metrics-version-diff" / "scripts"
SCRIPT = SCRIPTS / "compare.py"


def _load(path=SCRIPT, name="metrics_version_diff_compare"):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _measure(contract, aq, craft_axes, by_source=None, gstack=None):
    return {
        "contract": contract, "aq": aq, "tier": "Elite" if aq >= 88 else "Advanced",
        "pillars": [
            {"name": "Breadth", "weight": 30, "score": 90.0, "not_applicable": [],
             "axes": [{"name": "Skill fluency", "weight": 22, "score": 22.0, "normalized": 1.0,
                       "signals": {"skills_total": 755}}]},
            {"name": "Craft", "weight": 35, "score": sum(a["score"] for a in craft_axes),
             "not_applicable": [], "axes": craft_axes},
        ],
        "gstack": gstack or {"Execution": 8.0},
        "by_source": by_source or {},
        "sessions": 500,
    }


def _axis(name, score, signals):
    return {"name": name, "weight": 35, "score": score, "normalized": score / 35,
            "signals": signals}


BASE = _measure("19:19:19", 85, [
    _axis("Verification", 17.3, {"review_skills_per_call": 0.0008, "test_coverage": 0.4}),
    _axis("Grounding", 20.0, {"planning_ratio": 0.86}),
], by_source={"claude": 84, "codex": 70}, gstack={"Execution": 8.0, "Planning": 9.0})
HEAD = _measure("21:21:21", 88, [
    _axis("Verification", 27.3, {"review_coverage": 0.30, "test_coverage": 0.86}),
    _axis("Compounding", 26.0, {"compounding_writes": 567}),
], by_source={"claude": 87, "gemini": 60}, gstack={"Execution": 8.0, "Planning": 9.3})


class ResolveSpecTest(unittest.TestCase):
    def test_a_bare_ref_points_at_the_gnomon_repository(self):
        compare = _load()
        self.assertEqual(compare.resolve_spec("dhaka/e39h6-09-metrics-research-skill"),
                         "git+https://github.com/xmartlabs/gnomon@dhaka/e39h6-09-metrics-research-skill")
        self.assertEqual(compare.resolve_spec("main"),
                         "git+https://github.com/xmartlabs/gnomon@main")

    def test_package_specs_urls_and_local_paths_pass_through(self):
        compare = _load()
        with tempfile.TemporaryDirectory() as checkout:
            Path(checkout, "pyproject.toml").write_text("[project]\nname = 'gnomon-cli'\n")
            for spec in ("gnomon-cli==0.5.0", "git+https://example.com/fork@x", checkout):
                with self.subTest(spec):
                    self.assertEqual(compare.resolve_spec(spec), spec)


    def test_a_relative_checkout_path_becomes_absolute(self):
        compare = _load()
        with tempfile.TemporaryDirectory() as parent:
            os.mkdir(os.path.join(parent, "checkout"))
            Path(parent, "checkout", "pyproject.toml").write_text("[project]\n")
            here = os.getcwd()
            os.chdir(parent)
            try:
                self.assertEqual(compare.resolve_spec("checkout"),
                                 os.path.join(os.path.realpath(parent), "checkout"))
            finally:
                os.chdir(here)


    def test_built_distributions_and_setup_py_checkouts_are_paths(self):
        compare = _load()
        with tempfile.TemporaryDirectory() as parent:
            wheel = Path(parent, "gnomon_cli-0.6.0-py3-none-any.whl")
            sdist = Path(parent, "gnomon-cli-0.6.0.tar.gz")
            legacy = Path(parent, "legacy")
            for built in (wheel, sdist):
                built.write_bytes(b"")
            legacy.mkdir()
            Path(legacy, "setup.py").write_text("")
            for spec in (wheel, sdist, legacy):
                with self.subTest(spec.name):
                    self.assertEqual(compare.resolve_spec(str(spec)), str(spec))

    def test_a_ref_that_matches_a_plain_directory_stays_a_ref(self):
        compare = _load()
        with tempfile.TemporaryDirectory() as parent:
            os.mkdir(os.path.join(parent, "docs"))
            here = os.getcwd()
            os.chdir(parent)
            try:
                self.assertEqual(compare.resolve_spec("docs"),
                                 "git+https://github.com/xmartlabs/gnomon@docs")
            finally:
                os.chdir(here)


class WindowTest(unittest.TestCase):
    def test_a_closed_window_passes(self):
        _load().check_window("2026-11-01", "2026-11-30", today=date(2026, 12, 11))

    def test_a_window_that_reaches_today_is_refused(self):
        with self.assertRaisesRegex(ValueError, "before today"):
            _load().check_window("2026-12-01", "2026-12-11", today=date(2026, 12, 11))

    def test_the_cli_rejects_a_malformed_date_with_a_usage_error(self):
        with mock.patch("sys.stderr"), self.assertRaises(SystemExit) as raised:
            _load().main(["--base", "a", "--head", "b", "--since", "2026-11-01",
                          "--until", "not-a-date", "--out", "x"])
        self.assertEqual(raised.exception.code, 2)

    def test_a_reversed_window_is_refused(self):
        with self.assertRaisesRegex(ValueError, "after"):
            _load().check_window("2026-11-30", "2026-11-01", today=date(2026, 12, 11))


class DiffTest(unittest.TestCase):
    def setUp(self):
        self.diff = _load().diff_measures(BASE, HEAD)

    def test_headline_contract_aq_and_tier(self):
        self.assertEqual(self.diff["contract"], {"base": "19:19:19", "head": "21:21:21"})
        self.assertEqual(self.diff["aq"], {"base": 85, "head": 88, "delta": 3})
        self.assertEqual(self.diff["tier"], {"base": "Advanced", "head": "Elite"})

    def test_the_installed_commit_of_each_version_reaches_the_diff_and_the_markdown(self):
        compare = _load()
        sha = "1db348abd4de6a847b9f5b1e921760f2175856b0"
        diff = compare.diff_measures(dict(BASE, commit=None), dict(HEAD, commit=sha))
        self.assertEqual(diff["commit"], {"base": None, "head": sha})
        self.assertIn("Commit - -> 1db348abd4de.", compare.render_markdown(diff))

    def test_markdown_skips_the_commit_line_when_neither_version_has_one(self):
        self.assertNotIn("Commit", _load().render_markdown(self.diff))

    def test_axes_carry_status_and_aq_impact_sorted_by_size(self):
        axes = {(a["pillar"], a["name"]): a for a in self.diff["axes"]}
        self.assertEqual(axes[("Craft", "Grounding")]["status"], "removed")
        self.assertEqual(axes[("Craft", "Compounding")]["status"], "added")
        self.assertEqual(axes[("Breadth", "Skill fluency")]["status"], "same")
        verification = axes[("Craft", "Verification")]
        self.assertEqual(verification["status"], "changed")
        self.assertAlmostEqual(verification["delta"], 10.0)
        self.assertAlmostEqual(verification["aq_impact"], 3.5)  # 10 points x 35% pillar weight
        self.assertAlmostEqual(axes[("Craft", "Grounding")]["aq_impact"], -7.0)
        impacts = [abs(a["aq_impact"]) for a in self.diff["axes"]]
        self.assertEqual(impacts, sorted(impacts, reverse=True))

    def test_signals_report_changed_added_and_removed_keys(self):
        verification = next(a for a in self.diff["axes"] if a["name"] == "Verification")
        self.assertEqual(verification["signals"], {
            "changed": {"test_coverage": [0.4, 0.86]},
            "added": {"review_coverage": 0.30},
            "removed": {"review_skills_per_call": 0.0008},
        })

    def test_pillars_gstack_and_sources_line_up_by_name(self):
        craft = next(p for p in self.diff["pillars"] if p["name"] == "Craft")
        self.assertAlmostEqual(craft["delta"], 53.3 - 37.3)
        self.assertEqual(self.diff["gstack"]["Planning"]["delta"], 0.3)
        self.assertEqual(self.diff["by_source"]["claude"], {"base": 84, "head": 87, "delta": 3})
        self.assertEqual(self.diff["by_source"]["codex"], {"base": 70, "head": None, "delta": None})
        self.assertEqual(self.diff["by_source"]["gemini"], {"base": None, "head": 60, "delta": None})

    def test_sessions_per_source_line_up_so_a_drop_points_at_its_source(self):
        compare = _load()
        base = dict(BASE, source_sessions={
            "claude": {"sessions": 372, "change_sessions": 53},
            "codex": {"sessions": 59, "change_sessions": 34}})
        head = dict(HEAD, by_source={"claude": 86, "codex": 84}, source_sessions={
            "claude": {"sessions": 372, "change_sessions": 53},
            "codex": {"sessions": 14, "change_sessions": 1}})
        diff = compare.diff_measures(base, head)
        self.assertEqual(diff["source_sessions"]["codex"]["sessions"],
                         {"base": 59, "head": 14, "delta": -45})
        self.assertEqual(diff["source_sessions"]["claude"]["change_sessions"],
                         {"base": 53, "head": 53, "delta": 0})
        text = compare.render_markdown(diff)
        self.assertIn("| codex | 70 -> 84 | +14 | 59 -> 14 | 34 -> 1 |", text)
        self.assertIn("| claude | 84 -> 86 | +2 | 372 -> 372 | 53 -> 53 |", text)

    def test_a_source_on_one_side_or_without_counts_still_gets_a_row(self):
        compare = _load()
        # An older base may carry no per-source counts at all.
        head = dict(HEAD, source_sessions={"claude": {"sessions": 372, "change_sessions": 53}})
        text = compare.render_markdown(compare.diff_measures(BASE, head))
        self.assertIn("| claude | 84 -> 87 | +3 | - -> 372 | - -> 53 |", text)
        self.assertIn("| codex | 70 -> - | - | - -> - | - -> - |", text)
        self.assertIn("| gemini | - -> 60 | - | - -> - | - -> - |", text)

    def test_markdown_names_both_contracts_and_every_moved_axis(self):
        text = _load().render_markdown(self.diff)
        self.assertIn("19:19:19 -> 21:21:21", text)
        self.assertIn("AQ 85 -> 88 (+3)", text)
        for name in ("Verification", "Grounding", "Compounding"):
            self.assertIn(name, text)
        self.assertNotIn("| Breadth | Skill fluency |", text)  # unchanged axes stay out of the table


    def test_a_signal_move_without_a_score_move_is_not_a_changed_axis(self):
        compare = _load()
        head = json.loads(json.dumps(BASE))
        head["pillars"][0]["axes"][0]["signals"] = {"skills_total": 700}
        diff = compare.diff_measures(BASE, head)
        skill = [a for a in diff["axes"] if a["name"] == "Skill fluency"][0]
        self.assertEqual(skill["status"], "signals")
        markdown = compare.render_markdown(diff)
        self.assertNotIn("| Breadth | Skill fluency |", markdown)
        self.assertIn("skills_total: 755 -> 700 (score unchanged)", markdown)

    def test_axes_separate_the_axis_weight_from_the_normalized_value(self):
        compare = _load()
        head = json.loads(json.dumps(BASE))
        head["pillars"][1]["axes"][0].update(weight=47, score=0.4 * 47, normalized=0.4)
        diff = compare.diff_measures(BASE, head)
        verification = [a for a in diff["axes"] if a["name"] == "Verification"][0]
        self.assertEqual(verification["weight"], {"base": 35, "head": 47, "delta": 12})
        self.assertEqual(verification["normalized"]["head"], 0.4)
        self.assertIn("| Craft | Verification | changed | 35 -> 47 | 0.494 -> 0.4 |",
                      compare.render_markdown(diff))


class RunTest(unittest.TestCase):
    def test_runs_both_versions_in_their_own_environment_and_writes_the_diff(self):
        compare = _load()
        calls = []

        def fake_runner(command, cwd, capture_output, text):
            calls.append((command, cwd))
            out = command[command.index("--out") + 1]
            os.makedirs(out, exist_ok=True)
            measure = BASE if "gnomon-cli==0.5.0" in command else HEAD
            with open(os.path.join(out, "measure.json"), "w") as fh:
                json.dump(measure, fh)
            return type("Done", (), {"returncode": 0, "stdout": "", "stderr": ""})()

        with tempfile.TemporaryDirectory() as out:
            diff = compare.run("gnomon-cli==0.5.0", "main", "2026-11-01", "2026-11-30", out,
                               runner=fake_runner)
            self.assertTrue(os.path.isfile(os.path.join(out, "diff.json")))
            self.assertTrue(os.path.isfile(os.path.join(out, "diff.md")))
            for _, cwd in calls:
                # Checked while the workdir still exists: a gnomon package there would
                # shadow the installed version if -I were ever dropped.
                self.assertTrue(os.path.isdir(cwd))
                self.assertEqual(os.path.commonpath([os.path.realpath(cwd), os.path.realpath(out)]),
                                 os.path.realpath(out))
                self.assertFalse(os.path.exists(os.path.join(cwd, "gnomon")))
        self.assertEqual(diff["aq"]["delta"], 3)
        self.assertEqual(len(calls), 2)
        for command, cwd in calls:
            self.assertEqual(command[:4], ["uv", "run", "--no-project", "--refresh"])
            self.assertIn("--with", command)
            self.assertEqual(command[command.index("python"):command.index("python") + 2],
                             ["python", "-I"])
        self.assertIn("git+https://github.com/xmartlabs/gnomon@main", calls[0][0] + calls[1][0])

    def test_diff_json_names_versions_without_local_paths_or_url_credentials(self):
        compare = _load()

        def fake_runner(command, cwd, capture_output, text):
            out = command[command.index("--out") + 1]
            os.makedirs(out, exist_ok=True)
            measure = BASE if "secret-token" in " ".join(command) else HEAD
            with open(os.path.join(out, "measure.json"), "w") as fh:
                json.dump(measure, fh)
            return type("Done", (), {"returncode": 0, "stdout": "", "stderr": ""})()

        with tempfile.TemporaryDirectory() as checkout, tempfile.TemporaryDirectory() as out:
            Path(checkout, "pyproject.toml").write_text("[project]\nname = 'gnomon-cli'\n")
            base = "git+https://someone:secret-token@example.com/fork/gnomon@topic"
            compare.run(base, checkout, "2026-11-01", "2026-11-30", out, runner=fake_runner)
            written = Path(out, "diff.json").read_text()
            specs = json.loads(written)["specs"]
        self.assertNotIn("secret-token", written)
        self.assertNotIn("someone", written)
        self.assertNotIn(os.path.basename(checkout), written)
        self.assertEqual(specs["base"], "git+https://example.com/fork/gnomon@topic")
        self.assertEqual(specs["head"], "local checkout")

    def test_public_refs_and_package_pins_stay_readable_in_diff_json(self):
        compare = _load()
        self.assertEqual(compare.public_spec(compare.resolve_spec("main")),
                         "git+https://github.com/xmartlabs/gnomon@main")
        self.assertEqual(compare.public_spec("gnomon-cli==0.5.0"), "gnomon-cli==0.5.0")
        with tempfile.TemporaryDirectory() as tmp:
            wheel = Path(tmp, "gnomon_cli-0.6.0-py3-none-any.whl")
            wheel.write_text("")
            self.assertEqual(compare.public_spec(str(wheel)), "local distribution")

    def test_url_query_fragment_and_file_urls_never_reach_diff_json(self):
        compare = _load()
        self.assertEqual(
            compare.public_spec("git+https://example.com/gnomon@topic?token=abc#frag=xyz"),
            "git+https://example.com/gnomon@topic")
        self.assertEqual(compare.public_spec("git+ssh://git@example.com/fork/gnomon"),
                         "git+ssh://example.com/fork/gnomon")
        self.assertEqual(compare.public_spec("FILE:///home/someone/gnomon.whl"), "local file")
        self.assertEqual(
            compare.public_spec("gnomon-cli @ git+https://someone:secret@example.com/gnomon?t=1"),
            "gnomon-cli @ git+https://example.com/gnomon")
        self.assertEqual(compare.public_spec("gnomon-cli @ file:///home/someone/gnomon"),
                         "local file")
        self.assertEqual(compare.public_spec("git+file:///home/someone/gnomon"), "local file")

    def test_a_missing_uv_names_the_tool(self):
        compare = _load()

        def no_uv(command, cwd, capture_output, text):
            raise FileNotFoundError(2, "No such file or directory", "uv")

        with tempfile.TemporaryDirectory() as out:
            with self.assertRaisesRegex(RuntimeError, "needs uv"):
                compare.run("gnomon-cli==0.5.0", "main", "2026-11-01", "2026-11-30", out,
                            runner=no_uv)

    def test_a_failed_version_run_raises_with_its_error_output(self):
        compare = _load()

        def failing(command, cwd, capture_output, text):
            return type("Done", (), {"returncode": 2, "stdout": "",
                                     "stderr": "No solution found for gnomon-cli==9.9"})()

        with tempfile.TemporaryDirectory() as out:
            with self.assertRaises(RuntimeError) as raised:
                compare.run("gnomon-cli==9.9", "main", "2026-11-01", "2026-11-30", out,
                            runner=failing)
        self.assertIn("No solution found", str(raised.exception))



class MeasureTest(unittest.TestCase):
    """measure.py reads gnomon's own output; these run it against this checkout's gnomon."""

    STATS = {
        "corpus": {"sources": {"claude": {}}},
        "volume": {"total_sessions": 3, "total_prompts": 4, "tool_calls_total": 100,
                   "thinking_blocks": 12},
        "velocity": {"active_hours": 1, "tool_churn_edit_write": 100},
        "behavior": {
            "planning_ratio_explore_to_doing": 0.2, "delegate_actions": 0,
            "background_tasks": 0, "eligible_change_sessions": 0,
            "planned_eligible_sessions": 0, "ordered_facts_state": "unmeasured",
            "shell_test_runs": 0, "iteration_depth_mean": 2, "iteration_depth_p90": 3,
            "files_hammered_over_15x": 0, "error_rate_per_100_tools": 0,
        },
        "stack": {"skills_all": [], "top_skills": [], "models": []},
        "tools": {},
        "scoring_inputs_by_source": {
            "claude": {"window": {"volume": {"total_sessions": 2},
                                  "behavior": {"eligible_change_sessions": 1}}},
            "codex": {"window": {"volume": {"total_sessions": 1}, "behavior": {}}},
        },
    }

    def setUp(self):
        self.measure = _load(SCRIPTS / "measure.py", "metrics_version_diff_measure")

    def test_the_measure_mirrors_compute_aq_and_the_per_source_summary(self):
        from gnomon.scoring.aq import compute_aq
        # The smallest stats both compute_aq and compute_scores accept (same shape as
        # tests/test_planning_session_scope.py).
        stats = self.STATS
        summary = {"profiles_by_source": {"by_source": {
            "claude": {"aq": {"aq_0_100": 81}}, "codex": {"aq": {"aq_0_100": 64}}}}}
        result = self.measure.build(stats, summary, "2026-11-01", "2026-11-30")
        aq = compute_aq(stats)
        self.assertEqual(result["aq"], aq["aq_0_100"])
        self.assertEqual(result["contract"], aq["score_contract_id"])
        self.assertEqual(result["sessions"], 3)
        self.assertEqual(result["by_source"], {"claude": 81, "codex": 64})
        self.assertEqual(result["source_sessions"], {
            "claude": {"sessions": 2, "change_sessions": 1},
            "codex": {"sessions": 1, "change_sessions": None}})
        self.assertEqual(result["window"], {"since": "2026-11-01", "until": "2026-11-30"})
        expected = [(p["name"], a["name"], a["weight"], a["score"], a["normalized_score"])
                    for p in aq["pillars"] for a in p["axes"]]
        actual = [(p["name"], a["name"], a["weight"], a["score"], a["normalized"])
                  for p in result["pillars"] for a in p["axes"]]
        self.assertEqual(actual, expected)
        self.assertTrue(all(n is not None for *_, n in actual))
        self.assertEqual(set(result["gstack"]), {"Execution", "Planning", "Engineering"})

    def test_a_git_install_reports_the_commit_uv_resolved(self):
        sha = "1db348abd4de6a847b9f5b1e921760f2175856b0"
        direct_url = json.dumps({"url": "https://github.com/xmartlabs/gnomon",
                                 "vcs_info": {"vcs": "git", "requested_revision": "main",
                                              "commit_id": sha}})
        self.assertEqual(self.measure.commit_from_direct_url(direct_url), sha)

    def test_a_local_or_pypi_install_reports_no_commit_and_never_its_path(self):
        local = json.dumps({"url": "file:///home/someone/gnomon", "dir_info": {}})
        self.assertIsNone(self.measure.commit_from_direct_url(local))
        self.assertIsNone(self.measure.commit_from_direct_url(None))
        self.assertIsNone(self.measure.commit_from_direct_url("not json"))
        odd = json.dumps({"vcs_info": {"commit_id": "/home/someone"}})
        self.assertIsNone(self.measure.commit_from_direct_url(odd))
        self.assertIsNone(self.measure.commit_from_direct_url(json.dumps({"vcs_info": "git"})))

    def test_installed_commit_reads_the_gnomon_cli_distribution(self):
        from importlib import metadata
        sha = "1db348abd4de6a847b9f5b1e921760f2175856b0"
        dist = mock.Mock()
        dist.read_text.return_value = json.dumps({"vcs_info": {"commit_id": sha}})
        with mock.patch.object(metadata, "distribution", return_value=dist) as found:
            self.assertEqual(self.measure.installed_commit(), sha)
        found.assert_called_once_with("gnomon-cli")
        dist.read_text.assert_called_once_with("direct_url.json")
        # A PyPI install has no direct_url.json; a missing distribution has nothing at all.
        dist.read_text.return_value = None
        with mock.patch.object(metadata, "distribution", return_value=dist):
            self.assertIsNone(self.measure.installed_commit())
        with mock.patch.object(metadata, "distribution",
                               side_effect=metadata.PackageNotFoundError("gnomon-cli")):
            self.assertIsNone(self.measure.installed_commit())

    def test_the_measure_carries_the_installed_commit(self):
        with mock.patch.object(self.measure, "installed_commit", return_value="abc1234"):
            result = self.measure.build(self.STATS, {}, "2026-11-01", "2026-11-30")
        self.assertEqual(result["commit"], "abc1234")

    def _gnomon_argv(self, *, has_release_check):
        seen = {}
        real_find_spec = importlib.util.find_spec

        def find_spec(name, *args, **kwargs):
            if name == "gnomon.cli.freshness" and not has_release_check:
                return None
            return real_find_spec(name, *args, **kwargs)

        with tempfile.TemporaryDirectory() as out:
            with mock.patch("gnomon.cli.gnomon_cli.main", lambda: seen.update(argv=list(sys.argv))), \
                    mock.patch.object(importlib.util, "find_spec", find_spec), \
                    mock.patch("sys.argv", list(sys.argv)), mock.patch.dict(os.environ):
                with self.assertRaises(SystemExit):
                    self.measure.main(["--since", "2026-11-01", "--until", "2026-11-30",
                                       "--out", out])
        return seen["argv"]

    def test_a_version_with_a_release_check_is_told_to_skip_it(self):
        # The measured version is rarely the latest release (a branch, a tag, an old
        # pin), and the run is unattended, so the check must not stop it.
        self.assertIn("--allow-stale-cli", self._gnomon_argv(has_release_check=True))

    def test_a_version_without_a_release_check_gets_no_unknown_flag(self):
        # gnomon 0.4.0 does not know the flag and would forward it to paxel.
        self.assertNotIn("--allow-stale-cli", self._gnomon_argv(has_release_check=False))

    def test_a_run_that_writes_nothing_never_reads_an_earlier_run(self):
        with tempfile.TemporaryDirectory() as out:
            for name in ("stats.json", "summary.json"):
                with open(os.path.join(out, name), "w") as fh:
                    json.dump({"volume": {"total_sessions": 999}}, fh)
            # measure.main sets sys.argv and BROWSER for gnomon; keep both inside this test.
            with mock.patch("gnomon.cli.gnomon_cli.main", lambda: None), \
                    mock.patch("sys.argv", list(sys.argv)), mock.patch.dict(os.environ):
                with self.assertRaisesRegex(SystemExit, "no stats.json"):
                    self.measure.main(["--since", "2026-11-01", "--until", "2026-11-30",
                                       "--out", out])
            for name in ("stats.json", "summary.json", "measure.json"):
                self.assertFalse(os.path.exists(os.path.join(out, name)), name)


if __name__ == "__main__":
    unittest.main()
