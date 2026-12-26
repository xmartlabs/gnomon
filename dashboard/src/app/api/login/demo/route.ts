import { NextResponse } from "next/server";
import { dashboardKey } from "@/lib/auth";
import { demoMode } from "@/lib/demo";
import { requestIsHttps } from "@/lib/public-origin";
import { fromThisSite } from "@/lib/same-site";
import { SESSION_COOKIE, SESSION_MAX_AGE_S, issueDemoTeammateSession } from "@/lib/session";

const seeOther = (location: string) => new NextResponse(null, { status: 303, headers: { Location: location } });

/**
 * Demo only: signs the visitor in as one fictional teammate (DEMO_TEAMMATE),
 * to show what a company account opens on a real dashboard. It asks for no key
 * because it opens less than the key /login shows filled in. The way back to
 * the whole team is the ordinary /api/login. On a real dashboard this is a 404.
 */
export async function POST(req: Request): Promise<Response> {
  if (!demoMode()) return new Response("Not found", { status: 404 });
  // Another site must not switch the view under a visitor.
  if (!fromThisSite(req)) return Response.json({ error: "forbidden" }, { status: 403 });
  // Without a usable DEMO_DASHBOARD_KEY the demo is closed; /login says so.
  if (!dashboardKey()) return seeOther("/login");

  const res = seeOther("/");
  res.cookies.set(SESSION_COOKIE, await issueDemoTeammateSession(), {
    httpOnly: true,
    sameSite: "lax",
    secure: requestIsHttps(req),
    path: "/",
    maxAge: SESSION_MAX_AGE_S,
  });
  return res;
}
