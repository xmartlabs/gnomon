import { describe, it, expect, beforeEach } from "vitest";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { GET } from "@/app/api/health/route";
import { _resetDbForTests } from "@/lib/db";
import { useTempDbEnv } from "./helpers/env";

describe("GET /api/health", () => {
  beforeEach(() => useTempDbEnv());

  it("answers 200 once the database opens", async () => {
    const res = await GET();
    expect(res.status).toBe(200);
    expect(await res.json()).toEqual({ ok: true });
  });

  it("answers 503 when the database cannot be opened", async () => {
    // A regular file where the DB's directory should be: the open fails the
    // way an unwritable or missing data volume does.
    const blocker = path.join(fs.mkdtempSync(path.join(os.tmpdir(), "gnomon-")), "not-a-dir");
    fs.writeFileSync(blocker, "");
    process.env.GNOMON_DB_PATH = path.join(blocker, "t.db");
    _resetDbForTests();
    const res = await GET();
    expect(res.status).toBe(503);
    expect(await res.json()).toEqual({ ok: false });
  });
});
