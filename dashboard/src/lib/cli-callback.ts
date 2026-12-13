import { NextResponse } from "next/server";
import { issueTokens } from "@/lib/auth";
import { upsertPerson, uploadedMonths } from "@/lib/db";
import { DEMO_VISITOR_COOKIE, DEMO_VISITOR_MAX_AGE_S, demoMode, visitorId } from "@/lib/demo";
import { admitNewVisitor, dbFor, visitorDbExists } from "@/lib/demo-db";
import { isDemoTeamEmail } from "@/lib/demo-team";
import { clientIp } from "@/lib/rate-limit";
import { uploadHistory } from "@/lib/history";

/**
 * backToCli for a browser sign-in, typed or through the provider. In demo mode
 * the upload belongs to this browser: keep the visitor it already has, so a
 * second upload joins the first, or start a new one, and bind the tokens and
 * the visitor cookie to it. The fictional team's addresses are turned away.
 */
export async function backToCliFromBrowser(
  req: Request,
  redirectUri: string,
  identity: { email: string; name: string },
  count: number,
  secure: boolean
): Promise<Response> {
  if (!demoMode()) return backToCli(redirectUri, identity, count);
  if (isDemoTeamEmail(identity.email)) return backToCliForm("demo-email", redirectUri, count);
  let visitor = visitorId(cookieValue(req, DEMO_VISITOR_COOKIE));
  if (!visitor || !visitorDbExists(visitor)) {
    // This sign-in creates a database file: it counts against the guards.
    const refusal = admitNewVisitor(clientIp(req), Date.now());
    if (refusal) return backToCliForm(refusal, redirectUri, count);
    // Always a fresh id: one taken from the cookie would let whoever set the
    // cookie name the new file, and so know which visitor it belongs to.
    visitor = crypto.randomUUID();
  }
  const res = await backToCli(redirectUri, identity, count, visitor);
  res.cookies.set(DEMO_VISITOR_COOKIE, visitor, {
    httpOnly: true,
    sameSite: "lax",
    secure,
    path: "/",
    maxAge: DEMO_VISITOR_MAX_AGE_S,
  });
  return res;
}

/** A cookie's value from the raw Cookie header. */
function cookieValue(req: Request, name: string): string | undefined {
  for (const part of (req.headers.get("cookie") ?? "").split(";")) {
    const [key, ...rest] = part.trim().split("=");
    if (key === name) return rest.join("=");
  }
  return undefined;
}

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
  const db = dbFor(visitor, { create: true });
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
