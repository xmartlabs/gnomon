/**
 * DEMO_MODE=1 turns the dashboard into a public showcase: a fictional team in
 * its own database (demo.db), every page open without signing in, and every
 * write closed. Set by mistake on a real deploy, it shows fake data and
 * refuses uploads; the team's own database is never opened.
 */
export function demoMode(): boolean {
  return (process.env.DEMO_MODE ?? "").trim() === "1";
}

/** The calendar month in UTC, as the uploads key it: "2026-12". */
export function currentMonthKey(now: Date = new Date()): string {
  return `${now.getUTCFullYear()}-${String(now.getUTCMonth() + 1).padStart(2, "0")}`;
}
