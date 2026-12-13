import Database from "better-sqlite3";
import fs from "node:fs";
import path from "node:path";
import { getDb, initSchema, upsertPerson, upsertUpload, dbDir, type Db } from "@/lib/db";
import { currentMonthKey, demoMode, visitorId } from "@/lib/demo";
import { demoUploads } from "@/lib/demo-team";

// Demo mode's databases: demo.db with the fictional team, plus one copy per
// visitor (the fictional team and that visitor's uploads). Outside demo mode
// dbFor() is getDb(), so nothing here runs on a real dashboard.

/** The month each demo database was last written for, so dbFor() checks it without a query. */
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

/**
 * The database a request reads and writes. Outside demo mode, getDb(): the
 * visitor is ignored. In demo mode a valid visitor id opens that visitor's own
 * copy; without one, demo.db, the fictional team alone.
 *
 * Only `create` makes a visitor's file: the sign-in and the upload pass it,
 * for an id the server issued. Pages read a cookie anyone can set, so an id
 * with no file there reads demo.db and leaves nothing on disk.
 */
export function dbFor(visitor?: string | null, { create = false }: { create?: boolean } = {}): Db {
  if (!demoMode()) return getDb();
  const id = visitorId(visitor);
  const db = (id ? visitorDb(id, create) : null) ?? getDb();
  keepDemoTeamCurrent(db);
  return db;
}

/** Whether this visitor already has a database on disk. */
export function visitorDbExists(visitor: string): boolean {
  const id = visitorId(visitor);
  return id !== null && (_visitorDbs.has(id) || fs.existsSync(visitorFile(id)));
}

function visitorDir(): string {
  return path.join(dbDir(), "demo-visitors");
}

function visitorFile(id: string): string {
  return path.join(visitorDir(), `${id}.db`);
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
    const file = visitorFile(id);
    if (!create && !fs.existsSync(file)) return null;
    fs.mkdirSync(visitorDir(), { recursive: true });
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
  return db;
}

function closeEvicted(handle: Db): void {
  const i = _evicted.indexOf(handle);
  if (i !== -1) _evicted.splice(i, 1);
  if (handle.open) handle.close();
}

/**
 * The fictional team, ending at `monthKey`. Its uploads are rewritten when the
 * month changes, so the demo always shows the last three months. Visitors
 * upload to the demo too, so only the fictional people's rows are replaced:
 * everyone else's uploads and the stored settings stay.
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

/** Test-only: close every visitor database and forget which months were seeded. */
export function _resetDemoDbForTests(): void {
  _demoMonths = new WeakMap();
  for (const handle of _visitorDbs.values()) handle.close();
  _visitorDbs.clear();
  for (const handle of [..._evicted]) closeEvicted(handle);
}
