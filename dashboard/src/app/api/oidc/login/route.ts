import { NextResponse } from "next/server";
import { OIDC_FLOW_COOKIE, OIDC_FLOW_MAX_AGE_S, OIDC_FLOW_PATH, startSignIn } from "@/lib/oidc";
import { oidcSettings } from "@/lib/oidc-config";
import { safeNext } from "@/lib/session";

const seeOther = (location: string) => new NextResponse(null, { status: 303, headers: { Location: location } });

/** "Sign in with …" on /login: send the browser to the provider. */
export async function GET(req: Request): Promise<Response> {
  const settings = oidcSettings();
  // Off or misconfigured: /login shows what is available instead.
  if (!settings) return seeOther("/login");
  const next = safeNext(new URL(req.url).searchParams.get("next"));

  let started: Awaited<ReturnType<typeof startSignIn>>;
  try {
    started = await startSignIn(settings, { purpose: "page", next });
  } catch (err) {
    console.warn(`[oidc] provider unavailable: ${(err as Error).name}`);
    return seeOther("/login?error=provider");
  }

  const res = seeOther(started.location.toString());
  res.cookies.set(OIDC_FLOW_COOKIE, started.flowCookie, {
    httpOnly: true,
    // Lax, not Strict: the provider's redirect back is a cross-site top-level
    // navigation, and the cookie must ride along with it.
    sameSite: "lax",
    secure: settings.publicUrl.startsWith("https:"),
    path: OIDC_FLOW_PATH,
    maxAge: OIDC_FLOW_MAX_AGE_S,
  });
  return res;
}
