/**
 * DEMO_MODE=1 turns the dashboard into a public showcase: a fictional team in
 * its own database (demo.db), a sign-in page with the dashboard key filled in,
 * and the team token shown to everyone. Each visitor's uploads go to a database of their
 * own, named by a cookie, so nobody sees what another visitor uploaded. Set by
 * mistake on a real deploy, the team's own database is never opened.
 */
export function demoMode(): boolean {
  return (process.env.DEMO_MODE ?? "").trim() === "1";
}

/** The calendar month in UTC, as the uploads key it: "2026-12". */
export function currentMonthKey(now: Date = new Date()): string {
  return `${now.getUTCFullYear()}-${String(now.getUTCMonth() + 1).padStart(2, "0")}`;
}

/**
 * The fictional teammate whose own view a demo visitor can open, to see what a
 * company account shows on a real dashboard. One of demo-team.ts's people.
 */
export const DEMO_TEAMMATE = { email: "ada@example.com", name: "Ada Lovelace" };

/** A visitor's uploads are deleted once nobody opened them for this long; the pages say so. */
export const DEMO_UNUSED_DAYS = 30;

/** The browser cookie that names a demo visitor's own database. */
export const DEMO_VISITOR_COOKIE = "gnomon_demo_visitor";

/** A year: long enough to come back to an upload, short of forever. */
export const DEMO_VISITOR_MAX_AGE_S = 365 * 24 * 60 * 60;

const VISITOR_ID = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/;

/**
 * A visitor id as crypto.randomUUID() makes it, else null. The id names a file
 * on disk, so anything else (a path, a dot) is never passed on.
 */
export function visitorId(raw: string | null | undefined): string | null {
  return typeof raw === "string" && VISITOR_ID.test(raw) ? raw : null;
}
