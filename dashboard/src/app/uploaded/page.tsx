import { Mark } from "@/components/ds/Mark";
import { demoMode } from "@/lib/demo";
import { oidcSettings } from "@/lib/oidc-config";
import { safeNext } from "@/lib/session";

// Where the CLI lands after an upload. It is public and shows no metrics. The
// CLI sign-in leaves no browser session, so the profile link still asks for a
// sign-in: the provider's when OIDC is on (it opens the teammate's own
// profile), otherwise DASHBOARD_KEY, which most uploaders do not hold. Same
// card as /login and /cli-auth.

export const dynamic = "force-dynamic";

export default async function UploadedPage({
  searchParams,
}: {
  searchParams: Promise<{ next?: string }>;
}) {
  const { next } = await searchParams;
  const oidc = oidcSettings();
  // A demo visitor reads their profile in this same browser, after a sign-in whose key is filled in.
  const demo = demoMode();

  return (
    <main
      className="grid min-h-screen place-items-center bg-paper-2 p-4 sm:p-10"
      style={{ "--accent": "var(--pink-600)", "--accent-hover": "var(--pink-700)", "--focus-ring": "var(--pink-600)" } as React.CSSProperties}
    >
      <div className="w-full max-w-[480px] rounded-[20px] bg-paper p-6 sm:p-10">
        <div className="flex items-center gap-3">
          <Mark size={32} />
          <span className="serif text-[26px] font-bold tracking-[-0.02em]">gnomon</span>
          <span className="ml-auto whitespace-nowrap rounded-full bg-paper-2 px-3 py-1 text-[12px] font-semibold text-ink-60">
            Upload
          </span>
        </div>

        <h1 className="serif mt-8 mb-2.5 text-[34px] leading-[1.1] font-bold tracking-[-0.01em]">
          Profile uploaded
        </h1>
        <p className="max-w-[42ch] text-sm text-ink-60">
          Your build profile is on the team dashboard. You can close this tab.
        </p>

        <div className="my-6 flex gap-[11px] rounded-[12px] bg-paper-2 px-4 py-3.5 text-[13px] text-ink-60">
          <span className="flex-none font-semibold text-gain" aria-hidden="true">§</span>
          <span>
            A full copy of your profile is on your machine. Open <code className="num text-ink">profile.html</code> in
            the folder printed by the CLI.
          </span>
        </div>

        <a
          href={safeNext(next)}
          className="flex min-h-[52px] w-full items-center justify-center rounded-[10px] border border-[var(--slate-400)] text-base font-bold text-ink transition-colors hover:border-accent"
        >
          {demo || oidc ? "Open your profile" : "Open the team dashboard"}
        </a>
        <p className="mt-2.5 text-center text-[12px] text-ink-60">
          {demo
            ? "Only you see it, in this browser. The sign-in comes with the key filled in."
            : oidc
              ? `Sign in with ${oidc.providerName} to see it.`
              : "Needs the dashboard key."}
        </p>
      </div>
    </main>
  );
}
