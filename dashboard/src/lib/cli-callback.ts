import { NextResponse } from "next/server";
import { issueTokens } from "@/lib/auth";
import { getDb, upsertPerson, uploadedMonths } from "@/lib/db";
import { uploadHistory } from "@/lib/history";

/**
 * Hands a signed-in uploader back to the CLI's loopback listener: upload
 * tokens plus what this person already uploaded. Shared by the typed-email
 * sign-in and the OIDC callback, so both speak the same contract.
 */
export async function backToCli(
  redirectUri: string,
  identity: { email: string; name: string },
  count: number,
  visitor?: string
): Promise<NextResponse> {
  const answer = await cliTokens(identity, count, visitor);
  const dest = new URL(redirectUri);
  dest.searchParams.set("tokens", JSON.stringify(answer.tokens));
  dest.searchParams.set("uploaded", JSON.stringify(answer.uploaded));
  dest.searchParams.set("uploaded_history", JSON.stringify(answer.uploaded_history));
  return NextResponse.redirect(dest, 302);
}

/**
 * Upload tokens plus what this person already uploaded: the loopback
 * redirect's query, or the JSON answer to a CLI that signs in without a
 * browser. `uploaded` is the legacy alias; `uploaded_history` is the current
 * contract generation the CLI prefers (gnomon/upload/mirdash.py:
 * _history_from_query). Emitting only the alias makes the CLI fall back to its
 * pre-contract planner.
 */
export async function cliTokens(identity: { email: string; name: string }, count: number, visitor?: string) {
  // In demo mode the person lives in the visitor's own database, and the
  // tokens carry the visitor so the upload lands there too.
  const db = getDb(visitor, { create: true });
  const person = upsertPerson(db, identity.email, identity.name);
  return {
    tokens: await issueTokens(person, count, visitor),
    uploaded: uploadedMonths(db, person.id),
    uploaded_history: { outcome: "valid", months: uploadHistory(db, person.id) },
  };
}

/** Back to the /cli-auth form with a fixed error code, the callback and count kept. Relative on purpose. */
export function backToCliForm(error: string, redirectUri: string, count: number): Response {
  const back = new URLSearchParams({ error, redirect_uri: redirectUri, count: String(count) });
  return new NextResponse(null, { status: 303, headers: { Location: `/cli-auth?${back}` } });
}
