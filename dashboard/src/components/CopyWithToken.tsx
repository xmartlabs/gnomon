"use client";

import { useState } from "react";
import { CopyCommand } from "@/components/CopyCommand";
import { RevealToken } from "@/components/RevealToken";
import { commandWithToken, fetchTeamToken } from "@/lib/team-token-client";

/** Stands in for the token in the command on screen. */
export const TOKEN_MASK = "••••••••";

/** CopyFailure puts the Reveal right under it, hence "below". */
const COPY_FAILED = "Couldn't copy. Select the command and add the team token, revealed below, after --team-token=.";

/**
 * The upload command, copied with the team token in it so the browser tab it
 * opens comes with the token filled in. The page shows the token masked: it
 * is fetched on click, never put in the page, and copied without being shown.
 * Only when the copy fails does the token get a place of its own (CopyFailure).
 */
export function CopyCommandWithToken({ command }: { command: string }) {
  const [failure, setFailure] = useState<CopyFailureKind | null>(null);

  async function withToken(): Promise<string> {
    setFailure(null);
    const result = await fetchTeamToken();
    if (!result.ok) throw new Error(result.message);
    return commandWithToken(command, result.token);
  }

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "var(--space-3)" }}>
      <CopyCommand
        command={`${command} --team-token=${TOKEN_MASK}`}
        copyLabel="Copy command with the team token"
        copyText={withToken}
        onCopyError={(reason) => setFailure(reason === null ? { kind: "clipboard" } : { kind: "token", message: reason })}
      />
      {failure && <CopyFailure failure={failure} />}
    </div>
  );
}

/**
 * Why the copy failed. `token`: the token could not be had (an expired
 * session), and its message says why. `clipboard`: the browser refused the
 * clipboard (plain HTTP has none) while the token was fine.
 */
export type CopyFailureKind = { kind: "clipboard" } | { kind: "token"; message: string };

/**
 * The error under the command. A refused clipboard also gets a Reveal, the only
 * place the guide shows the token apart from the copied command; a failed
 * token would only fail again there.
 */
export function CopyFailure({ failure }: { failure: CopyFailureKind }) {
  return (
    <>
      <span role="alert" style={{ font: "var(--type-body-sm)", color: "var(--negative)" }}>
        {failure.kind === "clipboard" ? COPY_FAILED : failure.message}
      </span>
      {failure.kind === "clipboard" && <RevealToken />}
    </>
  );
}
