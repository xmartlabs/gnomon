import { largestTierSentence } from "@/lib/tiers";

// gnomon/scoring/aq.py's real cut-offs (TIER_FLOORS), lowest first. `span` is
// the tier's width on the 0-100 ladder, the same proportions the landing uses.
const LADDER = [
  { tier: "Novice", span: 25, range: "0 to 24", color: "var(--tier-novice)" },
  { tier: "Apprentice", span: 20, range: "25 to 44", color: "var(--tier-apprentice)" },
  { tier: "Adequate", span: 15, range: "45 to 59", color: "var(--tier-adequate)" },
  { tier: "Proficient", span: 15, range: "60 to 74", color: "var(--tier-proficient)" },
  { tier: "Advanced", span: 13, range: "75 to 87", color: "var(--tier-advanced)" },
  { tier: "Elite", span: 13, range: "88 to 100", color: "var(--tier-elite)" },
];

/** Each tier's colour on the ladder, for marking a tier elsewhere (the People table, a profile). */
export const TIER_COLOR: Record<string, string> = Object.fromEntries(LADDER.map((t) => [t.tier, t.color]));

/**
 * The landing's "Six levels, Novice to Elite" card, carrying this month's
 * headcount on each rung. Tiers nobody reached stay on the ladder with a dimmed swatch —
 * the shape never changes, and an empty rung is itself information.
 */
export function TierSplit({
  counts,
  uploaded,
  monthLabel,
}: {
  counts: { tier: string; count: number }[];
  uploaded: number;
  /** The month on screen, e.g. "June 2026"; the counts belong to it, not to today. */
  monthLabel: string;
}) {
  const byTier = new Map(counts.map((c) => [c.tier, c.count]));

  return (
    <section
      className="gn-band"
      style={{
        background: "var(--surface-band)",
        color: "var(--text-primary)",
        borderRadius: "var(--radius-xl)",
        padding: "var(--card-pad-lg)",
        display: "flex",
        flexWrap: "wrap",
        gap: "var(--space-11)",
        alignItems: "center",
      }}
    >
      <div style={{ flex: "1 1 260px", minWidth: 0 }}>
        <h2 style={{ margin: 0, font: "var(--type-title-lg)", letterSpacing: "var(--tracking-title)", textWrap: "balance" }}>
          How the team breaks down
        </h2>
        <p style={{ margin: "var(--space-5) 0 0", fontSize: 17, lineHeight: 1.55, color: "var(--text-secondary)", textWrap: "pretty" }}>
          {largestTierSentence(counts)} {uploaded} {uploaded === 1 ? "person" : "people"} uploaded for {monthLabel}.
        </p>
      </div>

      <div style={{ flex: "2 1 560px", minWidth: 0, overflowX: "auto" }}>
        <ol
          className="gn-ladder"
          aria-label="People per AQ tier"
          style={{ display: "flex", gap: 3, minWidth: 600, margin: 0, padding: 0, listStyle: "none" }}
        >
          {LADDER.map((t) => {
            const n = byTier.get(t.tier) ?? 0;
            return (
              <li key={t.tier} style={{ flex: `${t.span} 1 0`, minWidth: 0 }}>
                <div
                  style={{
                    fontFamily: "var(--font-hero)",
                    fontWeight: "var(--weight-bold)",
                    fontSize: 28,
                    lineHeight: 1,
                    fontVariantNumeric: "tabular-nums",
                  }}
                >
                  {n}
                </div>
                <div style={{ marginTop: "var(--space-1)", fontSize: 13, color: "var(--text-secondary)" }}>
                  {n === 1 ? "person" : "people"}
                </div>
                <div aria-hidden="true" style={{ height: 16, marginTop: "var(--space-5)", borderRadius: 2, background: t.color, opacity: n === 0 ? 0.35 : 1 }} />
                <div style={{ marginTop: "var(--space-5)", fontSize: 13, fontWeight: "var(--weight-bold)", letterSpacing: "0.08em", textTransform: "uppercase" }}>
                  {t.tier}
                </div>
                <div style={{ marginTop: "var(--space-1)", fontSize: 13, color: "var(--text-tertiary)" }}>{t.range}</div>
              </li>
            );
          })}
        </ol>
      </div>
    </section>
  );
}
