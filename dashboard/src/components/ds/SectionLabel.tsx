import { Tooltip } from "./Tooltip";

/**
 * A section's title. `size="lg"` is the landing's section heading (Space
 * Grotesk, sentence case); the default is a small semibold sub-heading inside
 * a card. Default tag is `div` — pass `as="h2"`/`as="h3"` for any label that
 * titles a real section (headings must still run h1 → h2 → h3 in order).
 */
export function SectionLabel({
  as: Tag = "div",
  size,
  hint,
  tight = false,
  trailing,
  children,
}: {
  as?: "div" | "h2" | "h3" | "h4";
  size?: "lg";
  hint?: string;
  tight?: boolean;
  trailing?: React.ReactNode;
  children: React.ReactNode;
}) {
  const lg = size === "lg";
  return (
    <Tag
      style={{
        display: "flex",
        alignItems: "center",
        gap: "var(--space-3)",
        margin: 0,
        marginBottom: tight ? "var(--space-4)" : lg ? "var(--space-8)" : "var(--space-5)",
        font: "inherit",
        fontWeight: "inherit",
      }}
    >
      <span
        style={
          lg
            ? { font: "var(--type-title-lg)", fontSize: 28, letterSpacing: "var(--tracking-title)", color: "var(--text-primary)", textWrap: "balance" }
            : { fontSize: "var(--size-body)", fontWeight: "var(--weight-semibold)", color: "var(--text-secondary)" }
        }
      >
        {children}
      </span>
      {hint && <Tooltip label={hint} />}
      {trailing && <span style={{ marginLeft: "auto" }}>{trailing}</span>}
    </Tag>
  );
}
