import fs from "node:fs";
import path from "node:path";
import { describe, it, expect, beforeEach, afterEach } from "vitest";
import { getDb, listPeople, uploadedMonths, distinctMonthKeys, upsertPerson, upsertUpload, _resetDbForTests } from "@/lib/db";
import { dbFor, ensureDemoTeam } from "@/lib/demo-db";
import { demoUploads } from "@/lib/demo-team";
import { currentMonthKey } from "@/lib/demo";
import { useTempDbEnv } from "./helpers/env";

describe("the fictional team", () => {
  it("keeps pnpm seed's people and months when it ends at 2026-06", () => {
    const rows = demoUploads("2026-06");
    const byPerson = new Map<string, string[]>();
    for (const r of rows) byPerson.set(r.email, [...(byPerson.get(r.email) ?? []), r.monthKey]);
    expect([...byPerson.keys()].sort()).toEqual([
      "ada@example.com",
      "alan@example.com",
      "grace@example.com",
      "iris@example.com",
      "kat@example.com",
    ]);
    expect(byPerson.get("grace@example.com")).toEqual(["2026-04", "2026-05", "2026-06"]);
    expect(byPerson.get("kat@example.com")).toEqual(["2026-06"]);
    const grace = rows.find((r) => r.email === "grace@example.com" && r.monthKey === "2026-06")!;
    expect(JSON.parse(grace.summaryJson).profile.aq.aq_0_100).toBe(81);
  });

  it("moves every month to end at the month it is given, across a year boundary", () => {
    const rows = demoUploads("2027-01");
    const grace = rows.filter((r) => r.email === "grace@example.com").map((r) => r.monthKey);
    expect(grace).toEqual(["2026-11", "2026-12", "2027-01"]);
    const latest = rows.find((r) => r.email === "grace@example.com" && r.monthKey === "2027-01")!;
    const summary = JSON.parse(latest.summaryJson);
    expect(summary.context.date_range[0]).toMatch(/^2027-01-01T/);
    expect(summary.progression_monthly.at(-1).month).toBe("2027-01");
  });

  it("names the current month in UTC", () => {
    expect(currentMonthKey(new Date("2026-12-31T23:30:00Z"))).toBe("2026-12");
    expect(currentMonthKey(new Date("2027-01-01T00:00:00Z"))).toBe("2027-01");
  });
});

describe("dbFor in demo mode", () => {
  let dir: string;
  beforeEach(() => {
    useTempDbEnv();
    dir = path.dirname(process.env.GNOMON_DB_PATH!);
  });
  afterEach(() => {
    delete process.env.DEMO_MODE;
  });

  it("opens demo.db beside the real database, filled with the fictional team up to this month", () => {
    process.env.DEMO_MODE = "1";
    const db = dbFor();
    expect(fs.existsSync(path.join(dir, "demo.db"))).toBe(true);
    expect(fs.existsSync(process.env.GNOMON_DB_PATH!)).toBe(false);
    expect(listPeople(db)).toHaveLength(5);
    expect(distinctMonthKeys(db, 1)).toEqual([currentMonthKey()]);
  });

  it("never touches the real database, even when it already holds the team's uploads", () => {
    upsertPerson(getDb(), "real@company.com", "Real Person");
    _resetDbForTests();
    process.env.DEMO_MODE = "1";
    expect(listPeople(dbFor()).map((p) => p.email)).not.toContain("real@company.com");
    delete process.env.DEMO_MODE;
    _resetDbForTests();
    expect(listPeople(getDb()).map((p) => p.email)).toEqual(["real@company.com"]);
  });

  it("does not seed anything with DEMO_MODE unset: dbFor is the team's database", () => {
    expect(dbFor(crypto.randomUUID(), { create: true })).toBe(getDb());
    expect(listPeople(getDb())).toEqual([]);
    expect(fs.existsSync(path.join(dir, "demo.db"))).toBe(false);
  });

  it("moves the team forward when the month changes, leaving no older months behind", () => {
    process.env.DEMO_MODE = "1";
    const db = dbFor();
    ensureDemoTeam(db, "2027-01");
    ensureDemoTeam(db, "2027-02");
    const grace = listPeople(db).find((p) => p.email === "grace@example.com")!;
    expect(uploadedMonths(db, grace.id).map((m) => m.monthKey)).toEqual(["2026-12", "2027-01", "2027-02"]);
    expect(listPeople(db)).toHaveLength(5);
  });

  it("keeps visitors' uploads and the stored settings when it moves the team forward", () => {
    process.env.DEMO_MODE = "1";
    const db = dbFor();
    const visitor = upsertPerson(db, "visitor@gmail.com", "Visitor");
    upsertUpload(db, { personId: visitor.id, monthKey: "2026-11", windowMonths: 6, summaryJson: demoUploads("2026-11")[0].summaryJson });
    db.prepare(`INSERT OR REPLACE INTO settings (key, value) VALUES ('some-secret', 'kept')`).run();
    ensureDemoTeam(db, "2027-01");
    expect(uploadedMonths(db, visitor.id).map((m) => m.monthKey)).toEqual(["2026-11"]);
    expect(db.prepare(`SELECT value FROM settings WHERE key = 'some-secret'`).get()).toEqual({ value: "kept" });
    expect(listPeople(db)).toHaveLength(6);
    const grace = listPeople(db).find((p) => p.email === "grace@example.com")!;
    expect(uploadedMonths(db, grace.id).map((m) => m.monthKey)).toEqual(["2026-11", "2026-12", "2027-01"]);
  });
});
