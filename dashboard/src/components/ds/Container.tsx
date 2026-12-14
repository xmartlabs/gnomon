/** Caps content at --layout-max and applies the page gutter. Backgrounds stay full width around it. */
export function Container({ style, children }: { style?: React.CSSProperties; children: React.ReactNode }) {
  return (
    <div style={{ maxWidth: "var(--layout-max)", margin: "0 auto", padding: "0 var(--layout-gutter)", ...style }}>
      {children}
    </div>
  );
}
