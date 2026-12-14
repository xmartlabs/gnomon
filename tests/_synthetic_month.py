"""Invented months of agent work, folded through the real Accumulator and compute_aq.

The same path as test_verification_discipline_e2e.py, at the size of a real month: about 900
tool calls, so the per-call rate terms clear their evidence floors. On a much smaller month any
extra call can lift a dropped term back in, and every change then looks like a lever.
"""
import itertools
from unittest import mock

from gnomon.cli import accumulator as accumulator_module
from gnomon.cli.accumulator import Accumulator
from gnomon.scoring.aq import compute_aq

_NO_CHURN = {"repos_seen": 0, "repos_with_commits": 0, "insertions": 0, "deletions": 0,
             "churn": 0, "commits": 0, "per_repo": []}
_ids = itertools.count()


class _Clock:
    def __init__(self, day):
        self.day, self.sec = day, 0

    def ts(self):
        self.sec += 7
        h, r = divmod(self.sec, 3600)
        m, s = divmod(r, 60)
        return f"2026-07-{self.day:02d}T{8 + h:02d}:{m:02d}:{s:02d}.000Z"


def _row(kind, sid, clock, content):
    msg = {"role": kind, "content": content}
    if kind == "assistant":
        msg["model"] = "claude-sonnet-4-6"
    return {"type": kind, "sessionId": sid, "cwd": "/repo", "timestamp": clock.ts(),
            "isSidechain": False, "message": msg}


def _tool(sid, clock, name, inp, ok=True):
    tid = f"tu{next(_ids)}"
    return [_row("assistant", sid, clock, [{"type": "tool_use", "id": tid, "name": name, "input": inp}]),
            _row("user", sid, clock, [{"type": "tool_result", "tool_use_id": tid,
                                        "is_error": not ok, "content": "ok"}])]


# A step is a name, or a tuple of a name and its arguments: "test", ("review", "review-pr").
STEPS = {
    "prompt": lambda sid, c, text="please implement the change in the ticket": [_row("user", sid, c, text)],
    "read": lambda sid, c, i=0: _tool(sid, c, "Read", {"file_path": f"/repo/src/m{i}.py"}),
    "grep": lambda sid, c: _tool(sid, c, "Bash", {"command": "grep -rn handler src/"}),
    "write": lambda sid, c, i=0: _tool(sid, c, "Write", {"file_path": f"/repo/src/{sid}_{i}.py",
                                                          "content": "x\n" * 60}),
    "edit": lambda sid, c, i=0: _tool(sid, c, "Edit", {"file_path": f"/repo/src/{sid}_{i}.py",
                                                        "old_string": "a", "new_string": "b\n" * 30}),
    "test": lambda sid, c, ok=True: _tool(sid, c, "Bash", {"command": "uv run pytest -q"}, ok=ok),
    "commit_mentioning_jest": lambda sid, c: _tool(sid, c, "Bash",
                                                   {"command": 'git commit -m "fix flaky jest setup"'}),
    "review": lambda sid, c, skill="code-review": _tool(sid, c, "Skill", {"skill": skill}),
    "plan_mode": lambda sid, c: _tool(sid, c, "ExitPlanMode", {"plan": "1. a\n2. b\n3. c"}),
    "skill": lambda sid, c, name="some-skill": _tool(sid, c, "Skill", {"skill": name}),
    "todo": lambda sid, c: _tool(sid, c, "TodoWrite", {"todos": [
        {"content": f"step {k}", "status": "pending"} for k in range(4)]}),
    "delegate": lambda sid, c, kind="Explore": _tool(sid, c, "Agent", {
        "subagent_type": kind, "prompt": "look around", "description": "d"}),
    "haiku_agent": lambda sid, c: _tool(sid, c, "Agent", {
        "subagent_type": "general-purpose", "model": "haiku", "prompt": "summarize", "description": "d"}),
    "memory": lambda sid, c, k=0: _tool(sid, c, "mcp__mem0__add_memory", {"text": f"fact {k}",
                                                                          "memory_id": f"m{k}"}),
    "claude_md": lambda sid, c, k=0: _tool(sid, c, "Edit", {"file_path": "/repo/CLAUDE.md",
                                                             "old_string": "a", "new_string": f"rule {k}"}),
    "cli": lambda sid, c, name="jq": _tool(sid, c, "Bash", {"command": f"{name} --version"}),
    "failing": lambda sid, c: _tool(sid, c, "Bash", {"command": "make build"}, ok=False),
    "static_check": lambda sid, c: _tool(sid, c, "Bash", {"command": "npx tsc --noEmit"}),
    "runner_version": lambda sid, c, name="jest": _tool(sid, c, "Bash", {"command": f"{name} --version"}),
    "browser": lambda sid, c: _tool(sid, c, "mcp__playwright__browser_snapshot", {}),
}


def rows_for(sessions):
    rows = []
    for k, steps in enumerate(sessions):
        clock, sid = _Clock(1 + k % 28), f"s{k}"
        for step in steps:
            name, *args = step if isinstance(step, tuple) else (step,)
            rows += STEPS[name](sid, clock, *args)
    return rows


def score(sessions):
    """(unrounded AQ, {axis name: axis score}, corpus stats) for a list of sessions."""
    acc = Accumulator()
    acc.begin_file("claude", "/c/claude.jsonl")
    for row in rows_for(sessions):
        acc.observe(row, None, None)
    acc.end_file()
    with mock.patch.object(accumulator_module, "git_churn", lambda *a, **k: dict(_NO_CHURN)):
        stats = acc.to_corpus_stats(None, None, None)
    agentic = compute_aq(stats)
    axes = {a["name"]: a.get("score") for p in agentic["pillars"] for a in p["axes"]}
    return sum(p["weight"] / 100 * p["score"] for p in agentic["pillars"]), axes, stats


def month(sessions=60, untested_every=0):
    """A plausible month: every session changes code and runs tests; half review, a third plan,
    a quarter delegate, a fifth save a memory, and one in seven recovers from a failed command.

    With untested_every=n, one session in n (k = n-1, 2n-1, ...) runs no tests, so a rule that
    credits a cheap call with test coverage has room to show up."""
    out = []
    for k in range(sessions):
        s = ["prompt", "read", ("read", 1), ("read", 2), "grep", "grep", "write", ("write", 1),
             ("write", 2), "edit", ("edit", 1), "test", "read", "test"]
        if untested_every and k % untested_every == untested_every - 1:
            s = [x for x in s if x != "test"]
        if k % 2 == 0:
            s.append("review")
        if k % 3 == 0:
            s = ["prompt", "plan_mode", "todo"] + s[1:]
        if k % 4 == 0:
            s[4:4] = ["delegate", "delegate"]
        if k % 5 == 0:
            s.append(("memory", k))
        if k % 7 == 0:
            s += ["failing", "read"]
        out.append(s)
    return out


def replace(sessions, old, new):
    return [[new if step == old else step for step in s] for s in sessions]
