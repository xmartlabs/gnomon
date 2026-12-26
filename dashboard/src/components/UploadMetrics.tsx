"use client";

import { Button } from "@/components/ds/Button";
import { RunCommand, runStepTitle, SignInStep, signInTitle } from "@/components/UploadSteps";
import type { UploadSignIn } from "@/lib/viewer";

const DIALOG_ID = "upload-metrics-dialog";

function dialogElement(): HTMLDialogElement | null {
  return document.getElementById(DIALOG_ID) as HTMLDialogElement | null;
}

/**
 * The header's "Upload metrics" button; it opens UploadMetricsDialog by id.
 * Render the two together, as AppHeader does from its one `upload` prop. A
 * button without its dialog fails loudly on click instead of doing nothing.
 */
export function UploadMetricsButton() {
  return (
    <Button
      variant="secondary"
      size="sm"
      iconLeft={<UploadIcon />}
      ariaHasPopup="dialog"
      ariaControls={DIALOG_ID}
      onClick={() => {
        const dialog = dialogElement();
        if (!dialog) throw new Error(`UploadMetricsButton: no <dialog id="${DIALOG_ID}"> on the page; render UploadMetricsDialog with it.`);
        dialog.showModal();
      }}
    >
      {/* Icon only on phones, where the header has no room for the label. */}
      <span className="gn-sr-only-phone">Upload metrics</span>
    </Button>
  );
}

/**
 * How to upload a month from here: the command for this server and, when the
 * browser tab it opens asks for one, the team token (revealed on click for a
 * manager, from the manager for a member). AppHeader renders it after the
 * header, so it takes the page's colours and not the dark band's.
 */
export function UploadMetricsDialog({ command, signIn }: { command: string; signIn: UploadSignIn }) {
  return (
    <dialog
      id={DIALOG_ID}
      className="gn-dialog"
      aria-labelledby={`${DIALOG_ID}-title`}
      aria-describedby={`${DIALOG_ID}-text`}
      onClick={(e) => {
        // A click on the backdrop lands on the dialog itself.
        if (e.target === e.currentTarget) e.currentTarget.close();
      }}
    >
      <div className="gn-dialog-body">
        <div className="gn-dialog-head">
          <div>
            <h2 id={`${DIALOG_ID}-title`} className="gn-dialog-title">
              Upload your metrics
            </h2>
            <p id={`${DIALOG_ID}-text`} className="gn-dialog-text">
              Run this on the machine where you use your AI tools. It reads your local sessions and sends your metrics here.
            </p>
          </div>
          <button type="button" className="gn-dialog-close" aria-label="Close" onClick={() => dialogElement()?.close()}>
            <CloseIcon />
          </button>
        </div>
        <ol className="gn-dialog-steps">
          <li>
            <span className="gn-step-n" aria-hidden="true">
              1
            </span>
            <span className="gn-dialog-step-title">{runStepTitle(signIn)}</span>
            <div className="gn-dialog-step-body">
              <RunCommand command={command} withToken={signIn.token === "in-command"} demo={signIn.demo} />
            </div>
          </li>
          <li>
            <span className="gn-step-n" aria-hidden="true">
              2
            </span>
            <span className="gn-dialog-step-title">{signInTitle(signIn)}</span>
            <div className="gn-dialog-step-body">
              <SignInStep signIn={signIn} />
            </div>
          </li>
          {signIn.demo && (
            <li>
              <span className="gn-step-n" aria-hidden="true">
                3
              </span>
              <span className="gn-dialog-step-title">Refresh this page</span>
              <div className="gn-dialog-step-body">
                You appear on the board with the fictional team. Only you see it, in the browser where you signed in.
              </div>
            </li>
          )}
        </ol>
      </div>
    </dialog>
  );
}

function UploadIcon() {
  return (
    <svg width="14" height="14" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M8 10.5V2.75M4.75 6 8 2.75 11.25 6M2.75 10.75v1.5c0 .55.45 1 1 1h8.5c.55 0 1-.45 1-1v-1.5" />
    </svg>
  );
}

function CloseIcon() {
  return (
    <svg width="14" height="14" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" aria-hidden="true">
      <path d="M4 4l8 8M12 4l-8 8" />
    </svg>
  );
}
