import { NextResponse, type NextRequest } from "next/server";
import { demoMode } from "@/lib/demo";
import { SESSION_COOKIE, readSession } from "@/lib/session";

/**
 * Every dashboard page needs a page session, the manager's or a member's. The
 * pages each check again (requireViewer), and decide what a member may see,
 * so this is the friendly redirect, not the only gate.
 */
export async function proxy(req: NextRequest) {
  // Demo mode: a fictional team in its own database, open to anyone.
  if (demoMode()) return NextResponse.next();
  if (await readSession(req.cookies.get(SESSION_COOKIE)?.value)) return NextResponse.next();
  const login = req.nextUrl.clone();
  login.pathname = "/login";
  login.search = `?next=${encodeURIComponent(req.nextUrl.pathname + req.nextUrl.search)}`;
  // Next's proxy runtime rejects a relative Location, so this is absolute;
  // nextUrl takes its host from the request's Host header, which platform
  // proxies (Railway, Render) pass through as the public one.
  return NextResponse.redirect(login, 307);
}

export const config = {
  // Public: the sign-in pages, the upload confirmation (it shows no data), the
  // CLI's endpoints (they carry their own auth), the OIDC round trip, the
  // health check, and Next's static assets. api/logout is public on purpose:
  // with an expired session, Sign out must still clear the cookie and land on
  // /login rather than be redirected mid-POST. Each public route is anchored to
  // a whole segment, so /loginx or /cli-authx are still gated.
  matcher: [
    "/((?!(?:login|uploaded|cli-auth|api/login|api/logout|api/cli-auth|api/oidc|api/gnomon/ingest|api/health)(?:/|$)|_next/static/|_next/image|icon\\.svg$|favicon\\.ico$).*)",
  ],
};
