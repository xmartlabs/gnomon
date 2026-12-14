import { SignJWT, jwtVerify } from "jose";
import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import { demoMode, visitorId } from "@/lib/demo";
import { allowsAnyDomain } from "@/lib/oidc-config";
import { dataDir } from "@/lib/paths";

const MAX_TOKENS = 12; // mirror _MAX_BACKFILL in gnomon/upload/mirdash.py

function secretMatches(input: string, expected: string): boolean {
  if (!expected || !input) return false;
  // Hash both to fixed-length digests so the compare is constant-time
  // regardless of input length (no early length-based return leak).
  const a = crypto.createHash("sha256").update(input).digest();
  const b = crypto.createHash("sha256").update(expected).digest();
  return crypto.timingSafeEqual(a, b);
}

/**
 * Whether the CLI sign-in asks for TEAM_TOKEN. Always with OIDC off (the
 * entrypoint refuses to start without it); optional with OIDC on, where the
 * provider proves who uploads and the token only narrows who may.
 */
export function teamTokenConfigured(): boolean {
  return (process.env.TEAM_TOKEN ?? "") !== "";
}

/**
 * With OIDC on, whether people without an account on the provider may still
 * sign the CLI in with TEAM_TOKEN plus a typed name and email. Opt-in with
 * OIDC_ALLOW_TEAM_TOKEN=1, and only while TEAM_TOKEN is set. The route limits
 * it to emails outside OIDC_ALLOWED_DOMAINS, so nobody can type a teammate's
 * company address and have their upload filed under it.
 */
export function teamTokenForOutsiders(): boolean {
  return (process.env.OIDC_ALLOW_TEAM_TOKEN ?? "").trim() === "1" && teamTokenConfigured();
}

/**
 * Whether /cli-auth, with OIDC on, also takes the team token with a typed name
 * and email. OIDC_ALLOW_TEAM_TOKEN opens it for people outside the allowed
 * domains, so it stays shut when any account may use the provider. A demo
 * opens it beside the provider whatever the domains: visitors pick either way
 * in, and each upload lands in that visitor's own database.
 */
export function typedSignInBesideProvider(allowedDomains: string[]): boolean {
  if (demoMode()) return teamTokenConfigured();
  return teamTokenForOutsiders() && !allowsAnyDomain(allowedDomains);
}

/** TEAM_TOKEN authorizes uploads from the CLI; it does not open the pages. */
export function checkTeamToken(input: string): boolean {
  return secretMatches(input, process.env.TEAM_TOKEN ?? "");
}

/**
 * DASHBOARD_KEY, the only secret that opens the dashboard pages, or null when
 * it is not usable. A key equal to TEAM_TOKEN counts as unset: everyone who
 * uploads would read the whole team again, which is what the split prevents.
 * Null keeps the dashboard closed rather than falling back to TEAM_TOKEN.
 *
 * A demo reads DEMO_DASHBOARD_KEY instead, because its sign-in page shows the
 * key to every visitor: a real dashboard's DASHBOARD_KEY left in the
 * environment, or a DEMO_MODE=1 set by mistake, never ends up on the page.
 */
export function dashboardKey(): string | null {
  const key = (demoMode() ? process.env.DEMO_DASHBOARD_KEY : process.env.DASHBOARD_KEY) ?? "";
  if (!key || key === (process.env.TEAM_TOKEN ?? "")) return null;
  return key;
}

export function checkDashboardKey(input: string): boolean {
  return secretMatches(input, dashboardKey() ?? "");
}

let _key: crypto.KeyObject | null = null;
let _persisted: string | null = null;

/** Test-only: drop the memoized key and secret after mutating JWT_SECRET or DATA_DIR. */
export function _resetSecretForTests(): void {
  _key = null;
  _persisted = null;
}

// Generated once and kept on the data volume, so tokens issued before a restart
// still verify after it.
function persistedSecret(): string {
  const file = path.join(dataDir(), "jwt-secret");
  if (!fs.existsSync(file)) {
    try {
      fs.writeFileSync(file, crypto.randomBytes(32).toString("hex"), { mode: 0o600, flag: "wx" });
    } catch {
      // A concurrent boot created it first — adopt theirs rather than overwrite,
      // else tokens it already issued would stop verifying.
    }
  }
  return fs.readFileSync(file, "utf-8").trim();
}

/** The server's signing secret: JWT_SECRET when set, else the persisted one. */
export function signingSecret(): string {
  // `||`, not `??`: an empty JWT_SECRET is an unset one. Treating "" as an
  // explicit secret makes jose refuse to sign with a zero-length HS256 key.
  // The persisted one is read once: page sessions verify on every request, and
  // the file never changes while the process runs.
  return process.env.JWT_SECRET || (_persisted ??= persistedSecret());
}

// Imported once as a KeyObject: passing raw bytes makes jose re-run
// crypto.subtle.importKey on every sign and verify.
function jwtKey(): crypto.KeyObject {
  if (!_key) _key = crypto.createSecretKey(Buffer.from(signingSecret(), "utf8"));
  return _key;
}

/**
 * Upload tokens for a person. `visitor`, in demo mode only, names the database
 * the person lives in, so the upload lands in that visitor's copy.
 */
export async function issueTokens(
  person: { id: number; email: string; name: string },
  count: number,
  visitor?: string
): Promise<string[]> {
  const n = Number.isFinite(count) ? Math.min(MAX_TOKENS, Math.max(1, Math.floor(count))) : 1;
  const key = jwtKey();
  // The CLI zips these against its planned month windows (one credential per
  // upload), so each gets its own jti — without it all n are the same byte
  // string, since the claims and second-resolution iat/exp are identical.
  return Promise.all(
    Array.from({ length: n }, () =>
      new SignJWT({ email: person.email, name: person.name, ...(visitor ? { visitor } : {}) })
        .setProtectedHeader({ alg: "HS256" })
        .setSubject(String(person.id))
        .setJti(crypto.randomUUID())
        .setIssuedAt()
        .setExpirationTime("2h")
        .sign(key)
    )
  );
}

export async function verifyToken(
  token: string
): Promise<{ personId: number; email: string; name: string; visitor?: string } | null> {
  try {
    // Pin the accepted algorithm to HS256 — without this, jose accepts any
    // alg the token header declares, defeating the HS256 contract.
    const { payload } = await jwtVerify(token, jwtKey(), { algorithms: ["HS256"] });
    if (typeof payload.email !== "string") return null;
    // Number("") and Number(" 1 ") are permissive, so require a bare run of
    // digits before converting.
    if (typeof payload.sub !== "string" || !/^\d+$/.test(payload.sub)) return null;
    const personId = Number(payload.sub);
    if (personId <= 0 || !Number.isSafeInteger(personId)) return null;
    const visitor = visitorId(typeof payload.visitor === "string" ? payload.visitor : null);
    return {
      personId,
      email: payload.email,
      name: typeof payload.name === "string" ? payload.name : "",
      ...(visitor ? { visitor } : {}),
    };
  } catch {
    return null;
  }
}

// The two literal forms the CLI emits, with a mandatory explicit port. Matching
// the raw string rather than the parsed hostname is deliberate: WHATWG URL
// normalizes decimal/octal/hex IPv4 aliases (http://2130706433:8799/,
// http://0177.0.0.1:8799/) to 127.0.0.1 and would accept credentialed forms
// like http://evil.com@127.0.0.1:8799/ that read as another host to a human.
// Those all reach loopback, but none is the contract's shape — and this guard
// decides where upload tokens get sent, so it matches the contract exactly.
const LOOPBACK_CALLBACK = /^http:\/\/(?:127\.0\.0\.1|localhost):\d{1,5}(?:[/?#]|$)/;

export function isLoopbackRedirect(uri: string): boolean {
  return LOOPBACK_CALLBACK.test(uri) && URL.parse(uri) !== null;
}
