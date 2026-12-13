import { cookies } from "next/headers";
import { notFound, redirect } from "next/navigation";
import { teamTokenConfigured } from "@/lib/auth";
import { getDb, getPersonByEmail, uploadedMonths, type Db } from "@/lib/db";
import { dbFor } from "@/lib/demo-db";
import { DEMO_VISITOR_COOKIE, demoMode } from "@/lib/demo";
import { oidcSettings } from "@/lib/oidc-config";
import { uploadCommand } from "@/lib/public-origin";
import { SESSION_COOKIE, readSession, type Session } from "@/lib/session";

type Person = { id: number; email: string; name: string };

/**
 * Who is reading. The manager (DASHBOARD_KEY) sees everyone; a member (OIDC)
 * sees only their own person, which is null until their first upload, since
 * signing in to the pages never creates one.
 */
export type Viewer = { kind: "manager" } | { kind: "member"; email: string; person: Person | null };

export function resolveViewer(db: Db, session: Session): Viewer {
  if (session.kind === "manager") return { kind: "manager" };
  return { kind: "member", email: session.email, person: getPersonByEmail(db, session.email) ?? null };
}

/**
 * Called first by every dashboard page. proxy.ts already redirects requests
 * without a session; checking again next to the data means a matcher mistake
 * cannot quietly publish the team's metrics.
 *
 * Manager only unless the page opts in with `members: true`, and then the
 * page must scope what it shows (canSeeProfile, memberHome). A new page that
 * forgets the option stays closed to members rather than open to them.
 */
export async function requireViewer(opts: { members?: boolean } = {}): Promise<Viewer> {
  // Demo mode: every visitor gets the team view of the fictional team plus
  // their own uploads (requestDb picks the visitor's database), so no page
  // needs a session there.
  if (demoMode()) return { kind: "manager" };
  const session = await readSession((await cookies()).get(SESSION_COOKIE)?.value);
  if (!session) redirect("/login");
  // 404, not 403: a member cannot tell a manager-only page from a missing one.
  if (session.kind === "member" && !opts.members) notFound();
  return resolveViewer(getDb(), session);
}

/**
 * The database a page reads. In demo mode it is the one the visitor cookie
 * names (the fictional team plus that visitor's uploads), or the fictional team
 * alone without a cookie; otherwise the team's database.
 */
export async function requestDb(): Promise<Db> {
  if (!demoMode()) return getDb();
  return dbFor((await cookies()).get(DEMO_VISITOR_COOKIE)?.value);
}

/**
 * A member's landing page: the month they asked for (the header's month
 * picker sends everyone to `/?month=`) when they uploaded it, else their
 * latest, or null before the first upload.
 */
export function memberHome(db: Db, personId: number, month?: string): string | null {
  const months = uploadedMonths(db, personId).map((m) => m.monthKey);
  const target = month && months.includes(month) ? month : months.at(-1);
  return target ? `/p/${personId}/${target}` : null;
}

export function canSeeProfile(viewer: Viewer, personId: number): boolean {
  return viewer.kind === "manager" || viewer.person?.id === personId;
}

/**
 * The upload guide's sign-in step. `in-command`: the manager's Copy puts
 * TEAM_TOKEN in the command, so the browser tab comes with it filled in; they
 * may still reveal it. `reveal`: the same manager with COPY_COMMAND_WITH_TOKEN=0,
 * who copies the bare command and reveals the token apart. `ask-manager`: a
 * member needs it but never sees it here; it exists to limit uploads to people
 * the manager gave it to. `none`: no token to mention.
 */
export type UploadSignIn = { provider: string | null; token: "in-command" | "reveal" | "ask-manager" | "none" };

export function uploadSignIn(viewer: Viewer): UploadSignIn {
  const provider = oidcSettings()?.providerName ?? null;
  if (!teamTokenConfigured()) return { provider, token: "none" };
  if (viewer.kind !== "manager") return { provider, token: "ask-manager" };
  return { provider, token: copyCommandWithToken() ? "in-command" : "reveal" };
}

/** COPY_COMMAND_WITH_TOKEN=0 keeps the team token out of the copied upload command. */
export function copyCommandWithToken(): boolean {
  return (process.env.COPY_COMMAND_WITH_TOKEN ?? "").trim() !== "0";
}

/**
 * The header's shortcuts. `myMetrics`: the signed-in person's own latest
 * month, for anyone signed in with the provider who has uploaded, a manager by
 * email included; the DASHBOARD_KEY session is nobody in particular. `upload`:
 * the command and its sign-in step, for anyone signed in and every demo visitor.
 */
export function headerLinks(
  db: Db,
  session: Session | null,
  origin: string
): { myMetrics: string | null; upload: { command: string; signIn: UploadSignIn } | null } {
  // The demo has no sessions: every visitor is the team view, and may upload.
  if (!session && !demoMode()) return { myMetrics: null, upload: null };
  const person = session?.email ? getPersonByEmail(db, session.email) : undefined;
  const viewer: Viewer = session ? resolveViewer(db, session) : { kind: "manager" };
  return {
    myMetrics: person ? memberHome(db, person.id) : null,
    upload: { command: uploadCommand(origin), signIn: uploadSignIn(viewer) },
  };
}
