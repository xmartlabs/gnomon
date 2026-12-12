import Link from "next/link";
import { Suspense } from "react";
import { UploadMetricsButton, UploadMetricsDialog } from "@/components/UploadMetrics";
import { MonthSelect } from "@/components/MonthSelect";
import { ThemeToggle } from "@/components/ThemeToggle";
import { Button } from "@/components/ds/Button";
import { Container } from "@/components/ds/Container";
import type { UploadSignIn } from "@/lib/viewer";
import { Mark } from "@/components/ds/Mark";

function Wordmark() {
  return (
    <span style={{ display: "inline-flex", alignItems: "center", gap: "var(--space-5)", color: "var(--text-primary)" }}>
      <Mark size={36} />
      <span
        style={{
          fontFamily: "var(--font-display-gn)",
          fontWeight: "var(--weight-bold)",
          fontSize: 28,
          letterSpacing: "-0.02em",
          color: "var(--text-primary)",
        }}
      >
        gnomon
      </span>
    </span>
  );
}

/**
 * Shared across both screens (app/(dashboard)/layout.tsx) — the wordmark always
 * returns to the team screen. `myMetrics` and `upload` come from headerLinks:
 * null hides each one. The upload dialog is rendered after the header, not
 * inside it, so it does not inherit the dark band's colours.
 */
export function AppHeader({
  months,
  myMetrics = null,
  upload = null,
  signedIn = false,
}: {
  months: string[];
  myMetrics?: string | null;
  upload?: { command: string; signIn: UploadSignIn } | null;
  /** Shows "Sign out"; the layout passes whether a session was read. */
  signedIn?: boolean;
}) {
  return (
    <>
      <header className="gn-band" style={{ background: "var(--surface-band)", color: "var(--text-primary)" }}>
        {/* Wraps on phones: the controls take a second row instead of running off screen. */}
        <Container
          style={{
            display: "flex",
            flexWrap: "wrap",
            alignItems: "center",
            columnGap: "var(--space-8)",
            rowGap: "var(--space-5)",
            paddingTop: "var(--space-8)",
            paddingBottom: "var(--space-4)",
          }}
        >
          <Link href="/" aria-label="gnomon — back to the team dashboard" style={{ background: "none", border: 0, padding: 0, cursor: "pointer" }}>
            <Wordmark />
          </Link>
          <div style={{ marginLeft: "auto", display: "flex", flexWrap: "wrap", justifyContent: "flex-end", alignItems: "center", gap: "var(--space-5)" }}>
            {myMetrics && (
              <Link
                href={myMetrics}
                style={{
                  font: "var(--type-body-sm)",
                  fontWeight: "var(--weight-semibold)",
                  color: "var(--text-primary)",
                  textDecoration: "none",
                  whiteSpace: "nowrap",
                }}
              >
                My metrics
              </Link>
            )}
            {upload && <UploadMetricsButton />}
            <Suspense fallback={null}>
              <MonthSelect months={months} />
            </Suspense>
            <ThemeToggle />
            {signedIn && (
              <form method="POST" action="/api/logout">
                <Button type="submit" variant="ghost" size="sm" iconLeft={<SignOutIcon />}>
                  {/* Icon only on phones, where the header has no room for the label. */}
                  <span className="gn-sr-only-phone">Sign out</span>
                </Button>
              </form>
            )}
          </div>
        </Container>
      </header>
      {upload && <UploadMetricsDialog command={upload.command} signIn={upload.signIn} />}
    </>
  );
}

function SignOutIcon() {
  return (
    <svg width="14" height="14" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M6.25 13.25h-2.5a1 1 0 0 1-1-1v-8.5a1 1 0 0 1 1-1h2.5M10.5 11 13.5 8l-3-3M13.25 8H6" />
    </svg>
  );
}
