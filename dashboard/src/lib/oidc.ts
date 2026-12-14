import * as client from "openid-client";
import crypto from "node:crypto";
import { SignJWT, jwtVerify } from "jose";
import { signingSecret } from "@/lib/auth";
import { emailDomainAllowed, type OidcSettings } from "@/lib/oidc-config";

/**
 * The OpenID Connect relying party: openid-client does discovery, PKCE, state,
 * nonce and the ID token checks; this module only carries one sign-in across
 * the round trip to the provider and applies gnomon's own rules to the result
 * (a verified email, in an allowed domain).
 */

/** Holds one in-flight sign-in between the redirect out and the callback. */
export const OIDC_FLOW_COOKIE = "gnomon_oidc";
export const OIDC_FLOW_PATH = "/api/oidc";
export const OIDC_FLOW_MAX_AGE_S = 10 * 60;

/** What the sign-in is for, and where it goes once the provider vouches. */
export type FlowPurpose =
  | { purpose: "page"; next: string }
  | { purpose: "cli"; redirectUri: string; count: number };

type Flow = FlowPurpose & { state: string; nonce: string; verifier: string };

export type SignInError = "provider" | "failed" | "expired" | "unverified" | "domain";

export type SignInResult =
  | { ok: true; flow: FlowPurpose; email: string; name: string }
  | { ok: false; error: SignInError; flow?: FlowPurpose };

const LOOPBACK = new Set(["127.0.0.1", "localhost", "[::1]"]);

let cached: { key: string; config: Promise<client.Configuration> } | null = null;

/**
 * Discovery runs on the first sign-in, never at boot, so an unreachable
 * provider cannot stop a deploy. A failure is not cached: the next sign-in
 * tries again.
 */
function providerConfig(settings: OidcSettings): Promise<client.Configuration> {
  const key = `${settings.issuer}\n${settings.clientId}\n${settings.clientSecret}`;
  if (cached?.key !== key) {
    const issuer = new URL(settings.issuer);
    // Plain HTTP only for a provider on this machine (tests, local runs);
    // openid-client refuses it everywhere else.
    const insecure = issuer.protocol === "http:" && LOOPBACK.has(issuer.hostname);
    // OIDC lets a client trust an ID token from the token endpoint on TLS
    // alone; this also checks its signature against the provider's JWKS, so a
    // misrouted or intercepted token endpoint cannot vouch for anyone.
    const execute = [client.enableNonRepudiationChecks];
    if (insecure) execute.push(client.allowInsecureRequests);
    const config = client.discovery(issuer, settings.clientId, undefined, clientAuth(settings.clientSecret), {
      execute,
      timeout: 5,
    });
    const entry = { key, config };
    cached = entry;
    config.catch(() => {
      if (cached === entry) cached = null;
    });
  }
  return cached!.config;
}

/**
 * Client credentials in the token request body when the provider lists
 * client_secret_post, else HTTP Basic. Basic form-urlencodes the id and secret
 * first (RFC 6749 2.3.1), which Google does not undo: a client id with `-`
 * becomes `%2D` and Google answers invalid_client.
 */
function clientAuth(secret: string): client.ClientAuth {
  const post = client.ClientSecretPost(secret);
  const basic = client.ClientSecretBasic(secret);
  return (as, c, body, headers) =>
    (as.token_endpoint_auth_methods_supported?.includes("client_secret_post") ? post : basic)(as, c, body, headers);
}

/** Its own key, so a flow cookie cannot pass as a page session or upload token. */
function flowKey(): crypto.KeyObject {
  return crypto.createSecretKey(crypto.createHmac("sha256", signingSecret()).update("oidc-flow").digest());
}

/** The provider's authorization URL and the signed flow cookie to set. Throws when the provider is unreachable. */
export async function startSignIn(
  settings: OidcSettings,
  purpose: FlowPurpose
): Promise<{ location: URL; flowCookie: string }> {
  const config = await providerConfig(settings);
  const verifier = client.randomPKCECodeVerifier();
  const state = client.randomState();
  const nonce = client.randomNonce();
  const location = client.buildAuthorizationUrl(config, {
    redirect_uri: settings.callbackUrl,
    scope: "openid email profile",
    code_challenge: await client.calculatePKCECodeChallenge(verifier),
    code_challenge_method: "S256",
    state,
    nonce,
  });
  const flow: Flow = { ...purpose, state, nonce, verifier };
  const flowCookie = await new SignJWT({ scope: "oidc-flow", flow })
    .setProtectedHeader({ alg: "HS256" })
    .setIssuedAt()
    .setExpirationTime(`${OIDC_FLOW_MAX_AGE_S}s`)
    .sign(flowKey());
  return { location, flowCookie };
}

async function readFlow(token: string | undefined): Promise<Flow | null> {
  if (!token) return null;
  try {
    const { payload } = await jwtVerify(token, flowKey(), { algorithms: ["HS256"] });
    return payload.scope === "oidc-flow" ? (payload.flow as Flow) : null;
  } catch {
    return null;
  }
}

function purposeOf(flow: Flow): FlowPurpose {
  return flow.purpose === "page"
    ? { purpose: "page", next: flow.next }
    : { purpose: "cli", redirectUri: flow.redirectUri, count: flow.count };
}

export function cookieFrom(req: Request, name: string): string | undefined {
  for (const part of (req.headers.get("cookie") ?? "").split(";")) {
    const [key, ...rest] = part.trim().split("=");
    if (key === name) return rest.join("=");
  }
  return undefined;
}

/** Completes the sign-in the provider redirected back with. Never throws. */
export async function finishSignIn(req: Request, settings: OidcSettings): Promise<SignInResult> {
  const flow = await readFlow(cookieFrom(req, OIDC_FLOW_COOKIE));
  if (!flow) return { ok: false, error: "expired" };
  const purpose = purposeOf(flow);

  let config: client.Configuration;
  try {
    config = await providerConfig(settings);
  } catch (err) {
    console.warn(`[oidc] provider unavailable: ${(err as Error).name}`);
    return { ok: false, error: "provider", flow: purpose };
  }

  // The callback as the provider saw it: behind a platform proxy req.url
  // carries the container's own address, so rebuild it on PUBLIC_URL.
  const current = new URL(settings.callbackUrl);
  current.search = new URL(req.url).search;

  let claims: client.IDToken | undefined;
  try {
    const tokens = await client.authorizationCodeGrant(config, current, {
      pkceCodeVerifier: flow.verifier,
      expectedState: flow.state,
      expectedNonce: flow.nonce,
      idTokenExpected: true,
    });
    claims = tokens.claims();
  } catch (err) {
    // The name and code only: messages can echo request parameters. A refused
    // token exchange adds the provider's OAuth error code (`invalid_grant`,
    // `invalid_client`…), a fixed word that says which setting is wrong.
    const code = (err as { code?: string }).code ?? "";
    const oauthError = (err as { error?: unknown }).error;
    const reason = typeof oauthError === "string" && /^[\w.-]{1,64}$/.test(oauthError) ? oauthError : "";
    console.warn(`[oidc] sign-in failed: ${(err as Error).name} ${code} ${reason}`.trim());
    return { ok: false, error: "failed", flow: purpose };
  }

  const claimedEmail = typeof claims?.email === "string" ? claims.email.trim() : "";
  if (!claimedEmail || claims?.email_verified !== true) {
    console.warn("[oidc] sign-in refused: the provider did not verify the email");
    return { ok: false, error: "unverified", flow: purpose };
  }
  // Checked as the provider sent it, BEFORE lowercasing: lowercasing folds
  // some characters onto ASCII (U+212A KELVIN SIGN becomes "k"), and the
  // check exists to refuse exactly those lookalikes.
  if (!emailDomainAllowed(claimedEmail, settings.allowedDomains)) {
    console.warn("[oidc] sign-in refused: the email's domain is not allowed");
    return { ok: false, error: "domain", flow: purpose };
  }
  const email = claimedEmail.toLowerCase();
  const claimed = typeof claims?.name === "string" ? claims.name.trim() : "";
  const name = claimed || email.slice(0, email.lastIndexOf("@"));
  return { ok: true, flow: purpose, email, name };
}

export function _resetOidcForTests(): void {
  cached = null;
}
