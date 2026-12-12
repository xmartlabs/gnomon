import { isLoopbackRedirect, teamTokenConfigured } from "@/lib/auth";
import { oidcState } from "@/lib/oidc-config";
import { cliAuthErrorMessage } from "@/lib/session";
import { Mark } from "@/components/ds/Mark";

// Styled like the landing (gnomon.xmartlabs.com): one white rounded card on the
// grey page, the gnomon mark and a Space Grotesk heading, a filled privacy
// note, rounded inputs and a pink primary button.

export default async function CliAuthPage({
  searchParams,
}: {
  searchParams: Promise<{ redirect_uri?: string; count?: string; error?: string; team_token?: string }>;
}) {
  // `gnomon --team-token` without a name and email opens this page with the
  // token in the URL, so only the name and email are left to type.
  const { redirect_uri = "", count = "1", error, team_token = "" } = await searchParams;
  // Refuse the form outright rather than let someone fill it in for a callback
  // the route will reject — this page is the layer that knows a human is here.
  const validCallback = isLoopbackRedirect(redirect_uri);
  const oidc = oidcState();
  // With OIDC on, TEAM_TOKEN is optional; unset, the page never mentions it.
  const askToken = oidc.mode === "off" || teamTokenConfigured();
  // A fixed message per code, never text from the URL.
  const message = cliAuthErrorMessage(error);

  return (
    // The sign-in card stays light in either theme, so pin the accent and focus
    // ring to their light values; the dark theme's pink-200 fails on white.
    <main
      className="grid min-h-screen place-items-center bg-paper-2 p-4 sm:p-10"
      style={{ "--accent": "var(--pink-600)", "--accent-hover": "var(--pink-700)", "--focus-ring": "var(--pink-600)", "--accent-mark": "var(--pink-500)" } as React.CSSProperties}
    >
      <div className="w-full max-w-[480px] rounded-[20px] bg-paper p-6 sm:p-10">
        <div className="flex items-center gap-3">
          <Mark size={32} />
          <span className="serif text-[26px] font-bold tracking-[-0.02em]">gnomon</span>
          <span className="ml-auto whitespace-nowrap rounded-full bg-paper-2 px-3 py-1 text-[12px] font-semibold text-ink-60">
            CLI sign-in
          </span>
        </div>

        <h1 className="serif mt-8 mb-2.5 text-[34px] leading-[1.1] font-bold tracking-[-0.01em]">
          {!validCallback ? "Nothing to authorize" : oidc.mode === "misconfigured" ? "Sign-in closed" : "Authorize upload"}
        </h1>

        {validCallback && oidc.mode === "misconfigured" ? (
          <p className="my-6 max-w-[38ch] rounded-[12px] bg-paper-2 px-4 py-3.5 text-sm text-ink-60">
            Sign-in is not configured: some of the <span className="num text-ink">OIDC_*</span> settings
            are missing. Ask whoever runs this dashboard to finish setting them.
          </p>
        ) : validCallback ? (
          <>
            <p className="max-w-[38ch] text-sm text-ink-60">
              {oidc.mode === "on"
                ? askToken
                  ? "Enter your team token and sign in to let the gnomon CLI upload your build profile."
                  : "Sign in to let the gnomon CLI upload your build profile."
                : "Enter your team token to let the gnomon CLI upload your build profile."}
            </p>

            <div className="my-6 flex gap-[11px] rounded-[12px] bg-paper-2 px-4 py-3.5 text-[13px] text-ink-60">
              <span className="flex-none font-semibold text-gain" aria-hidden="true">§</span>
              <span>
                Only <strong className="font-semibold text-ink">summary statistics</strong> are
                uploaded — prompts and file contents never leave your machine.
              </span>
            </div>

            {message && <p className="mb-5 text-[13px] font-medium text-accent">{message}</p>}

            <form method="POST" action="/api/cli-auth">
              <input type="hidden" name="redirect_uri" value={redirect_uri} />
              <input type="hidden" name="count" value={count} />
              {oidc.mode === "off" && (
                <>
                  <Field name="name" label="Name" type="text" placeholder="Grace Hopper" />
                  <Field name="email" label="Email" type="email" placeholder="grace@company.com" />
                </>
              )}
              {askToken && (
                <Field
                  name="team_token"
                  label="Team token"
                  type="password"
                  placeholder="••••••••••••"
                  defaultValue={team_token || undefined}
                  inputClassName="num tracking-[.18em]"
                />
              )}
              <button
                type="submit"
                className="mt-2 min-h-[52px] w-full cursor-pointer rounded-[10px] bg-[var(--pink-600)] text-base font-bold text-paper transition-colors hover:bg-[var(--pink-700)]"
              >
                {oidc.mode === "on" ? `Sign in with ${oidc.settings.providerName}` : "Authorize"}
              </button>
            </form>
          </>
        ) : (
          <p className="my-6 max-w-[38ch] rounded-[12px] bg-paper-2 px-4 py-3.5 text-sm text-ink-60">
            This page signs the gnomon CLI in. Start it from your terminal — run{" "}
            <span className="num text-ink">xl-ai-insights</span> and it will open this page with a
            local callback attached.
          </p>
        )}

        <div className="mt-[22px] flex justify-between border-t border-hairline pt-3.5 text-[11px] tracking-[.04em] text-ink-60">
          <span>callback</span>
          <span className="num text-ink">{URL.parse(redirect_uri)?.host ?? "—"}</span>
        </div>
      </div>
    </main>
  );
}

function Field({
  name,
  label,
  type,
  placeholder,
  defaultValue,
  inputClassName = "",
}: {
  name: string;
  label: string;
  type: string;
  placeholder: string;
  defaultValue?: string;
  inputClassName?: string;
}) {
  return (
    <div className="mb-5">
      <label
        htmlFor={name}
        className="mb-[7px] block text-[12px] font-semibold tracking-[.12em] text-ink-60 uppercase"
      >
        {label}
      </label>
      <input
        id={name}
        name={name}
        type={type}
        required
        placeholder={placeholder}
        defaultValue={defaultValue}
        // Filled, rounded input whose border turns pink on focus — the
        // landing's control shape, plus a 2px focus ring so keyboard focus
        // clears 3:1 (the border change alone does not). Placeholders use slate-500 (about 5:1 on
        // white); the pale ink-30 failed contrast once the input turned white.
        className={`w-full rounded-[10px] border border-[var(--slate-400)] bg-paper px-3.5 py-2.5 text-base
          text-ink outline-none focus:border-accent focus:ring-2 focus:ring-[var(--focus-ring)] placeholder:text-[var(--slate-500)] ${inputClassName}`}
      />
    </div>
  );
}
