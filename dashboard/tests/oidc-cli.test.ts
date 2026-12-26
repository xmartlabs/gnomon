import { describe, it, expect, beforeAll, afterAll, beforeEach, afterEach } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { POST } from "@/app/api/cli-auth/route";
import { GET as callback } from "@/app/api/oidc/callback/route";
import CliAuthPage from "@/app/cli-auth/page";
import { OIDC_FLOW_COOKIE, _resetOidcForTests } from "@/lib/oidc";
import { verifyToken } from "@/lib/auth";
import { getDb, listPeople, upsertPerson } from "@/lib/db";
import { _resetRateLimitForTests } from "@/lib/rate-limit";
import { useTempDbEnv, putUpload, TEST_TEAM_TOKEN } from "./helpers/env";
import { postForm } from "./helpers/request";
import { startFakeProvider, type FakeProvider } from "./helpers/fake-oidc";

const OIDC_VARS = ["OIDC_ISSUER", "OIDC_CLIENT_ID", "OIDC_CLIENT_SECRET", "OIDC_ALLOWED_DOMAINS", "PUBLIC_URL", "OIDC_PROVIDER_NAME"];
const PUBLIC_URL = "https://gnomon.example.com";
const CB = "http://127.0.0.1:8799/callback";
const GOOD = { email: "Grace@Example.com", email_verified: true, name: "Grace Hopper" };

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
    OIDC_PROVIDER_NAME: "Google",
    ...overrides,
  });
}

const post = (fields: Record<string, string>) => POST(postForm("http://internal:3000/api/cli-auth", fields));

const flowCookieOf = (res: Response) =>
  res.headers
    .getSetCookie()
    .find((c) => c.startsWith(`${OIDC_FLOW_COOKIE}=`))
    ?.split(";")[0]
    .slice(OIDC_FLOW_COOKIE.length + 1);

/** The CLI's whole round trip: the form post, the provider vouching for `claims`, the callback. */
async function cliSignIn(fields: Record<string, string>, claims: Record<string, unknown>, browserCookie?: string) {
  const started = await post(fields);
  expect(started.status).toBe(303);
  const authorize = new URL(started.headers.get("location")!);
  const code = `code-${Math.random()}`;
  provider.grant(code, {
    codeChallenge: authorize.searchParams.get("code_challenge")!,
    claims: { nonce: authorize.searchParams.get("nonce"), ...claims },
  });
  const req = new Request(
    `http://internal:3000/api/oidc/callback?${new URLSearchParams({ code, state: authorize.searchParams.get("state")! })}`
  );
  req.headers.set("cookie", [`${OIDC_FLOW_COOKIE}=${flowCookieOf(started)}`, ...(browserCookie ? [browserCookie] : [])].join("; "));
  return callback(req);
}

describe("CLI sign-in with OIDC on", () => {
  let saved: Record<string, string | undefined>;
  beforeEach(() => {
    saved = Object.fromEntries(OIDC_VARS.map((k) => [k, process.env[k]]));
    useTempDbEnv();
    _resetRateLimitForTests();
    _resetOidcForTests();
    oidcOn();
  });
  afterEach(() => {
    for (const k of OIDC_VARS) {
      if (saved[k] === undefined) delete process.env[k];
      else process.env[k] = saved[k];
    }
  });

  it("checks the team token, then sends the browser to the provider", async () => {
    const res = await post({ team_token: TEST_TEAM_TOKEN, redirect_uri: CB, count: "3" });
    expect(res.status).toBe(303);
    const authorize = new URL(res.headers.get("location")!);
    expect(authorize.origin + authorize.pathname).toBe(`${provider.issuer}/authorize`);
    expect(authorize.searchParams.get("redirect_uri")).toBe(`${PUBLIC_URL}/api/oidc/callback`);
    expect(flowCookieOf(res)).toBeTruthy();
  });

  it("issues upload tokens for the email the provider vouched for, back on the loopback", async () => {
    const res = await cliSignIn({ team_token: TEST_TEAM_TOKEN, redirect_uri: CB, count: "3" }, GOOD);
    expect(res.status).toBe(302);
    const loc = new URL(res.headers.get("location")!);
    expect(loc.origin + loc.pathname).toBe(CB);
    const tokens = JSON.parse(loc.searchParams.get("tokens")!);
    expect(tokens).toHaveLength(3);
    const claims = await verifyToken(tokens[0]);
    expect(claims?.email).toBe("grace@example.com");
    expect(claims?.name).toBe("Grace Hopper");
    expect(JSON.parse(loc.searchParams.get("uploaded")!)).toEqual([]);
    expect(JSON.parse(loc.searchParams.get("uploaded_history")!)).toEqual({ outcome: "valid", months: [] });
    // A CLI sign-in sets no page session.
    expect(res.headers.getSetCookie().some((c) => c.startsWith("gnomon_session="))).toBe(false);
  });

  it("ignores a typed name and email: only the provider's identity counts", async () => {
    const res = await cliSignIn(
      { team_token: TEST_TEAM_TOKEN, redirect_uri: CB, count: "1", name: "Mallory", email: "boss@example.com" },
      GOOD
    );
    const tokens = JSON.parse(new URL(res.headers.get("location")!).searchParams.get("tokens")!);
    expect((await verifyToken(tokens[0]))?.email).toBe("grace@example.com");
    expect(listPeople(getDb()).map((p) => p.email)).toEqual(["grace@example.com"]);
  });

  it("refuses the CLI's browserless JSON sign-in: a typed email proves nothing", async () => {
    oidcOn();
    const res = await POST(
      new Request("http://internal:3000/api/cli-auth", {
        method: "POST",
        headers: { "Content-Type": "application/x-www-form-urlencoded", Accept: "application/json" },
        body: new URLSearchParams({ team_token: TEST_TEAM_TOKEN, name: "Mallory", email: "boss@example.com", count: "1" }).toString(),
      })
    );
    expect(res.status).toBe(409);
    const body = await res.json();
    expect(body.tokens).toBeUndefined();
    expect(body.error).toContain("Run gnomon without --name and --email");
    expect(listPeople(getDb())).toEqual([]);
  });

  it("matches a person who already uploaded, by email", async () => {
    const db = getDb();
    const grace = upsertPerson(db, "grace@example.com", "Grace");
    putUpload(db, grace.id, "2026-05", {});
    const res = await cliSignIn({ team_token: TEST_TEAM_TOKEN, redirect_uri: CB, count: "1" }, GOOD);
    const loc = new URL(res.headers.get("location")!);
    expect(JSON.parse(loc.searchParams.get("uploaded")!)[0].monthKey).toBe("2026-05");
    expect(listPeople(db)).toHaveLength(1);
    expect((await verifyToken(JSON.parse(loc.searchParams.get("tokens")!)[0]))?.personId).toBe(grace.id);
  });

  it("names a person after the email when the provider sends no name", async () => {
    const res = await cliSignIn(
      { team_token: TEST_TEAM_TOKEN, redirect_uri: CB, count: "1" },
      { email: "grace@example.com", email_verified: true }
    );
    const tokens = JSON.parse(new URL(res.headers.get("location")!).searchParams.get("tokens")!);
    expect((await verifyToken(tokens[0]))?.name).toBe("grace");
  });

  it("refuses a wrong team token before reaching the provider", async () => {
    const res = await post({ team_token: "wrong", redirect_uri: CB, count: "3" });
    expect(res.status).toBe(303);
    const back = new URL(res.headers.get("location")!, "http://x");
    expect(back.pathname).toBe("/cli-auth");
    expect(back.searchParams.get("error")).toBe("token");
    expect(back.searchParams.get("redirect_uri")).toBe(CB);
    expect(back.searchParams.get("count")).toBe("3");
    expect(flowCookieOf(res)).toBeUndefined();
  });

  it("throttles wrong team tokens as before", async () => {
    for (let i = 0; i < 5; i++) await post({ team_token: "wrong", redirect_uri: CB, count: "1" });
    expect((await post({ team_token: TEST_TEAM_TOKEN, redirect_uri: CB, count: "1" })).status).toBe(429);
  });

  it("refuses a redirect_uri that is not on loopback", async () => {
    expect((await post({ team_token: TEST_TEAM_TOKEN, redirect_uri: "https://evil.com/cb", count: "1" })).status).toBe(400);
  });

  it("sends a refused identity back to the CLI form with a fixed code", async () => {
    const res = await cliSignIn(
      { team_token: TEST_TEAM_TOKEN, redirect_uri: CB, count: "3" },
      { email: "grace@gmail.com", email_verified: true }
    );
    expect(res.status).toBe(303);
    const back = new URL(res.headers.get("location")!, "http://x");
    expect(back.pathname).toBe("/cli-auth");
    expect(back.searchParams.get("error")).toBe("domain");
    expect(back.searchParams.get("redirect_uri")).toBe(CB);
    expect(back.searchParams.get("count")).toBe("3");
    expect(listPeople(getDb())).toEqual([]);
  });

  it("issues no upload token for a lookalike of an existing person's email", async () => {
    upsertPerson(getDb(), "kat@example.com", "Katherine");
    const res = await cliSignIn(
      { team_token: TEST_TEAM_TOKEN, redirect_uri: CB, count: "1" },
      { email: "\u212Aat@example.com", email_verified: true }
    );
    expect(new URL(res.headers.get("location")!, "http://x").searchParams.get("error")).toBe("domain");
    expect(listPeople(getDb())).toHaveLength(1);
  });

  it("goes back to the form when the provider is unreachable", async () => {
    process.env.OIDC_ISSUER = "http://127.0.0.1:1";
    const res = await post({ team_token: TEST_TEAM_TOKEN, redirect_uri: CB, count: "1" });
    expect(res.status).toBe(303);
    expect(new URL(res.headers.get("location")!, "http://x").searchParams.get("error")).toBe("provider");
  });

  describe("without TEAM_TOKEN", () => {
    beforeEach(() => {
      delete process.env.TEAM_TOKEN;
    });

    it("goes straight to the provider", async () => {
      const res = await cliSignIn({ redirect_uri: CB, count: "1" }, GOOD);
      expect(res.status).toBe(302);
      expect(new URL(res.headers.get("location")!).origin + "/callback").toBe(CB);
    });
  });

  it("ignores the token sign-in fields while OIDC_ALLOW_TEAM_TOKEN is unset", async () => {
    const res = await post({
      method: "token",
      team_token: TEST_TEAM_TOKEN,
      name: "Ada",
      email: "ada@gmail.com",
      redirect_uri: CB,
      count: "1",
    });
    expect(res.status).toBe(303);
    expect(new URL(res.headers.get("location")!).origin).toBe(provider.issuer);
    expect(listPeople(getDb())).toEqual([]);
  });

  describe("with OIDC_ALLOW_TEAM_TOKEN=1", () => {
    beforeEach(() => {
      process.env.OIDC_ALLOW_TEAM_TOKEN = "1";
    });
    afterEach(() => {
      delete process.env.OIDC_ALLOW_TEAM_TOKEN;
    });

    const tokenForm = (fields: Record<string, string>) =>
      post({ method: "token", team_token: TEST_TEAM_TOKEN, redirect_uri: CB, count: "2", ...fields });
    const postJsonForm = (fields: Record<string, string>) =>
      POST(
        new Request("http://internal:3000/api/cli-auth", {
          method: "POST",
          headers: { "Content-Type": "application/x-www-form-urlencoded", Accept: "application/json" },
          body: new URLSearchParams({ team_token: TEST_TEAM_TOKEN, count: "1", ...fields }).toString(),
        })
      );

    it("has no outsiders with OIDC_ALLOWED_DOMAINS=*: the JSON sign-in sends everyone to the provider", async () => {
      process.env.OIDC_ALLOWED_DOMAINS = "*";
      const res = await postJsonForm({ name: "Ada", email: "ada@gmail.com" });
      expect(res.status).toBe(409);
      expect(listPeople(getDb())).toEqual([]);
    });

    it("signs in someone outside the allowed domains with the team token, a name and an email", async () => {
      const res = await tokenForm({ name: "Ada Lovelace", email: "Ada@Gmail.com" });
      expect(res.status).toBe(302);
      const loc = new URL(res.headers.get("location")!);
      expect(loc.origin + loc.pathname).toBe(CB);
      const tokens = JSON.parse(loc.searchParams.get("tokens")!);
      expect(tokens).toHaveLength(2);
      expect(await verifyToken(tokens[0])).toMatchObject({ email: "ada@gmail.com", name: "Ada Lovelace" });
      expect(listPeople(getDb()).map((p) => p.email)).toEqual(["ada@gmail.com"]);
    });

    it("answers the CLI's browserless JSON sign-in for an outside email", async () => {
      const res = await postJsonForm({ name: "Ada", email: "ada@gmail.com" });
      expect(res.status).toBe(200);
      const body = await res.json();
      expect(body.tokens).toHaveLength(1);
      expect((await verifyToken(body.tokens[0]))?.email).toBe("ada@gmail.com");
    });

    it.each(["grace@example.com", "Grace@EXAMPLE.com", "grace@eng.example.com"])(
      "refuses the token sign-in for %s, an allowed domain: that account signs in with the provider",
      async (email) => {
        const res = await tokenForm({ name: "Mallory", email });
        expect(res.status).toBe(303);
        const back = new URL(res.headers.get("location")!, "http://x");
        expect(back.pathname).toBe("/cli-auth");
        expect(back.searchParams.get("error")).toBe("company");
        expect(back.searchParams.get("redirect_uri")).toBe(CB);
        expect(back.searchParams.get("count")).toBe("2");
        expect(listPeople(getDb())).toEqual([]);
      }
    );

    it("refuses the JSON sign-in for an allowed domain and says to use the browser", async () => {
      const res = await postJsonForm({ name: "Mallory", email: "grace@example.com" });
      expect(res.status).toBe(409);
      const body = await res.json();
      expect(body.tokens).toBeUndefined();
      expect(body.error).toContain("Run gnomon without --name and --email");
      expect(listPeople(getDb())).toEqual([]);
    });

    it.each([
      ["a lookalike character", "Kat@example.com"],
      ["a trailing dot on the domain", "grace@example.com."],
      ["two @ signs", "grace@evil.com@example.com"],
      ["no domain label", "grace@localhost"],
    ])("refuses an email with %s instead of filing it as an outsider", async (_label, email) => {
      const res = await tokenForm({ name: "Mallory", email });
      expect(new URL(res.headers.get("location")!, "http://x").searchParams.get("error")).toBe("identity");
      expect(listPeople(getDb())).toEqual([]);
    });

    it("refuses a wrong team token on the token sign-in and counts it toward the throttle", async () => {
      const res = await tokenForm({ team_token: "wrong", name: "Ada", email: "ada@gmail.com" });
      expect(new URL(res.headers.get("location")!, "http://x").searchParams.get("error")).toBe("token");
      for (let i = 0; i < 4; i++) await tokenForm({ team_token: "wrong", name: "Ada", email: "ada@gmail.com" });
      expect((await tokenForm({ name: "Ada", email: "ada@gmail.com" })).status).toBe(429);
      expect(listPeople(getDb())).toEqual([]);
    });

    it("keeps the provider sign-in, with the team token, for everyone else", async () => {
      const res = await cliSignIn({ team_token: TEST_TEAM_TOKEN, redirect_uri: CB, count: "1" }, GOOD);
      expect(res.status).toBe(302);
      const tokens = JSON.parse(new URL(res.headers.get("location")!).searchParams.get("tokens")!);
      expect((await verifyToken(tokens[0]))?.email).toBe("grace@example.com");
    });

    it("offers no token sign-in when TEAM_TOKEN is unset", async () => {
      delete process.env.TEAM_TOKEN;
      const res = await post({ method: "token", name: "Ada", email: "ada@gmail.com", redirect_uri: CB, count: "1" });
      expect(res.status).toBe(303);
      expect(new URL(res.headers.get("location")!).origin).toBe(provider.issuer);
      expect(listPeople(getDb())).toEqual([]);
    });
  });
});

describe("CLI sign-in with OIDC misconfigured", () => {
  beforeEach(() => {
    useTempDbEnv();
    _resetRateLimitForTests();
    for (const k of OIDC_VARS) delete process.env[k];
    process.env.OIDC_CLIENT_ID = "client-only";
  });
  afterEach(() => {
    delete process.env.OIDC_CLIENT_ID;
  });

  it("issues nothing, even with the typed-email form's fields", async () => {
    const res = await post({ team_token: TEST_TEAM_TOKEN, name: "Ada", email: "ada@example.com", redirect_uri: CB, count: "1" });
    expect(res.status).toBe(503);
    expect(res.headers.get("location")).toBeNull();
    expect(listPeople(getDb())).toEqual([]);
  });
});

describe("/cli-auth page", () => {
  let saved: Record<string, string | undefined>;
  beforeEach(() => {
    saved = Object.fromEntries(OIDC_VARS.map((k) => [k, process.env[k]]));
    for (const k of OIDC_VARS) delete process.env[k];
    useTempDbEnv();
  });
  afterEach(() => {
    for (const k of OIDC_VARS) {
      if (saved[k] === undefined) delete process.env[k];
      else process.env[k] = saved[k];
    }
  });

  const render = async (params: { redirect_uri?: string; count?: string; error?: string } = {}) =>
    renderToStaticMarkup(await CliAuthPage({ searchParams: Promise.resolve({ redirect_uri: CB, ...params }) }));

  it("keeps the name, email and team token form with OIDC off", async () => {
    const html = await render();
    expect(html).toContain('name="name"');
    expect(html).toContain('name="email"');
    expect(html).toContain('name="team_token"');
  });

  it("asks for the provider and the team token with OIDC on and TEAM_TOKEN set", async () => {
    oidcOn();
    const html = await render();
    expect(html).not.toContain('name="name"');
    expect(html).not.toContain('name="email"');
    expect(html).toContain('name="team_token"');
    expect(html).toContain("Sign in with Google");
  });

  it("never mentions the team token with OIDC on and TEAM_TOKEN unset", async () => {
    oidcOn();
    delete process.env.TEAM_TOKEN;
    const html = await render();
    expect(html).not.toContain('name="team_token"');
    expect(html.toLowerCase()).not.toContain("team token");
    expect(html).toContain("Sign in with Google");
  });

  it("asks for a company account, not \"your company account account\", when the provider has no name set", async () => {
    oidcOn();
    process.env.OIDC_ALLOW_TEAM_TOKEN = "1";
    const name = process.env.OIDC_PROVIDER_NAME;
    delete process.env.OIDC_PROVIDER_NAME;
    try {
      const html = await render();
      expect(html).toContain("Sign in with your company account");
      expect(html).toContain("No company account?");
    } finally {
      delete process.env.OIDC_ALLOW_TEAM_TOKEN;
      if (name !== undefined) process.env.OIDC_PROVIDER_NAME = name;
    }
  });

  it("offers the provider and, for people without an account, the team token form with OIDC_ALLOW_TEAM_TOKEN=1", async () => {
    oidcOn();
    process.env.OIDC_ALLOW_TEAM_TOKEN = "1";
    try {
      const html = await render();
      expect(html).toContain("Sign in with Google");
      expect(html).toContain('name="team_token"');
      expect(html).toContain('name="name"');
      expect(html).toContain('name="email"');
      expect(html).toContain('value="token"');
      expect(html).toContain("No Google account?");
      // Each way in is a form of its own, with its own team token field, so
      // neither points the reader back up the page.
      expect(html.split("<form").length - 1).toBe(2);
      const outsiderForm = html.slice(html.lastIndexOf("<form"));
      // Its own copy of the callback, or a typed sign-in would lose the CLI's port.
      for (const field of ['name="name"', 'name="email"', 'name="team_token"', 'value="token"', 'name="redirect_uri"', 'name="count"']) {
        expect(outsiderForm).toContain(field);
      }
      expect(outsiderForm).not.toContain("Sign in with Google");
      expect(html).not.toContain("token above");
    } finally {
      delete process.env.OIDC_ALLOW_TEAM_TOKEN;
    }
  });

  it("hides the team token form for outsiders with OIDC_ALLOWED_DOMAINS=*, since any account signs in", async () => {
    oidcOn();
    process.env.OIDC_ALLOWED_DOMAINS = "*";
    process.env.OIDC_ALLOW_TEAM_TOKEN = "1";
    try {
      const html = await render();
      expect(html).toContain("Sign in with Google");
      expect(html).not.toContain('name="email"');
      expect(html).not.toContain("No Google account?");
    } finally {
      delete process.env.OIDC_ALLOW_TEAM_TOKEN;
    }
  });

  it("offers only the provider with OIDC_ALLOW_TEAM_TOKEN=1 and TEAM_TOKEN unset", async () => {
    oidcOn();
    process.env.OIDC_ALLOW_TEAM_TOKEN = "1";
    delete process.env.TEAM_TOKEN;
    try {
      const html = await render();
      expect(html).not.toContain('name="email"');
      expect(html).not.toContain('name="team_token"');
    } finally {
      delete process.env.OIDC_ALLOW_TEAM_TOKEN;
    }
  });

  it("shows a closed page and no form with OIDC misconfigured", async () => {
    process.env.OIDC_CLIENT_ID = "client-only";
    const html = await render();
    expect(html).not.toContain("<form");
    expect(html).toContain("not configured");
  });

  it.each([
    ["token", "Invalid team token"],
    ["identity", "Name and a valid email are required"],
    ["domain", "That account&#x27;s email domain is not allowed here."],
    ["unverified", "Your provider has not verified that email address."],
    ["provider", "The sign-in provider is unavailable. Try again later."],
    ["company", "That email is on your company&#x27;s domain: use the sign-in button instead."],
  ])("shows the fixed message for error=%s", async (error, message) => {
    expect(await render({ error })).toContain(message);
  });

  it("never shows text from the URL", async () => {
    const html = await render({ error: "Call 555-0100 to verify your account" });
    expect(html).not.toContain("555-0100");
  });
});

describe("DEMO_MODE=1 with OIDC on: the provider's sign-in keeps the upload in this browser", () => {
  let saved: Record<string, string | undefined>;
  beforeEach(() => {
    saved = Object.fromEntries([...OIDC_VARS, "DEMO_MODE"].map((k) => [k, process.env[k]]));
    useTempDbEnv();
    _resetRateLimitForTests();
    _resetOidcForTests();
    oidcOn();
    process.env.DEMO_MODE = "1";
  });
  afterEach(() => {
    for (const k of [...OIDC_VARS, "DEMO_MODE"]) {
      if (saved[k] === undefined) delete process.env[k];
      else process.env[k] = saved[k];
    }
  });

  const visitorOf = (res: Response) =>
    res.headers
      .getSetCookie()
      .find((c) => c.startsWith("gnomon_demo_visitor="))
      ?.split(";")[0]
      .split("=")[1];
  // A real person: the fictional team's addresses (GOOD's among them) can't sign in to the demo.
  const VISITOR = { email: "Hedy@Example.com", email_verified: true, name: "Hedy Lamarr" };
  const tokenOf = (res: Response) => JSON.parse(new URL(res.headers.get("location")!).searchParams.get("tokens")!)[0];

  it("gives the browser a visitor cookie and binds the upload tokens to it", async () => {
    const res = await cliSignIn({ team_token: TEST_TEAM_TOKEN, redirect_uri: CB, count: "1" }, VISITOR);
    expect(res.status).toBe(302);
    const visitor = visitorOf(res);
    expect(visitor).toMatch(/^[0-9a-f-]{36}$/);
    const claims = await verifyToken(tokenOf(res));
    expect(claims?.visitor).toBe(visitor);
    expect(claims?.email).toBe("hedy@example.com");
  });

  it("keeps the visitor the browser already has", async () => {
    const first = visitorOf(await cliSignIn({ team_token: TEST_TEAM_TOKEN, redirect_uri: CB, count: "1" }, VISITOR))!;
    expect(first).toMatch(/^[0-9a-f-]{36}$/);
    const again = await cliSignIn({ team_token: TEST_TEAM_TOKEN, redirect_uri: CB, count: "1" }, VISITOR, `gnomon_demo_visitor=${first}`);
    expect((await verifyToken(tokenOf(again)))?.visitor).toBe(first);
  });

  // The /cli-auth form posts from the dashboard's own page.
  const typed = (fields: Record<string, string>) =>
    POST(
      new Request("http://internal:3000/api/cli-auth", {
        method: "POST",
        headers: { "content-type": "application/x-www-form-urlencoded", "sec-fetch-site": "same-origin" },
        body: new URLSearchParams(fields).toString(),
      })
    );
  const page = async () =>
    renderToStaticMarkup(await CliAuthPage({ searchParams: Promise.resolve({ redirect_uri: CB, count: "1" }) }));

  it("offers the provider and, below it, the team token with a name and email, even when any account may sign in", async () => {
    process.env.OIDC_ALLOWED_DOMAINS = "*";
    const html = await page();
    expect(html).toContain("Sign in with Google");
    expect(html).toContain('name="email"');
    expect(html).toContain("Authorize with the team token");
    expect(html).not.toContain("outside your company");
    // The demo's public token comes filled in on both ways in.
    expect(html.split(`value="${process.env.TEAM_TOKEN}"`).length - 1).toBe(2);
    expect(html).not.toContain("token above");
  });

  it("takes a typed sign-in with the team token whatever the email's domain", async () => {
    for (const domains of ["*", "example.com"]) {
      process.env.OIDC_ALLOWED_DOMAINS = domains;
      const res = await typed({ team_token: TEST_TEAM_TOKEN, name: "Hedy", email: "hedy@example.com", method: "token", redirect_uri: CB, count: "1" });
      expect(new URL(res.headers.get("location")!).origin).toBe("http://127.0.0.1:8799");
      expect(visitorOf(res)).toMatch(/^[0-9a-f-]{36}$/);
    }
  });

  it("turns away an address of the fictional team, whatever its case", async () => {
    const res = await cliSignIn({ team_token: TEST_TEAM_TOKEN, redirect_uri: CB, count: "1" }, GOOD);
    expect(visitorOf(res)).toBeUndefined();
    expect(new URL(res.headers.get("location")!, PUBLIC_URL).searchParams.get("error")).toBe("demo-email");
  });
});
