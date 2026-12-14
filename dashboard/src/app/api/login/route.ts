import { NextResponse } from "next/server";
import { checkDashboardKey, dashboardKey } from "@/lib/auth";
import { demoMode } from "@/lib/demo";
import { requestIsHttps } from "@/lib/public-origin";
import { clearFails, clientIp, isRateLimited, recordFail } from "@/lib/rate-limit";
import { SESSION_COOKIE, SESSION_MAX_AGE_S, issueViewerSession, safeNext } from "@/lib/session";

/** A 303 to a relative path — the public origin is not ours to know behind a proxy. */
const seeOther = (location: string) => new NextResponse(null, { status: 303, headers: { Location: location } });

export async function POST(req: Request): Promise<Response> {
  const ip = clientIp(req);
  const now = Date.now();

  // Read before the throttle check on purpose: the throttled bounce must carry
  // `next` back to the form. The body is a few bytes, and every unthrottled
  // request reads it anyway, so a locked-out client costs nothing extra.
  const form = new URLSearchParams(await req.text());
  const next = safeNext(form.get("next"));

  // Closed until the operator sets a usable key (DASHBOARD_KEY, or
  // DEMO_DASHBOARD_KEY in a demo). Nothing can match,
  // so this is not a failed guess and spends nothing from the throttle; the
  // form shows the not-configured message itself.
  if (!dashboardKey()) return seeOther(`/login?${new URLSearchParams({ next })}`);

  // Its own budget, apart from the CLI sign-in's: an uploader holds TEAM_TOKEN,
  // and a shared counter would let a valid CLI sign-in reset the guesses at
  // DASHBOARD_KEY. A browser posted this form, so it goes back to the form
  // with a message, and the destination, rather than to a bare JSON 429.
  // The demo shows its key on /login, so a wrong one reveals nothing; and
  // behind one proxy every visitor shares a bucket, so throttling would let
  // one script lock everyone out.
  const throttle = !demoMode();
  if (throttle && isRateLimited("dashboard-key", ip, now)) {
    console.warn(`[login] rate-limited failed auth from ${ip}`);
    return seeOther(`/login?${new URLSearchParams({ error: "throttled", next })}`);
  }

  if (!checkDashboardKey(form.get("dashboard_key") ?? "")) {
    if (throttle) recordFail("dashboard-key", ip, now);
    console.warn(`[login] invalid dashboard key from ${ip}`);
    const back = new URLSearchParams({ error: "invalid", next });
    return seeOther(`/login?${back}`);
  }
  clearFails("dashboard-key", ip);

  const res = seeOther(next);
  res.cookies.set(SESSION_COOKIE, await issueViewerSession(), {
    httpOnly: true,
    sameSite: "lax",
    // Platform proxies terminate TLS, so the scheme the browser used arrives
    // as a header. Spoofing it only makes the spoofer's own cookie stricter.
    secure: requestIsHttps(req),
    path: "/",
    maxAge: SESSION_MAX_AGE_S,
  });
  return res;
}
