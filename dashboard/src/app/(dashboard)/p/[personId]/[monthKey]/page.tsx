import Link from "next/link";
import { Suspense } from "react";
import { notFound } from "next/navigation";
import { getDb } from "@/lib/db";
import { canSeeProfile, requireViewer } from "@/lib/viewer";
import { buildPersonProfile, type PersonProfile } from "@/lib/metrics";
import { coachEnabled } from "@/lib/coach";
import { fmtMonthLabel, fmtMonthShort } from "@/lib/format";
import { SectionLabel } from "@/components/ds/SectionLabel";
import { Badge } from "@/components/ds/Badge";
import { ColumnChart } from "@/components/ds/ColumnChart";
import { PillarBar } from "@/components/ds/PillarBar";
import { Metric } from "@/components/ds/Metric";
import { Card } from "@/components/ds/Card";
import { Container } from "@/components/ds/Container";
import { Hero, HeroTitle } from "@/components/ds/Hero";
import { SuggestionsCard } from "@/components/SuggestionsCard";
import { TIER_COLOR } from "@/components/TierSplit";
import { AxisList } from "@/components/AxisList";
import { explainAxis, orderByPointsLost, pillarSummary } from "@/lib/axis-guide";

export const dynamic = "force-dynamic";

/** Beyond ~8 the columns become slivers; keep the most recent windows. */
const MAX_LEVEL_BARS = 8;

const PILLAR_ORDER = ["Breadth", "Craft", "Efficiency", "Savvy"];

/** A grid that fits as many columns of at least `min` px as the row allows. */
const autoGrid = (min: number): React.CSSProperties => ({
  display: "grid",
  gridTemplateColumns: `repeat(auto-fit, minmax(min(100%, ${min}px), 1fr))`,
  gap: "var(--layout-section-gap)",
});

/** The landing's lead number: Space Grotesk, pink. */
const leadNumber: React.CSSProperties = {
  fontFamily: "var(--font-hero)",
  fontWeight: "var(--weight-bold)",
  fontSize: 40,
  lineHeight: 1,
  letterSpacing: "var(--tracking-metric)",
  color: "var(--text-accent)",
  fontVariantNumeric: "tabular-nums",
};

export default async function PersonProfilePage({
  params,
}: {
  params: Promise<{ personId: string; monthKey: string }>;
}) {
  const viewer = await requireViewer({ members: true });
  const { personId, monthKey } = await params;
  const id = Number(personId);
  // A member reading someone else's profile gets the same 404 as a missing
  // one, so the response does not tell them which ids exist.
  if (!canSeeProfile(viewer, id)) notFound();
  const db = getDb();
  const p = Number.isSafeInteger(id) && id > 0 ? buildPersonProfile(db, id, monthKey) : null;
  if (!p) notFound();

  const coachOn = coachEnabled();
  const levels = p.levelOverTime.slice(-MAX_LEVEL_BARS);
  const pillarsByName = new Map(p.pillars.map((pillar) => [pillar.name, pillar]));

  return (
    <>
      <Hero
        copy={
          <>
            {/* Members have no team board to go back to. */}
            {viewer.kind === "manager" && (
              <nav aria-label="breadcrumb" style={{ marginBottom: "var(--space-8)" }}>
                <Link href="/" style={{ font: "var(--type-body-lg)" }}>
                  ← Team
                </Link>
              </nav>
            )}
            <HeroTitle>{p.name}</HeroTitle>
            <div style={{ margin: "var(--space-4) 0 0", fontSize: 16, color: "var(--text-tertiary)" }}>{p.email}</div>
            {p.archetype?.quote && (
              <p style={{ margin: "var(--space-8) 0 0", fontSize: 20, lineHeight: 1.5, color: "var(--text-secondary)", maxWidth: 520, textWrap: "pretty" }}>
                {p.archetype.title && (
                  <strong style={{ display: "block", color: "var(--text-primary)", fontWeight: "var(--weight-semibold)" }}>
                    {p.archetype.title}
                  </strong>
                )}
                {p.archetype.quote}
              </p>
            )}
          </>
        }
        aside={
          <Card padding={9} style={{ borderRadius: "var(--radius-xl)", boxShadow: "var(--shadow-hero)" }}>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: "var(--space-5)" }}>
              <span style={{ fontSize: 14, fontWeight: "var(--weight-semibold)", color: "var(--text-secondary)" }}>
                AQ · {fmtMonthLabel(p.monthKey)}
              </span>
              {p.tier && (
                <Badge tone={p.tier === "Elite" ? "accent" : "neutral"} dot={TIER_COLOR[p.tier]}>
                  {p.tier}
                </Badge>
              )}
            </div>
            <div style={{ display: "flex", alignItems: "flex-end", gap: "var(--space-6)", marginTop: "var(--space-7)" }}>
              <span style={{ font: "var(--type-metric-xl)", letterSpacing: "var(--tracking-metric)", color: "var(--text-accent)", fontVariantNumeric: "tabular-nums" }}>
                {p.aq}
              </span>
              <span style={{ paddingBottom: 8, fontSize: 16, color: "var(--text-secondary)" }}>out of 100</span>
            </div>
            {levels.length > 0 && (
              <>
                <div style={{ height: 1, background: "var(--rule-default)", margin: "var(--space-8) 0 var(--space-6)" }} />
                <SectionLabel as="h2">Level over time</SectionLabel>
                <ColumnChart
                  height={104}
                  data={levels.map((l) => ({ label: fmtMonthShort(l.monthKey), value: l.aq, emphasis: l.monthKey === p.monthKey }))}
                  ariaLabel={`${p.name}'s AQ, last ${levels.length} months`}
                />
              </>
            )}
          </Card>
        }
      />

      <Container style={{ display: "flex", flexDirection: "column", gap: "var(--space-12)", paddingTop: "var(--space-11)" }}>
        {coachOn && (
          <Card as="section">
            <SectionLabel as="h2" size="lg" hint="Each suggestion comes from one specific rubric axis.">
              Suggestions
            </SectionLabel>
            <Suspense fallback={null}>
              <SuggestionsCard db={db} profile={p} />
            </Suspense>
          </Card>
        )}

        <section>
          <SectionLabel as="h2" size="lg" hint="The gstack scorecard judges how you build; AQ judges how you operate the machine.">
            Scorecard
          </SectionLabel>
          <Scorecard scorecard={p.scorecard} />
        </section>

        {p.pillars.length > 0 && (
          <section>
            <SectionLabel as="h2" size="lg">
              How they operate agents
            </SectionLabel>
            <div style={autoGrid(240)}>
              {PILLAR_ORDER.filter((name) => pillarsByName.has(name)).map((name) => {
                const pillar = pillarsByName.get(name)!;
                const summary = pillarSummary(name);
                return (
                  <Card key={name} padding={8}>
                    <div style={{ display: "flex", alignItems: "baseline", gap: "var(--space-3)" }}>
                      <span style={leadNumber}>{Math.round(pillar.score)}</span>
                      <span style={{ fontSize: 15, color: "var(--text-secondary)" }}>of 100 · {pillar.weight}% of AQ</span>
                    </div>
                    <h3 style={{ margin: "var(--space-5) 0 0", font: "var(--type-title-md)", fontFamily: "var(--font-ui)", fontWeight: "var(--weight-semibold)" }}>
                      {pillar.name}
                    </h3>
                    {summary && (
                      <p style={{ margin: "var(--space-3) 0 0", font: "var(--type-body-sm)", color: "var(--text-secondary)", textWrap: "pretty" }}>
                        {summary}
                      </p>
                    )}
                    <div style={{ marginTop: "var(--space-6)" }}>
                      <AxisList
                        axes={orderByPointsLost(pillar.axes).map((axis) => ({
                          key: axis.name,
                          weight: axis.weight,
                          score: axis.score,
                          startHere: axis.startHere,
                          explanation: explainAxis(name, axis),
                        }))}
                      />
                    </div>
                  </Card>
                );
              })}
            </div>
          </section>
        )}

        <div style={autoGrid(420)}>
          <Card as="section">
            <SectionLabel as="h2" size="lg" hint="Deterministic counters: they don't judge, they just count.">
              Explore
            </SectionLabel>
            <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(120px, 1fr))", gap: "var(--space-8) var(--space-6)" }}>
              {p.explore.map((c) => (
                <div key={c.label}>
                  <div style={{ font: "var(--type-metric-sm)", fontVariantNumeric: "tabular-nums" }}>
                    {c.value}
                    {c.unit && <small style={{ marginLeft: 2, font: "var(--type-body-sm)", color: "var(--text-secondary)" }}>{c.unit}</small>}
                  </div>
                  <div style={{ marginTop: "var(--space-1)", font: "var(--type-body-sm)", color: "var(--text-secondary)", textWrap: "pretty" }}>
                    {c.label.charAt(0).toUpperCase() + c.label.slice(1).toLowerCase()}
                  </div>
                </div>
              ))}
            </div>
          </Card>
          <Card as="section">
            <SectionLabel as="h2" size="lg">
              Usage this month
            </SectionLabel>
            <div style={{ display: "flex", flexWrap: "wrap", gap: "var(--space-6) var(--space-9)", marginBottom: "var(--space-8)" }}>
              <Metric value={p.usage.sessions.toLocaleString("en-US")} caption="Sessions" size="sm" />
              <Metric value={p.usage.prompts.toLocaleString("en-US")} caption="Prompts" size="sm" />
              <Metric value={String(p.usage.actionsPerPrompt)} caption="Actions per prompt" size="sm" />
            </div>
            <SectionLabel as="h3">Models, share of turns (%)</SectionLabel>
            <div style={{ display: "flex", flexDirection: "column", gap: "var(--space-5)" }}>
              {p.modelMix.map((m) => (
                <PillarBar key={m.model} name={m.model} value={Math.round(m.pct * 100)} size="sm" tone={m.pct < 0.3 ? "muted" : undefined} />
              ))}
            </div>
          </Card>
        </div>
      </Container>
    </>
  );
}

/** The landing's card grid: a pink lead number, a title, one line of gloss. */
function Scorecard({ scorecard }: { scorecard: PersonProfile["scorecard"] }) {
  return (
    <div style={autoGrid(240)}>
      {scorecard.map((s) => (
        <Card key={s.key}>
          <div style={{ display: "flex", alignItems: "baseline", gap: "var(--space-3)" }}>
            <span style={leadNumber}>{s.value ?? "—"}</span>
            {s.value != null && <span style={{ fontSize: 15, color: "var(--text-secondary)" }}>of 10</span>}
          </div>
          <h3 style={{ margin: "var(--space-5) 0 0", font: "var(--type-title-md)", fontFamily: "var(--font-ui)", fontWeight: "var(--weight-semibold)", textTransform: "capitalize" }}>
            {s.key}
          </h3>
          <p style={{ margin: "var(--space-3) 0 0", font: "var(--type-body)", color: "var(--text-secondary)", textWrap: "pretty" }}>{s.gloss}</p>
        </Card>
      ))}
    </div>
  );
}
