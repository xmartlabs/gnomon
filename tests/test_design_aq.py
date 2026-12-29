import json
import os
import tempfile
import unittest
from datetime import datetime, timezone

from gnomon.scoring import design
from gnomon.scoring.design import (
    ACTIVE_SIGNALS, DESIGN_BLOCKS, SIGNAL_KEYS, build_design_block, compute_signals, parse_transcript,
    score_design, tier_for,
)


def _line(obj):
    return json.dumps(obj)


def _user(content, **extra):
    row = {"type": "user", "sessionId": "s1", "timestamp": "2026-11-03T10:00:00Z",
           "message": {"role": "user", "content": content}}
    row.update(extra)
    return _line(row)


def _tool_use(name, inp):
    return _line({"type": "assistant", "message": {"role": "assistant", "content": [
        {"type": "tool_use", "name": name, "input": inp}]}})


def _filler(n=10):
    return [("tool", "Grep", {"pattern": "p%d" % i}) for i in range(n)]


def _session(sid, events):
    return {"id": sid, "start": "2026-11-10T12:00:00Z", "events": list(events) + _filler()}


def _good_prototype(sid):
    """A designer who does things by the book, in Spanish."""
    return _session(sid, [
        ("prompt", "Leé el brief con los objetivos de negocio. Hipótesis: los usuarios "
                   "abandonan en el paso 2.", True),
        ("tool", "Read", {"file_path": "/w/app/docs/brief.md"}),
        ("prompt", "Definí el copy y el mensaje primero, y la navegación de secciones. "
                   "Dame 3 alternativas con pros y contras.", False),
        ("tool", "mcp__claude_ai_Mobbin__search", {"q": "checkout"}),
        ("tool", "Write", {"file_path": "/w/app/space/prototypes/checkout.tsx",
                           "content": '<div className="bg-primary text-foreground">'
                                      '{loading ? <Skeleton/> : empty ? "Sin resultados" : null}</div>'}),
        ("skill", "design-space:ready-for-dev"),
        ("tool", "Bash", {"command": "npm run space:smoke"}),
        ("skill", "design-space:share"),
        ("tool", "Write", {"file_path": "/w/app/docs/decisions/checkout.md",
                           "content": "Decisiones y aprendizajes"}),
    ])


def _rushed_prototype(sid):
    """A designer who jumps straight to UI with raw colors and nothing else."""
    return _session(sid, [
        ("prompt", "hacé una pantalla de login", False),
        ("tool", "Write", {"file_path": "/w/app/login.html",
                           "content": '<div style="color:#ff0000;background:#fff">Login</div>'}),
    ])


class ParseTranscriptTest(unittest.TestCase):
    def test_reads_prompts_images_tools_and_skills_in_order(self):
        s = parse_transcript([
            _user("<system-reminder>ignore me</system-reminder>Armá el prototipo"),
            _user([{"type": "text", "text": "mirá este boceto"}, {"type": "image", "source": {}}]),
            _tool_use("Skill", {"skill": "design-space:new-prototype"}),
            _user([{"type": "tool_result", "content": "ok"}]),
            _line({"type": "user", "isMeta": True, "attributionSkill": "design-space:new-prototype",
                   "message": {"content": "x"}}),
            _line({"type": "user", "isMeta": True, "attributionSkill": "ponytail:ponytail",
                   "message": {"content": "y"}}),
            "not json",
        ])
        self.assertEqual(s["id"], "s1")
        self.assertEqual(s["events"], [
            ("prompt", "Armá el prototipo", False),
            ("prompt", "mirá este boceto", True),
            ("tool", "Skill", {"skill": "design-space:new-prototype"}),
            ("skill", "design-space:new-prototype"),
            ("skill", "ponytail:ponytail"),
        ])

    def test_returns_none_without_conversation(self):
        self.assertIsNone(parse_transcript([_line({"type": "summary", "summary": "x"})]))


class ComputeSignalsTest(unittest.TestCase):
    def test_scores_habits_as_rates_over_prototype_sessions(self):
        signals, counts = compute_signals([_good_prototype("a"), _good_prototype("b"),
                                           _rushed_prototype("c"), _rushed_prototype("d")])
        self.assertEqual(counts, {"total": 4, "eligible": 4, "prototype": 4, "design_space": 2})
        half = {"value": 0.5, "denominator": 4}
        for key in ("1.context_before_ui", "2.user_context", "10.review", "1.problem_framing", "6.craft_first",
                    "6.alternatives", "8.content_first", "7.structure_first", "2.benchmark",
                    "10.states", "15.documented", "9.shared"):
            self.assertEqual(signals[key], half, key)
        # Checks and demo are judged only over sessions that were handed off.
        self.assertEqual(signals["13.checks_before_handoff"], {"value": 1.0, "denominator": 2})
        self.assertEqual(signals["16.demo_tested"], {"value": 1.0, "denominator": 2})
        # 4 token refs (2 sessions x bg-primary, text-foreground) vs 4 raw colors.
        self.assertEqual(signals["11.token_fidelity"], {"value": 0.5, "denominator": 8})

    def test_signal_is_none_when_nothing_gave_it_a_chance_to_show(self):
        signals, _ = compute_signals([_rushed_prototype("a")])
        self.assertIsNone(signals["4.synthesis_technique"])     # no research material
        self.assertIsNone(signals["11.figma_variables"])         # no Figma use
        self.assertIsNone(signals["13.checks_before_handoff"])   # nothing handed off
        self.assertEqual(sorted(signals), sorted(SIGNAL_KEYS))

    def test_a_product_skill_or_docs_mcp_before_the_ui_is_product_context(self):
        def proto(sid, *before):
            return _session(sid, list(before) + [
                ("prompt", "armá la pantalla", False),
                ("tool", "Write", {"file_path": "/w/a.html", "content": "<p>x</p>"})])
        signals, _ = compute_signals([
            proto("a", ("skill", "product-brief")),
            proto("b", ("tool", "mcp__claude_ai_Notion__fetch", {"id": "x"})),
            proto("c", ("tool", "mcp__claude_ai_Figma__get_screenshot", {})),
            proto("d"),
        ])
        self.assertEqual(signals["1.context_before_ui"], {"value": 0.5, "denominator": 4})

    def test_a_product_skill_after_the_first_ui_does_not_count(self):
        late = _session("a", [
            ("tool", "Write", {"file_path": "/w/a.html", "content": "<p>x</p>"}),
            ("skill", "product-brief"),
        ])
        self.assertEqual(compute_signals([late])[0]["1.context_before_ui"],
                         {"value": 0.0, "denominator": 1})

    def test_ignores_sessions_under_the_tool_call_floor(self):
        quick = {"id": "q", "start": "2026-11-01T00:00:00Z", "events": [("prompt", "hola", False)]}
        self.assertEqual(compute_signals([quick])[1]["eligible"], 0)

    def test_flags_long_context_re_pasted_at_the_start_of_several_sessions(self):
        pasted = "Contexto del proyecto: ".ljust(2000, "x")
        sessions = [_session("a", [("prompt", pasted, False)]),
                    _session("b", [("prompt", pasted, False)]),
                    _session("c", [("prompt", "corto", False)])]
        self.assertEqual(compute_signals(sessions)[0]["1.reusable_context"],
                         {"value": 1 / 3, "denominator": 3})


def _full(value):
    return {k: {"value": value, "denominator": 10} for k in SIGNAL_KEYS}


ACTIVE_BLOCKS = [b for b in DESIGN_BLOCKS if any(d[0] in ACTIVE_SIGNALS for d in b[2])]


class ScoreDesignTest(unittest.TestCase):
    def test_all_targets_met_is_100_and_elite_with_equal_block_weights(self):
        p = score_design(_full(1.0), 10)
        self.assertEqual((p["aq_0_100"], p["tier"]), (100.0, "Elite"))
        self.assertEqual(len(p["blocks"]), len(ACTIVE_BLOCKS))
        self.assertEqual({b["weight"] for b in p["blocks"]}, {round(1 / len(ACTIVE_BLOCKS), 4)})

    def test_only_the_mvp_signals_reach_the_profile(self):
        p = score_design(_full(1.0), 10)
        self.assertEqual([b["id"] for b in p["blocks"]], ["1", "2", "10"])
        keys = {x["key"] for b in p["blocks"] for x in b["subs"] + b["not_applicable"]}
        self.assertEqual(keys, set(ACTIVE_SIGNALS))
        # An inactive signal at zero does not move the score.
        signals = _full(1.0)
        signals["6.craft_first"] = {"value": 0.0, "denominator": 10}
        self.assertEqual(score_design(signals, 10)["aq_0_100"], 100.0)

    def test_not_applicable_signals_are_renormalized_out_not_scored_zero(self):
        signals = _full(1.0)
        signals["2.user_context"] = None
        signals["1.reusable_context"] = {"value": 0.0, "denominator": 2}   # under the floor
        p = score_design(signals, 10)
        self.assertEqual(p["aq_0_100"], 100.0)
        user = next(b for b in p["blocks"] if b["id"] == "2")
        self.assertIsNone(user["score"])
        self.assertEqual(user["weight"], 0)
        self.assertEqual(user["not_applicable"], [{"key": "2.user_context",
                                                   "label": "Target user given"}])
        product = next(b for b in p["blocks"] if b["id"] == "1")
        self.assertEqual([x["key"] for x in product["not_applicable"]], ["1.reusable_context"])

    def test_each_signal_is_capped_at_its_target(self):
        signals = _full(0.0)
        signals["1.context_before_ui"] = {"value": 1.0, "denominator": 10}   # target 0.6 -> 100
        signals["1.reusable_context"] = {"value": 0.45, "denominator": 10}   # target 0.9 -> 50
        block = next(b for b in score_design(signals, 10)["blocks"] if b["id"] == "1")
        self.assertEqual(block["score"], 75.0)

    def test_no_score_under_the_eligible_session_floor(self):
        p = score_design(_full(1.0), 4)
        self.assertIsNone(p["aq_0_100"])
        self.assertIsNone(p["tier"])

    def test_uses_the_aq_tier_floors(self):
        self.assertEqual([tier_for(x) for x in (88, 87.9, 75, 60, 45, 25, 0)],
                         ["Elite", "Advanced", "Advanced", "Proficient", "Adequate",
                          "Apprentice", "Novice"])


class BuildDesignBlockTest(unittest.TestCase):
    def test_reads_the_window_skips_subagents_and_carries_no_prompt_text(self):
        with tempfile.TemporaryDirectory() as root:
            def write(rel, lines):
                fp = os.path.join(root, rel)
                os.makedirs(os.path.dirname(fp), exist_ok=True)
                with open(fp, "w", encoding="utf-8") as fh:
                    fh.write("\n".join(lines))
                return fp

            lines = ([_user("Hipótesis secreta del cliente ACME")]
                     + [_tool_use("Grep", {"pattern": str(i)}) for i in range(10)]
                     + [_tool_use("Write", {"file_path": "/w/a.html", "content": "<p>x</p>"})])
            inside = write("proj/a.jsonl", lines)
            sub = write("proj/a/subagents/agent-1.jsonl", lines)
            outside = write("proj/b.jsonl", [l.replace("2026-11-03", "2026-09-03") for l in lines])
            block = build_design_block(
                [inside, sub, outside],
                datetime(2026, 11, 1, tzinfo=timezone.utc),
                datetime(2026, 12, 1, tzinfo=timezone.utc))

        self.assertEqual(block["sessions"], {"total": 1, "eligible": 1, "prototype": 1,
                                             "design_space": 0})
        self.assertEqual(block["heuristics_version"], design.HEURISTICS_VERSION)
        self.assertIsNone(block["profile"]["aq_0_100"])   # 1 session < floor
        self.assertNotIn("ACME", json.dumps(block))
        self.assertNotIn("a.html", json.dumps(block))


if __name__ == "__main__":
    unittest.main()
