import { describe, it, expect } from "vitest";
import { explainAxis, orderByPointsLost, pillarSummary } from "@/lib/axis-guide";

// Signals as compute_aq emits them (gnomon/scoring/aq.py), trimmed to what the
// guide reads. Orchestration 9 of 33 points is a fill of 27: Apprentice.
const orchestration = {
  name: "Orchestration",
  weight: 33,
  score: 9,
  signals: { subagent_types: 2, fanout_median: 1, frequency: null, o_harn: 0 },
};

describe("pillarSummary", () => {
  it("returns the pillar's one-line summary from the docs data", () => {
    expect(pillarSummary("Breadth")).toMatch(/^How much of the agent toolkit a developer actually uses/);
  });

  it("returns null for a pillar the docs do not describe", () => {
    expect(pillarSummary("Vibes")).toBeNull();
  });
});

describe("explainAxis", () => {
  it("resolves the axis by the name the upload uses and carries its copy and docs page", () => {
    const e = explainAxis("Breadth", orchestration)!;
    expect(e.name).toBe("Orchestration");
    expect(e.pillar).toBe("Breadth");
    expect(e.thesis).toMatch(/^Does the developer split big work across subagents/);
    expect(e.why).toMatch(/^One agent working alone/);
    expect(e.improve).toMatch(/^Write the split into the prompt/);
    expect(e.docsUrl).toBe("https://xmartlabs.github.io/gnomon/metrics/breadth/orchestration/");
  });

  it("uses the docs' short name when the upload carries the long one", () => {
    const e = explainAxis("Breadth", { name: "Tool command (MCP + CLI)", weight: 28, score: 4.9, signals: {} })!;
    expect(e.name).toBe("Tool command");
  });

  it("places the person on the level ladder from the axis fill", () => {
    const e = explainAxis("Breadth", orchestration)!;
    expect(e.fill).toBe(27);
    expect(e.levelIndex).toBe(1);
    expect(e.ladder!.map((r) => r.level)).toEqual(["Novice", "Apprentice", "Adequate", "Proficient", "Advanced", "Elite"]);
    expect(e.ladder![1].looksLike).toBe("Delegation happens now and then, usually one subagent of one kind.");
    expect(e.ladder![2].floor).toBe(45);
  });

  it("gives the current level's next habit as the next move", () => {
    expect(explainAxis("Breadth", orchestration)!.nextMove).toBe(
      "Use a second subagent type, for example one to explore and one to review.",
    );
  });

  it("puts a level floor in that level, not the one below", () => {
    const e = explainAxis("Breadth", { ...orchestration, score: 33 * 0.45 })!;
    expect(e.levelIndex).toBe(2);
  });

  it("never rounds a person up into a level they have not reached", () => {
    // 14.7 of 33 is 44.5%: still Apprentice, and shown as 44 so the number agrees.
    const below = explainAxis("Breadth", { ...orchestration, score: 14.7 })!;
    expect(below.levelIndex).toBe(1);
    expect(below.fill).toBe(44);
    // 28.9 of 33 is 87.6%: Advanced, not Elite.
    expect(explainAxis("Breadth", { ...orchestration, score: 28.9 })!.levelIndex).toBe(4);
  });

  it("has no next move at the top of the ladder", () => {
    const e = explainAxis("Breadth", { ...orchestration, score: 33 })!;
    expect(e.fill).toBe(100);
    expect(e.levelIndex).toBe(5);
    expect(e.nextMove).toBeNull();
  });

  it("shows no ladder or next move for an axis the rubric does not score", () => {
    const e = explainAxis("Efficiency", { name: "Steering leverage", weight: 50, score: 50, signals: { actions_per_prompt: 8.9 } })!;
    expect(e.ladder).toBeNull();
    expect(e.nextMove).toBeNull();
    expect(e.terms).toEqual([
      expect.objectContaining({ name: "Actions per instruction", value: "8.9", progress: null }),
    ]);
  });

  it("returns null for an axis the docs no longer describe", () => {
    expect(explainAxis("Craft", { name: "Grounding", weight: 30, score: 27.9, signals: { planning_ratio: 0.93 } })).toBeNull();
  });

  it("reads every term from the upload's signals against its target, and says so when a term is missing", () => {
    const terms = explainAxis("Breadth", orchestration)!.terms;
    expect(terms.map((t) => t.name)).toEqual(["Delegation frequency", "Subagent variety", "Fan-out", "Team sessions"]);
    expect(terms[1]).toEqual({
      name: "Subagent variety",
      definition: "Number of distinct subagent types used in the month.",
      target: "full credit at 8 types",
      value: "2",
      progress: 0.25,
    });
    expect(terms[2]).toMatchObject({ value: "1", progress: 0.2 });
    // frequency was null (not measured) and Team sessions has no signal at all.
    expect(terms[0]).toMatchObject({ value: null, progress: null });
    expect(terms[3]).toMatchObject({ value: null, progress: null });
  });

  it("formats each kind of term the way its target is written", () => {
    const skill = explainAxis("Breadth", {
      name: "Skill fluency", weight: 22, score: 10.5,
      signals: { skills_distinct: 50, skills_total_per_call: 0.0045, process_skills_matched: false },
    })!.terms;
    expect(skill[0]).toMatchObject({ value: "50", progress: 1 });
    expect(skill[1]).toMatchObject({ value: "4.5 per 1,000 calls", progress: 0.5 });
    expect(skill[2]).toMatchObject({ value: "Not yet", progress: 0 });

    const recovery = explainAxis("Efficiency", {
      name: "Recovery", weight: 50, score: 45,
      signals: { recovery_ratio: 0.898, api_per_100_tools: 0.5 },
    })!.terms;
    expect(recovery[0]).toMatchObject({ value: "90%", progress: 0.898 });
    expect(recovery[1]).toMatchObject({ value: "0.5 per 100 calls", progress: 0.75 });

    const mix = explainAxis("Savvy", {
      name: "Model mix", weight: 50, score: 40,
      signals: {
        distinct_models: 4, offload_share: 0.15,
        routing: { state: "measured", successful_lower_tier_pairs: 1, eligible_completed_substantive_pairs: 5 },
      },
    })!.terms;
    expect(mix.map((t) => [t.value, t.progress])).toEqual([["4", 1], ["15%", 0.5], ["20%", 0.5]]);

    const unrouted = explainAxis("Savvy", {
      name: "Model mix", weight: 50, score: 40,
      signals: { distinct_models: 1, offload_share: 0, routing: { state: "unsupported", score: null } },
    })!.terms;
    expect(unrouted[2]).toMatchObject({ value: null });
  });
});

describe("orderByPointsLost", () => {
  it("lists the axis losing the most points first and flags only it", () => {
    const ordered = orderByPointsLost([
      { name: "Verification", weight: 40, score: 40 },
      { name: "Context Intelligence", weight: 30, score: 27.9 },
      { name: "Compounding", weight: 30, score: 15 },
    ]);
    expect(ordered.map((a) => [a.name, a.startHere])).toEqual([
      ["Compounding", true],
      ["Context Intelligence", false],
      ["Verification", false],
    ]);
  });

  it("keeps rubric order on a tie", () => {
    const ordered = orderByPointsLost([
      { name: "A", weight: 50, score: 40 },
      { name: "B", weight: 50, score: 40 },
    ]);
    expect(ordered.map((a) => a.name)).toEqual(["A", "B"]);
  });

  it("flags nothing when every axis is full", () => {
    const ordered = orderByPointsLost([
      { name: "Steering leverage", weight: 50, score: 50 },
      { name: "Recovery", weight: 50, score: 50 },
    ]);
    expect(ordered.some((a) => a.startHere)).toBe(false);
  });
});
