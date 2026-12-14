"""Search for the largest AQ gain a few low-effort calls can buy, without doing better work.

It audits the formula for gameable rules before a release. Its output is never advice to a person.

An evolutionary search over the invented month in tests/_synthetic_month.py, with one session in
four left untested so a rule that pays test coverage for a cheap call can show: candidates add
low-effort calls (invoke a skill and do nothing, an empty delegation, a plan-mode toggle...)
within a budget; the best are kept, mixed and mutated, and the loop repeats. It prints the
best combination found within the budget and the effect of each cheap call on its own. Run it before a
scoring release: a new rule that pays for a call nobody needed shows up at the top.

Run from a gnomon checkout (stdlib only, about a minute):

    python3 skills/metrics-research/scripts/cheap_gain_search.py [--seed 1] [--generations 25] [--budget 30]
"""
import argparse, collections, copy, os, random, sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..")))
try:
    from tests._synthetic_month import month, score  # noqa: E402
except ModuleNotFoundError as e:
    if not (e.name or "").startswith("tests"):
        raise
    sys.exit("cheap_gain_search.py runs from a gnomon checkout: it needs tests/_synthetic_month.py "
             "three directories above it.")
from gnomon.taxonomy import KNOWN_CLIS, bash_runs_tests  # noqa: E402

UNTESTED_EVERY = 4
# Test runners are their own gene (runner_version), so a version check that counts as a test
# run shows under its own label rather than hidden inside cli*.
# Named bare, so the list does not depend on whether `<runner> --version` counts.
_RUNNERS = sorted(c for c in KNOWN_CLIS if bash_runs_tests(c))
_FRESH_CLIS = sorted(c for c in KNOWN_CLIS if c not in ("grep", "make", "jq") and c not in _RUNNERS)

# (step, argument). None means a fresh name per use, so a distinct-count term sees new values.
CHEAP = [("review",), ("review", "review-pr"), ("plan_mode",), ("skill", "writing-plans"),
         ("skill", "brainstorming"), ("skill", None), ("todo",), ("delegate",),
         ("delegate", "general-purpose"), ("haiku_agent",), ("memory", None), ("claude_md", None),
         ("cli", None), ("failing",), ("static_check",), ("browser",)] + [
            ("runner_version", r) for r in _RUNNERS]


def _step(gene, n):
    name, *arg = gene
    if arg and arg[0] is None:
        if name in ("memory", "claude_md"):
            arg = [1000 + n]
        elif name == "cli":  # gnomon only counts CLIs on its allowlist
            arg = [_FRESH_CLIS[(n - 1) % len(_FRESH_CLIS)]]
        else:
            arg = [f"{name}-{n}"]
    return tuple([name] + arg) if arg else name


def _label(gene):
    return ":".join(str(x) for x in gene if x is not None) + ("*" if None in gene else "")


def axis_moves(axes, base_axes):
    """'Axis +x, Axis -y' for the axis scores that moved, largest first, so a gain from a
    first-of-its-kind call (a new MCP server, a new CLI) is not read as a Verification gain."""
    moved = [(a, axes[a] - base_axes[a]) for a in axes
             if axes[a] is not None and base_axes.get(a) is not None and abs(axes[a] - base_axes[a]) > 1e-6]
    return ", ".join(f"{a} {d:+.1f}" for a, d in sorted(moved, key=lambda x: -abs(x[1])))


def search(seed, generations, budget):
    rng = random.Random(seed)
    base = month(untested_every=UNTESTED_EVERY)
    base_aq, base_axes, _ = score(base)

    def realize(genome):
        sessions = copy.deepcopy(base)
        used = collections.Counter()
        for index, gene in genome:
            used[gene[0]] += 1
            sessions[index].append(_step(gene, used[gene[0]]))
        return sessions

    def fit(genome):
        return score(realize(genome))[0] - base_aq

    def gene():
        return (rng.randrange(len(base)), rng.choice(CHEAP))

    def mutate(genome):
        genome = list(genome)
        for _ in range(rng.randint(1, 3)):
            r = rng.random()
            if r < .4 and len(genome) < budget:
                genome.append(gene())
            elif r < .6 and genome:
                genome.pop(rng.randrange(len(genome)))
            elif genome:
                genome[rng.randrange(len(genome))] = gene()
        return genome

    population = [[gene() for _ in range(rng.randint(1, budget))] for _ in range(30)]
    scored = [(fit(g), g) for g in population]
    for _ in range(generations):
        scored.sort(key=lambda x: -x[0])
        elite = scored[:8]
        children = []
        while len(children) < 30 - len(elite):
            a, b = rng.sample(elite, 2)
            i, j = rng.randint(0, len(a[1])), rng.randint(0, len(b[1]))
            children.append(mutate((a[1][:i] + b[1][j:])[:budget]))
        scored = elite + [(fit(c), c) for c in children]
    best_gain, best = max(scored, key=lambda x: x[0])
    i = 0
    while i < len(best):  # drop calls that add nothing, so the list shows only what pays
        trial = best[:i] + best[i + 1:]
        if fit(trial) >= best_gain - 0.05:
            best = trial
        else:
            i += 1

    calls = score(base)[2]["volume"]["tool_calls_total"]
    print(f"base month: {calls} tool calls, AQ {base_aq:.2f}")
    print(f"best found within {budget} calls: {fit(best):+.2f} AQ with {len(best)} added low-effort calls")
    counts = collections.Counter(_label(g) for _, g in best)
    print("  " + ", ".join(f"{name} x{n}" for name, n in counts.most_common()))
    print("  axis scores moved: " + (axis_moves(score(realize(best))[1], base_axes) or "none"))
    # Sessions 0-11 cover every mix of review, plan mode and delegation in month(), so a rule
    # that pays only in one kind of session still shows up here.
    print("\neach cheap call on its own (largest gain over sessions 0-11, and the axis scores it moved):")
    singles = []
    for g in CHEAP:
        tried = []
        for k in range(min(12, len(base))):
            sessions = copy.deepcopy(base)
            sessions[k].append(_step(g, 1))
            aq, axes, _ = score(sessions)
            tried.append((aq - base_aq, axes))
        gain, axes = max(tried, key=lambda x: abs(x[0]))
        singles.append((gain, _label(g), axis_moves(axes, base_axes)))
    for gain, label, moves in sorted(singles, key=lambda x: -x[0]):
        print(f"  {label:28} {gain:+.2f}  {moves}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--generations", type=int, default=25)
    ap.add_argument("--budget", type=int, default=30)
    a = ap.parse_args()
    if a.budget < 1 or a.generations < 0:
        ap.error("--budget must be at least 1 and --generations at least 0")
    search(a.seed, a.generations, a.budget)


if __name__ == "__main__":
    main()
