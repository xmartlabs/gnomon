/**
 * OpenID Connect is opt-in per installation. It is ON only when every
 * required variable is set and well formed; some but not all of them is a
 * misconfiguration, which keeps OIDC sign-in closed rather than falling back
 * to the typed-email form (that fallback is exactly the impersonation hole
 * OIDC exists to close). docker-entrypoint.sh refuses to start in that case.
 */
export const OIDC_REQUIRED = [
  "OIDC_ISSUER",
  "OIDC_CLIENT_ID",
  "OIDC_CLIENT_SECRET",
  "OIDC_ALLOWED_DOMAINS",
  "PUBLIC_URL",
] as const;

export type OidcSettings = {
  issuer: string;
  clientId: string;
  clientSecret: string;
  /** Lowercased email domains, compared exactly. */
  allowedDomains: string[];
  /** The dashboard's public origin, without a trailing slash. */
  publicUrl: string;
  /** Registered with the provider; must match it byte for byte. */
  callbackUrl: string;
  /** Completes "Sign in with …". */
  providerName: string;
  /**
   * Lowercased emails that see the whole team after signing in with the
   * provider, as the DASHBOARD_KEY holder does. Optional; an entry that is not
   * an email simply matches nobody.
   */
  managerEmails: string[];
};

export type OidcState =
  | { mode: "off" }
  | { mode: "misconfigured"; missing: string[] }
  | { mode: "on"; settings: OidcSettings };

export const CALLBACK_PATH = "/api/oidc/callback";
/** Reads as "Sign in with your company account" when OIDC_PROVIDER_NAME is unset. */
export const DEFAULT_PROVIDER_NAME = "your company account";

let warned = "";

/**
 * Once per distinct problem, so an operator can tell why sign-in is closed.
 * Names only: values can be secrets.
 */
function warnMisconfigured(names: string[]): void {
  const key = names.join(" ");
  if (warned === key) return;
  warned = key;
  console.warn(`[oidc] OIDC is misconfigured and sign-in is closed; missing or invalid: ${key}`);
}

export function _resetOidcConfigForTests(): void {
  warned = "";
}

const env = (name: string): string => (process.env[name] ?? "").trim();

function httpUrl(raw: string): URL | null {
  const url = URL.parse(raw);
  return url && (url.protocol === "https:" || url.protocol === "http:") ? url : null;
}

/**
 * Plain ASCII entries only, checked before lowercasing, for the same reason as
 * emailDomainAllowed: "\u212Arace@example.com" would otherwise lowercase onto
 * krace@example.com and hand someone else the team view.
 */
function parseManagerEmails(raw: string): string[] {
  return raw
    .split(",")
    .map((e) => e.trim())
    .filter((e) => /^[\x21-\x7e]+$/.test(e))
    .map((e) => e.toLowerCase());
}

/**
 * The OIDC_ALLOWED_DOMAINS entry that lets a verified email on any domain sign
 * in. Only the bare "*": an empty value still counts as unset, so a forgotten
 * variable stops the container instead of opening sign-in to everyone.
 */
export const ANY_DOMAIN = "*";

export function allowsAnyDomain(allowedDomains: string[]): boolean {
  return allowedDomains.includes(ANY_DOMAIN);
}

/** OIDC_ALLOWED_DOMAINS: comma-separated, trimmed, lowercased, empty entries dropped. */
export function parseDomains(raw: string): string[] {
  return raw.split(",").map((d) => d.trim().toLowerCase()).filter(Boolean);
}

export function oidcState(): OidcState {
  const set = OIDC_REQUIRED.filter((name) => env(name));
  if (set.length === 0) return { mode: "off" };

  const missing: string[] = OIDC_REQUIRED.filter((name) => !env(name));
  const issuer = httpUrl(env("OIDC_ISSUER"));
  if (env("OIDC_ISSUER") && !issuer) missing.push("OIDC_ISSUER");
  const allowedDomains = parseDomains(env("OIDC_ALLOWED_DOMAINS"));
  if (env("OIDC_ALLOWED_DOMAINS") && allowedDomains.length === 0) missing.push("OIDC_ALLOWED_DOMAINS");
  // An origin only: the callback path is appended here, and a base path would
  // not be served by this app anyway.
  const publicUrl = httpUrl(env("PUBLIC_URL"));
  if (env("PUBLIC_URL") && (!publicUrl || publicUrl.pathname !== "/" || publicUrl.search)) {
    missing.push("PUBLIC_URL");
  }
  if (missing.length > 0) {
    const names = OIDC_REQUIRED.filter((name) => missing.includes(name));
    warnMisconfigured(names);
    return { mode: "misconfigured", missing: names };
  }

  const origin = publicUrl!.origin;
  return {
    mode: "on",
    settings: {
      issuer: env("OIDC_ISSUER"),
      clientId: env("OIDC_CLIENT_ID"),
      clientSecret: env("OIDC_CLIENT_SECRET"),
      allowedDomains,
      publicUrl: origin,
      callbackUrl: `${origin}${CALLBACK_PATH}`,
      providerName: env("OIDC_PROVIDER_NAME") || DEFAULT_PROVIDER_NAME,
      managerEmails: parseManagerEmails(env("OIDC_MANAGER_EMAILS")),
    },
  };
}

/** The settings when OIDC is on, else null. */
export function oidcSettings(): OidcSettings | null {
  const state = oidcState();
  return state.mode === "on" ? state.settings : null;
}

/**
 * A typed email plain enough to file an upload under when nobody vouched for
 * it: printable ASCII, one @, and a domain of dot-separated labels with no
 * trailing dot. Anything looser could pass for a teammate's company address
 * on the team page ("grace@example.com." or a lookalike character) while
 * slipping past emailDomainAllowed.
 */
export function isPlainEmail(email: string): boolean {
  return /^[\x21-\x3f\x41-\x7e]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+$/.test(email.trim());
}

/**
 * Whether a typed email belongs to the company: an allowed domain or any
 * subdomain of one. Wider than emailDomainAllowed on purpose. Sign-in keeps the
 * exact match, but the token sign-in refuses these addresses too, since
 * "ana@eng.example.com" would pass for a teammate on the team page.
 */
export function isCompanyAddress(email: string, allowedDomains: string[]): boolean {
  if (allowsAnyDomain(allowedDomains)) return true;
  const domain = email.trim().slice(email.trim().lastIndexOf("@") + 1).toLowerCase();
  return allowedDomains.some((d) => domain === d || domain.endsWith(`.${d}`));
}

/**
 * Exact match on the domain: no subdomains, no suffixes, unless the list holds
 * ANY_DOMAIN, which takes any domain. Only plain ASCII
 * addresses with a single @: lowercasing folds some other characters onto
 * ASCII (U+212A KELVIN SIGN becomes "k"), which could land a lookalike
 * address on an allowed domain or on someone else's person.
 */
export function emailDomainAllowed(email: string, allowedDomains: string[]): boolean {
  const address = email.trim();
  if (!/^[\x21-\x7e]+$/.test(address)) return false;
  const at = address.indexOf("@");
  if (at < 1 || at !== address.lastIndexOf("@")) return false;
  const domain = address.slice(at + 1).toLowerCase();
  return domain !== "" && (allowsAnyDomain(allowedDomains) || allowedDomains.includes(domain));
}
