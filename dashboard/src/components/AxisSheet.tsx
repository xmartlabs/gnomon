import type { AxisExplanation, TermReading } from "@/lib/axis-guide";

/** Small accent label (sentence case): "Your next move", "Next level". */
const accentLabel: React.CSSProperties = {
  fontSize: 13,
  fontWeight: "var(--weight-semibold)",
  color: "var(--text-accent)",
};

const sentence = (s: string) => (s ? s.charAt(0).toUpperCase() + s.slice(1) : s);
const fmtPoints = (n: number) => String(Number(n.toFixed(1)));

/** Gauge column geometry: the fill number sits left of the track, inside the column. */
const GAUGE = { column: 64, track: 46, trackWidth: 10, pin: 22, number: 34 };

/**
 * The body of one axis's sheet: what it asks, where the person stands on its
 * level ladder, the one habit that moves them up, what was measured, and why.
 * The copy is the docs site's (src/data/metrics.json); the numbers are theirs.
 */
export function AxisSheet({ axis, titleId }: { axis: AxisExplanation; titleId: string }) {
  return (
    <>
      {/* Right padding keeps this line clear of the sheet's close button. */}
      <p style={{ margin: 0, paddingRight: 52, fontSize: 14, fontWeight: "var(--weight-medium)", color: "var(--text-secondary)" }}>
        {axis.pillar} · {fmtPoints(axis.points)} of {axis.weight} points
      </p>
      <h2
        id={titleId}
        style={{
          margin: "var(--space-3) 0 var(--space-5)",
          paddingRight: 52,
          fontFamily: "var(--font-hero)",
          fontWeight: "var(--weight-bold)",
          fontSize: 34,
          lineHeight: 1.1,
          letterSpacing: "var(--tracking-metric)",
          textWrap: "balance",
        }}
      >
        {axis.name}
      </h2>
      <p style={{ margin: "0 0 var(--space-9)", fontSize: 17, lineHeight: 1.45, color: "var(--text-secondary)", textWrap: "pretty" }}>
        {axis.thesis}
      </p>

      {axis.ladder ? (
        <Ladder axis={axis} />
      ) : (
        <p style={{ margin: 0, fontSize: 14, color: "var(--text-tertiary)" }}>The rubric has no level scale for this axis yet.</p>
      )}

      {axis.nextMove && (
        <div
          style={{
            margin: "var(--space-6) 0 0",
            padding: "var(--space-6) var(--space-7)",
            borderRadius: "var(--radius-lg)",
            background: "var(--surface-accent-subtle)",
          }}
        >
          <span style={accentLabel}>Your next move</span>
          <p style={{ margin: "var(--space-2) 0 0", fontSize: 16, fontWeight: "var(--weight-medium)", textWrap: "pretty" }}>
            {axis.nextMove}
          </p>
        </div>
      )}

      <h3 style={{ margin: "var(--space-10) 0 var(--space-4)", fontSize: 16, fontWeight: "var(--weight-semibold)" }}>
        What we measured this month
      </h3>
      <ul style={{ listStyle: "none", margin: 0, padding: 0 }}>
        {axis.terms.map((t) => (
          <TermRow key={t.name} term={t} />
        ))}
      </ul>

      <details style={{ borderTop: "1px solid var(--rule-default)", padding: "var(--space-6) 0", marginTop: "var(--space-6)" }}>
        <summary>Why it matters</summary>
        <p style={{ margin: "var(--space-4) 0 0", fontSize: 14, color: "var(--text-secondary)", textWrap: "pretty" }}>{axis.why}</p>
      </details>
      <details open style={{ borderTop: "1px solid var(--rule-default)", borderBottom: "1px solid var(--rule-default)", padding: "var(--space-6) 0" }}>
        <summary>How to improve</summary>
        <p style={{ margin: "var(--space-4) 0 0", fontSize: 14, color: "var(--text-secondary)", textWrap: "pretty" }}>{axis.improve}</p>
      </details>
      <p style={{ margin: "var(--space-8) 0 0" }}>
        <a href={axis.docsUrl} target="_blank" rel="noopener noreferrer" style={{ fontWeight: "var(--weight-semibold)" }}>
          How {axis.name} is scored →
        </a>
      </p>
    </>
  );
}

/**
 * Novice at the bottom, Elite at the top. The track beside the rungs fills up
 * to the person's rung, where a pin carries their fill; the rung above is
 * marked as the next level.
 */
function Ladder({ axis }: { axis: AxisExplanation }) {
  const ladder = axis.ladder!;
  const rungs = ladder.map((r, i) => ({ ...r, i })).reverse();
  const current = ladder[axis.levelIndex];
  return (
    <ol
      aria-label={`Level on ${axis.name}: ${axis.fill} of 100, ${current.level}`}
      style={{
        listStyle: "none",
        margin: 0,
        padding: "var(--space-6) var(--space-7) var(--space-6) var(--space-4)",
        background: "var(--surface-sunken)",
        borderRadius: "var(--radius-lg)",
      }}
    >
      {rungs.map((r) => {
        const here = r.i === axis.levelIndex;
        const next = r.i === axis.levelIndex + 1;
        // The rule under a rung separates it from the one below, except where
        // the highlighted current rung already does.
        const ruled = r.i > 0 && !here && r.i - 1 !== axis.levelIndex;
        return (
          <li
            key={r.level}
            aria-current={here ? "step" : undefined}
            style={{ display: "grid", gridTemplateColumns: `${GAUGE.column}px minmax(0, 1fr)`, columnGap: "var(--space-4)" }}
          >
            <Track filled={r.i < axis.levelIndex} here={here} fill={axis.fill} top={r.i === ladder.length - 1} bottom={r.i === 0} />
            <div
              style={
                here
                  ? { margin: "var(--space-2) 0", padding: "var(--space-5) var(--space-6)", background: "var(--surface-raised)", borderRadius: "var(--radius-md)" }
                  : { padding: "var(--space-4) 0", borderBottom: ruled ? "1px solid var(--rule-default)" : "none" }
              }
            >
              <div style={{ display: "flex", alignItems: "baseline", gap: "var(--space-4)", fontSize: here ? 15 : 14 }}>
                <span style={{ fontWeight: here ? "var(--weight-semibold)" : undefined, color: here || next ? "var(--text-primary)" : "var(--text-tertiary)" }}>
                  {r.level}
                  {here && " · you are here"}
                </span>
                {next && <span style={{ ...accentLabel, fontSize: 12 }}>Next level</span>}
                <span data-figure style={{ marginLeft: "auto", fontSize: 12, color: "var(--text-tertiary)" }}>
                  {r.floor}
                </span>
              </div>
              {here && (
                <p style={{ margin: "var(--space-3) 0 0", fontSize: 14, color: "var(--text-secondary)", textWrap: "pretty" }}>
                  {r.looksLike}
                </p>
              )}
            </div>
          </li>
        );
      })}
    </ol>
  );
}

/** One rung's slice of the vertical gauge. */
function Track({ filled, here, fill, top, bottom }: { filled: boolean; here: boolean; fill: number; top: boolean; bottom: boolean }) {
  const left = GAUGE.track - GAUGE.trackWidth / 2;
  const bar = (background: string, extra: React.CSSProperties) => (
    <span aria-hidden="true" style={{ position: "absolute", left, width: GAUGE.trackWidth, background, ...extra }} />
  );
  if (!here) {
    return (
      <div style={{ position: "relative" }}>
        {bar(filled ? "var(--accent-mark)" : "var(--surface-active)", {
          top: top ? "var(--space-4)" : 0,
          bottom: bottom ? "var(--space-4)" : 0,
          borderRadius: top ? "999px 999px 0 0" : bottom ? "0 0 999px 999px" : undefined,
        })}
      </div>
    );
  }
  return (
    <div style={{ position: "relative" }}>
      {!top && bar("var(--surface-active)", { top: 0, height: "50%" })}
      {bar("var(--accent-mark)", { top: "50%", bottom: bottom ? "var(--space-4)" : 0, borderRadius: bottom ? "0 0 999px 999px" : undefined })}
      <span
        aria-hidden="true"
        style={{
          position: "absolute",
          left: GAUGE.track - GAUGE.pin / 2,
          top: "50%",
          width: GAUGE.pin,
          height: GAUGE.pin,
          marginTop: -GAUGE.pin / 2,
          boxSizing: "border-box",
          borderRadius: "var(--radius-full)",
          background: "var(--surface-raised)",
          border: "4px solid var(--accent-mark)",
        }}
      />
      <span
        aria-hidden="true"
        style={{
          position: "absolute",
          left: 0,
          width: GAUGE.number,
          top: "50%",
          transform: "translateY(-50%)",
          textAlign: "right",
          fontFamily: "var(--font-hero)",
          fontWeight: "var(--weight-bold)",
          fontSize: 16,
          lineHeight: 1,
          color: "var(--text-accent)",
          fontVariantNumeric: "tabular-nums",
        }}
      >
        {fill}
      </span>
    </div>
  );
}

function TermRow({ term }: { term: TermReading }) {
  return (
    <li style={{ padding: "var(--space-5) 0", borderTop: "1px solid var(--rule-default)" }}>
      <div style={{ display: "flex", alignItems: "baseline", gap: "var(--space-4)", fontSize: 14 }}>
        <span>{term.name}</span>
        <span
          style={
            term.value == null
              ? { marginLeft: "auto", fontSize: 13, color: "var(--text-tertiary)", whiteSpace: "nowrap" }
              : { marginLeft: "auto", fontFamily: "var(--font-hero)", fontWeight: "var(--weight-semibold)", fontVariantNumeric: "tabular-nums", whiteSpace: "nowrap" }
          }
        >
          {term.value ?? "Not in this upload"}
        </span>
      </div>
      {term.progress != null && (
        <div
          role="img"
          aria-label={`${term.name}: ${Math.round(term.progress * 100)}% of full credit`}
          style={{ position: "relative", height: 6, marginTop: "var(--space-4)", background: "var(--chart-track)", borderRadius: "var(--radius-full)" }}
        >
          <span style={{ position: "absolute", inset: "0 auto 0 0", width: `${term.progress * 100}%`, background: "var(--chart-1)", borderRadius: "var(--radius-full)" }} />
        </div>
      )}
      <p style={{ margin: "var(--space-3) 0 0", fontSize: 13, color: "var(--text-tertiary)", textWrap: "pretty" }}>
        {term.definition} {sentence(term.target)}.
      </p>
    </li>
  );
}
