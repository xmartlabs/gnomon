import { teamTokenConfigured } from "@/lib/auth";
import { demoMode } from "@/lib/demo";
import { clientIp } from "@/lib/rate-limit";
import { fromThisSite } from "@/lib/same-site";
import { SESSION_COOKIE, readSession } from "@/lib/session";

const NO_STORE = { "Cache-Control": "no-store" };

/** The session cookie's value from a raw Cookie header. */
function sessionCookie(req: Request): string | undefined {
  for (const part of (req.headers.get("cookie") ?? "").split(";")) {
    const [name, ...rest] = part.trim().split("=");
    if (name === SESSION_COOKIE) return rest.join("=");
  }
  return undefined;
}

/**
 * The empty board's "Reveal" button: hands the team token to whoever is signed
 * in to the pages, so they can paste it into the CLI sign-in or pass it to the
 * team. Fetched on click and never rendered into the page, so it stays out of
 * the HTML, page caches and screenshots. A manager session proves the holder
 * knows DASHBOARD_KEY or signed in under an email in OIDC_MANAGER_EMAILS, not
 * that they know TEAM_TOKEN: revealing the upload secret to them is
 * deliberate, since whoever reads the whole team also hands out the token.
 * Rotating DASHBOARD_KEY ends every session; rotating TEAM_TOKEN alone does
 * not, and the button then reveals the new token. Members signed in with OIDC
 * never get it: with TEAM_TOKEN set, it limits uploads to the people the
 * manager handed it to. With OIDC on and no TEAM_TOKEN there is nothing to
 * reveal.
 */
export async function POST(req: Request): Promise<Response> {
  // A demo's token is public: /cli-auth shows it to every visitor, signed in
  // or not, so a session would guard nothing here and only the same-site check
  // below still applies. The proxy sends a visitor without a session to
  // /login before this route anyway, as on every page of the demo.
  if (!demoMode() && (await readSession(sessionCookie(req)))?.kind !== "manager") {
    return Response.json({ error: "unauthorized" }, { status: 401, headers: NO_STORE });
  }
  if (!fromThisSite(req)) {
    return Response.json({ error: "forbidden" }, { status: 403, headers: NO_STORE });
  }
  if (!teamTokenConfigured()) {
    return Response.json({ error: "not found" }, { status: 404, headers: NO_STORE });
  }
  console.info(`[team-token] revealed to a page session from ${clientIp(req)}`);
  return Response.json({ token: process.env.TEAM_TOKEN }, { headers: NO_STORE });
}
