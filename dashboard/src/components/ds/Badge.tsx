type Tone = "neutral" | "accent" | "solid" | "positive" | "negative" | "warning";

const TONES: Record<Tone, { color: string; border: string; background: string }> = {
  neutral: { color: "var(--text-secondary)", border: "var(--surface-sunken)", background: "var(--surface-sunken)" },
  accent: { color: "var(--text-accent)", border: "var(--accent-subtle)", background: "var(--accent-subtle)" },
  solid: { color: "var(--accent-on)", border: "var(--accent)", background: "var(--accent)" },
  positive: { color: "var(--positive)", border: "var(--positive)", background: "transparent" },
  negative: { color: "var(--negative)", border: "var(--negative)", background: "transparent" },
  warning: { color: "var(--warning)", border: "var(--warning)", background: "transparent" },
};

export function Badge({
  tone = "neutral",
  uppercase = false,
  dot,
  children,
}: {
  tone?: Tone;
  uppercase?: boolean;
  /** Colour of a leading dot, e.g. the tier's colour on the AQ ladder. */
  dot?: string;
  children: React.ReactNode;
}) {
  const t = TONES[tone];
  return (
    <span
      style={{
        display: "inline-flex",
        alignItems: "center",
        gap: "var(--space-3)",
        height: 26,
        padding: "0 var(--space-5)",
        fontFamily: "var(--font-label)",
        fontSize: "var(--size-label-lg)",
        fontWeight: "var(--weight-semibold)",
        letterSpacing: uppercase ? "var(--tracking-label)" : 0,
        textTransform: uppercase ? "uppercase" : "none",
        color: t.color,
        background: t.background,
        border: `var(--rule-width) solid ${t.border}`,
        borderRadius: "var(--radius-full)",
        whiteSpace: "nowrap",
      }}
    >
      {dot && <span aria-hidden="true" style={{ width: 8, height: 8, borderRadius: "var(--radius-full)", background: dot, boxShadow: "inset 0 0 0 1px rgb(0 0 0 / 0.2)", flex: "none" }} />}
      {children}
    </span>
  );
}
