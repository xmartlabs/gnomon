import { describe, it, expect, beforeEach } from "vitest";
import { POST } from "@/app/api/team-token/route";
import { SESSION_COOKIE, issueViewerSession } from "@/lib/session";
import { useTempDbEnv, TEST_TEAM_TOKEN } from "./helpers/env";

const ORIGIN = "http://dash.test";

function reveal(headers: Record<string, string>): Promise<Response> {
  return POST(new Request(`${ORIGIN}/api/team-token`, { method: "POST", headers: { host: "dash.test", ...headers } }));
}

const signedIn = async () => `${SESSION_COOKIE}=${await issueViewerSession()}`;

describe("POST /api/team-token", () => {
  beforeEach(() => useTempDbEnv());

  it("hands the team token to a signed-in page on this same site, never cached", async () => {
    const res = await reveal({ cookie: await signedIn(), origin: ORIGIN });
    expect(res.status).toBe(200);
    expect(await res.json()).toEqual({ token: TEST_TEAM_TOKEN });
    expect(res.headers.get("cache-control")).toBe("no-store");
  });

  it("accepts the browser's same-origin fetch metadata when the Origin is missing", async () => {
    const res = await reveal({ cookie: await signedIn(), "sec-fetch-site": "same-origin" });
    expect(res.status).toBe(200);
  });

  it("finds the session among the browser's other cookies", async () => {
    const cookie = `theme=dark; ${await signedIn()}; other=a=b`;
    const res = await reveal({ cookie, origin: ORIGIN });
    expect(res.status).toBe(200);
  });

  it("refuses without a page session", async () => {
    const res = await reveal({ origin: ORIGIN });
    expect(res.status).toBe(401);
    expect(await res.text()).not.toContain(TEST_TEAM_TOKEN);
  });

  it("refuses a session signed under a dashboard key that has since been rotated", async () => {
    const cookie = await signedIn();
    process.env.DASHBOARD_KEY = "rotated-dashboard-key";
    const res = await reveal({ cookie, origin: ORIGIN });
    expect(res.status).toBe(401);
  });

  it("reveals the new team token after TEAM_TOKEN alone is rotated, to whoever holds the dashboard key", async () => {
    const cookie = await signedIn();
    process.env.TEAM_TOKEN = "rotated-team-token";
    const res = await reveal({ cookie, origin: ORIGIN });
    expect(res.status).toBe(200);
    expect(await res.json()).toEqual({ token: "rotated-team-token" });
  });

  it("refuses a request from another site even with a session", async () => {
    const res = await reveal({ cookie: await signedIn(), origin: "https://evil.example", "sec-fetch-site": "cross-site" });
    expect(res.status).toBe(403);
    expect(await res.text()).not.toContain(TEST_TEAM_TOKEN);
  });

  it("refuses when neither the Origin nor fetch metadata vouch for the page", async () => {
    const res = await reveal({ cookie: await signedIn() });
    expect(res.status).toBe(403);
  });
});
