"use client";

import { useEffect, useRef, useState } from "react";
import { CheckIcon, CopyCommand } from "@/components/CopyCommand";
import { commandWithToken, fetchTeamToken } from "@/lib/team-token-client";

type Status =
  | { kind: "idle" }
  | { kind: "loading" }
  | { kind: "copied" }
  | { kind: "error"; message: string }
  // The plain Copy worked: remind that whoever runs it still needs the token.
  | { kind: "plain-copied" };

class TokenError extends Error {}

/** How long the plain copy's reminder stays: long enough to read, not for good. */
const NOTICE_MS = 8000;

const COPY_FAILED = "Couldn't copy. Use Copy, then add --team-token= with the token revealed below.";

/**
 * The upload command with two copies: as shown (to run, reminding that the
 * token is still needed), and to share, with the team token appended so the
 * browser tab skips asking for it. Only for a manager, who
 * can reveal the token anyway. The token is fetched on click, never put in
 * the page, and copied without being shown.
 */
export function CopyCommandWithToken({ command }: { command: string }) {
  const [status, setStatus] = useState<Status>({ kind: "idle" });
  const timer = useRef<number | undefined>(undefined);

  useEffect(() => () => window.clearTimeout(timer.current), []);

  function plainCopied(): void {
    setStatus({ kind: "plain-copied" });
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => setStatus({ kind: "idle" }), NOTICE_MS);
  }

  async function copy(): Promise<void> {
    setStatus({ kind: "loading" });
    const text = fetchTeamToken().then((result) => {
      if (!result.ok) throw new TokenError(result.message);
      return commandWithToken(command, result.token);
    });
    text.catch(() => {}); // handled below; keeps an early clipboard failure from leaving it unhandled
    try {
      if (!navigator.clipboard) throw new Error("no clipboard");
      if (typeof ClipboardItem !== "undefined" && navigator.clipboard.write) {
        // A promise inside ClipboardItem keeps the click's permission across the fetch (Safari needs it).
        const blob = text.then((t) => new Blob([t], { type: "text/plain" }));
        await navigator.clipboard.write([new ClipboardItem({ "text/plain": blob })]);
      } else {
        await navigator.clipboard.writeText(await text);
      }
      setStatus({ kind: "copied" });
      window.clearTimeout(timer.current);
      timer.current = window.setTimeout(() => setStatus({ kind: "idle" }), 2000);
    } catch {
      // The token's own failure (expired session, refused) says more than a clipboard error.
      const tokenError = await text.then(
        () => null,
        (e: unknown) => (e instanceof TokenError ? e.message : null)
      );
      setStatus({ kind: "error", message: tokenError ?? COPY_FAILED });
    }
  }

  const label = status.kind === "copied" ? "Copied" : status.kind === "loading" ? "Copying…" : "Copy to share";
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "var(--space-3)" }}>
      <CopyCommand command={command} stacked onCopied={plainCopied}>
        <button
          type="button"
          className="gn-copy"
          data-status={status.kind === "copied" ? "copied" : "idle"}
          aria-label="Copy command to share, with the team token"
          disabled={status.kind === "loading"}
          onClick={copy}
        >
          {status.kind === "copied" ? <CheckIcon /> : <KeyIcon />}
          <span aria-live="polite">{label}</span>
        </button>
      </CopyCommand>
      <span role="status" className="gn-upload-note gn-copy-notice">
        {status.kind === "plain-copied" &&
          "Copied without the team token. Whoever runs it pastes the token in step 2."}
      </span>
      {status.kind === "error" && (
        <span role="alert" style={{ font: "var(--type-body-sm)", color: "var(--negative)" }}>
          {status.message}
        </span>
      )}
    </div>
  );
}

function KeyIcon() {
  return (
    <svg width="14" height="14" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" aria-hidden="true">
      <circle cx="5.25" cy="10.75" r="2.75" />
      <path d="M7.25 8.75l6-6M11 5l1.75 1.75M9.5 6.5l1.25 1.25" />
    </svg>
  );
}
