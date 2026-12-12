import { SESSION_COOKIE } from "@/lib/session";
import { requestIsHttps } from "@/lib/public-origin";
import { fromThisSite } from "@/lib/same-site";

const NO_STORE = { "Cache-Control": "no-store" };

/**
 * The header's "Sign out": clears the page session, the manager's or a
 * member's, and lands on /login. Only this site's own pages may ask, so a form
 * on another site cannot sign anyone out. It ends this browser's session only;
 * a provider sign-in stays open at the provider, and rotating DASHBOARD_KEY is
 * still what ends every manager session at once.
 */
export async function POST(req: Request): Promise<Response> {
  if (!fromThisSite(req)) {
    return Response.json({ error: "forbidden" }, { status: 403, headers: NO_STORE });
  }
  const cookie = [`${SESSION_COOKIE}=`, "Path=/", "Max-Age=0", "HttpOnly", "SameSite=Lax", ...(requestIsHttps(req) ? ["Secure"] : [])].join("; ");
  return new Response(null, { status: 303, headers: { Location: "/login", "Set-Cookie": cookie, ...NO_STORE } });
}
