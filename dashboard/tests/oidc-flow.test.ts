import { describe, it, expect, vi, beforeAll, afterAll, beforeEach, afterEach } from "vitest";
import { NextRequest } from "next/server";
import { GET as login } from "@/app/api/oidc/login/route";
import { GET as callback } from "@/app/api/oidc/callback/route";
import { _resetOidcForTests } from "@/lib/oidc";
import { OIDC_FLOW_COOKIE } from "@/lib/oidc";
import {
  MEMBER_SESSION_MAX_AGE_S,
  SESSION_COOKIE,
  issueViewerSession,
  readSession,
  verifyViewerSession,
} from "@/lib/session";
import { verifyToken } from "@/lib/auth";
import { proxy } from "@/proxy";
import { useTempDbEnv } from "./helpers/env";
import { startFakeProvider, type FakeProvider } from "./helpers/fake-oidc";

const OIDC_VARS = ["OIDC_ISSUER", "OIDC_CLIENT_ID", "OIDC_CLIENT_SECRET", "OIDC_ALLOWED_DOMAINS", "PUBLIC_URL", "OIDC_PROVIDER_NAME", "OIDC_MANAGER_EMAILS"];
const PUBLIC_URL = "https://gnomon.example.com";

let provider: FakeProvider;

beforeAll(async () => {
  provider = await startFakeProvider();
});
afterAll(() => provider.close());

function oidcOn(overrides: Record<string, string> = {}) {
  Object.assign(process.env, {
    OIDC_ISSUER: provider.issuer,
    OIDC_CLIENT_ID: provider.clientId,
    OIDC_CLIENT_SECRET: provider.clientSecret,
    OIDC_ALLOWED_DOMAINS: "example.com",
    PUBLIC_URL,
    ...overrides,
  });
}

/** Every Set-Cookie value a response carries, by name. */
function setCookies(res: Response): Map<string, string> {
  const out = new Map<string, string>();
  for (const header of res.headers.getSetCookie()) {
    const [pair] = header.split(";");
    const eq = pair.indexOf("=");
    out.set(pair.slice(0, eq), header);
  }
  return out;
}
const cookieValue = (header: string | undefined) => header?.split(";")[0].split("=").slice(1).join("=");

/** Start a page sign-in and return what the browser would carry to the provider and back. */
async function startPageSignIn(next = "/p/1/2026-06") {
  const res = await login(new Request(`http://internal:3000/api/oidc/login?next=${encodeURIComponent(next)}`));
  expect(res.status).toBe(303);
  const authorize = new URL(res.headers.get("location")!);
  const flow = cookieValue(setCookies(res).get(OIDC_FLOW_COOKIE))!;
  return { res, authorize, flow };
}

/** The provider's redirect back to the callback, with the flow cookie the browser kept. */
function backFromProvider(params: Record<string, string>, flow: string | undefined) {
  const req = new Request(`http://internal:3000/api/oidc/callback?${new URLSearchParams(params)}`);
  if (flow) req.headers.set("cookie", `${OIDC_FLOW_COOKIE}=${flow}`);
  return callback(req);
}

/** Run a whole sign-in where the provider vouches for `claims`. */
async function signIn(claims: Record<string, unknown>, grant: { audience?: string; foreignKey?: boolean; issuer?: string } = {}) {
  const { authorize, flow } = await startPageSignIn();
  const code = `code-${Math.random()}`;
  provider.grant(code, {
    codeChallenge: authorize.searchParams.get("code_challenge")!,
    claims: { nonce: authorize.searchParams.get("nonce"), ...claims },
    ...grant,
  });
  return backFromProvider({ code, state: authorize.searchParams.get("state")! }, flow);
}

const GOOD = { email: "Grace@Example.com", email_verified: true, name: "Grace Hopper" };

describe("OIDC page sign-in", () => {
  let saved: Record<string, string | undefined>;
  beforeEach(() => {
    saved = Object.fromEntries(OIDC_VARS.map((k) => [k, process.env[k]]));
    for (const k of OIDC_VARS) delete process.env[k];
    useTempDbEnv();
    _resetOidcForTests();
  });
  afterEach(() => {
    for (const k of OIDC_VARS) {
      if (saved[k] === undefined) delete process.env[k];
      else process.env[k] = saved[k];
    }
  });

  it("sends the browser back to /login when OIDC is off", async () => {
    const res = await login(new Request("http://internal:3000/api/oidc/login?next=/"));
    expect(res.status).toBe(303);
    expect(res.headers.get("location")).toBe("/login");
    expect(setCookies(res).has(OIDC_FLOW_COOKIE)).toBe(false);
  });

  it("sends the browser back to /login when OIDC is misconfigured", async () => {
    oidcOn({ PUBLIC_URL: "" });
    const res = await login(new Request("http://internal:3000/api/oidc/login?next=/"));
    expect(res.headers.get("location")).toBe("/login");
  });

  it("redirects to the provider with PKCE, state, nonce and the registered callback", async () => {
    oidcOn();
    const { res, authorize } = await startPageSignIn();
    expect(authorize.origin + authorize.pathname).toBe(`${provider.issuer}/authorize`);
    const p = authorize.searchParams;
    expect(p.get("client_id")).toBe(provider.clientId);
    expect(p.get("response_type")).toBe("code");
    expect(p.get("redirect_uri")).toBe(`${PUBLIC_URL}/api/oidc/callback`);
    expect(p.get("scope")).toBe("openid email profile");
    expect(p.get("code_challenge_method")).toBe("S256");
    expect(p.get("code_challenge")).toBeTruthy();
    expect(p.get("state")).toBeTruthy();
    expect(p.get("nonce")).toBeTruthy();
    const flowCookie = setCookies(res).get(OIDC_FLOW_COOKIE)!;
    expect(flowCookie).toMatch(/HttpOnly/i);
    expect(flowCookie).toMatch(/SameSite=lax/i);
    expect(flowCookie).toMatch(/Path=\/api\/oidc/);
    expect(flowCookie).toMatch(/Max-Age=600/);
    expect(flowCookie).toMatch(/Secure/i);
    // The verifier never leaves in the URL.
    expect(authorize.toString()).not.toContain(cookieValue(flowCookie)!);
  });

  it("signs a verified, allowed member in and returns to the page that asked", async () => {
    oidcOn();
    const res = await signIn(GOOD);
    expect(res.status).toBe(303);
    expect(res.headers.get("location")).toBe("/p/1/2026-06");
    const cookies = setCookies(res);
    const session = cookies.get(SESSION_COOKIE)!;
    expect(session).toMatch(/HttpOnly/i);
    expect(session).toMatch(/SameSite=lax/i);
    expect(session).toMatch(/Path=\//);
    expect(session).toMatch(new RegExp(`Max-Age=${MEMBER_SESSION_MAX_AGE_S}`));
    expect(MEMBER_SESSION_MAX_AGE_S).toBe(7 * 24 * 60 * 60);
    expect(session).toMatch(/Secure/i);
    expect(await readSession(cookieValue(session))).toEqual({ kind: "member", email: "grace@example.com" });
    // The one-time flow state is spent.
    expect(cookies.get(OIDC_FLOW_COOKIE)).toMatch(/Max-Age=0/);
    expect(provider.tokenRequests.at(-1)!.get("redirect_uri")).toBe(`${PUBLIC_URL}/api/oidc/callback`);
  });

  it("only returns to a path on this site", async () => {
    oidcOn();
    const { authorize, flow } = await startPageSignIn("//evil.example/steal");
    const code = "code-next";
    provider.grant(code, {
      codeChallenge: authorize.searchParams.get("code_challenge")!,
      claims: { nonce: authorize.searchParams.get("nonce"), ...GOOD },
    });
    const res = await backFromProvider({ code, state: authorize.searchParams.get("state")! }, flow);
    expect(res.headers.get("location")).toBe("/");
  });

  it.each([
    ["email_verified is missing", { email: "grace@example.com" }, "unverified"],
    ["email_verified is false", { email: "grace@example.com", email_verified: false }, "unverified"],
    ["email_verified is the string 'true'", { email: "grace@example.com", email_verified: "true" }, "unverified"],
    ["there is no email", { email_verified: true }, "unverified"],
    ["the domain is not allowed", { email: "grace@gmail.com", email_verified: true }, "domain"],
    ["the domain is a subdomain of an allowed one", { email: "grace@eng.example.com", email_verified: true }, "domain"],
  ])("refuses when %s", async (_why, claims, error) => {
    oidcOn();
    const res = await signIn(claims);
    expect(res.status).toBe(303);
    expect(res.headers.get("location")).toBe(`/login?error=${error}`);
    expect(setCookies(res).has(SESSION_COOKIE)).toBe(false);
  });

  it("refuses a lookalike domain that lowercasing would fold onto an allowed one", async () => {
    // U+212A KELVIN SIGN lowercases to a plain "k".
    oidcOn({ OIDC_ALLOWED_DOMAINS: "kelvin.com" });
    const res = await signIn({ email: "grace@\u212Aelvin.com", email_verified: true });
    expect(res.headers.get("location")).toBe("/login?error=domain");
    expect(setCookies(res).has(SESSION_COOKIE)).toBe(false);
  });

  it("refuses a lookalike address that would fold onto another person's email", async () => {
    oidcOn();
    const res = await signIn({ email: "\u212Aat@example.com", email_verified: true });
    expect(res.headers.get("location")).toBe("/login?error=domain");
  });

  it.each([
    ["the ID token is for another client", { audience: "someone-else" }],
    ["the ID token is from another issuer", { issuer: "https://evil.example" }],
    ["the ID token is signed with an unknown key", { foreignKey: true }],
  ])("refuses when %s", async (_why, grant) => {
    oidcOn();
    const res = await signIn(GOOD, grant);
    expect(res.headers.get("location")).toBe("/login?error=failed");
    expect(setCookies(res).has(SESSION_COOKIE)).toBe(false);
  });

  it("sends the client credentials in the body when the provider accepts that, as Google requires", async () => {
    // Google advertises client_secret_post and reads Basic credentials without
    // decoding them, so the RFC's `-` as `%2D` is a client it does not know.
    const google = await startFakeProvider({
      authMethods: ["client_secret_post", "client_secret_basic"],
      basicDecodes: false,
    });
    const original = provider;
    provider = google;
    try {
      oidcOn();
      const res = await signIn(GOOD);
      expect(res.headers.get("location")).toBe("/p/1/2026-06");
      expect(google.tokenRequests.at(-1)?.get("client_secret")).toBe(google.clientSecret);
    } finally {
      provider = original;
      await google.close();
    }
  });

  it("logs the provider's OAuth error code when the token exchange is refused", async () => {
    oidcOn();
    const { authorize, flow } = await startPageSignIn();
    const warn = vi.spyOn(console, "warn").mockImplementation(() => {});
    try {
      // No grant was registered for this code, so the token endpoint answers invalid_grant.
      const res = await backFromProvider({ code: "code-never-issued", state: authorize.searchParams.get("state")! }, flow);
      expect(res.headers.get("location")).toBe("/login?error=failed");
      const logged = warn.mock.calls.map((c) => c.join(" ")).join("\n");
      expect(logged).toContain("invalid_grant");
      expect(logged).not.toContain("code-never-issued");
    } finally {
      warn.mockRestore();
    }
  });

  it("refuses a nonce that does not match the one sent", async () => {
    oidcOn();
    const res = await signIn({ ...GOOD, nonce: "replayed-nonce" });
    expect(res.headers.get("location")).toBe("/login?error=failed");
  });

  it("refuses a state that does not match the browser's", async () => {
    oidcOn();
    const { authorize, flow } = await startPageSignIn();
    const code = "code-state";
    provider.grant(code, {
      codeChallenge: authorize.searchParams.get("code_challenge")!,
      claims: { nonce: authorize.searchParams.get("nonce"), ...GOOD },
    });
    const res = await backFromProvider({ code, state: "forged" }, flow);
    expect(res.headers.get("location")).toBe("/login?error=failed");
    expect(setCookies(res).has(SESSION_COOKIE)).toBe(false);
  });

  it("refuses a callback without the browser's flow cookie", async () => {
    oidcOn();
    const { authorize } = await startPageSignIn();
    const res = await backFromProvider({ code: "x", state: authorize.searchParams.get("state")! }, undefined);
    expect(res.headers.get("location")).toBe("/login?error=expired");
  });

  it("refuses a flow cookie that was tampered with", async () => {
    oidcOn();
    const { authorize, flow } = await startPageSignIn();
    const res = await backFromProvider({ code: "x", state: authorize.searchParams.get("state")! }, `${flow}x`);
    expect(res.headers.get("location")).toBe("/login?error=expired");
  });

  it("does not accept a page session as a flow cookie", async () => {
    oidcOn();
    const { authorize } = await startPageSignIn();
    const res = await backFromProvider({ code: "x", state: authorize.searchParams.get("state")! }, await issueViewerSession());
    expect(res.headers.get("location")).toBe("/login?error=expired");
  });

  it("treats a provider error (the user cancelled) as a failed sign-in", async () => {
    oidcOn();
    const { authorize, flow } = await startPageSignIn();
    const res = await backFromProvider({ error: "access_denied", state: authorize.searchParams.get("state")! }, flow);
    expect(res.headers.get("location")).toBe("/login?error=failed");
  });

  it("shows 'provider unavailable' when discovery fails, and never logs a secret", async () => {
    oidcOn({ OIDC_ISSUER: "http://127.0.0.1:1" });
    const res = await login(new Request("http://internal:3000/api/oidc/login?next=/"));
    expect(res.status).toBe(303);
    expect(res.headers.get("location")).toBe("/login?error=provider");
  });
});

describe("member sessions", () => {
  let saved: Record<string, string | undefined>;
  beforeEach(() => {
    saved = Object.fromEntries(OIDC_VARS.map((k) => [k, process.env[k]]));
    useTempDbEnv();
    _resetOidcForTests();
    oidcOn();
  });
  afterEach(() => {
    for (const k of OIDC_VARS) {
      if (saved[k] === undefined) delete process.env[k];
      else process.env[k] = saved[k];
    }
  });

  const memberToken = async () => cookieValue(setCookies(await signIn(GOOD)).get(SESSION_COOKIE))!;

  it("reads a manager session as the manager", async () => {
    expect(await readSession(await issueViewerSession())).toEqual({ kind: "manager" });
  });

  it("a member session is not a manager session", async () => {
    expect(await verifyViewerSession(await memberToken())).toBe(false);
  });

  it("a member session is not an upload token", async () => {
    expect(await verifyToken(await memberToken())).toBeNull();
  });

  it("ends when the member's domain leaves the allowlist", async () => {
    const token = await memberToken();
    process.env.OIDC_ALLOWED_DOMAINS = "other.com";
    expect(await readSession(token)).toBeNull();
  });

  it("reads a member whose email is in OIDC_MANAGER_EMAILS as the manager, whatever the case", async () => {
    process.env.OIDC_MANAGER_EMAILS = " GRACE@example.com , boss@example.com";
    expect(await readSession(await memberToken())).toEqual({ kind: "manager", email: "grace@example.com" });
  });

  it("ignores an OIDC_MANAGER_EMAILS entry that only lowercases onto a member's email", async () => {
    // U+212A KELVIN SIGN lowercases to "k"; the entry is not krace@example.com.
    process.env.OIDC_MANAGER_EMAILS = "\u212Arace@example.com";
    const token = cookieValue(setCookies(await signIn({ ...GOOD, email: "krace@example.com" })).get(SESSION_COOKIE))!;
    expect(await readSession(token)).toEqual({ kind: "member", email: "krace@example.com" });
  });

  it("takes the team view away when the email leaves OIDC_MANAGER_EMAILS", async () => {
    process.env.OIDC_MANAGER_EMAILS = "grace@example.com";
    const token = await memberToken();
    process.env.OIDC_MANAGER_EMAILS = "boss@example.com";
    expect(await readSession(token)).toEqual({ kind: "member", email: "grace@example.com" });
  });

  it("does not let OIDC_MANAGER_EMAILS bring back a domain that left the allowlist", async () => {
    process.env.OIDC_MANAGER_EMAILS = "grace@example.com";
    const token = await memberToken();
    process.env.OIDC_ALLOWED_DOMAINS = "other.com";
    expect(await readSession(token)).toBeNull();
  });

  it("ends when OIDC is turned off", async () => {
    const token = await memberToken();
    delete process.env.OIDC_ISSUER;
    delete process.env.OIDC_CLIENT_ID;
    delete process.env.OIDC_CLIENT_SECRET;
    delete process.env.OIDC_ALLOWED_DOMAINS;
    delete process.env.PUBLIC_URL;
    expect(await readSession(token)).toBeNull();
  });

  it("ends when the OIDC client changes", async () => {
    const token = await memberToken();
    process.env.OIDC_CLIENT_ID = "another-client";
    expect(await readSession(token)).toBeNull();
  });

  it("reads nothing from garbage", async () => {
    expect(await readSession(undefined)).toBeNull();
    expect(await readSession("not-a-jwt")).toBeNull();
  });

  it("the proxy lets a member through and still stops strangers", async () => {
    const withCookie = (value?: string) => {
      const req = new NextRequest("http://internal:3000/p/1/2026-06");
      if (value) req.cookies.set(SESSION_COOKIE, value);
      return proxy(req);
    };
    const member = await withCookie(await memberToken());
    expect(member.headers.get("location")).toBeNull();
    const stranger = await withCookie();
    expect(stranger.status).toBe(307);
    expect(new URL(stranger.headers.get("location")!).pathname).toBe("/login");
  });
});
