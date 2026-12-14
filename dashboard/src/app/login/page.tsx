import { headers } from "next/headers";
import { dashboardKey, teamTokenConfigured } from "@/lib/auth";
import { demoMode } from "@/lib/demo";
import { oidcSettings } from "@/lib/oidc-config";
import { publicOrigin, uploadCommand } from "@/lib/public-origin";
import { loginErrorMessage, safeNext } from "@/lib/session";
import { Mark } from "@/components/ds/Mark";
import { RunCommand, SignInStep } from "@/components/UploadSteps";
import type { UploadSignIn } from "@/lib/viewer";

// Same card as /cli-auth, so both sign-in forms read as one product: one
// white rounded card on the grey page, the gnomon mark and a Space Grotesk
// heading, a rounded input and a pink primary button.

export const dynamic = "force-dynamic";

export default async function LoginPage({
  searchParams,
}: {
  searchParams: Promise<{ next?: string; error?: string }>;
}) {
  const { next, error: errorCode } = await searchParams;
  // The manager signs in with DASHBOARD_KEY; with OIDC on, members sign in
  // with the provider. With neither, nothing can sign in, so the page says why
  // instead of offering a form that can only fail.
  const keyForm = dashboardKey() !== null;
  // Demo mode shows its key filled in, and says so: a visitor walks through the
  // sign-in a real dashboard has, without being handed a secret to find.
  const demo = demoMode();
  const oidc = oidcSettings();
  const configured = keyForm || oidc !== null;
  const error = configured ? loginErrorMessage(errorCode) : null;
  const target = safeNext(next);
  // Without OIDC a teammate never gets past this page, so it is where they
  // learn how to upload. With OIDC they sign in and find it in the header.
  // Without TEAM_TOKEN as well, every upload is refused, so say nothing.
  // The demo's sign-in hands every visitor the key, so they upload from the header.
  const uploadHint = !demo && !oidc && teamTokenConfigured() ? uploadCommand(publicOrigin(await headers())) : null;

  return (
    // The card stays light in either theme, so pin the accent and focus ring to
    // their light values; the dark theme's pink-200 fails on white.
    <main
      className="grid min-h-screen place-items-center bg-paper-2 p-4 sm:p-10"
      style={{ "--accent": "var(--pink-600)", "--accent-hover": "var(--pink-700)", "--focus-ring": "var(--pink-600)", "--accent-mark": "var(--pink-500)" } as React.CSSProperties}
    >
      <div className="w-full max-w-[480px] rounded-[20px] bg-paper p-6 sm:p-10">
        <div className="flex items-center gap-3">
          <Mark size={32} />
          <span className="serif text-[26px] font-bold tracking-[-0.02em]">gnomon</span>
          <span className="ml-auto whitespace-nowrap rounded-full bg-paper-2 px-3 py-1 text-[12px] font-semibold text-ink-60">
            Team dashboard
          </span>
        </div>

        <h1 className="serif mt-8 mb-2.5 text-[34px] leading-[1.1] font-bold tracking-[-0.01em]">
          {configured ? "Sign in" : demo ? "Demo not set up" : "Dashboard closed"}
        </h1>
        {demo && configured ? (
          <p className="mb-6 max-w-[38ch] text-sm text-ink-60">
            Sign in to see the fictional team&apos;s metrics, and your own once you upload.
          </p>
        ) : oidc ? (
          <p className="mb-6 max-w-[38ch] text-sm text-ink-60">
            Sign in to see your own metrics.
            {keyForm && " Whoever runs this dashboard can use the dashboard key to see the whole team."}
          </p>
        ) : configured ? (
          <p className="mb-6 max-w-[38ch] text-sm text-ink-60">
            Enter the dashboard key to see the team&apos;s metrics. It is not the team token the gnomon
            CLI asks for; whoever runs this dashboard holds it.
          </p>
        ) : demo ? (
          <p className="max-w-[42ch] text-sm text-ink-60">
            This demo signs in with <code className="num">DEMO_DASHBOARD_KEY</code>, which its sign-in page
            shows to every visitor. Whoever runs it has to set that variable to a value different from{" "}
            <code className="num">TEAM_TOKEN</code>.
          </p>
        ) : (
          <p className="max-w-[42ch] text-sm text-ink-60">
            This dashboard is not configured for sign-in: whoever runs it has to set{" "}
            <code className="num">DASHBOARD_KEY</code>, a secret different from{" "}
            <code className="num">TEAM_TOKEN</code>. Uploads from the gnomon CLI keep working meanwhile.
          </p>
        )}

        {error && <p className="mb-5 text-[13px] font-medium text-accent">{error}</p>}

        {oidc && (
          <a
            href={`/api/oidc/login?${new URLSearchParams({ next: target })}`}
            className="mt-2 flex min-h-[52px] w-full items-center justify-center rounded-[10px] bg-[var(--pink-600)] text-base font-bold text-paper transition-colors hover:bg-[var(--pink-700)]"
          >
            Sign in with {oidc.providerName}
          </a>
        )}

        {oidc && keyForm && (
          <p className="my-6 flex items-center gap-3 text-[12px] font-semibold tracking-[.12em] text-ink-60 uppercase">
            <span className="h-px flex-1 bg-[var(--slate-400)]" aria-hidden="true" />
            or
            <span className="h-px flex-1 bg-[var(--slate-400)]" aria-hidden="true" />
          </p>
        )}

        {keyForm && (
          <form method="POST" action="/api/login">
            <input type="hidden" name="next" value={target} />
            <div className="mb-5">
              <label
                htmlFor="dashboard_key"
                className="mb-[7px] block text-[12px] font-semibold tracking-[.12em] text-ink-60 uppercase"
              >
                Dashboard key
              </label>
              <input
                id="dashboard_key"
                name="dashboard_key"
                type={demo ? "text" : "password"}
                required
                autoFocus={!oidc}
                defaultValue={demo ? (dashboardKey() ?? undefined) : undefined}
                placeholder="••••••••••••"
                // The /cli-auth input: slate-500 placeholder (about 5:1 on white)
                // and a 2px ring so keyboard focus clears 3:1.
                className="num w-full rounded-[10px] border border-[var(--slate-400)] bg-paper px-3.5 py-2.5 text-base tracking-[.18em]
                  text-ink outline-none focus:border-accent focus:ring-2 focus:ring-[var(--focus-ring)] placeholder:text-[var(--slate-500)]"
              />
            </div>
            {demo && (
              <p role="note" className="mb-5 max-w-[38ch] rounded-[12px] border border-accent px-4 py-3.5 text-[13px] text-ink">
                The key is filled in because this is a demo. On a real dashboard only whoever runs it holds
                this key, and it opens every person&apos;s metrics.
              </p>
            )}
            <button
              type="submit"
              className="mt-2 min-h-[52px] w-full cursor-pointer rounded-[10px] bg-[var(--pink-600)] text-base font-bold text-paper transition-colors hover:bg-[var(--pink-700)]"
            >
              Sign in
            </button>
          </form>
        )}

        {uploadHint && <UploadHint command={uploadHint} />}
      </div>
    </main>
  );
}

/**
 * The hint shows only with OIDC off and TEAM_TOKEN set, to a visitor who is
 * nobody yet, so its sign-in step reads as a member's: paste the token the
 * manager gave you, then name and email. SignInStep renders that branch as
 * inline text, which is what lets it sit inside the <p> below.
 */
const TEAMMATE_WITHOUT_OIDC: UploadSignIn = { provider: null, token: "ask-manager" };

/** How a teammate uploads from here; the token itself comes from the manager, never this public page. */
function UploadHint({ command }: { command: string }) {
  return (
    <section aria-labelledby="upload-hint" className="mt-8 border-t border-hairline pt-6">
      <h2 id="upload-hint" className="mb-1 text-[15px] font-semibold">
        Upload your metrics
      </h2>
      <p className="mb-4 text-sm text-ink-60">No dashboard key needed. Run this in a terminal:</p>
      <RunCommand command={command} />
      <p className="mt-4 text-sm text-ink-60" style={{ textWrap: "pretty" }}>
        <SignInStep signIn={TEAMMATE_WITHOUT_OIDC} /> Your results show in the terminal and in the
        profile.html it writes.
      </p>
    </section>
  );
}
