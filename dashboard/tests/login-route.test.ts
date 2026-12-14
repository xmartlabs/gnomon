import { describe, it, expect, beforeEach } from "vitest";
import { POST } from "@/app/api/login/route";
import { POST as cliAuthPost } from "@/app/api/cli-auth/route";
import { SESSION_COOKIE, verifyViewerSession } from "@/lib/session";
import { _resetRateLimitForTests } from "@/lib/rate-limit";
import { useTempDbEnv, TEST_DASHBOARD_KEY, TEST_TEAM_TOKEN } from "./helpers/env";
import { postForm } from "./helpers/request";

const post = (fields: Record<string, string>, headers: Record<string, string> = {}) => {
  const req = postForm("http://test/api/login", fields);
  for (const [k, v] of Object.entries(headers)) req.headers.set(k, v);
  return POST(req);
};

/** The gnomon_session value a response sets, if any. */
const sessionOf = (res: Response) => {
  const header = res.headers.get("set-cookie") ?? "";
  const match = header.match(new RegExp(`${SESSION_COOKIE}=([^;]+)`));
  return match ? { value: match[1], header } : null;
};

describe("POST /api/login", () => {
  beforeEach(() => {
    useTempDbEnv();
    _resetRateLimitForTests();
  });

  it("sets a session cookie and returns to the page that asked", async () => {
    const res = await post({ dashboard_key: TEST_DASHBOARD_KEY, next: "/p/3/2026-06" });
    expect(res.status).toBe(303);
    expect(res.headers.get("location")).toBe("/p/3/2026-06");
    const cookie = sessionOf(res)!;
    expect(await verifyViewerSession(cookie.value)).toBe(true);
    expect(cookie.header).toMatch(/HttpOnly/i);
    expect(cookie.header).toMatch(/SameSite=lax/i);
    expect(cookie.header).toMatch(/Path=\//);
    expect(cookie.header).toMatch(/Max-Age=2592000/);
    expect(cookie.header).not.toMatch(/Secure/i);
  });

  it("marks the cookie Secure when the request arrived over HTTPS", async () => {
    const res = await post({ dashboard_key: TEST_DASHBOARD_KEY, next: "/" }, { "x-forwarded-proto": "https" });
    expect(sessionOf(res)!.header).toMatch(/Secure/i);
    // A chain of proxies lists the client-facing scheme first, as publicOrigin reads it.
    const chained = await post({ dashboard_key: TEST_DASHBOARD_KEY, next: "/" }, { "x-forwarded-proto": "https, http" });
    expect(sessionOf(chained)!.header).toMatch(/Secure/i);
  });

  it("refuses a wrong token: back to the form with an error, the destination kept, no cookie", async () => {
    const res = await post({ dashboard_key: "wrong", next: "/p/3/2026-06" });
    expect(res.status).toBe(303);
    const loc = new URL(res.headers.get("location")!, "http://test");
    expect(loc.pathname).toBe("/login");
    expect(loc.searchParams.get("error")).toBe("invalid");
    expect(loc.searchParams.get("next")).toBe("/p/3/2026-06");
    expect(sessionOf(res)).toBeNull();
  });

  it("refuses TEAM_TOKEN: the upload secret does not open the pages", async () => {
    const res = await post({ dashboard_key: TEST_TEAM_TOKEN, next: "/" });
    expect(res.status).toBe(303);
    expect(res.headers.get("location")).toBe("/login?error=invalid&next=%2F");
    expect(sessionOf(res)).toBeNull();
  });

  it("refuses the old form field, so a stale form cannot sign in with TEAM_TOKEN", async () => {
    const res = await post({ team_token: TEST_TEAM_TOKEN, next: "/" });
    expect(res.headers.get("location")).toBe("/login?error=invalid&next=%2F");
    expect(sessionOf(res)).toBeNull();
  });

  it.each([
    ["unset", () => delete process.env.DASHBOARD_KEY],
    ["empty", () => (process.env.DASHBOARD_KEY = "")],
    ["equal to TEAM_TOKEN", () => (process.env.DASHBOARD_KEY = TEST_TEAM_TOKEN)],
  ])("stays closed while DASHBOARD_KEY is %s: no cookie, and no failed attempt counted", async (_label, unconfigure) => {
    unconfigure();
    let last!: Response;
    for (let i = 0; i < 6; i++) last = await post({ dashboard_key: TEST_TEAM_TOKEN, next: "/p/3/2026-06" });
    expect(last.status).toBe(303);
    // Back to /login with no error code: the page itself says the key is missing.
    expect(last.headers.get("location")).toBe(`/login?next=${encodeURIComponent("/p/3/2026-06")}`);
    expect(sessionOf(last)).toBeNull();

    process.env.DASHBOARD_KEY = TEST_DASHBOARD_KEY;
    const res = await post({ dashboard_key: TEST_DASHBOARD_KEY, next: "/" });
    expect(res.headers.get("location")).toBe("/");
    expect(sessionOf(res)).not.toBeNull();
  });

  it("never redirects off-site after sign-in", async () => {
    const res = await post({ dashboard_key: TEST_DASHBOARD_KEY, next: "//evil.com/" });
    expect(res.headers.get("location")).toBe("/");
  });

  it("throttles repeated wrong tokens, back on the form rather than a bare JSON page", async () => {
    let last!: Response;
    for (let i = 0; i < 6; i++) last = await post({ dashboard_key: "wrong", next: "/p/3/2026-06" });
    expect(last.status).toBe(303);
    // The destination survives the lockout, as it does a wrong token.
    expect(last.headers.get("location")).toBe(`/login?error=throttled&next=${encodeURIComponent("/p/3/2026-06")}`);
    expect(sessionOf(last)).toBeNull();
  });

  it("never echoes an off-site destination on the throttled bounce", async () => {
    for (let i = 0; i < 5; i++) await post({ dashboard_key: "wrong", next: "/" });
    const res = await post({ dashboard_key: "wrong", next: "//evil.com/" });
    expect(res.headers.get("location")).toBe("/login?error=throttled&next=%2F");
  });

  const cliSignIn = (teamToken: string) =>
    cliAuthPost(
      postForm("http://test/api/cli-auth", {
        team_token: teamToken,
        name: "Ada",
        email: "ada@example.com",
        redirect_uri: "http://127.0.0.1:8799/callback",
        count: "1",
      })
    );

  it("does not let a valid CLI sign-in reset the dashboard key budget", async () => {
    // An uploader holds TEAM_TOKEN; signing in with it must not buy more
    // guesses at DASHBOARD_KEY.
    for (let i = 0; i < 4; i++) await post({ dashboard_key: "wrong", next: "/" });
    expect((await cliSignIn(TEST_TEAM_TOKEN)).status).toBe(302);
    await post({ dashboard_key: "wrong", next: "/" });
    const res = await post({ dashboard_key: TEST_DASHBOARD_KEY, next: "/" });
    expect(res.headers.get("location")).toBe("/login?error=throttled&next=%2F");
    expect(sessionOf(res)).toBeNull();
  });

  it("keeps its own budget: wrong CLI tokens do not lock the dashboard sign-in", async () => {
    for (let i = 0; i < 5; i++) await cliSignIn("wrong");
    const res = await post({ dashboard_key: TEST_DASHBOARD_KEY, next: "/" });
    expect(res.headers.get("location")).toBe("/");
    expect(sessionOf(res)).not.toBeNull();
  });
});
