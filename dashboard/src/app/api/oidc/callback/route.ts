import { NextResponse } from "next/server";
import { isLoopbackRedirect } from "@/lib/auth";
import { backToCliForm, backToCliFromBrowser } from "@/lib/cli-callback";
import { OIDC_FLOW_COOKIE, OIDC_FLOW_PATH, finishSignIn } from "@/lib/oidc";
import { oidcSettings } from "@/lib/oidc-config";
import { MEMBER_SESSION_MAX_AGE_S, SESSION_COOKIE, issueMemberSession } from "@/lib/session";

const seeOther = (location: string) => new NextResponse(null, { status: 303, headers: { Location: location } });

/** Where the provider sends the browser back, for page and CLI sign-ins alike. */
export async function GET(req: Request): Promise<Response> {
  const settings = oidcSettings();
  if (!settings) return seeOther("/login");
  const secure = settings.publicUrl.startsWith("https:");

  const result = await finishSignIn(req, settings);
  const flow = result.flow;
  let res: Response;
  if (flow?.purpose === "cli" && !isLoopbackRedirect(flow.redirectUri)) {
    // Checked before the round trip and signed since; this is a backstop.
    res = NextResponse.json({ error: "redirect_uri must be a loopback URL" }, { status: 400 });
  } else if (!result.ok) {
    // A fixed code; /login and /cli-auth map it to a fixed message.
    res =
      flow?.purpose === "cli"
        ? backToCliForm(result.error, flow.redirectUri, flow.count)
        : seeOther(`/login?error=${result.error}`);
  } else if (result.flow.purpose === "cli") {
    // An upload sign-in: tokens for the CLI, no page session.
    res = await backToCliFromBrowser(req, result.flow.redirectUri, result, result.flow.count, secure);
  } else {
    const page = seeOther(result.flow.next);
    page.cookies.set(SESSION_COOKIE, await issueMemberSession(result.email), {
      httpOnly: true,
      sameSite: "lax",
      secure,
      path: "/",
      maxAge: MEMBER_SESSION_MAX_AGE_S,
    });
    res = page;
  }
  // One use only: a replayed callback finds no flow to finish.
  const spent = [OIDC_FLOW_COOKIE + "=", `Path=${OIDC_FLOW_PATH}`, "Max-Age=0", "HttpOnly", "SameSite=lax"];
  if (secure) spent.push("Secure");
  res.headers.append("Set-Cookie", spent.join("; "));
  return res;
}
