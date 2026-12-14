import { Container } from "./Container";

/**
 * The landing's hero: a dark band that continues the header. `copy` sits on
 * the band (light text); `aside` is usually a white Card lifted off it.
 * `fill` stretches the band down to the footer, for a page that is only the hero.
 */
export function Hero({ copy, aside, fill }: { copy: React.ReactNode; aside?: React.ReactNode; fill?: boolean }) {
  return (
    <section
      className={fill ? "gn-hero-fill" : undefined}
      style={{ background: "var(--surface-band)", paddingBottom: "var(--space-12)" }}
    >
      <Container
        style={{
          display: "flex",
          flexWrap: "wrap",
          alignItems: "center",
          gap: "var(--space-11) var(--space-12)",
          paddingTop: "var(--space-11)",
        }}
      >
        <div className="gn-band" style={{ flex: "1 1 460px", minWidth: 0, color: "var(--text-primary)" }}>
          {copy}
        </div>
        {aside && <div style={{ flex: "1 1 420px", minWidth: 0, maxWidth: 540 }}>{aside}</div>}
      </Container>
    </section>
  );
}

/** Page title on the band — Space Grotesk, as the landing's h1. */
export function HeroTitle({ children }: { children: React.ReactNode }) {
  return (
    <h1
      style={{
        margin: 0,
        fontFamily: "var(--font-display-gn)",
        fontWeight: "var(--weight-bold)",
        fontSize: "var(--size-display)",
        lineHeight: 1.05,
        letterSpacing: "-0.02em",
        textWrap: "balance",
      }}
    >
      {children}
    </h1>
  );
}

/** Supporting line under a HeroTitle. */
export function HeroLead({ children }: { children: React.ReactNode }) {
  return (
    <p style={{ margin: "var(--space-6) 0 0", fontSize: 19, lineHeight: 1.5, color: "var(--text-secondary)", maxWidth: 560, textWrap: "pretty" }}>
      {children}
    </p>
  );
}
