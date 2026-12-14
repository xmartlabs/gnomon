"use client";

import { useEffect, useRef, useState } from "react";

type Status = "idle" | "copied" | "manual";

const LABEL: Record<Status, string> = { idle: "Copy", copied: "Copied", manual: "Press Ctrl+C" };

/**
 * A shell command in a terminal-style block with a copy button. The Clipboard
 * API only exists on HTTPS and localhost, so a plain-HTTP deployment falls back
 * to execCommand; if that fails too, the command is left selected for Ctrl+C.
 *
 * `copyText`: what to copy when it differs from what is shown and is only
 * known on click (the command with the team token in it). It has no
 * execCommand fallback, since selecting the page would copy what is shown; a
 * failure goes to `onCopyError` with the rejection's message, if any.
 */
export function CopyCommand({
  command,
  prompt = true,
  copyLabel = "Copy command",
  copyText,
  onCopyError,
  children,
}: {
  command: string;
  /** Show the `$` shell prompt; off for a value that is pasted rather than run. */
  prompt?: boolean;
  /** Accessible name of the copy button. */
  copyLabel?: string;
  copyText?: () => Promise<string>;
  onCopyError?: (message: string | null) => void;
  /** Extra buttons after Copy, in the same style. */
  children?: React.ReactNode;
}) {
  const codeRef = useRef<HTMLElement>(null);
  const timer = useRef<number | undefined>(undefined);
  const [status, setStatus] = useState<Status>("idle");

  useEffect(() => () => window.clearTimeout(timer.current), []);

  function selectCommand(): void {
    const node = codeRef.current;
    const selection = window.getSelection();
    if (!node || !selection) return;
    const range = document.createRange();
    range.selectNodeContents(node);
    selection.removeAllRanges();
    selection.addRange(range);
  }

  function copied(): void {
    setStatus("copied");
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => setStatus("idle"), 2000);
  }

  async function copyResolved(resolve: () => Promise<string>): Promise<void> {
    setStatus("idle");
    const text = resolve();
    text.catch(() => {}); // read below; keeps an early clipboard failure from leaving it unhandled
    try {
      if (!navigator.clipboard) throw new Error("no clipboard");
      if (typeof ClipboardItem !== "undefined" && navigator.clipboard.write) {
        // A promise inside ClipboardItem keeps the click's permission across the fetch (Safari needs it).
        const blob = text.then((t) => new Blob([t], { type: "text/plain" }));
        await navigator.clipboard.write([new ClipboardItem({ "text/plain": blob })]);
      } else {
        await navigator.clipboard.writeText(await text);
      }
      copied();
    } catch {
      // Why the text could not be had (an expired session) says more than a clipboard error.
      const reason = await text.then(
        () => null,
        (e: unknown) => (e instanceof Error ? e.message : null)
      );
      onCopyError?.(reason);
    }
  }

  async function copy(): Promise<void> {
    if (copyText) return copyResolved(copyText);
    let ok = false;
    try {
      if (navigator.clipboard) {
        await navigator.clipboard.writeText(command);
        ok = true;
      }
    } catch {
      ok = false;
    }
    if (!ok) {
      selectCommand();
      ok = document.execCommand?.("copy") ?? false;
    }
    setStatus(ok ? "copied" : "manual");
    window.clearTimeout(timer.current);
    if (ok) timer.current = window.setTimeout(() => setStatus("idle"), 2000);
  }

  return (
    <div className="gn-terminal">
      {prompt && (
        <span className="gn-terminal-prompt" aria-hidden="true">
          $
        </span>
      )}
      <code ref={codeRef}>{prompt ? tokens(command) : <span className="gn-terminal-value">{command}</span>}</code>
      <span className="gn-terminal-actions">
        <button type="button" className="gn-copy" data-status={status} aria-label={copyLabel} onClick={copy}>
          {status === "copied" ? <CheckIcon /> : <CopyIcon />}
          {/* Every label this button can show sits in the same cell, the unused
              ones hidden, so the button keeps the width of the longest and the
              command beside it never rewraps when the label changes. A copy
              that fetches its text (copyText) never falls back to "manual". */}
          <span className="gn-copy-labels">
            <span className="gn-copy-label" aria-live="polite">{LABEL[status]}</span>
            {(copyText ? [LABEL.idle, LABEL.copied] : Object.values(LABEL)).map((label) => (
              <span key={label} className="gn-copy-sizer" aria-hidden="true">
                {label}
              </span>
            ))}
          </span>
        </button>
        {children}
      </span>
    </div>
  );
}

/**
 * Wrap lines between words, never inside a flag like `--dashboard-url`. A
 * `--flag=value` breaks after the `=`, and the value itself only breaks when
 * it can't fit on a line. The text content stays exactly `command`.
 */
function tokens(command: string): React.ReactNode[] {
  return command.split(" ").flatMap((word, i) => {
    const eq = word.indexOf("=");
    const parts =
      eq === -1
        ? [<span key={`w${i}`}>{word}</span>]
        : [
            <span key={`w${i}`}>{word.slice(0, eq + 1)}</span>,
            <wbr key={`b${i}`} />,
            <span key={`v${i}`} className="gn-terminal-value">
              {word.slice(eq + 1)}
            </span>,
          ];
    return i === 0 ? parts : [" ", ...parts];
  });
}

function CopyIcon() {
  return (
    <svg width="14" height="14" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" aria-hidden="true">
      <rect x="5.25" y="5.25" width="8.5" height="8.5" rx="1.75" />
      <path d="M10.75 5.25V3.5a1.25 1.25 0 0 0-1.25-1.25h-6A1.25 1.25 0 0 0 2.25 3.5v6a1.25 1.25 0 0 0 1.25 1.25h1.75" />
    </svg>
  );
}

function CheckIcon() {
  return (
    <svg width="14" height="14" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.75" aria-hidden="true">
      <path d="M3 8.5l3.25 3.25L13 5" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}
