import Database from "better-sqlite3";
import fs from "node:fs";
import path from "node:path";
import { getDb, initSchema, upsertPerson, upsertUpload, dbDir, type Db } from "@/lib/db";
import { DEMO_UNUSED_DAYS, currentMonthKey, demoMode, visitorId } from "@/lib/demo";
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

/** New visitors one throttle bucket may start per minute (one bucket for everyone behind Railway's proxy). */
const NEW_VISITORS_PER_MINUTE = 30;
const NEW_VISITOR_WINDOW_MS = 60_000;
/** When each bucket's recent new visitors started, oldest first. */
let _newVisitors = new Map<string, number[]>();
const DEFAULT_MAX_VISITOR_MB = 1024;

/**
 * Whether a sign-in may start a new visitor, and so a new database file. The
 * team token is public in demo mode and a correct token never counts as a
 * failed attempt, so without this a script could fill the volume. Returns the
 * refusal code for the sign-in form, or null to go ahead.
 */
export function admitNewVisitor(bucket: string, now: number): "demo-busy" | "demo-full" | null {
  if (visitorsFull()) return "demo-full";
  const recent = (_newVisitors.get(bucket) ?? []).filter((t) => now - t < NEW_VISITOR_WINDOW_MS);
  if (recent.length >= NEW_VISITORS_PER_MINUTE) {
    _newVisitors.set(bucket, recent);
    return "demo-busy";
  }
  recent.push(now);
  _newVisitors.delete(bucket); // re-insert: most recently active last
  _newVisitors.set(bucket, recent);
  if (_newVisitors.size > 10_000) _newVisitors.delete(_newVisitors.keys().next().value!);
  return null;
}

/** The visitors' total bytes on disk, measured at most once per USAGE_TTL_MS. */
let _usage: { bytes: number; at: number } | null = null;
const USAGE_TTL_MS = 5_000;

/** Whether the visitors' databases use up DEMO_MAX_VISITOR_MB (default 1024) on the volume. */
export function visitorsFull(): boolean {
  const raw = Number((process.env.DEMO_MAX_VISITOR_MB ?? "").trim() || DEFAULT_MAX_VISITOR_MB);
  const budget = (Number.isFinite(raw) && raw >= 0 ? raw : DEFAULT_MAX_VISITOR_MB) * 1024 * 1024;
  return visitorBytes(Date.now()) >= budget;
}

/** A visitor's database file, or the journal SQLite keeps beside it. */
const VISITOR_FILE = /^([0-9a-f-]{36})\.db(?:-wal|-shm|-journal)?$/;
/** A visitor's database nobody opened for this long is deleted at the next measurement. */
const UNUSED_FOR_MS = DEMO_UNUSED_DAYS * 24 * 60 * 60 * 1000;
/** How often a database in use has its modification time moved, as its last use. */
const TOUCH_EVERY_MS = 24 * 60 * 60 * 1000;
/** When each open visitor database last had its modification time moved. */
const _touched = new Map<string, number>();

/**
 * Walking the directory costs one stat per file, so uploads and sign-ins share
 * one measurement for a few seconds instead of each paying for it. The same
 * walk deletes the databases nobody used for UNUSED_FOR_MS, so a demo that
 * filled up takes visitors again once the old ones go.
 */
function visitorBytes(now: number): number {
  if (_usage && now - _usage.at < USAGE_TTL_MS) return _usage.bytes;
  let bytes = 0;
  let names: string[] = [];
  try {
    names = fs.readdirSync(visitorDir());
  } catch {
    // no visitor yet
  }
  const visitors = new Map<string, { names: string[]; bytes: number; lastUsed: number }>();
  for (const name of names) {
    let stat: fs.Stats;
    try {
      stat = fs.statSync(path.join(visitorDir(), name));
    } catch {
      continue; // removed meanwhile
    }
    const id = VISITOR_FILE.exec(name)?.[1];
    if (!id) {
      bytes += stat.size;
      continue;
    }
    const files = visitors.get(id) ?? { names: [], bytes: 0, lastUsed: 0 };
    files.names.push(name);
    files.bytes += stat.size;
    files.lastUsed = Math.max(files.lastUsed, stat.mtimeMs);
    visitors.set(id, files);
  }
  for (const [id, files] of visitors) {
    if (now - files.lastUsed > UNUSED_FOR_MS && !isOpen(id)) {
      try {
        for (const name of files.names) fs.rmSync(path.join(visitorDir(), name), { force: true });
        console.info(`[demo] deleted a visitor database unused for ${DEMO_UNUSED_DAYS} days`);
        continue;
      } catch (err) {
        console.warn(`[demo] could not delete an unused visitor database: ${(err as Error).message}`);
      }
    }
    bytes += files.bytes;
  }
  _usage = { bytes, at: now };
  return bytes;
}

/** Whether a request may still hold this visitor's database, pooled or waiting to close. */
function isOpen(id: string): boolean {
  const file = visitorFile(id);
  return _visitorDbs.has(id) || _evicted.some((handle) => handle.open && handle.name === file);
}

/** Moves the database's modification time to now, at most once per TOUCH_EVERY_MS while it stays open. */
function touch(id: string): void {
  const now = Date.now();
  if (now - (_touched.get(id) ?? 0) < TOUCH_EVERY_MS) return;
  _touched.set(id, now); // a failure too: retry and warn once a day, not on every request
  try {
    fs.utimesSync(visitorFile(id), new Date(now), new Date(now));
  } catch (err) {
    console.warn(`[demo] could not mark a visitor database as used: ${(err as Error).message}`);
  }
}

/**
 * Adds a write that just landed to the cached total, so uploads made before
 * the next measurement can't run past the budget on a stale count.
 */
export function noteVisitorWrite(bytes: number): void {
  if (_usage) _usage.bytes += bytes;
}

/**
 * The visitor's own database, or null when it has no file. Unlike dbFor() it
 * never falls back to demo.db: an upload must land in the visitor's database
 * or nowhere, since demo.db is what every visitor reads.
 */
export function openVisitorDb(visitor: string | null | undefined): Db | null {
  const id = visitorId(visitor);
  const db = id ? visitorDb(id, false) : null;
  if (db) keepDemoTeamCurrent(db);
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
    const exists = fs.existsSync(file);
    if (!create && !exists) return null;
    fs.mkdirSync(visitorDir(), { recursive: true });
    const opened = new Database(file);
    initSchema(opened);
    db = opened;
    if (!exists) _usage = null; // a new file: measure again rather than guess its size
  }
  _visitorDbs.set(id, db);
  touch(id);
  if (_visitorDbs.size > VISITOR_DBS_OPEN) {
    const [oldest, handle] = _visitorDbs.entries().next().value!;
    _visitorDbs.delete(oldest);
    _touched.delete(oldest); // reopening touches it again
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
  _newVisitors = new Map();
  _usage = null;
  for (const handle of _visitorDbs.values()) handle.close();
  _visitorDbs.clear();
  _touched.clear();
  for (const handle of [..._evicted]) closeEvicted(handle);
}
