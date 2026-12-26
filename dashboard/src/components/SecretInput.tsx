"use client";

import { useState } from "react";
import { EyeIcon } from "@/components/RevealToken";

/**
 * A filled-in secret, hidden like a password until the eye button shows it.
 * The button does nothing without JavaScript, and the form still submits.
 */
export function SecretInput({
  id,
  name,
  value,
  what,
  className,
}: {
  id: string;
  name: string;
  value: string;
  /** Names the secret for the button, e.g. "key" gives "Show key". */
  what: string;
  className: string;
}) {
  const [shown, setShown] = useState(false);
  return (
    <div className="relative">
      <input
        id={id}
        name={name}
        type={shown ? "text" : "password"}
        required
        autoComplete="off"
        defaultValue={value}
        className={`${className} pr-12`}
      />
      <button
        type="button"
        aria-label={shown ? `Hide ${what}` : `Show ${what}`}
        aria-controls={id}
        onClick={() => setShown(!shown)}
        className="absolute inset-y-0 right-1 grid w-11 cursor-pointer place-items-center rounded-[10px] text-ink-60 hover:text-ink"
      >
        <EyeIcon off={shown} />
      </button>
    </div>
  );
}
