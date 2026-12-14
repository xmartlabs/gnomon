/**
 * The landing's pillar row: name in semibold with its weight beside it in
 * grey, the score on the right, and a pill-shaped bar underneath.
 */
export function PillarBar({
  name,
  weight,
  value,
  max = 100,
  size,
  tone,
  reference,
}: {
  name: string;
  /** Display string next to the name, e.g. "30%" — the pillar's rubric weight, not its score. */
  weight?: string;
  value: number;
  max?: number;
  size?: "sm" | "lg";
  tone?: "muted";
  /** Team-average marker rendered as a strong tick over the track. */
  reference?: number | null;
}) {
  const pct = Math.max(0, Math.min(100, (value / max) * 100));
  const height = size === "sm" ? 6 : 8;
  const fontSize = size === "sm" ? "var(--size-body-sm)" : size === "lg" ? "var(--size-body-lg)" : "var(--size-body)";

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "var(--space-3)" }}>
      <div style={{ display: "flex", alignItems: "baseline", gap: "var(--space-3)", fontSize, lineHeight: 1.35 }}>
        <span style={{ fontWeight: size === "sm" ? "var(--weight-regular)" : "var(--weight-semibold)" }}>{name}</span>
        {weight && <span style={{ color: "var(--text-secondary)" }}>{weight}</span>}
        <span style={{ marginLeft: "auto", fontVariantNumeric: "tabular-nums", fontWeight: "var(--weight-semibold)" }}>
          {value}
          {max !== 100 && <span style={{ color: "var(--text-secondary)", fontWeight: "var(--weight-regular)" }}> / {max}</span>}
        </span>
      </div>
      <div
        role="img"
        aria-label={`${name}: ${value} of ${max}`}
        style={{ height, background: "var(--chart-track)", borderRadius: "var(--radius-full)", position: "relative" }}
      >
        <span
          style={{
            position: "absolute",
            inset: "0 auto 0 0",
            width: `${pct}%`,
            borderRadius: "var(--radius-full)",
            background: tone === "muted" ? "var(--chart-3)" : "var(--chart-1)",
          }}
        />
        {reference != null && (
          <span
            aria-hidden="true"
            style={{
              position: "absolute",
              top: -3,
              bottom: -3,
              left: `${Math.max(0, Math.min(100, (reference / max) * 100))}%`,
              width: "var(--rule-width-strong)",
              background: "var(--rule-strong)",
            }}
          />
        )}
      </div>
    </div>
  );
}
