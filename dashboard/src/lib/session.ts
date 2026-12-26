import { SignJWT, jwtVerify } from "jose";
import crypto from "node:crypto";
import { dashboardKey, signingSecret } from "@/lib/auth";
import { DEMO_TEAMMATE, demoMode } from "@/lib/demo";
import { emailDomainAllowed, oidcSettings, type OidcSettings } from "@/lib/oidc-config";

/**
 * Page sessions: whoever holds DASHBOARD_KEY signs in to READ the dashboard,
 * once per browser, and keeps a cookie. TEAM_TOKEN, which the CLI uploads
 * with, does not open the pages.
 */
export const SESSION_COOKIE = "gnomon_session";
export const SESSION_MAX_AGE_S = 30 * 24 * 60 * 60;

/**
 * Bound to DASHBOARD_KEY: rotating the key changes this signing key, so every
 * existing page session stops verifying at once. It is also a different key
 * from the upload tokens', so neither kind of token can stand in for the other.
 */
function viewerKey(key: string): crypto.KeyObject {
  const mac = crypto.createHmac("sha256", signingSecret()).update(`viewer:${key}`).digest();
  return crypto.createSecretKey(mac);
}

export async function issueViewerSession(): Promise<string> {
  const key = dashboardKey();
  // Callers check the key first; this only stops a session signed with nothing.
  if (!key) throw new Error("DASHBOARD_KEY is not configured");
  return new SignJWT({ scope: "viewer" })
    .setProtectedHeader({ alg: "HS256" })
    .setIssuedAt()
    .setExpirationTime(`${SESSION_MAX_AGE_S}s`)
    .sign(viewerKey(key));
}

export async function verifyViewerSession(token: string | undefined): Promise<boolean> {
  const key = dashboardKey();
  if (!token || !key) return false;
  try {
    const { payload } = await jwtVerify(token, viewerKey(key), { algorithms: ["HS256"] });
    return payload.scope === "viewer";
  } catch {
    return false;
  }
}

/**
 * Member sessions: with OIDC on, a teammate the provider vouched for signs in
 * to read their OWN profile. Same cookie as the manager's, a different key, so
 * neither session verifies as the other.
 */
export const MEMBER_SESSION_MAX_AGE_S = 7 * 24 * 60 * 60;

/**
 * A manager signed in by email (OIDC_MANAGER_EMAILS) keeps it; the DASHBOARD_KEY session is nobody in particular.
 * `demoTeammate`: the demo's teammate view, the one demo session that does not see the whole team.
 */
export type Session =
  | { kind: "manager"; email?: string }
  | { kind: "member"; email: string; demoTeammate?: true };

/**
 * Bound to the OIDC issuer and client: pointing the installation at another
 * provider or client ends every member session at once, and turning OIDC off
 * leaves nothing to verify them with.
 */
function memberKey(settings: OidcSettings): crypto.KeyObject {
  const mac = crypto
    .createHmac("sha256", signingSecret())
    .update(`member:${settings.issuer}\n${settings.clientId}`)
    .digest();
  return crypto.createSecretKey(mac);
}

/** `email` must already be the provider-verified, allowlisted address. */
export async function issueMemberSession(email: string): Promise<string> {
  const settings = oidcSettings();
  if (!settings) throw new Error("OIDC is not configured");
  return new SignJWT({ scope: "member", email: email.trim().toLowerCase() })
    .setProtectedHeader({ alg: "HS256" })
    .setIssuedAt()
    .setExpirationTime(`${MEMBER_SESSION_MAX_AGE_S}s`)
    .sign(memberKey(settings));
}

async function verifyMemberSession(token: string): Promise<string | null> {
  const settings = oidcSettings();
  if (!settings) return null;
  try {
    const { payload } = await jwtVerify(token, memberKey(settings), { algorithms: ["HS256"] });
    if (payload.scope !== "member" || typeof payload.email !== "string") return null;
    // Re-checked on every request: removing a domain revokes its sessions now,
    // not when they expire.
    return emailDomainAllowed(payload.email, settings.allowedDomains) ? payload.email : null;
  } catch {
    return null;
  }
}

/**
 * The demo's teammate view, signed with a key of its own bound to
 * DEMO_DASHBOARD_KEY. The token names nobody: it always means DEMO_TEAMMATE,
 * so it cannot be made to read as anyone else, and outside demo mode it is
 * neither issued nor accepted.
 */
function demoTeammateKey(key: string): crypto.KeyObject {
  const mac = crypto.createHmac("sha256", signingSecret()).update(`demo-teammate:${key}`).digest();
  return crypto.createSecretKey(mac);
}

export async function issueDemoTeammateSession(): Promise<string> {
  const key = dashboardKey();
  if (!demoMode() || !key) throw new Error("The teammate view exists only in a demo with DEMO_DASHBOARD_KEY set");
  return new SignJWT({ scope: "demo-teammate" })
    .setProtectedHeader({ alg: "HS256" })
    .setIssuedAt()
    .setExpirationTime(`${SESSION_MAX_AGE_S}s`)
    .sign(demoTeammateKey(key));
}

async function verifyDemoTeammateSession(token: string): Promise<boolean> {
  const key = dashboardKey();
  if (!demoMode() || !key) return false;
  try {
    const { payload } = await jwtVerify(token, demoTeammateKey(key), { algorithms: ["HS256"] });
    return payload.scope === "demo-teammate";
  } catch {
    return false;
  }
}

/**
 * Who a page session belongs to: the manager, a member, or nobody. A member
 * whose email is in OIDC_MANAGER_EMAILS is a manager, checked here on every
 * request, so removing the email takes the team view away on the next load.
 */
export async function readSession(token: string | undefined): Promise<Session | null> {
  if (!token) return null;
  if (await verifyViewerSession(token)) return { kind: "manager" };
  if (await verifyDemoTeammateSession(token)) return { kind: "member", email: DEMO_TEAMMATE.email, demoTeammate: true };
  const email = await verifyMemberSession(token);
  if (!email) return null;
  return oidcSettings()?.managerEmails.includes(email) ? { kind: "manager", email } : { kind: "member", email };
}

const LOCAL = "http://local.invalid";

/**
 * Where to send the browser after sign-in. Only a path on this same site:
 * `//host`, `/\host` and absolute URLs would turn the login form into an open
 * redirect. The NORMALIZED path is checked too — dot segments collapse
 * `/.//evil.com` and `/a/..//evil.com` into `//evil.com` during parsing.
 */
export function safeNext(raw: string | null | undefined): string {
  if (!raw || !raw.startsWith("/") || raw.includes("\\")) return "/";
  const url = URL.parse(raw, LOCAL);
  if (!url || url.origin !== LOCAL || url.pathname.startsWith("//")) return "/";
  return url.pathname + url.search;
}

/**
 * The /login form shows a fixed message per error code, never text from the
 * URL: a crafted link could otherwise put any words on a trusted-looking page.
 */
const OIDC_ERRORS: [string, string][] = [
  ["provider", "The sign-in provider is unavailable. Try again later."],
  ["failed", "Sign-in failed. Try again."],
  ["expired", "That sign-in expired. Start again."],
  ["unverified", "Your provider has not verified that email address."],
  ["domain", "That account's email domain is not allowed here."],
];

const LOGIN_ERRORS = new Map([
  ["invalid", "Invalid dashboard key"],
  ["throttled", "Too many attempts. Try again in a minute."],
  ...OIDC_ERRORS,
]);

export function loginErrorMessage(code: string | undefined): string | null {
  return (code && LOGIN_ERRORS.get(code)) || null;
}

/** The same rule for /cli-auth, whose errors come back from its route and the OIDC callback. */
const CLI_AUTH_ERRORS = new Map([
  ["token", "Invalid team token"],
  ["identity", "Name and a valid email are required"],
  ["company", "That email is on your company's domain: use the sign-in button instead."],
  ["demo-busy", "Too many new visitors right now: try again in a minute."],
  ["demo-full", "This demo is full and takes no new visitors for now."],
  ["demo-email", "That email belongs to the demo's fictional team: use your own."],
  ...OIDC_ERRORS,
]);

export function cliAuthErrorMessage(code: string | undefined): string | null {
  return (code && CLI_AUTH_ERRORS.get(code)) || null;
}
