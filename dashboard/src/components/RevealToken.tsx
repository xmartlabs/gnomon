"use client";

import { useEffect, useRef, useState } from "react";
import { CopyCommand } from "@/components/CopyCommand";
import { fetchTeamToken } from "@/lib/team-token-client";

/** How long a revealed token stays on screen, so it is not left up during a screen share. */
export const REVEAL_MS = 30_000;

type State = { kind: "hidden" } | { kind: "loading" } | { kind: "shown"; token: string } | { kind: "error"; message: string };

/**
 * The team token, masked until asked for. The token is fetched on click from
 * /api/team-token (page session + same site only; in demo mode any visitor) and
 * never rendered into the page, so it stays out of the HTML and anything that
 * captures it.
 */
export function RevealToken() {
  const [state, setState] = useState<State>({ kind: "hidden" });
  const timer = useRef<number | undefined>(undefined);

  useEffect(() => () => window.clearTimeout(timer.current), []);

  function hide(): void {
    window.clearTimeout(timer.current);
    setState({ kind: "hidden" });
  }

  async function reveal(): Promise<void> {
    setState({ kind: "loading" });
    const result = await fetchTeamToken();
    if (!result.ok) {
      setState({ kind: "error", message: result.message });
      return;
    }
    setState({ kind: "shown", token: result.token });
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(hide, REVEAL_MS);
  }

  if (state.kind === "shown") {
    return (
      <CopyCommand command={state.token} prompt={false} copyLabel="Copy team token">
        <button type="button" className="gn-copy" aria-label="Hide team token" onClick={hide}>
          <EyeIcon off />
          <span>Hide</span>
        </button>
      </CopyCommand>
    );
  }

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "var(--space-3)" }}>
      <div className="gn-terminal">
        <span className="gn-terminal-mask" aria-hidden="true">
          ••••••••••••••••
        </span>
        <span className="gn-terminal-actions">
          <button
            type="button"
            className="gn-copy"
            aria-label="Reveal team token"
            disabled={state.kind === "loading"}
            onClick={reveal}
          >
            <EyeIcon />
            <span>{state.kind === "loading" ? "Revealing…" : "Reveal"}</span>
          </button>
        </span>
      </div>
      {state.kind === "error" && (
        <span role="alert" style={{ font: "var(--type-body-sm)", color: "var(--negative)" }}>
          {state.message}
        </span>
      )}
    </div>
  );
}

export function EyeIcon({ off }: { off?: boolean }) {
  return (
    <svg width="14" height="14" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" aria-hidden="true">
      <path d="M1.75 8s2.25-4.5 6.25-4.5S14.25 8 14.25 8 12 12.5 8 12.5 1.75 8 1.75 8z" strokeLinejoin="round" />
      <circle cx="8" cy="8" r="1.9" />
      {off && <path d="M2.5 2.5l11 11" strokeLinecap="round" />}
    </svg>
  );
}
