// Deterministic fake team — no randomness, so runs are reproducible and the
// Playwright gate can assert exact numbers. `pnpm seed` writes it ending at
// 2026-06; demo mode writes it ending at the current month.
import { DEMO_TEAMMATE } from "./demo";
import { makeSummary } from "./sample-summary";

// `top` is the pillar this person leads on, so the table's Top pillar column
// shows four different answers rather than whatever the fixture happens to rank
// first for everyone. `aq` maps months back from the latest one (0 is the
// latest, -1 the month before) to that month's AQ.
const PEOPLE = [
  { ...DEMO_TEAMMATE, scale: 1.0, top: "Craft", aq: { [-1]: 79, 0: 93 } },
  { email: "alan@example.com", name: "Alan Turing", scale: 0.86, top: "Efficiency", aq: { [-1]: 88, 0: 85 } },
  { email: "grace@example.com", name: "Grace Hopper", scale: 0.8, top: "Breadth", aq: { [-2]: 70, [-1]: 74, 0: 81 } },
  { email: "kat@example.com", name: "Katherine J.", scale: 0.65, top: "Savvy", aq: { 0: 66 } },
  // Deliberately low trajectory so the tier-distribution widget shows real
  // (not contrived) coverage across the bottom of the real 6-tier scale
  // instead of only the top 3 the other four people happen to land in.
  { email: "iris@example.com", name: "Iris Watson", scale: 0.3, top: "Breadth", aq: { [-2]: 20, [-1]: 30, 0: 46 } },
];

/**
 * Whether an address belongs to the fictional team. A visitor signing in with
 * one would share that person's row in their own copy and see the demo's
 * monthly reseed wipe their upload, so the demo turns those addresses away.
 */
export function isDemoTeamEmail(email: string): boolean {
  const norm = email.toLowerCase().trim();
  return PEOPLE.some((p) => p.email === norm);
}

// Same shape compute_aq writes: a pillar's weight is its share of AQ, each
// pillar's axes split 100 points by their own (effective) weights, an axis
// scores weight x normalized, and the pillar score (0-100) is the sum of its
// axes. The leader fills ~97% and the rest sit lower, so `topPillar` is
// unambiguous. Axis names are the real ones so the profile's axis sheet can
// explain them, and each carries signals consistent with its fill.
const PILLARS = [
  { name: "Breadth", weight: 30, axes: [["Orchestration", 33], ["Skill fluency", 22], ["Tool command (MCP + CLI)", 28], ["Discipline", 17]] },
  { name: "Craft", weight: 35, axes: [["Verification", 47], ["Context Intelligence", 27], ["Compounding", 26]] },
  { name: "Efficiency", weight: 20, axes: [["Steering leverage", 50], ["Recovery", 50]] },
  { name: "Savvy", weight: 15, axes: [["Model mix", 50], ["Token economy", 50]] },
] as const;

const round1 = (n: number) => Math.round(n * 10) / 10;
const round3 = (n: number) => Math.round(n * 1000) / 1000;

/** The signals compute_aq would publish for an axis filled to `f` (0-1). */
function signalsFor(axis: string, f: number): Record<string, unknown> {
  switch (axis) {
    case "Orchestration":
      return { subagent_types: Math.round(8 * f), fanout_median: Math.round(5 * f), frequency: round3(0.78 * f) };
    case "Skill fluency":
      return { skills_distinct: Math.round(40 * f), skills_total_per_call: round3(9 * f) / 1000, process_skills_matched: f > 0.5 };
    case "Tool command (MCP + CLI)":
      return { mcp_servers: Math.round(15 * f), clis: Math.round(40 * f) };
    case "Discipline":
      return { planning_practice_share: round3(0.3 * f) };
    case "Verification":
      return { test_coverage: round3(f), review_coverage: round3(f * 0.9) };
    case "Context Intelligence":
      return { coverage: round3(0.6 * f) };
    case "Compounding":
      return { compounding_writes_per_call: round3(1.8 * f) / 1000, compounding_skills_matched: f > 0.5 };
    case "Steering leverage":
      return { actions_per_prompt: 12 };
    case "Recovery":
      return { recovery_ratio: round3(f), api_per_100_tools: round1(2 * (1 - f)) };
    case "Model mix":
      return {
        distinct_models: Math.max(1, Math.round(3 * f)), offload_share: round3(0.3 * f),
        routing: { state: "measured", successful_lower_tier_pairs: Math.round(4 * f), eligible_completed_substantive_pairs: 10 },
      };
    case "Token economy":
      return { cli_share: round3(0.7 * f) };
    default:
      return {};
  }
}

function pillarsFor(top: string, aq: number) {
  return PILLARS.map((p) => {
    const fill = p.name === top ? 0.97 : 0.62 + (aq / 100) * 0.2;
    const axes = p.axes.map(([name, weight], i) => {
      const f = Math.max(0, fill - i * 0.04);
      return { name, weight, score: round1(weight * f), signals: signalsFor(name, f) };
    });
    return {
      name: p.name,
      weight: p.weight,
      score: round1(axes.reduce((sum, a) => sum + a.score, 0)),
      axes,
    };
  });
}

// A 4th, minor model so the team-level model mix actually exercises its
// "Otros" overflow bucket in `pnpm dev`, not only in unit tests.
const MODELS = [
  { model_id: "claude-opus-4-8", model: "Opus 4.8", share: 0.58 },
  { model_id: "claude-fable-5", model: "Fable 5", share: 0.27 },
  { model_id: "claude-haiku-4-5", model: "Haiku 4.5", share: 0.1 },
  { model_id: "claude-sonnet-4", model: "Sonnet 4", share: 0.05 },
];

const tierFor = (aq: number) =>
  aq >= 88 ? "Elite" : aq >= 75 ? "Advanced" : aq >= 60 ? "Proficient"
  : aq >= 45 ? "Adequate" : aq >= 25 ? "Apprentice" : "Novice";

function monthsEndingAt(monthKey: string, count: number): string[] {
  const [y, m] = monthKey.split("-").map(Number);
  return Array.from({ length: count }, (_, i) => {
    const d = new Date(Date.UTC(y, m - 1 - (count - 1 - i), 1));
    return `${d.getUTCFullYear()}-${String(d.getUTCMonth() + 1).padStart(2, "0")}`;
  });
}

/** Per-month blocks so the usage chart has a real series, not one repeated bar. */
function monthlyBlocks(monthKey: string, scale: number) {
  const months = monthsEndingAt(monthKey, 3);
  const noticed = [];
  const progression = [];
  for (const [i, month] of months.entries()) {
    // Gentle month-over-month growth, deterministic per person.
    const grow = (base: number) => Math.round(base * scale * (1 + i * 0.09));
    const total = grow(4.2e9);
    noticed.push({
      month,
      token_usage: {
        // Proportions taken from a real summary: cache reads dominate and
        // output is a fraction of a percent. Inventing a fat output share
        // would inflate estimated cost by more than an order of magnitude.
        by_model: MODELS.map((m) => ({
          model_id: m.model_id,
          model: m.model,
          input: Math.round(total * m.share * 0.0017),
          output: Math.round(total * m.share * 0.0037),
          cache_read: Math.round(total * m.share * 0.974),
          cache_creation: Math.round(total * m.share * 0.0206),
        })),
      },
    });
    progression.push({
      month,
      prompts: grow(900),
      sessions: grow(130),
      tool_calls: grow(13000),
      active_days: 12 + i,
      models: MODELS.map((m) => [m.model_id, Math.round(20000 * m.share)] as [string, number]),
      top_model: MODELS[0].model_id,
      tokens_total: total,
    });
  }
  return { noticed, progression };
}

function summaryFor(monthKey: string, aq: number, scale: number, top: string) {
  const { noticed, progression } = monthlyBlocks(monthKey, scale);
  const latest = progression.at(-1)!;
  return makeSummary({
    context: {
      // Tz-aware ISO timestamps, exactly what the real CLI uploads.
      date_range: [`${monthKey}-01T00:00:00-03:00`, `${monthKey}-28T00:00:00-03:00`],
      total_sessions: latest.sessions,
      total_prompts: latest.prompts,
    },
    noticed_stats_monthly: noticed,
    progression_monthly: progression,
    profile: {
      // Scores track AQ so the scorecard trend lines actually move month over
      // month instead of drawing a flat rule.
      scores: {
        execution: { value: Math.round(aq * 0.098 * 10) / 10, gloss: "How much you ship, how fast" },
        planning: { value: Math.round(aq * 0.105 * 10) / 10, gloss: "Think before you build" },
        engineering: { value: Math.round(aq * 0.092 * 10) / 10, gloss: "How clean your work is" },
      },
      aq: { aq_0_100: aq, tier: tierFor(aq), pillars: pillarsFor(top, aq) },
      model_usage: MODELS.map((m) => ({ model_id: m.model_id, model: m.model, pct: m.share })),
    },
  });
}

export type DemoUpload = { email: string; name: string; monthKey: string; summaryJson: string };

/** Every fictional upload, oldest month first per person, with the latest in `latestMonth`. */
export function demoUploads(latestMonth: string): DemoUpload[] {
  const months = monthsEndingAt(latestMonth, 3);
  return PEOPLE.flatMap((p) =>
    Object.entries(p.aq)
      .map(([offset, aq]) => ({ monthKey: months[months.length - 1 + Number(offset)], aq }))
      .sort((a, b) => a.monthKey.localeCompare(b.monthKey))
      .map(({ monthKey, aq }) => ({
        email: p.email,
        name: p.name,
        monthKey,
        summaryJson: JSON.stringify(summaryFor(monthKey, aq, p.scale, p.top)),
      }))
  );
}

/** The team as the demo's sign-in page previews it: each person's latest AQ, best first, as the board sorts them. */
export function demoRoster(): { name: string; aq: number; tier: string }[] {
  return PEOPLE.map((p) => ({ name: p.name, aq: p.aq[0], tier: tierFor(p.aq[0]) })).sort((a, b) => b.aq - a.aq);
}
