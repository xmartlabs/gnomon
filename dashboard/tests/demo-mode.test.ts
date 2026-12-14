import fs from "node:fs";
import path from "node:path";
import { describe, it, expect, beforeEach, afterEach, vi } from "vitest";
import { NextRequest } from "next/server";
import { renderToStaticMarkup } from "react-dom/server";

// Pages read cookies and headers and end requests through next/navigation;
// both are stubbed so the real gates run.
// Tests set cookieJar to send a cookie with the page request.
const cookieJar: Record<string, string> = {};
vi.mock("next/headers", () => ({
  cookies: async () => ({ get: (name: string) => (name in cookieJar ? { name, value: cookieJar[name] } : undefined) }),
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

describe("DEMO_MODE=1: sign in with the dashboard key filled in, then the team view", () => {
  beforeEach(() => {
    useTempDbEnv();
    process.env.DEMO_MODE = "1";
    for (const k of Object.keys(cookieJar)) delete cookieJar[k];
  });
  afterEach(() => {
    delete process.env.DEMO_MODE;
  });

  const login = async (key: string) => {
    const { POST } = await import("@/app/api/login/route");
    return POST(
      new Request("http://demo.example.com/api/login", {
        method: "POST",
        headers: { "content-type": "application/x-www-form-urlencoded" },
        body: new URLSearchParams({ dashboard_key: key, next: "/" }).toString(),
      })
    );
  };

  it("sends a visitor without a session to /login, as any dashboard does", async () => {
    const res = await proxy(page("/"));
    expect(new URL(res.headers.get("location")!).pathname).toBe("/login");
    await expect(requireViewer()).rejects.toThrow("redirect:/login");
  });

  it("shows the demo's own key filled in on /login, and says why", async () => {
    const html = renderToStaticMarkup(await LoginPage({ searchParams: Promise.resolve({}) }));
    expect(html).toContain('value="sekret-demo"');
    // DASHBOARD_KEY may belong to a real dashboard; a demo never prints it.
    expect(html).not.toContain("sekret-dashboard");
    expect(html).toContain("because this is a demo");
    expect(html).toContain("fictional team");
    // The teammate hint asks for a token from a manager; demo visitors upload from the header.
    expect(html).not.toContain("Upload your metrics");
  });

  it("signs in with the key it shows, not DASHBOARD_KEY, and never throttles wrong ones", async () => {
    const { _resetRateLimitForTests } = await import("@/lib/rate-limit");
    _resetRateLimitForTests();
    for (let i = 0; i < 10; i++) {
      expect((await login("wrong")).headers.get("location")).toContain("error=invalid");
    }
    expect((await login("sekret-dashboard")).headers.get("location")).toContain("error=invalid");
    const res = await login("sekret-demo");
    expect(res.headers.get("location")).toBe("/");
    expect(res.headers.getSetCookie().some((c) => c.startsWith("gnomon_session="))).toBe(true);
  });

  for (const [label, value] of [
    ["unset", undefined],
    ["equal to TEAM_TOKEN", "sekret-team"],
  ] as const) {
    it(`says what the demo needs when DEMO_DASHBOARD_KEY is ${label}`, async () => {
      if (value === undefined) delete process.env.DEMO_DASHBOARD_KEY;
      else process.env.DEMO_DASHBOARD_KEY = value;
      const html = renderToStaticMarkup(await LoginPage({ searchParams: Promise.resolve({}) }));
      expect(html).toContain("Demo not set up");
      expect(html).toContain("DEMO_DASHBOARD_KEY");
      expect(html).not.toContain("Dashboard closed");
      expect(html).not.toContain('name="dashboard_key"');
      expect(html).not.toContain("sekret-dashboard");
      const res = await login("sekret-dashboard");
      expect(res.headers.get("location")).toMatch(/^\/login\?/);
      expect(res.headers.getSetCookie()).toEqual([]);
    });
  }

  it("answers every page as the team view once signed in", async () => {
    const { issueViewerSession } = await import("@/lib/session");
    cookieJar.gnomon_session = await issueViewerSession();
    expect(await requireViewer()).toEqual({ kind: "manager" });
    expect(await requireViewer({ members: true })).toEqual({ kind: "manager" });
  });

  it("shows a banner that the team is fictional, linking to the self-hosting guide", async () => {
    const { issueViewerSession } = await import("@/lib/session");
    cookieJar.gnomon_session = await issueViewerSession();
    const html = renderToStaticMarkup(await DashboardLayout({ children: "page" }));
    expect(html).toContain("fictional team");
    expect(html).toContain('href="https://xmartlabs.github.io/gnomon/teams/dashboard/"');
    expect(html).toContain("Upload metrics");
    expect(html).toContain('id="upload-metrics-dialog"');
  });
});

describe("DEMO_MODE unset: pages stay closed", () => {
  beforeEach(() => {
    useTempDbEnv();
    for (const k of Object.keys(cookieJar)) delete cookieJar[k];
  });

  it("still redirects a visitor without a session to /login", async () => {
    const res = await proxy(page("/"));
    expect(new URL(res.headers.get("location")!).pathname).toBe("/login");
  });

  it("never signs in with DEMO_DASHBOARD_KEY", async () => {
    const { POST } = await import("@/app/api/login/route");
    const res = await POST(
      new Request("http://demo.example.com/api/login", {
        method: "POST",
        headers: { "content-type": "application/x-www-form-urlencoded" },
        body: new URLSearchParams({ dashboard_key: "sekret-demo", next: "/" }).toString(),
      })
    );
    expect(res.headers.get("location")).toContain("error=invalid");
    expect(res.headers.getSetCookie()).toEqual([]);
    // Nor does the page fall back to it once DASHBOARD_KEY is gone.
    delete process.env.DASHBOARD_KEY;
    const html = renderToStaticMarkup(await LoginPage({ searchParams: Promise.resolve({}) }));
    expect(html).toContain("Dashboard closed");
    expect(html).not.toContain("sekret-demo");
  });

  it("still sends requireViewer to /login without a session", async () => {
    await expect(requireViewer()).rejects.toThrow("redirect:/login");
  });

  it("shows no demo banner", async () => {
    const html = renderToStaticMarkup(await DashboardLayout({ children: "page" }));
    expect(html).not.toContain("fictional team");
  });

  it("offers no upload button without a session", async () => {
    const html = renderToStaticMarkup(await DashboardLayout({ children: "page" }));
    expect(html).not.toContain("Upload metrics");
  });
});

describe("DEMO_MODE=1: a working dashboard, each visitor's uploads private to their browser", () => {
  const CB = "http://127.0.0.1:8799/cb";
  beforeEach(() => {
    useTempDbEnv();
    process.env.DEMO_MODE = "1";
    for (const k of Object.keys(cookieJar)) delete cookieJar[k];
  });
  afterEach(() => {
    delete process.env.DEMO_MODE;
  });

  // The /cli-auth form posts from this site, so the browser says same-origin.
  const signIn = async (email: string, cookie?: string, site = "same-origin", teamToken = process.env.TEAM_TOKEN!) => {
    const { POST: cliAuth } = await import("@/app/api/cli-auth/route");
    return cliAuth(
      new Request("http://demo.example.com/api/cli-auth", {
        method: "POST",
        headers: {
          "content-type": "application/x-www-form-urlencoded",
          "sec-fetch-site": site,
          ...(cookie ? { cookie } : {}),
        },
        body: new URLSearchParams({ team_token: teamToken, name: "Visitor", email, redirect_uri: CB, count: "1" }).toString(),
      })
    );
  };
  const visitorCookie = (res: Response) => {
    const set = res.headers.getSetCookie().find((c) => c.startsWith("gnomon_demo_visitor="));
    return set ? set.split(";")[0].split("=")[1] : null;
  };
  const tokenFrom = (res: Response) => JSON.parse(new URL(res.headers.get("location")!).searchParams.get("tokens")!)[0] as string;
  const upload = async (token: string) => {
    const { POST: ingest } = await import("@/app/api/gnomon/ingest/route");
    const { makeSummary } = await import("./fixtures/summary");
    const { postJson } = await import("./helpers/request");
    return ingest(postJson("http://demo.example.com/api/gnomon/ingest", makeSummary(), token));
  };
  const emailsSeenBy = async (visitor?: string) => {
    const { requestDb } = await import("@/lib/viewer");
    const { latestUploads } = await import("@/lib/db");
    for (const k of Object.keys(cookieJar)) delete cookieJar[k];
    if (visitor) cookieJar.gnomon_demo_visitor = visitor;
    return latestUploads(await requestDb()).map((u) => u.email);
  };

  it("gives the browser a visitor cookie at sign-in and binds the upload tokens to it", async () => {
    const res = await signIn("visitor@gmail.com");
    expect(res.status).toBe(302);
    const visitor = visitorCookie(res);
    expect(visitor).toMatch(/^[0-9a-f-]{36}$/);
    const { verifyToken } = await import("@/lib/auth");
    expect((await verifyToken(tokenFrom(res)))?.visitor).toBe(visitor);
  });

  it("keeps the visitor a browser already has", async () => {
    const first = visitorCookie(await signIn("visitor@gmail.com"))!;
    const again = await signIn("visitor@gmail.com", `gnomon_demo_visitor=${first}`);
    const { verifyToken } = await import("@/lib/auth");
    expect((await verifyToken(tokenFrom(again)))?.visitor).toBe(first);
  });

  it("shows an upload only to the visitor who made it, next to the fictional team", async () => {
    const res = await signIn("visitor@gmail.com");
    expect((await upload(tokenFrom(res))).status).toBe(200);
    const mine = await emailsSeenBy(visitorCookie(res)!);
    expect(mine).toContain("visitor@gmail.com");
    expect(mine).toContain("ada@example.com");
    const other = visitorCookie(await signIn("other@gmail.com"))!;
    expect(await emailsSeenBy(other)).not.toContain("visitor@gmail.com");
    expect(await emailsSeenBy()).not.toContain("visitor@gmail.com");
  });

  it("lets two visitors use the same email without touching each other's data", async () => {
    const a = await signIn("same@gmail.com");
    const b = await signIn("same@gmail.com");
    expect((await upload(tokenFrom(a))).status).toBe(200);
    expect(await emailsSeenBy(visitorCookie(b)!)).not.toContain("same@gmail.com");
  });

  it("reads the fictional team alone for a malformed visitor cookie, never another file", async () => {
    const res = await signIn("visitor@gmail.com");
    await upload(tokenFrom(res));
    expect(await emailsSeenBy("../demo")).not.toContain("visitor@gmail.com");
    expect(await emailsSeenBy("../demo")).toContain("ada@example.com");
  });

  it("refuses a sign-in posted from another site, leaving the browser's visitor alone", async () => {
    const first = await signIn("visitor@gmail.com");
    await upload(tokenFrom(first));
    const res = await signIn("visitor@gmail.com", undefined, "cross-site");
    expect(res.status).toBe(403);
    expect(visitorCookie(res)).toBeNull();
    expect(res.headers.get("location")).toBeNull();
    expect(await emailsSeenBy(visitorCookie(first)!)).toContain("visitor@gmail.com");
  });

  it("creates no database for a visitor cookie it never issued", async () => {
    const stranger = crypto.randomUUID();
    expect(await emailsSeenBy(stranger)).toContain("ada@example.com");
    const dir = path.join(path.dirname(process.env.GNOMON_DB_PATH!), "demo-visitors");
    expect(fs.existsSync(path.join(dir, `${stranger}.db`))).toBe(false);
  });

  it("keeps a visitor's database usable for a request still holding it when many others sign in", async () => {
    const first = await signIn("visitor@gmail.com");
    await upload(tokenFrom(first));
    cookieJar.gnomon_demo_visitor = visitorCookie(first)!;
    const { requestDb } = await import("@/lib/viewer");
    const { latestUploads } = await import("@/lib/db");
    const held = await requestDb();
    const { dbFor } = await import("@/lib/demo-db");
    for (let i = 0; i < 70; i++) dbFor(crypto.randomUUID(), { create: true });
    expect(latestUploads(held).map((u) => u.email)).toContain("visitor@gmail.com");
  });

  // Each new visitor creates a database file and seeds the demo team into it.
  // That takes about a second here but went past vitest's 5s default on a slow
  // CI runner, so this test gets its own limit.
  it("keeps the open visitor databases bounded however many visitors sign in at once", async () => {
    const { dbFor, _openVisitorDbsForTests } = await import("@/lib/demo-db");
    for (let i = 0; i < 300; i++) dbFor(crypto.randomUUID(), { create: true });
    expect(_openVisitorDbsForTests()).toBeLessThanOrEqual(128);
  }, 30_000);

  it("asks to sign in again when the visitor's database is gone, and does not recreate it", async () => {
    const res = await signIn("visitor@gmail.com");
    const visitor = visitorCookie(res)!;
    const { _resetDemoDbForTests } = await import("@/lib/demo-db");
    _resetDemoDbForTests(); // a restart: no handle stays open on the file
    const file = path.join(path.dirname(process.env.GNOMON_DB_PATH!), "demo-visitors", `${visitor}.db`);
    fs.rmSync(file);
    const up = await upload(tokenFrom(res));
    expect(up.status).toBe(403);
    expect((await up.json()).error).toMatch(/sign in again/);
    expect(fs.existsSync(file)).toBe(false);
  });

  it("turns away new visitors past 30 a minute, so a script cannot mint databases without limit", async () => {
    for (let i = 0; i < 30; i++) expect(visitorCookie(await signIn(`v${i}@gmail.com`))).not.toBeNull();
    const res = await signIn("late@gmail.com");
    expect(visitorCookie(res)).toBeNull();
    expect(new URL(res.headers.get("location")!, "http://demo.example.com").searchParams.get("error")).toBe("demo-busy");
    const dir = path.join(path.dirname(process.env.GNOMON_DB_PATH!), "demo-visitors");
    expect(fs.readdirSync(dir).filter((f) => f.endsWith(".db"))).toHaveLength(30);
  });

  it("still lets a returning visitor in when new ones are turned away", async () => {
    const mine = visitorCookie(await signIn("visitor@gmail.com"))!;
    for (let i = 0; i < 30; i++) await signIn(`v${i}@gmail.com`);
    const again = await signIn("visitor@gmail.com", `gnomon_demo_visitor=${mine}`);
    expect(again.status).toBe(302);
    expect(new URL(again.headers.get("location")!).origin).toBe("http://127.0.0.1:8799");
  });

  it("refuses new visitors and uploads once the visitors' databases use up DEMO_MAX_VISITOR_MB", async () => {
    const first = await signIn("visitor@gmail.com");
    process.env.DEMO_MAX_VISITOR_MB = "0";
    try {
      const res = await signIn("new@gmail.com");
      expect(visitorCookie(res)).toBeNull();
      expect(new URL(res.headers.get("location")!, "http://demo.example.com").searchParams.get("error")).toBe("demo-full");
      const up = await upload(tokenFrom(first));
      expect(up.status).toBe(507);
      expect((await up.json()).error).toMatch(/demo is full/);
    } finally {
      delete process.env.DEMO_MAX_VISITOR_MB;
    }
  });

  it("turns away an address of the fictional team, so a visitor can't merge into or overwrite it", async () => {
    const res = await signIn(" Ada@Example.com ");
    expect(visitorCookie(res)).toBeNull();
    expect(new URL(res.headers.get("location")!, "http://demo.example.com").searchParams.get("error")).toBe("demo-email");
    const { cliAuthErrorMessage } = await import("@/lib/session");
    expect(cliAuthErrorMessage("demo-email")).toMatch(/fictional team/);
  });

  it("starts a visitor under an id it makes up, never one the browser chose", async () => {
    const chosen = "11111111-2222-4333-8444-555555555555";
    const res = await signIn("visitor@gmail.com", `gnomon_demo_visitor=${chosen}`);
    const visitor = visitorCookie(res);
    expect(visitor).toMatch(/^[0-9a-f-]{36}$/);
    expect(visitor).not.toBe(chosen);
    expect(fs.existsSync(path.join(path.dirname(process.env.GNOMON_DB_PATH!), "demo-visitors", `${chosen}.db`))).toBe(false);
  });

  it("never locks visitors out over mistyped tokens: the token is public, and they share one bucket", async () => {
    const { _resetRateLimitForTests } = await import("@/lib/rate-limit");
    _resetRateLimitForTests();
    for (let i = 0; i < 10; i++) {
      const wrong = await signIn("prankster@gmail.com", undefined, "same-origin", "wrong");
      expect(new URL(wrong.headers.get("location")!, "http://demo.example.com").searchParams.get("error")).toBe("token");
    }
    const res = await signIn("visitor@gmail.com");
    expect(res.status).toBe(302);
    expect(new URL(res.headers.get("location")!).origin).toBe("http://127.0.0.1:8799");
  });

  it("counts each upload against the budget at once, not when the cached total next expires", async () => {
    const token = tokenFrom(await signIn("visitor@gmail.com"));
    const dir = path.join(path.dirname(process.env.GNOMON_DB_PATH!), "demo-visitors");
    const onDisk = fs.readdirSync(dir).reduce((sum, name) => sum + fs.statSync(path.join(dir, name)).size, 0);
    const { makeSummary } = await import("./fixtures/summary");
    const payload = Buffer.byteLength(JSON.stringify(makeSummary()));
    // Room for half an upload: the first fits, the second, a moment later, must not.
    process.env.DEMO_MAX_VISITOR_MB = String((onDisk + payload / 2) / (1024 * 1024));
    try {
      expect((await upload(token)).status).toBe(200);
      expect((await upload(token)).status).toBe(507);
    } finally {
      delete process.env.DEMO_MAX_VISITOR_MB;
    }
  });

  it("deletes a visitor's database unused for 30 days, keeping recent ones and ones still open", async () => {
    const { _resetDemoDbForTests } = await import("@/lib/demo-db");
    const dir = path.join(path.dirname(process.env.GNOMON_DB_PATH!), "demo-visitors");
    const filesOf = (id: string) => fs.readdirSync(dir).filter((name) => name.startsWith(id));
    const age = (id: string, days: number) => {
      const when = new Date(Date.now() - days * 24 * 60 * 60 * 1000);
      for (const name of filesOf(id)) fs.utimesSync(path.join(dir, name), when, when);
    };
    const stale = visitorCookie(await signIn("stale@gmail.com"))!;
    const recent = visitorCookie(await signIn("recent@gmail.com"))!;
    _resetDemoDbForTests(); // close both, as after a quiet month
    age(stale, 31);
    age(recent, 29);
    fs.writeFileSync(path.join(dir, `${stale}.db-wal`), ""); // its journal goes too
    age(stale, 31);
    const open = visitorCookie(await signIn("open@gmail.com"))!;
    age(open, 31); // old on disk, but in use right now

    expect(visitorCookie(await signIn("next@gmail.com"))).not.toBeNull(); // measures, and sweeps
    expect(filesOf(stale)).toEqual([]);
    expect(filesOf(recent)).not.toEqual([]);
    expect(filesOf(open)).not.toEqual([]);
  });

  it("counts a visit as use, so a visitor who comes back keeps their uploads", async () => {
    const { _resetDemoDbForTests } = await import("@/lib/demo-db");
    const res = await signIn("visitor@gmail.com");
    const visitor = visitorCookie(res)!;
    expect((await upload(tokenFrom(res))).status).toBe(200);
    _resetDemoDbForTests();
    const file = path.join(path.dirname(process.env.GNOMON_DB_PATH!), "demo-visitors", `${visitor}.db`);
    const old = new Date(Date.now() - 29 * 24 * 60 * 60 * 1000);
    fs.utimesSync(file, old, old);
    expect(await emailsSeenBy(visitor)).toContain("visitor@gmail.com");
    expect(Date.now() - fs.statSync(file).mtimeMs).toBeLessThan(60_000);
  });

  it("warns once a day, not on every request, when it can't mark a database as used", async () => {
    const visitor = visitorCookie(await signIn("visitor@gmail.com"))!;
    const { _resetDemoDbForTests } = await import("@/lib/demo-db");
    _resetDemoDbForTests();
    const utimes = vi.spyOn(fs, "utimesSync").mockImplementation(() => {
      throw new Error("EROFS: read-only file system");
    });
    const warn = vi.spyOn(console, "warn").mockImplementation(() => {});
    try {
      for (let i = 0; i < 3; i++) await emailsSeenBy(visitor);
      expect(warn.mock.calls.filter(([msg]) => String(msg).includes("could not mark")).length).toBe(1);
    } finally {
      utimes.mockRestore();
      warn.mockRestore();
    }
  });

  it("opens no database for an upload whose visitor file is gone or whose id is malformed, never demo.db", async () => {
    const { openVisitorDb, _resetDemoDbForTests } = await import("@/lib/demo-db");
    const visitor = visitorCookie(await signIn("visitor@gmail.com"))!;
    _resetDemoDbForTests();
    fs.rmSync(path.join(path.dirname(process.env.GNOMON_DB_PATH!), "demo-visitors", `${visitor}.db`));
    expect(openVisitorDb(visitor)).toBeNull();
    expect(openVisitorDb("../demo")).toBeNull();
  });

  it("fills up once a non-zero budget is crossed, and falls back to the default for a value it can't read", async () => {
    process.env.DEMO_MAX_VISITOR_MB = "0.01"; // 10 KB: less than one visitor's database
    try {
      expect(visitorCookie(await signIn("first@gmail.com"))).not.toBeNull();
      const { _resetDemoDbForTests } = await import("@/lib/demo-db");
      _resetDemoDbForTests(); // drop the cached total
      expect(visitorCookie(await signIn("second@gmail.com"))).toBeNull();
      process.env.DEMO_MAX_VISITOR_MB = "lots";
      _resetDemoDbForTests();
      expect(visitorCookie(await signIn("third@gmail.com"))).not.toBeNull();
    } finally {
      delete process.env.DEMO_MAX_VISITOR_MB;
    }
  });

  it("lets new visitors in again once the minute has passed", async () => {
    const { admitNewVisitor } = await import("@/lib/demo-db");
    const t0 = 1_000_000;
    for (let i = 0; i < 30; i++) expect(admitNewVisitor("bucket", t0 + i)).toBeNull();
    expect(admitNewVisitor("bucket", t0 + 59_000)).toBe("demo-busy");
    expect(admitNewVisitor("bucket", t0 + 60_030)).toBeNull();
  });

  it("shows the refusals on the sign-in form in plain words", async () => {
    const { cliAuthErrorMessage } = await import("@/lib/session");
    expect(cliAuthErrorMessage("demo-busy")).toMatch(/try again in a minute/);
    expect(cliAuthErrorMessage("demo-full")).toMatch(/demo is full/);
  });

  it("refuses an upload token without a visitor", async () => {
    const { issueTokens } = await import("@/lib/auth");
    const [token] = await issueTokens({ id: 1, email: "ada@example.com", name: "Ada" }, 1);
    const res = await upload(token);
    expect(res.status).toBe(403);
    expect(await emailsSeenBy()).toHaveLength(5);
  });

  it("refuses the headless sign-in, which has no browser to keep the visitor", async () => {
    const { POST: cliAuth } = await import("@/app/api/cli-auth/route");
    const res = await cliAuth(
      new Request("http://demo.example.com/api/cli-auth", {
        method: "POST",
        headers: { "content-type": "application/x-www-form-urlencoded", accept: "application/json" },
        body: new URLSearchParams({ team_token: process.env.TEAM_TOKEN!, name: "V", email: "v@gmail.com", count: "1" }).toString(),
      })
    );
    expect(res.status).toBe(409);
    const body = await res.json();
    expect(body.tokens).toBeUndefined();
    expect(body.error).toContain("browser");
  });

  it("still refuses a wrong team token", async () => {
    const { POST: cliAuth } = await import("@/app/api/cli-auth/route");
    const res = await cliAuth(
      new Request("http://demo.example.com/api/cli-auth", {
        method: "POST",
        headers: { "content-type": "application/x-www-form-urlencoded" },
        body: new URLSearchParams({ team_token: "wrong", name: "V", email: "v@gmail.com", redirect_uri: CB, count: "1" }).toString(),
      })
    );
    expect(res.status).toBe(303);
    expect(res.headers.get("location")).toContain("error=token");
    expect(visitorCookie(res)).toBeNull();
  });

  it("fills the token in on /cli-auth and says, before authorizing, that the upload stays in this browser", async () => {
    const { default: CliAuthPage } = await import("@/app/cli-auth/page");
    const html = renderToStaticMarkup(await CliAuthPage({ searchParams: Promise.resolve({ redirect_uri: CB }) }));
    expect(html).toContain("<form");
    expect(html).toContain(`value="${process.env.TEAM_TOKEN}"`);
    expect(html).toContain("only visible in this browser");
    expect(html.indexOf("only visible in this browser")).toBeLessThan(html.indexOf('type="submit"'));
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

  it("says in the banner that uploads stay in the visitor's browser", async () => {
    const html = renderToStaticMarkup(await DashboardLayout({ children: "page" }));
    expect(html).toContain("only visible to you, in this browser");
  });

  it("sends the uploader on to their profile, with no key to ask for", async () => {
    const { default: UploadedPage } = await import("@/app/uploaded/page");
    const html = renderToStaticMarkup(await UploadedPage({ searchParams: Promise.resolve({ next: "/p/6/2026-12" }) }));
    expect(html).toContain("Open your profile");
    expect(html).toContain("Only you see it, in this browser.");
    expect(html).not.toContain("dashboard key");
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
    expect(html).not.toContain("only visible in this browser");
  });

  it("stores an upload whose token carries a visitor in the team's database", async () => {
    const { issueTokens } = await import("@/lib/auth");
    const { getDb, upsertPerson, latestUploads } = await import("@/lib/db");
    const { POST: ingest } = await import("@/app/api/gnomon/ingest/route");
    const { makeSummary } = await import("./fixtures/summary");
    const { postJson } = await import("./helpers/request");
    const person = upsertPerson(getDb(), "real@company.com", "Real Person");
    const [token] = await issueTokens(person, 1, crypto.randomUUID());
    const res = await ingest(postJson("http://dash.example.com/api/gnomon/ingest", makeSummary(), token));
    expect(res.status).toBe(200);
    expect(latestUploads(getDb()).map((u) => u.email)).toEqual(["real@company.com"]);
    expect(fs.existsSync(path.join(path.dirname(process.env.GNOMON_DB_PATH!), "demo-visitors"))).toBe(false);
  });

  it("reads the team's database whatever visitor cookie a page sends", async () => {
    const { requestDb } = await import("@/lib/viewer");
    const { getDb } = await import("@/lib/db");
    cookieJar.gnomon_demo_visitor = crypto.randomUUID();
    try {
      expect(await requestDb()).toBe(getDb());
    } finally {
      delete cookieJar.gnomon_demo_visitor;
    }
  });

  it("sets no visitor cookie and ignores one sent", async () => {
    const { POST: cliAuth } = await import("@/app/api/cli-auth/route");
    const res = await cliAuth(
      new Request("http://demo.example.com/api/cli-auth", {
        method: "POST",
        headers: { "content-type": "application/x-www-form-urlencoded", cookie: "gnomon_demo_visitor=11111111-1111-4111-8111-111111111111" },
        body: new URLSearchParams({ team_token: process.env.TEAM_TOKEN!, name: "V", email: "v@gmail.com", redirect_uri: "http://127.0.0.1:8799/cb", count: "1" }).toString(),
      })
    );
    expect(res.status).toBe(302);
    expect(res.headers.getSetCookie().some((c) => c.startsWith("gnomon_demo_visitor="))).toBe(false);
    const { verifyToken } = await import("@/lib/auth");
    const token = JSON.parse(new URL(res.headers.get("location")!).searchParams.get("tokens")!)[0];
    expect((await verifyToken(token))?.visitor).toBeUndefined();
  });
});
