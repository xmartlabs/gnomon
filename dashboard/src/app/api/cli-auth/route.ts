import { NextResponse } from "next/server";
import { checkTeamToken, isLoopbackRedirect, teamTokenConfigured, typedSignInBesideProvider } from "@/lib/auth";
import { backToCli, backToCliForm, backToCliFromBrowser, cliTokens } from "@/lib/cli-callback";
import { demoMode } from "@/lib/demo";
import { OIDC_FLOW_COOKIE, OIDC_FLOW_MAX_AGE_S, OIDC_FLOW_PATH, startSignIn } from "@/lib/oidc";
import { isCompanyAddress, isPlainEmail, oidcState } from "@/lib/oidc-config";
import { clearFails, clientIp, isRateLimited, recordFail } from "@/lib/rate-limit";
import { requestIsHttps } from "@/lib/public-origin";
import { fromThisSite } from "@/lib/same-site";
import { cliAuthErrorMessage } from "@/lib/session";

/**
 * Signs the CLI in with TEAM_TOKEN plus a name and email. The browser form gets
 * a redirect to the CLI's loopback callback. A CLI that already holds the token
 * (`gnomon --team-token`) asks with `Accept: application/json` instead, and
 * gets the same tokens and history as JSON, without a browser or a callback.
 * Both share one failed-attempt budget. With OIDC on the provider signs the
 * CLI in through the browser instead, and the JSON sign-in is refused, unless
 * OIDC_ALLOW_TEAM_TOKEN lets people without an account keep the token sign-in
 * for emails outside the allowed domains.
 */
export async function POST(req: Request): Promise<Response> {
  const ip = clientIp(req);
  const wantsJson = (req.headers.get("accept") ?? "").includes("application/json");
  const now = Date.now();
  const oidc = oidcState();

  // Half-configured OIDC: no sign-in at all. Falling back to the typed-email
  // form would reopen the impersonation OIDC is there to close. The page
  // renders no form in this state, so only a hand-made request gets here.
  if (oidc.mode === "misconfigured") {
    return NextResponse.json({ error: "sign-in is not configured" }, { status: 503 });
  }
  const askToken = oidc.mode === "off" || teamTokenConfigured();
  // With OIDC on, the typed-identity sign-in stays open only for outsiders,
  // when the operator opted in and not every account may use the provider;
  // a demo keeps it open beside the provider (typedSignInBesideProvider).
  const outsiders = oidc.mode === "on" && typedSignInBesideProvider(oidc.settings.allowedDomains);

  // Shed throttled callers before reading or parsing the body — that traffic is
  // exactly what the throttle exists to stop paying for.
  // The demo's token is public, so failed guesses reveal nothing; and behind
  // one proxy every visitor shares a bucket, so throttling them would let one
  // script lock everyone out.
  const throttle = askToken && !demoMode();

  if (throttle && isRateLimited("team-token", ip, now)) {
    // Never log the submitted token — only the outcome and source.
    console.warn(`[cli-auth] rate-limited failed auth from ${ip}`);
    return NextResponse.json({ error: "too many attempts, try again later" }, { status: 429 });
  }

  const form = new URLSearchParams(await req.text());
  const teamToken = form.get("team_token") ?? "";
  const redirectUri = form.get("redirect_uri") ?? "";
  // Coerce the request field here; the hard [1,12] cap stays in issueTokens.
  const requested = Number(form.get("count"));
  const count = Number.isFinite(requested) ? Math.trunc(requested) : 1;

  if (!wantsJson && !isLoopbackRedirect(redirectUri)) {
    // Backstop only — the page refuses to render a form for a bad redirect_uri,
    // so a human never reaches this.
    return NextResponse.json(
      { error: "redirect_uri must be a http://127.0.0.1 or http://localhost URL" },
      { status: 400 }
    );
  }

  // JSON answers the CLI directly; the browser form goes back to /cli-auth.
  const refuse = (code: string, status: number) =>
    wantsJson
      ? NextResponse.json({ error: cliAuthErrorMessage(code) ?? code }, { status })
      : backToCliForm(code, redirectUri, count);

  // A demo upload belongs to the browser that signed in: its visitor cookie
  // names the database the upload lands in. The headless sign-in has no
  // browser, so it would upload where nobody can see it.
  if (wantsJson && demoMode()) {
    return NextResponse.json(
      { error: "This demo signs in from the browser, so your upload stays visible to you. Run gnomon without --team-token, --name and --email." },
      { status: 409 }
    );
  }

  // A typed name and email prove nothing; with OIDC on only the provider says
  // who uploads, and that needs the browser. Refused before the token check,
  // so it spends none of the failed-attempt budget.
  if (wantsJson && oidc.mode === "on" && !outsiders) {
    return NextResponse.json(
      {
        error: `This dashboard signs in with ${oidc.settings.providerName}. Run gnomon without --name and --email to sign in in the browser.`,
      },
      { status: 409 }
    );
  }

  if (askToken) {
    if (!checkTeamToken(teamToken)) {
      if (throttle) recordFail("team-token", ip, now);
      console.warn(`[cli-auth] invalid team token from ${ip}`);
      return refuse("token", 401);
    }
  }

  // The form picks the token sign-in with its second button; the JSON sign-in
  // has no other way in.
  const typedIdentity = oidc.mode === "off" || (outsiders && (wantsJson || form.get("method") === "token"));

  if (oidc.mode === "on" && !typedIdentity) {
    if (askToken) clearFails("team-token", ip);
    let started: Awaited<ReturnType<typeof startSignIn>>;
    try {
      started = await startSignIn(oidc.settings, { purpose: "cli", redirectUri, count });
    } catch (err) {
      console.warn(`[cli-auth] provider unavailable: ${(err as Error).name}`);
      return backToCliForm("provider", redirectUri, count);
    }
    const res = new NextResponse(null, { status: 303, headers: { Location: started.location.toString() } });
    res.cookies.set(OIDC_FLOW_COOKIE, started.flowCookie, {
      httpOnly: true,
      sameSite: "lax",
      secure: oidc.settings.publicUrl.startsWith("https:"),
      path: OIDC_FLOW_PATH,
      maxAge: OIDC_FLOW_MAX_AGE_S,
    });
    return res;
  }

  const name = (form.get("name") ?? "").trim();
  const email = (form.get("email") ?? "").trim();
  if (!name || !/.+@.+\..+/.test(email)) return refuse("identity", 400);
  if (oidc.mode === "on") {
    if (!isPlainEmail(email)) return refuse("identity", 400);
    // A company address, or one on a company subdomain, signs in with the
    // provider, or anyone holding the token could upload as that teammate. A
    // demo visitor's upload lands in their own database, so any address goes.
    if (!demoMode() && isCompanyAddress(email, oidc.settings.allowedDomains)) {
      if (wantsJson) {
        return NextResponse.json(
          {
            error: `${email} signs in with ${oidc.settings.providerName}. Run gnomon without --name and --email to sign in in the browser.`,
          },
          { status: 409 }
        );
      }
      return refuse("company", 403);
    }
  }
  clearFails("team-token", ip);

  if (wantsJson) return NextResponse.json(await cliTokens({ email, name }, count));
  if (!demoMode()) return backToCli(redirectUri, { email, name }, count);

  // The visitor cookie is what keeps a browser's uploads visible to it. A form
  // posted from another site arrives without it (SameSite=Lax), so answering
  // would hand that browser a new visitor and hide what it uploaded.
  if (!fromThisSite(req)) return NextResponse.json({ error: "forbidden" }, { status: 403 });

  return backToCliFromBrowser(req, redirectUri, { email, name }, count, requestIsHttps(req));
}
