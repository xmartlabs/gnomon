"use client";

import { useState } from "react";
import { CopyCommand } from "@/components/CopyCommand";
import { commandWithToken, fetchTeamToken } from "@/lib/team-token-client";

/** Stands in for the token in the command on screen. */
export const TOKEN_MASK = "••••••••";

const COPY_FAILED = "Couldn't copy. Select the command, then reveal the team token in step 2 and add it after --team-token=.";

/**
 * The upload command, copied with the team token in it so the browser tab it
 * opens comes with the token filled in. The page shows the token masked: it
 * is fetched on click, never put in the page, and copied without being shown.
 */
export function CopyCommandWithToken({ command }: { command: string }) {
  const [error, setError] = useState<string | null>(null);

  async function withToken(): Promise<string> {
    setError(null);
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
        onCopyError={(reason) => setError(reason ?? COPY_FAILED)}
      />
      {error && (
        <span role="alert" style={{ font: "var(--type-body-sm)", color: "var(--negative)" }}>
          {error}
        </span>
      )}
    </div>
  );
}
