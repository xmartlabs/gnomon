import Database from "better-sqlite3";
import fs from "node:fs";
import path from "node:path";
import { currentMonthKey, demoMode, visitorId } from "@/lib/demo";
import { demoUploads } from "@/lib/demo-team";
import { dataDir } from "@/lib/paths";

export type Db = Database.Database;

export function initSchema(db: Db): void {
  db.pragma("journal_mode = WAL");
  db.pragma("foreign_keys = ON");
  db.exec(`
    CREATE TABLE IF NOT EXISTS people (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      email TEXT NOT NULL UNIQUE,
      name TEXT NOT NULL,
      created_at INTEGER NOT NULL DEFAULT (unixepoch() * 1000)
    );
    CREATE TABLE IF NOT EXISTS uploads (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      person_id INTEGER NOT NULL REFERENCES people(id),
      month_key TEXT NOT NULL,
      window_months INTEGER NOT NULL,
      summary_json TEXT NOT NULL,
      uploaded_at INTEGER NOT NULL DEFAULT (unixepoch() * 1000),
      UNIQUE (person_id, month_key)
    );
    CREATE TABLE IF NOT EXISTS settings (
      key TEXT PRIMARY KEY,
      value TEXT NOT NULL
    );
  `);
}

let _db: Db | null = null;
/** The month each demo database was last written for, so getDb() checks it without a query. */
let _demoMonths = new WeakMap<Db, string>();
/** Open visitor databases, oldest first, closed past VISITOR_DBS_OPEN. */
const _visitorDbs = new Map<string, Db>();
const VISITOR_DBS_OPEN = 64;
/** How long an evicted handle stays open for the requests still holding it. */
const EVICTED_CLOSE_DELAY_MS = 60_000;
/** Evicted handles waiting to close, oldest first. */
const _evicted: Db[] = [];
/**
 * At most this many wait: a flood of new visitors closes the oldest at once,
 * so open handles (and file descriptors) stay bounded under any load.
 */
const EVICTED_OPEN = 64;

function dbFile(): string {
  const custom = process.env.GNOMON_DB_PATH;
  if (custom) fs.mkdirSync(path.dirname(custom), { recursive: true });
  const file = custom || path.join(dataDir(), "gnomon.db");
  // Demo mode keeps its fictional team beside the real database, never in it.
  return demoMode() ? path.join(path.dirname(file), "demo.db") : file;
}

/**
 * The database for this request. In demo mode a valid visitor id opens that
 * visitor's own copy (the fictional team plus their uploads); without one,
 * demo.db, the fictional team alone. Outside demo mode the visitor is ignored.
 *
 * Only `create` makes a visitor's file: the sign-in and the upload pass it,
 * for an id the server issued. Pages read a cookie anyone can set, so an id
 * with no file there reads demo.db and leaves nothing on disk.
 */
export function getDb(visitor?: string | null, { create = false }: { create?: boolean } = {}): Db {
  if (demoMode()) {
    const id = visitorId(visitor);
    const db = id ? visitorDb(id, create) : null;
    if (db) return db;
  }
  if (!_db) {
    const db = new Database(dbFile());
    initSchema(db);
    _db = db; // only cache after schema init succeeds, so a failure retries next call
  }
  if (demoMode()) keepDemoTeamCurrent(_db);
  return _db;
}

function keepDemoTeamCurrent(db: Db): void {
  const month = currentMonthKey();
  if (_demoMonths.get(db) !== month) ensureDemoTeam(db, month);
}

function visitorDb(id: string, create: boolean): Db | null {
  let db = _visitorDbs.get(id);
  if (db) {
    _visitorDbs.delete(id); // re-insert below: most recently used last
  } else {
    const dir = path.join(path.dirname(dbFile()), "demo-visitors");
    const file = path.join(dir, `${id}.db`);
    if (!create && !fs.existsSync(file)) return null;
    fs.mkdirSync(dir, { recursive: true });
    const opened = new Database(file);
    initSchema(opened);
    db = opened;
  }
  _visitorDbs.set(id, db);
  if (_visitorDbs.size > VISITOR_DBS_OPEN) {
    const [oldest, handle] = _visitorDbs.entries().next().value!;
    _visitorDbs.delete(oldest);
    // A page that already holds this handle may still be rendering across an
    // await, so it closes later instead of under that request.
    _evicted.push(handle);
    setTimeout(() => closeEvicted(handle), EVICTED_CLOSE_DELAY_MS).unref();
    if (_evicted.length > EVICTED_OPEN) closeEvicted(_evicted[0]);
  }
  keepDemoTeamCurrent(db);
  return db;
}

function closeEvicted(handle: Db): void {
  const i = _evicted.indexOf(handle);
  if (i !== -1) _evicted.splice(i, 1);
  if (handle.open) handle.close();
}

/**
 * Demo mode: the fictional team, ending at `monthKey`. Its uploads are
 * rewritten when the month changes, so the demo always shows the last three
 * months. Visitors upload to the demo too, so only the fictional people's rows
 * are replaced: everyone else's uploads and the stored settings stay.
 */
export function ensureDemoTeam(db: Db, monthKey: string): void {
  const seeded = db.prepare(`SELECT value FROM settings WHERE key = 'demo-month'`).get() as
    | { value: string }
    | undefined;
  if (seeded?.value === monthKey) {
    _demoMonths.set(db, monthKey);
    return;
  }
  const rows = demoUploads(monthKey);
  const emails = [...new Set(rows.map((r) => r.email))];
  db.transaction(() => {
    const forget = db.prepare(`DELETE FROM uploads WHERE person_id IN (SELECT id FROM people WHERE email = ?)`);
    for (const email of emails) forget.run(email);
    for (const row of rows) {
      const person = upsertPerson(db, row.email, row.name);
      upsertUpload(db, { personId: person.id, monthKey: row.monthKey, windowMonths: 6, summaryJson: row.summaryJson });
    }
    db.prepare(`INSERT OR REPLACE INTO settings (key, value) VALUES ('demo-month', ?)`).run(monthKey);
  })();
  _demoMonths.set(db, monthKey);
}

/** Test-only: how many visitor database handles are open, evicted ones included. */
export function _openVisitorDbsForTests(): number {
  return [..._visitorDbs.values(), ..._evicted].filter((db) => db.open).length;
}

/** Test-only: drop the singleton so the next getDb() honors a new GNOMON_DB_PATH. */
export function _resetDbForTests(): void {
  _db = null;
  _demoMonths = new WeakMap();
  for (const handle of _visitorDbs.values()) handle.close();
  _visitorDbs.clear();
  for (const handle of [..._evicted]) closeEvicted(handle);
}

export function upsertPerson(db: Db, email: string, name: string) {
  const normEmail = email.toLowerCase().trim();
  db.prepare(
    `INSERT INTO people (email, name) VALUES (?, ?)
     ON CONFLICT(email) DO UPDATE SET name = excluded.name`
  ).run(normEmail, name.trim());
  return db.prepare(`SELECT id, email, name FROM people WHERE email = ?`)
    .get(normEmail) as { id: number; email: string; name: string };
}

export function upsertUpload(
  db: Db,
  args: { personId: number; monthKey: string; windowMonths: number; summaryJson: string }
): void {
  // Atomic: the upload and its stale-coach-cache eviction must commit together,
  // else a crash between them leaves new metrics beside stale coach text.
  db.transaction(() => {
    db.prepare(
      `INSERT INTO uploads (person_id, month_key, window_months, summary_json)
       VALUES (@personId, @monthKey, @windowMonths, @summaryJson)
       ON CONFLICT(person_id, month_key) DO UPDATE SET
         window_months = excluded.window_months,
         summary_json = excluded.summary_json,
         uploaded_at = unixepoch() * 1000`
    ).run(args);
    // Re-uploading a month supersedes its metrics, so cached AI-coach text for
    // that (person, month) is stale — drop it so it regenerates on next view.
    // Prefix match, not an exact key: coach entries are stamped with the upload
    // they describe (lib/coach.ts), so this also collects any paragraph written
    // by a generation that was still in flight when this upload landed.
    // The bare key is the pre-hash format; without it, entries written by an
    // older build would never be read again and never collected either.
    const coachKey = `coach:${args.personId}:${args.monthKey}`;
    db.prepare(`DELETE FROM settings WHERE key = ? OR key LIKE ? ESCAPE '\\'`)
      .run(coachKey, `${coachKey}:%`);
    // Team insight isn't tied to any one person's upload — it describes the
    // whole team's numbers for this month, so ANY upload landing for this
    // monthKey invalidates it, scoped by monthKey alone (see lib/coach.ts).
    const teamKey = `coach-team:${args.monthKey}`;
    db.prepare(`DELETE FROM settings WHERE key = ? OR key LIKE ? ESCAPE '\\'`)
      .run(teamKey, `${teamKey}:%`);
    // Person suggestions depend on this one person's own data for this month,
    // same per-person scope as the coach cache above, distinct prefix so it
    // never collides with either `coach:` or `coach-team:`.
    const suggestionsKey = `coach-suggestions:${args.personId}:${args.monthKey}`;
    db.prepare(`DELETE FROM settings WHERE key = ? OR key LIKE ? ESCAPE '\\'`)
      .run(suggestionsKey, `${suggestionsKey}:%`);
  })();
}

/** Every monthKey with at least one upload, most recent first. */
export function distinctMonthKeys(db: Db, limit?: number): string[] {
  const sql =
    `SELECT DISTINCT month_key AS monthKey FROM uploads ORDER BY month_key DESC` +
    (limit ? ` LIMIT ?` : "");
  const rows = (limit ? db.prepare(sql).all(limit) : db.prepare(sql).all()) as {
    monthKey: string;
  }[];
  return rows.map((r) => r.monthKey);
}

export function uploadedMonths(db: Db, personId: number) {
  return db.prepare(
    `SELECT month_key AS monthKey, uploaded_at AS uploadedAt
     FROM uploads WHERE person_id = ? ORDER BY month_key`
  ).all(personId) as { monthKey: string; uploadedAt: number }[];
}

export function getPerson(db: Db, id: number) {
  return db.prepare(`SELECT id, email, name FROM people WHERE id = ?`)
    .get(id) as { id: number; email: string; name: string } | undefined;
}

/** The person behind an email, matched the way upsertPerson stores it. */
export function getPersonByEmail(db: Db, email: string) {
  return db.prepare(`SELECT id, email, name FROM people WHERE email = ?`)
    .get(email.trim().toLowerCase()) as { id: number; email: string; name: string } | undefined;
}

export function listPeople(db: Db) {
  return db.prepare(`SELECT id, email, name FROM people ORDER BY name`)
    .all() as { id: number; email: string; name: string }[];
}

export function uploadsForPerson(db: Db, personId: number) {
  const rows = db.prepare(
    `SELECT month_key AS monthKey, window_months AS windowMonths,
            uploaded_at AS uploadedAt, summary_json AS summaryJson
     FROM uploads WHERE person_id = ? ORDER BY month_key`
  ).all(personId) as {
    monthKey: string; windowMonths: number; uploadedAt: number; summaryJson: string;
  }[];
  return rows.map((r) => ({
    monthKey: r.monthKey,
    windowMonths: r.windowMonths,
    uploadedAt: r.uploadedAt,
    summary: JSON.parse(r.summaryJson),
  }));
}

export function getUpload(db: Db, personId: number, monthKey: string) {
  const row = db.prepare(
    `SELECT window_months AS windowMonths, summary_json AS summaryJson
     FROM uploads WHERE person_id = ? AND month_key = ?`
  ).get(personId, monthKey) as { windowMonths: number; summaryJson: string } | undefined;
  return row && { windowMonths: row.windowMonths, summary: JSON.parse(row.summaryJson) };
}

export function latestUploads(db: Db) {
  const rows = db.prepare(
    `SELECT u.person_id AS personId, p.email, p.name, u.month_key AS monthKey, u.summary_json AS summaryJson
     FROM uploads u
     JOIN people p ON p.id = u.person_id
     WHERE u.month_key = (SELECT MAX(month_key) FROM uploads WHERE person_id = u.person_id)`
  ).all() as { personId: number; email: string; name: string; monthKey: string; summaryJson: string }[];
  return rows.map((r) => ({ personId: r.personId, email: r.email, name: r.name, monthKey: r.monthKey, summary: JSON.parse(r.summaryJson) }));
}
