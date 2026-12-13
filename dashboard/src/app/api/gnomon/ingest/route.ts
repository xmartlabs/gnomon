import { NextResponse } from "next/server";
import { verifyToken } from "@/lib/auth";
import { getDb } from "@/lib/db";
import { noteVisitorWrite, openVisitorDb, visitorsFull } from "@/lib/demo-db";
import { demoMode } from "@/lib/demo";
import { ingestSummary, IngestError } from "@/lib/ingest";

export async function POST(req: Request): Promise<Response> {
  const auth = req.headers.get("authorization") ?? "";
  const token = auth.startsWith("Bearer ") ? auth.slice(7) : "";
  const claims = token ? await verifyToken(token) : null;
  if (!claims) {
    return NextResponse.json({ error: "invalid or missing token" }, { status: 401 });
  }
  // A demo upload belongs to the visitor who signed in: without one it would
  // land in demo.db, which every visitor reads, and once that visitor's file
  // is gone the token's person no longer exists anywhere to upload to. Opened
  // here, before reading the body, so the handle is held for the whole request.
  const visitorDb = demoMode() ? openVisitorDb(claims.visitor) : null;
  if (demoMode() && !visitorDb) {
    return NextResponse.json({ error: "sign in again from the browser to upload to this demo" }, { status: 403 });
  }
  if (demoMode() && visitorsFull()) {
    return NextResponse.json({ error: "this demo is full and takes no new uploads for now" }, { status: 507 });
  }

  // Matches the CLI's own pre-POST refusal (_INGEST_MAX_BYTES in
  // gnomon/upload/mirdash.py) so a non-gnomon client cannot persist a payload
  // the contract says the server rejects. Read per-request so the env override
  // stays testable.
  const cap = Number(process.env.MAX_INGEST_BYTES) || 900 * 1024;
  const tooLarge = () => NextResponse.json({ error: "payload too large" }, { status: 413 });
  if (Number(req.headers.get("content-length")) > cap) return tooLarge();

  // Read the raw text ONCE so we can both validate a parsed copy and store the
  // original bytes verbatim. Enforce the byte cap on the actual body too.
  // TODO(task-11): a chunked body with no content-length is still fully
  // buffered before this check — cap request size at the proxy/server layer.
  const raw = await req.text();
  if (Buffer.byteLength(raw, "utf8") > cap) return tooLarge();

  let body: unknown;
  try {
    body = JSON.parse(raw);
  } catch {
    return NextResponse.json({ error: "body must be valid JSON" }, { status: 400 });
  }

  try {
    const { reportUrl, stored } = ingestSummary(visitorDb ?? getDb(), claims.personId, body, raw);
    if (visitorDb && stored) noteVisitorWrite(Buffer.byteLength(raw, "utf8"));
    if (!stored) {
      console.info(`[ingest] kept stored month for person ${claims.personId} — upload was less complete`);
    }
    // The CLI opens reportUrl when the upload ends. The profile itself needs
    // DASHBOARD_KEY, which most uploaders do not hold, so send them to the
    // public confirmation, which links on to the profile for those who do.
    return NextResponse.json({ reportUrl: `/uploaded?next=${encodeURIComponent(reportUrl)}` });
  } catch (err) {
    if (err instanceof IngestError) {
      return NextResponse.json({ error: err.message }, { status: 400 });
    }
    throw err;
  }
}
