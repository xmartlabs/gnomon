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

describe("DEMO_MODE=1: a working dashboard, with a public token", () => {
  beforeEach(() => {
    useTempDbEnv();
    process.env.DEMO_MODE = "1";
  });
  afterEach(() => {
    delete process.env.DEMO_MODE;
  });

  it("takes uploads into demo.db, next to the fictional team", async () => {
    const { POST: ingest } = await import("@/app/api/gnomon/ingest/route");
    const { issueTokens } = await import("@/lib/auth");
    const { getDb, latestUploads, upsertPerson } = await import("@/lib/db");
    const { makeSummary } = await import("./fixtures/summary");
    const { postJson } = await import("./helpers/request");
    const db = getDb();
    const before = latestUploads(db).length;
    const person = upsertPerson(db, "visitor@gmail.com", "Visitor");
    const [token] = await issueTokens(person, 1);
    const res = await ingest(postJson("http://demo.example.com/api/gnomon/ingest", makeSummary(), token));
    expect(res.status).toBe(200);
    expect(latestUploads(getDb()).map((u) => u.email)).toContain("visitor@gmail.com");
    expect(latestUploads(getDb()).length).toBe(before + 1);
  });

  it("signs the CLI in with the team token, from the browser form and from the headless CLI", async () => {
    const { POST: cliAuth } = await import("@/app/api/cli-auth/route");
    const fields = { team_token: process.env.TEAM_TOKEN!, name: "Visitor", email: "visitor@gmail.com", redirect_uri: "http://127.0.0.1:8799/cb", count: "1" };
    const form = await cliAuth(
      new Request("http://demo.example.com/api/cli-auth", {
        method: "POST",
        headers: { "content-type": "application/x-www-form-urlencoded" },
        body: new URLSearchParams(fields).toString(),
      })
    );
    expect(form.status).toBe(302);
    expect(form.headers.get("location")).toContain("http://127.0.0.1:8799/cb");
    const json = await cliAuth(
      new Request("http://demo.example.com/api/cli-auth", {
        method: "POST",
        headers: { "content-type": "application/x-www-form-urlencoded", accept: "application/json" },
        body: new URLSearchParams(fields).toString(),
      })
    );
    expect(json.status).toBe(200);
    expect((await json.json()).tokens).toHaveLength(1);
  });

  it("still refuses a wrong team token", async () => {
    const { POST: cliAuth } = await import("@/app/api/cli-auth/route");
    const res = await cliAuth(
      new Request("http://demo.example.com/api/cli-auth", {
        method: "POST",
        headers: { "content-type": "application/x-www-form-urlencoded", accept: "application/json" },
        body: new URLSearchParams({ team_token: "wrong", name: "V", email: "v@gmail.com", count: "1" }).toString(),
      })
    );
    expect(res.status).toBe(401);
  });

  it("fills the token in on /cli-auth and says, before authorizing, that uploads are public", async () => {
    const { default: CliAuthPage } = await import("@/app/cli-auth/page");
    const html = renderToStaticMarkup(
      await CliAuthPage({ searchParams: Promise.resolve({ redirect_uri: "http://127.0.0.1:8799/cb" }) })
    );
    expect(html).toContain("<form");
    expect(html).toContain(`value="${process.env.TEAM_TOKEN}"`);
    expect(html).toContain("public demo");
    expect(html).not.toContain("Uploads are closed");
    expect(html.indexOf("public demo")).toBeLessThan(html.indexOf('type="submit"'));
  });

  it("reveals the team token to a visitor without a session", async () => {
    const { POST: reveal } = await import("@/app/api/team-token/route");
    const res = await reveal(
      new Request("http://demo.example.com/api/team-token", {
        method: "POST",
        headers: { origin: "http://demo.example.com", host: "demo.example.com" },
      })
    );
    expect(res.status).toBe(200);
    expect((await res.json()).token).toBe(process.env.TEAM_TOKEN);
  });

  it("still refuses to reveal it to another site", async () => {
    const { POST: reveal } = await import("@/app/api/team-token/route");
    const res = await reveal(
      new Request("http://demo.example.com/api/team-token", {
        method: "POST",
        headers: { origin: "https://evil.example.org", host: "demo.example.com" },
      })
    );
    expect(res.status).toBe(403);
  });

  it("puts the token in the upload guide's copied command, as for a manager", async () => {
    const { uploadSignIn } = await import("@/lib/viewer");
    expect(uploadSignIn({ kind: "manager" }).token).toBe("in-command");
  });

  it("says in the banner that anything uploaded is public", async () => {
    const html = renderToStaticMarkup(await DashboardLayout({ children: "page" }));
    expect(html).toContain("Anything you upload here is public");
    expect(html).not.toContain("Uploads are closed");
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

describe("DEMO_MODE unset: the token stays behind a manager session", () => {
  beforeEach(useTempDbEnv);

  it("refuses to reveal the team token without a session", async () => {
    const { POST: reveal } = await import("@/app/api/team-token/route");
    const res = await reveal(
      new Request("http://demo.example.com/api/team-token", {
        method: "POST",
        headers: { origin: "http://demo.example.com", host: "demo.example.com" },
      })
    );
    expect(res.status).toBe(401);
  });

  it("leaves the token out of /cli-auth", async () => {
    const { default: CliAuthPage } = await import("@/app/cli-auth/page");
    const html = renderToStaticMarkup(
      await CliAuthPage({ searchParams: Promise.resolve({ redirect_uri: "http://127.0.0.1:8799/cb" }) })
    );
    expect(html).not.toContain(process.env.TEAM_TOKEN!);
    expect(html).not.toContain("public demo");
  });
});
