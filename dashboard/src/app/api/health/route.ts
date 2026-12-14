import { NextResponse } from "next/server";
import { getDb } from "@/lib/db";

export const dynamic = "force-dynamic";

/**
 * Public liveness for deploy gates and platform healthchecks. The pages now
 * redirect to /login before touching SQLite, so polling `/` would pass on a
 * box whose data volume is broken; this opens the database. It reveals nothing
 * beyond ok/not ok.
 */
export async function GET(): Promise<Response> {
  try {
    getDb().prepare("SELECT 1").get();
    return NextResponse.json({ ok: true });
  } catch (err) {
    console.error("[health] database unavailable:", err);
    return NextResponse.json({ ok: false }, { status: 503 });
  }
}
