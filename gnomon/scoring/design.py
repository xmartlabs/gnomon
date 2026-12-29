"""Design AQ: how a designer uses AI across the design process.

Blocks and habits come from the Xmartlabs Design team's "Gnomon para Design" practice map
(its own numbering, which has no 12 or 14). Principle inherited from the AQ: measure habits,
not volume. Every signal is a rate over the smallest pool of sessions where the habit could
show; a signal with no such session is not applicable and renormalized out, never scored 0.
All blocks weigh the same; tiers reuse the AQ floors.

MVP (heuristics v2): only ACTIVE_SIGNALS are scored. They measure how the designer works with
the AI (product context and the user given to it, and asking it for a review), not the classic
design process, and they do not depend on a specific tool. The other signals are still computed
into `signals`, so the Design team can switch them on again one at a time. Skills, MCPs,
subagents, autonomy and error recovery come from the developer AQ (aq.py) and are not repeated here.

Only Claude Code transcripts are read (designers use Claude Code, often inside Claude
Desktop). Prompt text and file contents are inspected locally; the summary block carries
numbers only.
"""
import json
import os
import re
import unicodedata
from collections import Counter
from datetime import datetime, timezone

from gnomon.scoring.aq import TIER_FLOORS

HEURISTICS_VERSION = "2"
MIN_TOOL_CALLS = 10          # a session needs this many tool calls to count
MIN_ELIGIBLE_SESSIONS = 5    # below this a month has no Design AQ, as with the AQ
MIN_SIGNAL_DENOMINATOR = 3   # a signal judged on fewer sessions is too noisy to score

# (block id, block name, [(signal key, label, what it proves, target, design_space)])
DESIGN_BLOCKS = (
    ("1", "Product framework", (
        ("1.context_before_ui", "Product context given first",
         "Before the first UI, the AI read or was told the brief, goals or product docs, "
         "or a product skill or a docs MCP was used.", 0.6, False),
        ("1.problem_framing", "Problem framed first",
         "The problem was framed as a hypothesis or current-state analysis before the UI.", 0.4, False),
        ("1.reusable_context", "Context not re-pasted",
         "Sessions start without re-pasting long context another session already had.", 0.9, False),
    )),
    ("2", "User understanding", (
        ("2.user_context", "Target user given",
         "The AI was told who the users are: personas, pain points or research.", 0.5, False),
        ("2.benchmark", "Benchmark used",
         "References were looked up (Mobbin, web search) or a benchmark was requested.", 0.3, False),
    )),
    ("3", "User journey & flow", (
        ("3.flow_mapped", "Flow mapped",
         "The user steps were mapped or a flowchart was generated.", 0.3, False),
    )),
    ("4", "Research synthesis", (
        ("4.synthesis_technique", "Synthesis technique",
         "Research material was analysed with a named technique (thematic, affinity, coding...).", 0.5, False),
        ("4.citations", "Sources cited",
         "The agent was asked to cite where each finding comes from.", 0.5, False),
    )),
    ("5", "Data driven", (
        ("5.data_before_decision", "Data before design",
         "Quantitative or qualitative data was read or used before the UI was built.", 0.3, False),
    )),
    ("6", "Ideation", (
        ("6.craft_first", "Sketch first",
         "A sketch, screenshot or Figma frame was given before generating the prototype.", 0.5, False),
        ("6.alternatives", "Alternatives compared",
         "Options were requested or compared with explicit pros and cons.", 0.4, False),
    )),
    ("7", "Information architecture", (
        ("7.structure_first", "Structure first",
         "Sections, navigation or a sitemap were worked out before the UI.", 0.25, False),
    )),
    ("8", "Storytelling / content first", (
        ("8.content_first", "Content first",
         "The message or copy was defined before the layout.", 0.4, False),
    )),
    ("9", "Prototypes", (
        ("9.reaches_code", "Reaches code",
         "Design work ended in HTML or working code, not only in a description.", 0.6, False),
        ("9.shared", "Shared for validation",
         "The prototype was shared, deployed or sent for feedback.", 0.3, True),
    )),
    ("10", "Review with AI", (
        ("10.review", "Asked the AI for a review",
         "The AI reviewed the work against good practices or accessibility (WCAG), "
         "or a review or audit skill or subagent ran.", 0.5, False),
        ("10.states", "Edge states covered",
         "Loading, empty or error states were designed or requested.", 0.6, False),
    )),
    ("11", "Design System AI-ready", (
        ("11.token_fidelity", "Tokens over raw values",
         "Share of style values written through tokens instead of raw colors.", 0.9, False),
        ("11.figma_variables", "Figma variables read",
         "Figma variables or components were read through the MCP, not eyeballed.", 0.5, False),
    )),
    ("13", "Verification & QA", (
        ("13.checks_before_handoff", "Checks before handoff",
         "Checks ran (space:check, ready-for-dev, tests, audits) in sessions that were handed off.", 0.6, True),
    )),
    ("15", "Documentation", (
        ("15.documented", "Rationale written",
         "Decisions, rationale or learnings were written to a document.", 0.3, False),
    )),
    ("16", "Review before rollout", (
        ("16.demo_tested", "Demo exercised",
         "The prototype was opened in a browser, screenshotted or smoke-tested before handoff.", 0.6, True),
    )),
)

SIGNAL_KEYS = tuple(s[0] for _, _, signals in DESIGN_BLOCKS for s in signals)

# The MVP: the only signals that reach the profile and the score.
ACTIVE_SIGNALS = frozenset({"1.context_before_ui", "1.reusable_context", "2.user_context",
                            "10.review"})

# ---- transcripts -------------------------------------------------------------------------

_HARNESS_RX = re.compile(
    r"<(system-reminder|local-command-[a-z]+|command-[a-z]+)>[\s\S]*?</\1>")


def _clean_prompt(text):
    return _HARNESS_RX.sub(" ", text).strip()


def parse_transcript(lines):
    """One Claude Code transcript (JSONL lines) -> ordered events, or None when empty.

    Events: ("prompt", text, has_image) | ("tool", name, input_dict) | ("skill", name).
    Slash-invoked skills only show up as per-turn `attributionSkill`; each skill counts
    once per session."""
    sid = start = None
    events, seen_skills = [], set()

    def add_skill(name):
        if isinstance(name, str) and name and name not in seen_skills:
            seen_skills.add(name)
            events.append(("skill", name))

    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if not isinstance(row, dict):
            continue
        sid = sid or (row.get("sessionId") if isinstance(row.get("sessionId"), str) else None)
        start = start or (row.get("timestamp") if isinstance(row.get("timestamp"), str) else None)
        add_skill(row.get("attributionSkill"))
        msg = row.get("message")
        if not isinstance(msg, dict):
            continue
        content = msg.get("content")
        if row.get("type") == "user" and row.get("isMeta") is not True:
            if isinstance(content, str):
                text = _clean_prompt(content)
                if text:
                    events.append(("prompt", text, False))
                continue
            if not isinstance(content, list):
                continue
            blocks = [b for b in content if isinstance(b, dict)]
            if any(b.get("type") == "tool_result" for b in blocks):
                continue          # tool results come back as user messages
            text = _clean_prompt("\n".join(
                b.get("text") or "" for b in blocks if b.get("type") == "text"))
            has_image = any(b.get("type") == "image" for b in blocks)
            if text or has_image:
                events.append(("prompt", text, has_image))
        elif row.get("type") == "assistant" and isinstance(content, list):
            for b in content:
                if (isinstance(b, dict) and b.get("type") == "tool_use"
                        and isinstance(b.get("name"), str)):
                    inp = b.get("input") if isinstance(b.get("input"), dict) else {}
                    events.append(("tool", b["name"], inp))
                    if b["name"] == "Skill":
                        add_skill(inp.get("skill"))
    if not events or not start:
        return None
    return {"id": sid or start, "start": start, "events": events}


def _parse_ts(iso):
    try:
        dt = datetime.fromisoformat(iso.replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def read_sessions(paths, since=None, until=None):
    """Parse the given Claude Code transcripts, keeping sessions that START in [since, until).
    Subagent sidechains are skipped: the parent session already records the launch."""
    sessions = []
    for fp in paths:
        if "/subagents/" in fp.replace("\\", "/"):
            continue
        try:
            # A transcript last written before the window can't hold a session inside it.
            if since and os.path.getmtime(fp) < since.timestamp():
                continue
            with open(fp, encoding="utf-8", errors="replace") as fh:
                session = parse_transcript(fh)
        except OSError:
            continue
        if session is None:
            continue
        ts = _parse_ts(session["start"])
        if ts is None or (since and ts < since) or (until and ts >= until):
            continue
        sessions.append(session)
    return sessions


# ---- lexicons (lower-cased, accents stripped; Spanish and English) ------------------------

def _fold(s):
    return "".join(c for c in unicodedata.normalize("NFD", s)
                   if unicodedata.category(c) != "Mn").lower()


_RX = {k: re.compile(v) for k, v in {
    "goals": r"\b(objetivos?|goals?|kpis?|metas?|business goals?|okrs?|brief(ing)?|prd|requerimientos|requirements|alcance|scope)\b",
    "framing": r"\b(hipotesis|hypothes[ie]s|problema|problem( statement)?|situacion actual|current state|as-is|pain ?points?|dolores?|creemos que|we believe)\b",
    "user": r"\b(usuari[oa]s?|users?|personas?|target|publico objetivo|audiencia|audience|pain ?points?|dolores?|empat(ia|hy)|jobs to be done|jtbd|research|investigacion)\b",
    "benchmark": r"\b(benchmark(ing)?|referentes?|referencias?|references?|competencia|competitors?|inspiracion|inspiration|mobbin|dribbble|como lo hace)\b",
    "flow": r"\b(user ?flow|flujo( de usuario)?|journey|recorrido|paso a paso|step[- ]by[- ]step|flowchart|diagrama de flujo|happy path)\b",
    "mermaid": r"\b(flowchart (td|lr|tb)|graph (td|lr|tb)|sequencediagram|journey\s*\n)",
    "research_material": r"\b(entrevistas?|interviews?|encuestas?|surveys?|respuestas|responses|transcripcion(es)?|transcripts?|card sorting|focus group|tests? de usabilidad|usability tests?)\b",
    "synthesis": r"\b(tematic[oa]|thematic|afinidad|affinity|codific(ar|acion)|coding|etiquet(ar|as)|tagging|clusters?|agrup(ar|a) (por|los)|guion de entrevista|interview (script|guide)|card sorting|tabula(r|ndo)|sintesis|synthesi[sz]e?)\b",
    "cite": r"\b(cita(r|me|la)?|cite|fuentes?|sources?|de donde sale|where (does|did) .* come from|evidencia|evidence|verbatim)\b",
    "data": r"\b(datos|data|metricas?|metrics?|analytics|conversion(es)?|retencion|retention|funnel|embudo|nps|kpis?|encuesta|survey)\b",
    "alternatives": r"\b(alternativas?|alternatives?|opciones|options|variantes?|variants?|pros y contras|pros and cons|pros/cons|compar(a|ar|e|ison)|trade-?offs?)\b",
    "ia": r"\b(arquitectura de (la )?informacion|information architecture|sitemap|mapa del sitio|navegacion|navigation|menu|secciones|sections|jerarquia de (contenido|secciones)|card sorting|taxonomia|taxonomy)\b",
    "content": r"\b(copy|copies|microcopy|contenido|content|mensaje|message|que queremos (comunicar|decir)|tono|tone of voice|headline|titulares?|storytelling|narrativa)\b",
    "states": r"\b(empty state|estado vacio|vacio|loading|cargando|skeleton|spinner|error state|estado de error|mensaje de error|sin resultados|no results|offline)\b",
    "review": r"\b(wcag|a11y|accesib(le|ilidad)|accessib(le|ility)|contraste|contrast|heuristic(a|as|s)?|nielsen|ley(es)? de ux|laws of ux|fitts|hick|jerarquia visual|visual hierarchy)\b",
    "rationale": r"\b(decisiones|decisions|racional(es)?|rationale|aprendizajes|learnings|por que elegimos|why we chose|next steps|proximos pasos)\b",
    "design_intent": r"\b(disen(o|ar)|design|pantalla|screen|prototip(o|ar)|prototype|mockup|wireframe|ui|ux|layout|figma|componente|component)\b",
    "handoff_prompt": r"\b(comparti(r|lo)|share|link|preview|deploy(ar)?|publica(r|lo)|handoff|entrega(r)?)\b",
}.items()}

_PRODUCT_SKILL = re.compile(r"(product|prd|brief|discovery|requirement)", re.I)
_DOCS_MCP = re.compile(
    r"^mcp__.*(notion|confluence|atlassian|jira|linear|drive|gdocs|google_docs|coda|clickup|asana)",
    re.I)
_CONTEXT_FILE = re.compile(r"(brief|prd|goals?|objetivos?|requirements?|requisitos|context|contexto|claude\.md|agents\.md|readme)", re.I)
_RESEARCH_FILE = re.compile(r"(\.(csv|xlsx|tsv)$)|(interview|entrevista|survey|encuesta|research|investigacion|insights?)", re.I)
_DATA_FILE = re.compile(r"(\.(csv|xlsx|tsv)$)|(data|analytics|metrics|metricas|kpi)", re.I)
_UI_FILE = re.compile(r"\.(html?|tsx|jsx|vue|svelte|css|scss)$", re.I)
_SPACE_PATH = re.compile(r"(^|/)(apps/)?space/|space\.config\.ts$")
_DOC_FILE = re.compile(r"\.(md|mdx)$", re.I)
_DOC_NAME = re.compile(r"(doc|decision|rationale|learning|aprendizaje|notes|notas|brief|adr|retro)", re.I)
_HANDOFF_SKILL = re.compile(r"^design-space:(share|feedback|ready-for-dev|to-production)$")
_REVIEW_SKILL = re.compile(r"(a11y|accessib|copy-review|ds-fidelity|state-coverage|impeccable|review|audit|critique|ready-for-dev)", re.I)
_CHECK_COMMAND = re.compile(r"(space:(check|smoke)|\blint\b|\btest\b|vitest|jest|playwright|axe|lighthouse|pa11y)", re.I)
_BROWSER_TOOL = re.compile(r"(playwright|chrome|browser|screenshot|preview|puppeteer)", re.I)
_BROWSER_COMMAND = re.compile(r"(agent-browser|playwright|space:smoke|screencapture|open https?://)", re.I)
_SHARE_COMMAND = re.compile(r"(vercel|netlify|gh pr create|surge|space:design)", re.I)
_FIGMA = re.compile(r"figma", re.I)
_FIGMA_FRAME = re.compile(r"figma.*(get_design_context|get_screenshot|get_image|get_metadata)", re.I)
_FIGMA_VARIABLES = re.compile(r"figma.*(variable|get_design_context|code_connect|design_system|get_styles)", re.I)
_BENCHMARK_TOOL = re.compile(r"mobbin|^WebSearch$|^WebFetch$", re.I)
_FLOW_TOOL = re.compile(r"figjam|generate_diagram", re.I)
_DATA_SKILL = re.compile(r"data.?driven", re.I)
_RAW_COLOR = re.compile(r"#[0-9a-f]{3,8}\b|rgba?\(|hsla?\(|-\[#", re.I)
_TOKEN_REF = re.compile(
    r"var\(--|\b(bg|text|border|ring|fill|stroke)-(primary|secondary|muted|accent|foreground|"
    r"background|destructive|card|popover|input|ring|border|surface|success|warning|danger|info)\b", re.I)
_WRITE_TOOLS = ("Write", "Edit", "MultiEdit", "NotebookEdit")


# ---- per-session facts --------------------------------------------------------------------

def _s(v):
    return v if isinstance(v, str) else ""


def _path(ev):
    if ev[0] != "tool":
        return ""
    inp = ev[2]
    return _s(inp.get("file_path") or inp.get("path") or inp.get("notebook_path"))


def _is_write(ev):
    return ev[0] == "tool" and ev[1] in _WRITE_TOOLS


def _written(ev):
    if ev[0] != "tool":
        return ""
    inp = ev[2]
    if isinstance(inp.get("edits"), list):
        return "\n".join(_s(e.get("new_string")) for e in inp["edits"] if isinstance(e, dict))
    return _s(inp.get("content")) or _s(inp.get("new_string")) or _s(inp.get("new_source"))


def _bash(ev):
    return _s(ev[2].get("command")) if ev[0] == "tool" and ev[1] == "Bash" else ""


def _is_ui_write(ev):
    if not _is_write(ev):
        return False
    p = _path(ev).replace("\\", "/")
    return bool(_UI_FILE.search(p) or _SPACE_PATH.search(p))


def _prompts(events):
    return _fold("\n".join(e[1] for e in events if e[0] == "prompt"))


def session_facts(session):
    ev = session["events"]
    tools = [e for e in ev if e[0] == "tool"]
    first_ui = next((i for i, e in enumerate(ev) if _is_ui_write(e)), -1)
    before = ev if first_ui == -1 else ev[:first_ui]
    after = ev if first_ui == -1 else ev[first_ui:]
    skills = [e[1] for e in ev if e[0] == "skill"]
    prompts_all = _prompts(ev)
    commands = "\n".join(_bash(e) for e in ev)
    uses_figma = any(_FIGMA.search(e[1]) for e in tools)
    prototype = first_ui != -1 or "design-space:new-prototype" in skills
    tokens = raw = 0
    for e in ev:
        if _is_ui_write(e):
            text = _written(e)
            tokens += len(_TOKEN_REF.findall(text))
            raw += len(_RAW_COLOR.findall(text))
    first_prompt = next((e[1] for e in ev if e[0] == "prompt"), "")
    return {
        "eligible": len(tools) >= MIN_TOOL_CALLS,
        "prototype": prototype,
        "design_intent": prototype or uses_figma or bool(_RX["design_intent"].search(prompts_all)),
        "uses_space": (any(n.startswith("design-space:") for n in skills)
                       or bool(re.search(r"space:(check|smoke|design)", commands))
                       or any(_path(e).endswith("space.config.ts") for e in ev)),
        "uses_figma": uses_figma,
        "handoff": (any(_HANDOFF_SKILL.search(n) for n in skills)
                    or bool(_SHARE_COMMAND.search(commands))
                    or (prototype and bool(_RX["handoff_prompt"].search(_prompts(after))))),
        "research": (_reads(ev, _RESEARCH_FILE)
                     or bool(_RX["research_material"].search(prompts_all))),
        "first_prompt": first_prompt,
        "before": before,
        "all": ev,
        "prompts_before": _prompts(before),
        "prompts_all": prompts_all,
        "skills": skills,
        "tokens": tokens,
        "raw": raw,
    }


def _reads(events, rx):
    return any(e[0] == "tool" and e[1] == "Read" and rx.search(_path(e)) for e in events)


def _any_tool(events, rx):
    return any(e[0] == "tool" and rx.search(e[1]) for e in events)


def _review_agent(events):
    return any(e[0] == "tool" and e[1] in ("Agent", "Task")
               and _REVIEW_SKILL.search(_s(e[2].get("subagent_type")) + " " + _s(e[2].get("description")))
               for e in events)


def _ran_checks(f):
    return (any(_REVIEW_SKILL.search(n) for n in f["skills"]) or _review_agent(f["all"])
            or any(_CHECK_COMMAND.search(_bash(e)) for e in f["all"]))


def _exercised_demo(f):
    return (_any_tool(f["all"], _BROWSER_TOOL)
            or any(_BROWSER_COMMAND.search(_bash(e)) for e in f["all"]))


def _documented(f):
    for e in f["all"]:
        if not _is_write(e):
            continue
        p = _path(e)
        if not _DOC_FILE.search(p) or p.lower().endswith("claude.md"):
            continue
        if _DOC_NAME.search(p) or _RX["rationale"].search(_fold(_written(e))):
            return True
    return False


def _product_context_first(f):
    before = f["before"]
    return (_reads(before, _CONTEXT_FILE) or bool(_RX["goals"].search(f["prompts_before"]))
            or any(e[0] == "skill" and _PRODUCT_SKILL.search(e[1]) for e in before)
            or _any_tool(before, _DOCS_MCP))


def _rate(pool, test):
    if not pool:
        return None
    return {"value": sum(1 for f in pool if test(f)) / len(pool), "denominator": len(pool)}


def _repasted(pool, long_chars=1500, prefix=300):
    """Long first prompts another session also opened with: context re-pasted, not reused."""
    groups = {}
    for i, f in enumerate(pool):
        if len(f["first_prompt"]) >= long_chars:
            groups.setdefault(f["first_prompt"][:prefix], []).append(i)
    return {i for g in groups.values() if len(g) > 1 for i in g}


def compute_signals(sessions):
    """One period of sessions -> (signals, counts). Signal values are rates in [0, 1] over the
    smallest relevant pool; None means the pool was empty (the habit had no chance to show)."""
    facts = [session_facts(s) for s in sessions]
    eligible = [f for f in facts if f["eligible"]]
    proto = [f for f in eligible if f["prototype"]]
    design = [f for f in eligible if f["design_intent"]]
    handoff = [f for f in proto if f["handoff"]]
    research = [f for f in eligible if f["research"]]
    figma = [f for f in eligible if f["uses_figma"]]
    repasted = _repasted(eligible)
    reused = [(i not in repasted) for i in range(len(eligible))]
    tokens = sum(f["tokens"] for f in eligible)
    refs = tokens + sum(f["raw"] for f in eligible)

    signals = {
        "1.context_before_ui": _rate(proto, _product_context_first),
        "1.problem_framing": _rate(proto, lambda f: bool(_RX["framing"].search(f["prompts_before"]))),
        "1.reusable_context": ({"value": sum(reused) / len(reused), "denominator": len(reused)}
                               if reused else None),
        "2.user_context": _rate(proto, lambda f: bool(_RX["user"].search(f["prompts_all"]))
                                or _reads(f["all"], _RESEARCH_FILE)),
        "2.benchmark": _rate(proto, lambda f: _any_tool(f["all"], _BENCHMARK_TOOL)
                             or bool(_RX["benchmark"].search(f["prompts_all"]))),
        "3.flow_mapped": _rate(proto, lambda f: bool(_RX["flow"].search(f["prompts_all"]))
                               or _any_tool(f["all"], _FLOW_TOOL)
                               or any(_is_write(e) and _RX["mermaid"].search(_fold(_written(e)))
                                      for e in f["all"])),
        "4.synthesis_technique": _rate(research, lambda f: bool(_RX["synthesis"].search(f["prompts_all"]))),
        "4.citations": _rate(research, lambda f: bool(_RX["cite"].search(f["prompts_all"]))),
        "5.data_before_decision": _rate(proto, lambda f: _reads(f["before"], _DATA_FILE)
                                        or bool(_RX["data"].search(f["prompts_before"]))
                                        or any(_DATA_SKILL.search(n) for n in f["skills"])),
        "6.craft_first": _rate(proto, lambda f: any(e[0] == "prompt" and e[2] for e in f["before"])
                               or _any_tool(f["before"], _FIGMA_FRAME)),
        "6.alternatives": _rate(proto, lambda f: bool(_RX["alternatives"].search(f["prompts_all"]))),
        "7.structure_first": _rate(proto, lambda f: bool(_RX["ia"].search(f["prompts_before"]))),
        "8.content_first": _rate(proto, lambda f: bool(_RX["content"].search(f["prompts_before"]))),
        "9.reaches_code": _rate(design, lambda f: f["prototype"]),
        "9.shared": _rate(proto, lambda f: f["handoff"]),
        "10.review": _rate(proto, lambda f: any(_REVIEW_SKILL.search(n) for n in f["skills"])
                           or _review_agent(f["all"])
                           or bool(_RX["review"].search(f["prompts_all"]))),
        "10.states": _rate(proto, lambda f: bool(_RX["states"].search(f["prompts_all"]))
                           or any(_is_ui_write(e) and _RX["states"].search(_fold(_written(e)))
                                  for e in f["all"])),
        "11.token_fidelity": {"value": tokens / refs, "denominator": refs} if refs else None,
        "11.figma_variables": _rate(figma, lambda f: _any_tool(f["all"], _FIGMA_VARIABLES)),
        "13.checks_before_handoff": _rate(handoff, _ran_checks),
        "15.documented": _rate(proto, _documented),
        "16.demo_tested": _rate(handoff, _exercised_demo),
    }
    counts = {"total": len(facts), "eligible": len(eligible), "prototype": len(proto),
              "design_space": sum(1 for f in eligible if f["uses_space"])}
    return signals, counts


# ---- scoring ------------------------------------------------------------------------------

def tier_for(score):
    return next(name for name, floor in TIER_FLOORS if score >= floor)


def _r1(x):
    return round(x, 1)


def score_design(signals, eligible_sessions):
    """Only ACTIVE_SIGNALS are scored; a block with none of them is left out. Each signal
    scores min(value / target, 1); a block is the mean of its scored signals;
    the Design AQ is the mean of the scored blocks x 100. Not-applicable signals (None, or
    judged on fewer than MIN_SIGNAL_DENOMINATOR sessions) are left out, never scored 0."""
    enough = eligible_sessions >= MIN_ELIGIBLE_SESSIONS
    blocks = []
    for block_id, name, all_defs in DESIGN_BLOCKS:
        defs = [d for d in all_defs if d[0] in ACTIVE_SIGNALS]
        if not defs:
            continue
        subs, not_applicable = [], []
        for key, label, proves, target, design_space in defs:
            s = signals.get(key)
            if not enough or not s or s["denominator"] < MIN_SIGNAL_DENOMINATOR:
                not_applicable.append({"key": key, "label": label})
                continue
            pct = min(s["value"] / target, 1.0)
            subs.append({"key": key, "label": label, "proves": proves,
                         "your_value": round(s["value"], 4), "target": target, "unit": "%",
                         "pct": _r1(pct * 100), "direction": "higher", "is_drag": pct < 0.5,
                         "denominator": s["denominator"], "design_space": design_space})
        for sub in subs:
            sub["weight"] = round(1 / len(subs), 4)
        score = (_r1(sum(min(x["your_value"] / x["target"], 1.0) for x in subs) / len(subs) * 100)
                 if subs else None)
        blocks.append({"id": block_id, "name": name, "score": score, "subs": subs,
                       "not_applicable": not_applicable})
    scored = [b for b in blocks if b["score"] is not None]
    for b in blocks:
        b["weight"] = round(1 / len(scored), 4) if b["score"] is not None else 0
    aq = _r1(sum(b["score"] for b in scored) / len(scored)) if scored else None
    return {"aq_0_100": aq, "tier": tier_for(aq) if aq is not None else None, "blocks": blocks}


def _usage(sessions, top=50):
    skills, servers = Counter(), Counter()
    for s in sessions:
        for e in s["events"]:
            if e[0] == "skill":
                skills[e[1]] += 1
            elif e[0] == "tool" and e[1].startswith("mcp__"):
                parts = e[1].split("__")
                if len(parts) > 1 and parts[1]:
                    servers[parts[1]] += 1
    return {"top_skills": [{"name": n, "calls": c} for n, c in skills.most_common(top)],
            "top_mcp_servers": [{"server": n, "calls": c} for n, c in servers.most_common(top)]}


def build_design_block(claude_paths, since=None, until=None):
    """The `design` block of summary.json for the run's window: raw signals, session counts,
    the scored Design AQ profile, and skill / MCP usage. Numbers and tool names only."""
    sessions = read_sessions(claude_paths, since, until)
    signals, counts = compute_signals(sessions)
    return {
        "heuristics_version": HEURISTICS_VERSION,
        "sessions": counts,
        "signals": signals,
        "profile": score_design(signals, counts["eligible"]),
        "usage": _usage(sessions),
    }
