import { DEMO_TEAMMATE, DEMO_UNUSED_DAYS } from "@/lib/demo";

// borderBottom: .gn-app underlines links with one, which would double this underline.
const LINK: React.CSSProperties = { color: "white", fontWeight: 700, textDecoration: "underline", borderBottom: 0 };

/**
 * Above every page in demo mode, so nobody mistakes the fictional team for a
 * real one, or wonders who sees their upload: only they do, in this browser.
 * It also switches between the two views a real dashboard has, the whole team
 * and one teammate's own. `teammate` says which one is on screen. `demoKey` is
 * the demo's public key, which the way back to the team signs in with, as
 * /login does; null hides both switches, since nobody can sign in.
 */
export function DemoBanner({ teammate, demoKey }: { teammate: boolean; demoKey: string | null }) {
  return (
    <div
      role="note"
      style={{
        // Its focus ring is white: the theme's pink one would vanish on this pink.
        ["--focus-ring" as string]: "white",
        display: "flex",
        flexWrap: "wrap",
        justifyContent: "center",
        columnGap: "var(--space-6)",
        background: "var(--pink-600)",
        color: "white",
        fontSize: 14,
        textAlign: "center",
        padding: "var(--space-2) var(--space-4)",
      }}
    >
      <span>
        {teammate
          ? `Demo: this is what ${DEMO_TEAMMATE.name}, a teammate, sees with a company account: only their own metrics.`
          : `Demo: a fictional team, with made-up numbers. What you upload is only visible to you, in this browser, and is deleted after ${DEMO_UNUSED_DAYS} days without a visit.`}
      </span>
      {demoKey && (
        <form method="POST" action={teammate ? "/api/login" : "/api/login/demo"}>
          {teammate && <input type="hidden" name="dashboard_key" value={demoKey} />}
          <button type="submit" style={{ ...LINK, cursor: "pointer" }}>
            {teammate ? "See the whole team" : "See it as a teammate"}
          </button>
        </form>
      )}
      <a href="https://xmartlabs.github.io/gnomon/teams/dashboard/" style={LINK}>
        Run your own dashboard
      </a>
    </div>
  );
}
