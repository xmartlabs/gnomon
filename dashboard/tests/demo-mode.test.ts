import { describe, it, expect, beforeEach, afterEach, vi } from "vitest";
import { NextRequest } from "next/server";
import { renderToStaticMarkup } from "react-dom/server";

// Pages read cookies and headers and end requests through next/navigation;
// both are stubbed so the real gates run.
vi.mock("next/headers", () => ({
  cookies: async () => ({ get: () => undefined }),
  headers: async () => new Headers({ host: "demo.example.com" }),
}));
vi.mock("next/navigation", () => ({
  redirect: (to: string) => {
    throw new Error(`redirect:${to}`);
  },
  notFound: () => {
    throw new Error("notFound");
  },
}));

const { proxy } = await import("@/proxy");
const { requireViewer } = await import("@/lib/viewer");
const { default: LoginPage } = await import("@/app/login/page");
const { default: DashboardLayout } = await import("@/app/(dashboard)/layout");
const { useTempDbEnv } = await import("./helpers/env");

const page = (path: string) => new NextRequest(`http://demo.example.com${path}`);

describe("DEMO_MODE=1: open, read-only pages", () => {
  beforeEach(() => {
    useTempDbEnv();
    process.env.DEMO_MODE = "1";
  });
  afterEach(() => {
    delete process.env.DEMO_MODE;
  });

  it("lets a visitor without a session through the proxy", async () => {
    const res = await proxy(page("/"));
    expect(res.headers.get("location")).toBeNull();
    expect(res.status).toBe(200);
  });

  it("answers every page as the team view, with no session", async () => {
    expect(await requireViewer()).toEqual({ kind: "manager" });
    expect(await requireViewer({ members: true })).toEqual({ kind: "manager" });
  });

  it("sends /login to the dashboard", async () => {
    await expect(LoginPage({ searchParams: Promise.resolve({}) })).rejects.toThrow("redirect:/");
  });

  it("shows a banner that the team is fictional, linking to the self-hosting guide", async () => {
    const html = renderToStaticMarkup(await DashboardLayout({ children: "page" }));
    expect(html).toContain("fictional team");
    expect(html).toContain('href="https://xmartlabs.github.io/gnomon/teams/dashboard/"');
    expect(html).not.toContain("Sign out");
  });
});

describe("DEMO_MODE unset: pages stay closed", () => {
  beforeEach(() => useTempDbEnv());

  it("still redirects a visitor without a session to /login", async () => {
    const res = await proxy(page("/"));
    expect(new URL(res.headers.get("location")!).pathname).toBe("/login");
  });

  it("still sends requireViewer to /login without a session", async () => {
    await expect(requireViewer()).rejects.toThrow("redirect:/login");
  });

  it("shows no demo banner", async () => {
    const html = renderToStaticMarkup(await DashboardLayout({ children: "page" }));
    expect(html).not.toContain("fictional team");
  });
});

describe("DEMO_MODE=1: every write closed", () => {
  beforeEach(() => {
    useTempDbEnv();
    process.env.DEMO_MODE = "1";
  });
  afterEach(() => {
    delete process.env.DEMO_MODE;
  });

  it("refuses uploads, even with a valid upload token", async () => {
    const { POST: ingest } = await import("@/app/api/gnomon/ingest/route");
    const { issueTokens } = await import("@/lib/auth");
    const { getDb, latestUploads } = await import("@/lib/db");
    const before = latestUploads(getDb()).length;
    const [token] = await issueTokens({ id: 1, email: "ada@example.com", name: "Ada" }, 1);
    const res = await ingest(
      new Request("http://demo.example.com/api/gnomon/ingest", {
        method: "POST",
        headers: { authorization: `Bearer ${token}`, "content-type": "application/json" },
        body: JSON.stringify({ month_key: "2026-12", window_months: 1, summary: {} }),
      })
    );
    expect(res.status).toBe(403);
    expect((await res.json()).error).toContain("demo");
    expect(latestUploads(getDb())).toHaveLength(before);
  });

  it("refuses the CLI sign-in, from the browser form and from the headless CLI", async () => {
    const { POST: cliAuth } = await import("@/app/api/cli-auth/route");
    const fields = { team_token: process.env.TEAM_TOKEN!, name: "Ada", email: "ada@gmail.com", redirect_uri: "http://127.0.0.1:8799/cb", count: "1" };
    const form = await cliAuth(
      new Request("http://demo.example.com/api/cli-auth", {
        method: "POST",
        headers: { "content-type": "application/x-www-form-urlencoded" },
        body: new URLSearchParams(fields).toString(),
      })
    );
    expect(form.status).toBe(403);
    expect(form.headers.get("location")).toBeNull();
    const json = await cliAuth(
      new Request("http://demo.example.com/api/cli-auth", {
        method: "POST",
        headers: { "content-type": "application/x-www-form-urlencoded", accept: "application/json" },
        body: new URLSearchParams(fields).toString(),
      })
    );
    expect(json.status).toBe(403);
    const body = await json.json();
    expect(body.tokens).toBeUndefined();
    expect(body.error).toContain("demo");
  });

  it("shows on /cli-auth that uploads are closed, with no form", async () => {
    const { default: CliAuthPage } = await import("@/app/cli-auth/page");
    const html = renderToStaticMarkup(
      await CliAuthPage({ searchParams: Promise.resolve({ redirect_uri: "http://127.0.0.1:8799/cb" }) })
    );
    expect(html).toContain("Uploads are closed");
    expect(html).not.toContain("<form");
  });

  it("never reveals the team token", async () => {
    const { POST: reveal } = await import("@/app/api/team-token/route");
    const { SESSION_COOKIE, issueViewerSession } = await import("@/lib/session");
    const res = await reveal(
      new Request("http://demo.example.com/api/team-token", {
        method: "POST",
        headers: { cookie: `${SESSION_COOKIE}=${await issueViewerSession()}`, origin: "http://demo.example.com", host: "demo.example.com" },
      })
    );
    expect(res.status).toBe(404);
    expect(JSON.stringify(await res.json())).not.toContain(process.env.TEAM_TOKEN!);
  });

  it("offers no team token step in the upload guide", async () => {
    const { uploadSignIn } = await import("@/lib/viewer");
    expect(uploadSignIn({ kind: "manager" }).token).toBe("none");
  });

  it("sends the key sign-in form to the dashboard without checking anything", async () => {
    const { POST: login } = await import("@/app/api/login/route");
    const res = await login(
      new Request("http://demo.example.com/api/login", {
        method: "POST",
        headers: { "content-type": "application/x-www-form-urlencoded" },
        body: new URLSearchParams({ dashboard_key: "wrong" }).toString(),
      })
    );
    expect(res.status).toBe(303);
    expect(res.headers.get("location")).toBe("/");
    expect(res.headers.getSetCookie()).toEqual([]);
  });
});
