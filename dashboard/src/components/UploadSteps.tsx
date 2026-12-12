import { CopyCommand } from "@/components/CopyCommand";
import { CopyCommandWithToken } from "@/components/CopyWithToken";
import { RevealToken } from "@/components/RevealToken";
import type { UploadSignIn } from "@/lib/viewer";

/**
 * How a teammate gets a month onto this dashboard, in the order they do it.
 * `forSelf`: a member reading their own empty profile, not the manager
 * setting up the team.
 */
export function UploadSteps({
  command,
  signIn,
  forSelf = false,
}: {
  command: string;
  signIn: UploadSignIn;
  forSelf?: boolean;
}) {
  return (
    <ol className="gn-steps">
      <Step n={1} title={runStepTitle(signIn)}>
        <RunCommand command={command} withToken={signIn.token === "in-command"} />
      </Step>
      <Step n={2} title={signInTitle(signIn)}>
        <SignInStep signIn={signIn} />
      </Step>
      <Step n={3} title="Refresh this page">
        {forSelf
          ? "Your month shows up here, scored."
          : "Their month shows up here, scored. Everyone else repeats steps 1 and 2."}
      </Step>
    </ol>
  );
}

/**
 * The first step's title, here and in the header's upload dialog. A manager
 * whose copy carries the token can also send the command to the team.
 */
export function runStepTitle(signIn: UploadSignIn): string {
  return signIn.token === "in-command" ? "Run this in a terminal, or share it with your team" : "Run this in a terminal";
}

/**
 * The upload command to copy, and what it needs installed. `withToken`: the
 * copy carries the team token, for a manager (see COPY_COMMAND_WITH_TOKEN).
 */
export function RunCommand({ command, withToken = false }: { command: string; withToken?: boolean }) {
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "var(--space-4)" }}>
      {withToken ? <CopyCommandWithToken command={command} /> : <CopyCommand command={command} />}
      {withToken && (
        <span className="gn-upload-note">
          The copied command includes the team token. Share it only with your team.
        </span>
      )}
      <span className="gn-upload-note">
        Needs{" "}
        <a href="https://docs.astral.sh/uv/getting-started/installation/" target="_blank" rel="noopener noreferrer">
          uv
        </a>{" "}
        installed.
      </span>
    </div>
  );
}

/** The sign-in step's title: what the browser tab the command opens asks for. */
export function signInTitle(signIn: UploadSignIn): string {
  if (signIn.provider) return `Sign in with ${signIn.provider}`;
  if (signIn.token === "in-command") return "Enter your name and email";
  return signIn.token === "none" ? "Sign in" : "Sign in with the team token";
}

/**
 * What to do in that tab. The token itself is fetched on click by RevealToken
 * and only for a manager, whose copied command may already carry it; a member
 * is told to ask for it.
 */
export function SignInStep({ signIn }: { signIn: UploadSignIn }) {
  // With OIDC off, /cli-auth also asks for a name and email.
  const signInThere = signIn.provider ? `, then sign in with ${signIn.provider}` : " and enter your name and email";
  if (signIn.token === "in-command") {
    const there = signIn.provider ? `Sign in with ${signIn.provider} there.` : "Enter your name and email there.";
    return (
      <div style={{ display: "flex", flexDirection: "column", gap: "var(--space-4)" }}>
        <span>A browser tab opens with the team token already filled in. {there} If you need the token on its own:</span>
        <RevealToken />
      </div>
    );
  }
  if (signIn.token === "reveal") {
    return (
      <div style={{ display: "flex", flexDirection: "column", gap: "var(--space-4)" }}>
        <span>A browser tab opens. Paste the team token there{signInThere}:</span>
        <RevealToken />
      </div>
    );
  }
  if (signIn.token === "ask-manager") {
    return <span>A browser tab opens. Paste the team token your manager gave you{signInThere}.</span>;
  }
  if (signIn.provider) return <span>A browser tab opens. Sign in with {signIn.provider} there.</span>;
  // OIDC off and no TEAM_TOKEN: nothing can prove who uploads (the Docker
  // entrypoint refuses to start like this; `next dev` does not).
  return <span>This server refuses uploads until whoever runs it sets TEAM_TOKEN.</span>;
}

function Step({ n, title, children }: { n: number; title: string; children: React.ReactNode }) {
  return (
    <li>
      <span className="gn-step-n" aria-hidden="true">
        {n}
      </span>
      <span style={{ font: "var(--type-title-sm)", color: "var(--text-primary)", alignSelf: "center" }}>{title}</span>
      <div style={{ font: "var(--type-body)", color: "var(--text-secondary)", textWrap: "pretty" }}>{children}</div>
    </li>
  );
}
