import { Container } from "@/components/ds/Container";

/** The landing's closing strip, so the dashboard ends the way the site does. */
export function AppFooter() {
  return (
    <footer className="gn-band" style={{ background: "var(--surface-footer)", color: "var(--text-secondary)", fontSize: 14 }}>
      <Container
        style={{
          display: "flex",
          flexWrap: "wrap",
          justifyContent: "space-between",
          gap: "var(--space-5)",
          paddingTop: "var(--space-8)",
          paddingBottom: "var(--space-8)",
        }}
      >
        <span>Gnomon is an open-source project by Xmartlabs.</span>
        <span>
          <a href="https://xmartlabs.github.io/gnomon/">Documentation</a>
          {" · "}
          <a href="https://github.com/xmartlabs/gnomon">GitHub</a>
        </span>
      </Container>
    </footer>
  );
}
