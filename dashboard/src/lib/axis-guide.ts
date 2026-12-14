/**
 * What each AQ axis means and how to move it, for the profile's axis sheet.
 *
 * The copy comes from `src/data/metrics.json`, a byte-for-byte copy of the docs
 * site's `docs/data/metrics.json` (the Docker build context is `dashboard/`, so
 * the original is out of reach; `tests/test_docs_metrics_sync.py` fails when the
 * two drift). The person's numbers come from the axis `signals` in their upload.
 */
import metrics from "@/data/metrics.json";

const DOCS_SITE = "https://xmartlabs.github.io/gnomon/";

type Term = {
  name: string;
  definition: string;
  target_label: string;
  kind?: string | null;
  target?: number | null;
  unit?: string | null;
};
type Axis = {
  name: string;
  code_name: string;
  page: string;
  thesis: string;
  why: string;
  improve: string;
  terms: Term[];
  rubric: { level: string; looks_like: string; next: string }[];
};
type Pillar = { name: string; summary: string; axes: Axis[] };

const PILLARS = metrics.pillars as Pillar[];
const LEVELS = metrics.levels as { name: string; floor: number }[];

type Signals = Record<string, unknown>;

/** A signal value only when the upload measured it: numbers and booleans, never null. */
const num = (s: Signals, key: string): number | null =>
  typeof s[key] === "number" && Number.isFinite(s[key]) ? (s[key] as number) : null;
const bool = (s: Signals, key: string): boolean | null => (typeof s[key] === "boolean" ? (s[key] as boolean) : null);

/** The routed share of linked lead→subagent pairs that went to a cheaper tier. */
function cheaperSubagents(s: Signals): number | null {
  const r = s.routing as Record<string, unknown> | undefined;
  if (!r || r.state !== "measured") return null;
  const eligible = num(r, "eligible_completed_substantive_pairs");
  const successful = num(r, "successful_lower_tier_pairs");
  return eligible && successful != null ? successful / eligible : null;
}

/**
 * Which upload signal feeds which rubric term, per axis (`code_name` → term name).
 * Mirrors the signal dicts in `compute_aq` (gnomon/scoring/aq.py). A term with no
 * entry here has no published signal and reads as "not in this upload".
 */
const READERS: Record<string, Record<string, (s: Signals) => number | boolean | null>> = {
  Orchestration: {
    "Delegation frequency": (s) => num(s, "frequency"),
    "Subagent variety": (s) => num(s, "subagent_types"),
    "Fan-out": (s) => num(s, "fanout_median"),
  },
  "Skill fluency": {
    "Skill variety": (s) => num(s, "skills_distinct"),
    "Skill use rate": (s) => num(s, "skills_total_per_call"),
    "Process skills": (s) => bool(s, "process_skills_matched"),
  },
  "Tool command (MCP + CLI)": {
    "MCP servers": (s) => num(s, "mcp_servers"),
    "Command-line tools": (s) => num(s, "clis"),
  },
  Discipline: {
    "Planning habit": (s) => num(s, "planning_practice_share"),
  },
  Verification: {
    "Test coverage": (s) => num(s, "test_coverage"),
    "Review coverage": (s) => num(s, "review_coverage"),
  },
  "Context Intelligence": {
    "Grounded change sessions": (s) => num(s, "coverage"),
  },
  Compounding: {
    "Knowledge writes": (s) => num(s, "compounding_writes_per_call"),
    "Reflection skills": (s) => bool(s, "compounding_skills_matched"),
  },
  "Steering leverage": {
    "Actions per instruction": (s) => num(s, "actions_per_prompt"),
  },
  Recovery: {
    "Error recovery": (s) => num(s, "recovery_ratio"),
    "API retry hygiene": (s) => num(s, "api_per_100_tools"),
  },
  "Model mix": {
    "Model variety": (s) => num(s, "distinct_models"),
    "Off-default share": (s) => num(s, "offload_share"),
    "Cheaper subagents": cheaperSubagents,
  },
  "Token economy": {
    "CLI share": (s) => num(s, "cli_share"),
  },
};

export type TermReading = {
  name: string;
  definition: string;
  /** The docs' target phrase, e.g. "full credit at 8 types". */
  target: string;
  /** The person's value, formatted like the target; null when the upload has none. */
  value: string | null;
  /** 0–1 share of full credit, when the term has a target to measure against. */
  progress: number | null;
};

export type AxisExplanation = {
  /** The docs' display name ("Tool command", not "Tool command (MCP + CLI)"). */
  name: string;
  pillar: string;
  points: number;
  weight: number;
  /** Axis fill 0–100: points out of the axis weight. */
  fill: number;
  thesis: string;
  why: string;
  improve: string;
  docsUrl: string;
  /** Novice → Elite; null when the rubric does not score this axis yet. */
  ladder: { level: string; floor: number; looksLike: string }[] | null;
  /** Index into `ladder` (and the level scale) where the fill sits. */
  levelIndex: number;
  /** The current level's one habit that moves you up; null at the top or unscored. */
  nextMove: string | null;
  terms: TermReading[];
};

const round = (x: number, places: number) => Math.round(x * 10 ** places) / 10 ** places;
const clamp01 = (x: number) => round(Math.max(0, Math.min(1, x)), 3);
const plain = (x: number) => String(Number.isInteger(x) ? x : round(x, 1));

function readTerm(term: Term, raw: number | boolean | null): TermReading {
  const base = { name: term.name, definition: term.definition, target: term.target_label };
  if (raw == null) return { ...base, value: null, progress: null };
  if (typeof raw === "boolean") return { ...base, value: raw ? "Yes" : "Not yet", progress: raw ? 1 : 0 };

  const target = term.target ?? null;
  const progress =
    term.kind === "fraction" ? clamp01(raw)
    : term.kind === "inverse" && target ? clamp01(1 - raw / target)
    : term.kind === "target" && target ? clamp01(raw / target)
    : null;

  switch (term.unit) {
    case "percent":
      return { ...base, value: `${Math.round(raw * 100)}%`, progress };
    case "per_1000_calls":
      return { ...base, value: `${plain(raw * 1000)} per 1,000 calls`, progress };
    case "per_100_calls":
      return { ...base, value: `${plain(raw)} per 100 calls`, progress };
    default:
      return { ...base, value: plain(raw), progress };
  }
}

function levelIndexFor(fill: number): number {
  let index = 0;
  LEVELS.forEach((level, i) => {
    if (fill >= level.floor) index = i;
  });
  return index;
}

export function pillarSummary(pillar: string): string | null {
  return PILLARS.find((p) => p.name === pillar)?.summary ?? null;
}

/** The explanation for one uploaded axis, or null when the docs no longer describe it. */
export function explainAxis(
  pillar: string,
  axis: { name: string; weight: number; score: number; signals?: Signals },
): AxisExplanation | null {
  const entry = PILLARS.find((p) => p.name === pillar)?.axes.find((a) => a.code_name === axis.name);
  if (!entry) return null;

  // The level comes from the unrounded fill (as tier_for does in aq.py), and the
  // fill is shown rounded down, so the number never claims a level not reached.
  // round(_, 6) only absorbs float noise such as 14.85 / 33 = 44.999…
  const rawFill = axis.weight > 0 ? round(Math.max(0, Math.min(1, axis.score / axis.weight)) * 100, 6) : 0;
  const fill = Math.floor(rawFill);
  const levelIndex = levelIndexFor(rawFill);
  const scored = entry.rubric.length === LEVELS.length;
  const signals = axis.signals ?? {};
  const readers = READERS[entry.code_name] ?? {};

  return {
    name: entry.name,
    pillar,
    points: axis.score,
    weight: axis.weight,
    fill,
    thesis: entry.thesis,
    why: entry.why,
    improve: entry.improve,
    docsUrl: DOCS_SITE + entry.page.replace(/\.md$/, "/"),
    ladder: scored
      ? entry.rubric.map((r, i) => ({ level: r.level, floor: LEVELS[i].floor, looksLike: r.looks_like }))
      : null,
    levelIndex,
    nextMove: scored ? entry.rubric[levelIndex].next || null : null,
    terms: entry.terms.map((t) => readTerm(t, readers[t.name]?.(signals) ?? null)),
  };
}

/** Axes ordered by points lost (largest first, ties keep rubric order); the first carries `startHere` when it lost any. */
export function orderByPointsLost<T extends { weight: number; score: number }>(axes: T[]): (T & { startHere: boolean })[] {
  const lost = (a: T) => round(a.weight - a.score, 1);
  return axes
    .map((a, i) => ({ a, i }))
    .sort((x, y) => lost(y.a) - lost(x.a) || x.i - y.i)
    .map(({ a }, rank) => ({ ...a, startHere: rank === 0 && lost(a) > 0 }));
}
