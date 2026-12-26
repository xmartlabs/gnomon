import { Container } from "@/components/ds/Container";
import { HeroLead, HeroTitle } from "@/components/ds/Hero";
import { Mark } from "@/components/ds/Mark";
import { Tooltip } from "@/components/ds/Tooltip";
import { DEMO_UNUSED_DAYS } from "@/lib/demo";
import { demoRoster } from "@/lib/demo-team";

const GUIDE_URL = "https://xmartlabs.github.io/gnomon/teams/dashboard/";

/**
 * The demo's /login. Visitors arrive from a link without knowing what gnomon
 * is, so a bare sign-in form reads as a wall: this page says what is behind it
 * (the fictional team, previewed), why a real dashboard asks, what each way in
 * opens there, and what to do once inside. `children` is the sign-in form;
 * `keyFilledIn` says whether that form has the demo's key, which the teammate
 * view needs too.
 */
export function DemoSignIn({ keyFilledIn, children }: { keyFilledIn: boolean; children: React.ReactNode }) {
  return (
    <main className="gn-demo">
      <div className="gn-demo-band">
        <Container>
          <div className="gn-demo-hero">
            <div className="gn-band gn-demo-intro">
              <div className="mb-9 flex items-center gap-3">
                <Mark size={32} />
                <span className="serif text-[26px] font-bold tracking-[-0.02em]">gnomon</span>
              </div>
              <HeroTitle>See how a team works with AI</HeroTitle>
              <HeroLead>
                gnomon scores how each person works with AI agents and shows the whole team on one dashboard. The team
                in this demo is fictional, but the dashboard is ready to use: upload your own metrics and compare.
              </HeroLead>
            </div>

            {/* The card stays light in either theme, as on the real /login, so
                .gn-demo-card pins its colours to their light values. */}
            <section
              aria-labelledby="demo-sign-in"
              className="gn-demo-card"
            >
              <h2 id="demo-sign-in" className="serif mb-2.5 text-[28px] leading-[1.1] font-bold tracking-[-0.01em]">
                Sign in to the demo
              </h2>
              <p className="mb-6 text-sm text-ink-60" style={{ textWrap: "pretty" }}>
                A real dashboard holds real people&apos;s metrics, so it asks you to sign in first.{" "}
                {keyFilledIn
                  ? "The key below is already filled in because this is a demo: press Sign in to see the whole team."
                  : "In this demo, signing in shows you the whole team."}
              </p>
              {children}
            </section>

            <TeamPreview />
          </div>
        </Container>
      </div>

      <Container>
        <div className="gn-demo-body">
          <AccessGuide bothViews={keyFilledIn} />
          <NextSteps />
        </div>
      </Container>
    </main>
  );
}

/** The board's own people and scores, so the visitor sees what signing in opens. */
function TeamPreview() {
  return (
    <section aria-labelledby="demo-team" className="gn-band gn-demo-team">
      <h2 id="demo-team">The team inside</h2>
      <ul>
        {demoRoster().map((p) => (
          <li key={p.name}>
            <span className="gn-demo-name">{p.name}</span>
            <span className="gn-demo-track" aria-hidden="true">
              <span style={{ width: `${p.aq}%` }} />
            </span>
            <span className="gn-demo-aq">{p.aq}</span>
            <span className="gn-demo-tier">{p.tier}</span>
          </li>
        ))}
      </ul>
      <p>Each score is an AQ (Agentic Quotient), from 0 to 100.</p>
    </section>
  );
}

const ACCESS = [
  {
    credential: "Dashboard key",
    opens: "Everyone's metrics",
    detail:
      "For whoever leads the team. With company accounts on, you can turn this key off and choose manager accounts by email instead.",
    hint: "Railway creates a random one with your project; with Docker you generate it yourself. Changing it signs out every browser that used it. To turn it off, remove DASHBOARD_KEY.",
  },
  {
    credential: "Company account",
    opens: "Your own metrics",
    detail:
      "Optional. Teammates sign in with Google, Okta or another provider and see only themselves. The accounts you choose as managers see everyone.",
    hint: "Works with any OpenID Connect provider: Google Workspace, Okta, Microsoft Entra, Auth0, Keycloak and others. You choose which email domains can sign in.",
  },
  {
    credential: "Team token",
    opens: "No pages, only uploads",
    detail:
      "For everyone who uploads from the terminal. Without company accounts, teammates read their own results on their machine, not on the dashboard.",
    hint: "Another random token created with your project, or by you with Docker. Share it privately with your team; change it when someone leaves.",
  },
];

function AccessGuide({ bothViews }: { bothViews: boolean }) {
  return (
    <section aria-labelledby="demo-access">
      <h2 id="demo-access">On your own dashboard, how you sign in decides what you see</h2>
      <p className="gn-demo-lead">
        Whoever runs the dashboard sets this up.
        {bothViews && " This demo lets you try the first two: the whole team, or one teammate's own view."}
      </p>
      <ul className="gn-demo-access">
        {ACCESS.map((a) => (
          <li key={a.credential}>
            <div className="gn-demo-credential">
              <h3>{a.credential}</h3>
              {/* Narrow enough to stay on a phone's screen under the shortest name. */}
              <Tooltip label={a.hint} width={220} />
            </div>
            <div>
              <strong>{a.opens}</strong>
              <p>{a.detail}</p>
            </div>
          </li>
        ))}
      </ul>
      <p className="gn-demo-ready">
        This is a demo, but gnomon is ready to use with your team: deploy it on Railway or with Docker.
      </p>
      <a className="gn-demo-link" href={GUIDE_URL}>
        Set up your own dashboard
      </a>
    </section>
  );
}

const STEPS = [
  { title: "Look around the team", detail: "Open anyone's profile to see what they do well and what to improve." },
  {
    title: "Add your own metrics",
    detail:
      "In the team view, press Upload metrics and run the command it gives you on the machine where you use your AI tools.",
  },
  {
    title: "Find yourself on the board",
    detail: "Refresh the page to see your month next to the fictional team.",
  },
];

function NextSteps() {
  return (
    <section aria-labelledby="demo-steps">
      <h2 id="demo-steps">Once you are in</h2>
      <ol className="gn-steps">
        {STEPS.map((s, i) => (
          <li key={s.title}>
            <span className="gn-step-n" aria-hidden="true">
              {i + 1}
            </span>
            <h3>{s.title}</h3>
            <p>{s.detail}</p>
          </li>
        ))}
      </ol>
      <div className="gn-demo-private">
        <h3>What you upload is yours</h3>
        <p>
          Other visitors never see it. It shows up only in this browser and is deleted after {DEMO_UNUSED_DAYS} days
          without a visit.
        </p>
      </div>
    </section>
  );
}
