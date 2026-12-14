/**
 * The landing's white panel: a rounded card on the grey page. Groups one
 * section of content; inside a card, a Divider still separates sub-sections.
 */
export function Card({
  as: Tag = "div",
  padding = 9,
  style,
  children,
}: {
  as?: "div" | "section";
  /** Spacing-scale step (1-14) for the inner padding. Defaults to --space-9 (32px). */
  padding?: number;
  style?: React.CSSProperties;
  children: React.ReactNode;
}) {
  return (
    <Tag
      style={{
        background: "var(--surface-raised)",
        borderRadius: "var(--radius-lg)",
        padding: `var(--space-${padding})`,
        boxShadow: "var(--shadow-card)",
        minWidth: 0,
        ...style,
      }}
    >
      {children}
    </Tag>
  );
}
