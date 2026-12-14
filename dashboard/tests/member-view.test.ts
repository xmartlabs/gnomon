import { describe, it, expect, beforeEach, afterEach, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { createElement } from "react";
import { getDb, upsertPerson } from "@/lib/db";
import { canSeeProfile, headerLinks, memberHome, resolveViewer, uploadSignIn } from "@/lib/viewer";
import { AppHeader } from "@/components/AppHeader";
import { UploadSteps } from "@/components/UploadSteps";
import { UploadMetricsDialog } from "@/components/UploadMetrics";
import { CopyFailure } from "@/components/CopyWithToken";
import { CopyCommand } from "@/components/CopyCommand";
import { POST as teamToken } from "@/app/api/team-token/route";
import LoginPage from "@/app/login/page";
import { issueMemberSession, issueViewerSession, SESSION_COOKIE } from "@/lib/session";
import { useTempDbEnv, putUpload, TEST_TEAM_TOKEN } from "./helpers/env";

// Hoisted above the imports by vitest. /login prints the upload command for
// this server, as the browser reached it.
vi.mock("next/headers", () => ({ headers: async () => new Headers({ host: "gnomon.example.com" }) }));

const OIDC_VARS = ["OIDC_ISSUER", "OIDC_CLIENT_ID", "OIDC_CLIENT_SECRET", "OIDC_ALLOWED_DOMAINS", "PUBLIC_URL", "OIDC_PROVIDER_NAME", "OIDC_MANAGER_EMAILS"];

function oidcOn() {
  Object.assign(process.env, {
    OIDC_ISSUER: "https://idp.example.com",
    OIDC_CLIENT_ID: "client-1",
    OIDC_CLIENT_SECRET: "secret-1",
    OIDC_ALLOWED_DOMAINS: "example.com",
    PUBLIC_URL: "https://gnomon.example.com",
    OIDC_PROVIDER_NAME: "Google",
  });
}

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

describe("resolveViewer", () => {
  it("the manager is the manager", () => {
    expect(resolveViewer(getDb(), { kind: "manager" })).toEqual({ kind: "manager" });
  });

  it("finds a member's person by email", () => {
    const grace = upsertPerson(getDb(), "Grace@Example.com", "Grace");
    expect(resolveViewer(getDb(), { kind: "member", email: "grace@example.com" })).toEqual({
      kind: "member",
      email: "grace@example.com",
      person: grace,
    });
  });

  it("a member who never uploaded has no person, and signing in creates none", () => {
    const viewer = resolveViewer(getDb(), { kind: "member", email: "new@example.com" });
    expect(viewer).toEqual({ kind: "member", email: "new@example.com", person: null });
    expect(getDb().prepare("SELECT COUNT(*) AS n FROM people").get()).toEqual({ n: 0 });
  });
});

describe("memberHome", () => {
  it("is the member's latest month", () => {
    const db = getDb();
    const grace = upsertPerson(db, "grace@example.com", "Grace");
    putUpload(db, grace.id, "2026-04", {});
    putUpload(db, grace.id, "2026-06", {});
    putUpload(db, grace.id, "2026-05", {});
    expect(memberHome(db, grace.id)).toBe(`/p/${grace.id}/2026-06`);
  });

  it("is the month the member picked, when they uploaded it", () => {
    const db = getDb();
    const grace = upsertPerson(db, "grace@example.com", "Grace");
    putUpload(db, grace.id, "2026-04", {});
    putUpload(db, grace.id, "2026-06", {});
    expect(memberHome(db, grace.id, "2026-04")).toBe(`/p/${grace.id}/2026-04`);
    expect(memberHome(db, grace.id, "2026-05")).toBe(`/p/${grace.id}/2026-06`);
  });

  it("is nothing before the first upload", () => {
    const grace = upsertPerson(getDb(), "grace@example.com", "Grace");
    expect(memberHome(getDb(), grace.id)).toBeNull();
  });
});

describe("canSeeProfile", () => {
  const grace = { id: 1, email: "grace@example.com", name: "Grace" };

  it("the manager sees everyone", () => {
    expect(canSeeProfile({ kind: "manager" }, 1)).toBe(true);
    expect(canSeeProfile({ kind: "manager" }, 2)).toBe(true);
  });

  it("a member sees only their own profile", () => {
    const member = { kind: "member" as const, email: grace.email, person: grace };
    expect(canSeeProfile(member, 1)).toBe(true);
    expect(canSeeProfile(member, 2)).toBe(false);
  });

  it("a member without uploads sees no profile", () => {
    expect(canSeeProfile({ kind: "member", email: "new@example.com", person: null }, 1)).toBe(false);
  });
});

describe("uploadSignIn", () => {
  const member = { kind: "member" as const, email: "grace@example.com", person: null };

  it("OIDC off: the manager's copied command carries the team token", () => {
    expect(uploadSignIn({ kind: "manager" })).toEqual({ provider: null, token: "in-command" });
  });

  it("OIDC on with TEAM_TOKEN: the manager signs in with the provider, the command still carries the token", () => {
    oidcOn();
    expect(uploadSignIn({ kind: "manager" })).toEqual({ provider: "Google", token: "in-command" });
  });

  it("COPY_COMMAND_WITH_TOKEN=0: the manager copies the bare command and reveals the token apart, as before", () => {
    process.env.COPY_COMMAND_WITH_TOKEN = "0";
    try {
      expect(uploadSignIn({ kind: "manager" })).toEqual({ provider: null, token: "reveal" });
      oidcOn();
      expect(uploadSignIn({ kind: "manager" })).toEqual({ provider: "Google", token: "reveal" });
      expect(uploadSignIn(member)).toEqual({ provider: "Google", token: "ask-manager" });
    } finally {
      delete process.env.COPY_COMMAND_WITH_TOKEN;
    }
  });

  it("any other COPY_COMMAND_WITH_TOKEN keeps the token in the command", () => {
    for (const value of ["1", "", "yes"]) {
      process.env.COPY_COMMAND_WITH_TOKEN = value;
      expect(uploadSignIn({ kind: "manager" }).token).toBe("in-command");
    }
    delete process.env.COPY_COMMAND_WITH_TOKEN;
  });

  it("OIDC on with TEAM_TOKEN: a member is told to ask the manager, never shown it", () => {
    oidcOn();
    expect(uploadSignIn(member)).toEqual({ provider: "Google", token: "ask-manager" });
  });

  it("OIDC on without TEAM_TOKEN: nobody hears of a token", () => {
    oidcOn();
    delete process.env.TEAM_TOKEN;
    expect(uploadSignIn({ kind: "manager" })).toEqual({ provider: "Google", token: "none" });
    expect(uploadSignIn(member)).toEqual({ provider: "Google", token: "none" });
  });
});

describe("UploadSteps", () => {
  const render = (signIn: Parameters<typeof UploadSteps>[0]["signIn"]) =>
    renderToStaticMarkup(UploadSteps({ command: "uvx gnomon-cli", signIn }));

  it("opens with the same run step as the header's upload dialog, uv note included", () => {
    const signIn = { provider: "Google", token: "none" } as const;
    const page = render(signIn);
    const dialog = renderToStaticMarkup(UploadMetricsDialog({ command: "uvx gnomon-cli", signIn }));
    for (const html of [page, dialog]) {
      expect(html).toContain("Run this in a terminal");
      expect(html).toContain("docs.astral.sh/uv");
    }
  });

  it("keeps the team token step with OIDC off", () => {
    const html = render({ provider: null, token: "reveal" });
    expect(html).toContain("Sign in with the team token");
    expect(html).toContain("Reveal");
  });

  it("with OIDC off, says the tab also asks for name and email, as /cli-auth does", () => {
    for (const token of ["reveal", "ask-manager"] as const) {
      expect(render({ provider: null, token })).toContain("enter your name and email");
    }
    expect(render({ provider: "Google", token: "ask-manager" })).not.toContain("name and email");
  });

  it("names the provider and offers the reveal to the manager", () => {
    const html = render({ provider: "Google", token: "reveal" });
    expect(html).toContain("Sign in with Google");
    expect(html).toContain("Reveal");
  });

  it("sends a member to the manager for the token, with no reveal", () => {
    const html = render({ provider: "Google", token: "ask-manager" });
    expect(html).toContain("Sign in with Google");
    expect(html).toContain("your manager");
    expect(html).not.toContain("Reveal");
  });

  it("gives the manager one Copy that carries the token, in both places, masked on the page", () => {
    const signIn = { provider: null, token: "in-command" } as const;
    const page = render(signIn);
    const dialog = renderToStaticMarkup(UploadMetricsDialog({ command: "uvx gnomon-cli", signIn }));
    for (const html of [page, dialog]) {
      expect(html).toContain('aria-label="Copy command with the team token"');
      expect(html).not.toContain('aria-label="Copy command"');
      expect(html).toContain("--team-token=");
      expect(html).toContain("••••••••");
      expect(html).toContain("Run this in a terminal, or share it with your team");
      expect(html).toContain("The copied command includes the team token. Share it only with your team.");
      expect(html).toContain("Enter your name and email");
      expect(html).toContain("The command opens a browser tab with the team token filled in.");
      // The copied command already carries the token, so no second place shows it.
      expect(html).not.toContain("Reveal");
      expect(html).not.toContain("on its own");
      expect(html).not.toContain(TEST_TEAM_TOKEN);
    }
  });

  it("keeps the copy button as wide as its longest label, so the command never rewraps on click", () => {
    const html = renderToStaticMarkup(createElement(CopyCommand, { command: "uvx gnomon-cli --dashboard-url=https://example.com" }));
    const sizers = [...html.matchAll(/<span class="gn-copy-sizer" aria-hidden="true">([^<]+)<\/span>/g)].map((m) => m[1]);
    // Every label the button can show takes room, hidden, from the start.
    expect(sizers).toEqual(["Copy", "Copied", "Press Ctrl+C"]);
    expect(html).toContain('<span class="gn-copy-label" aria-live="polite">Copy</span>');
  });

  it("reserves no room for \"Press Ctrl+C\" when the copy fetches its text, since that copy never falls back to it", () => {
    const html = renderToStaticMarkup(
      createElement(CopyCommand, { command: "uvx gnomon-cli", copyText: () => Promise.resolve("uvx gnomon-cli --team-token=t") })
    );
    const sizers = [...html.matchAll(/<span class="gn-copy-sizer" aria-hidden="true">([^<]+)<\/span>/g)].map((m) => m[1]);
    expect(sizers).toEqual(["Copy", "Copied"]);
  });

  it("offers the token on its own only when the browser blocked the copy", () => {
    // The guide no longer shows the token apart, so a blocked clipboard (plain
    // HTTP has none) would leave the manager without it but for this Reveal.
    const blocked = renderToStaticMarkup(CopyFailure({ failure: { kind: "clipboard" } }));
    expect(blocked).toContain('role="alert"');
    expect(blocked).toContain("Select the command and add the team token, revealed below, after --team-token=.");
    // No colon after the flag: it would read as part of the token.
    expect(blocked).not.toContain("--team-token=:");
    expect(blocked).toContain("Reveal");
    expect(blocked).not.toContain(TEST_TEAM_TOKEN);
    // A failure to get the token (an expired session) says why; Reveal would only fail the same way.
    const expired = renderToStaticMarkup(CopyFailure({ failure: { kind: "token", message: "Your session expired. Sign in again." } }));
    expect(expired).toContain("Your session expired. Sign in again.");
    expect(expired).not.toContain("Reveal");
  });

  it("with the provider, the manager's sign-in step names it and keeps the token prefilled", () => {
    const html = render({ provider: "Google", token: "in-command" });
    expect(html).toContain("Sign in with Google");
    expect(html).toContain("The command opens a browser tab with the team token filled in. Sign in with Google there.");
    expect(html).not.toContain("Reveal");
  });

  it("gives the manager with COPY_COMMAND_WITH_TOKEN=0, a member and a tokenless server only the bare command", () => {
    for (const signIn of [
      { provider: null, token: "reveal" },
      { provider: "Google", token: "ask-manager" },
      { provider: "Google", token: "none" },
    ] as const) {
      const html = render(signIn);
      expect(html).toContain('aria-label="Copy command"');
      expect(html).not.toContain("--team-token");
      expect(html).not.toContain("share it with your team");
    }
  });

  it("never mentions a token when there is none", () => {
    const html = render({ provider: "Google", token: "none" });
    expect(html).toContain("Sign in with Google");
    expect(html.toLowerCase()).not.toContain("token");
  });
});

describe("POST /api/team-token", () => {
  const ask = (session: string) =>
    teamToken(
      new Request("http://test/api/team-token", {
        method: "POST",
        headers: { cookie: `${SESSION_COOKIE}=${session}`, "sec-fetch-site": "same-origin" },
      })
    );

  it("still reveals the token to the manager", async () => {
    oidcOn();
    const res = await ask(await issueViewerSession());
    expect(res.status).toBe(200);
    expect(await res.json()).toEqual({ token: TEST_TEAM_TOKEN });
  });

  it("reveals the token to a manager signed in with the provider", async () => {
    oidcOn();
    process.env.OIDC_MANAGER_EMAILS = "grace@example.com";
    const res = await ask(await issueMemberSession("grace@example.com"));
    expect(res.status).toBe(200);
    expect(await res.json()).toEqual({ token: TEST_TEAM_TOKEN });
  });

  it("refuses a member", async () => {
    oidcOn();
    const res = await ask(await issueMemberSession("grace@example.com"));
    expect(res.status).toBe(401);
  });

  it("is not found when there is no TEAM_TOKEN", async () => {
    oidcOn();
    delete process.env.TEAM_TOKEN;
    const res = await ask(await issueViewerSession());
    expect(res.status).toBe(404);
  });
});

describe("/login page", () => {
  const render = async (params: { next?: string; error?: string } = {}) =>
    renderToStaticMarkup(await LoginPage({ searchParams: Promise.resolve(params) }));

  it("offers the provider next to the dashboard key with OIDC on", async () => {
    oidcOn();
    const html = await render({ next: "/p/1/2026-06" });
    expect(html).toContain('href="/api/oidc/login?next=%2Fp%2F1%2F2026-06"');
    expect(html).toContain("Sign in with Google");
    expect(html).toContain('name="dashboard_key"');
  });

  it("offers only the provider when OIDC is on and DASHBOARD_KEY is unset", async () => {
    oidcOn();
    delete process.env.DASHBOARD_KEY;
    const html = await render();
    expect(html).toContain("Sign in with Google");
    expect(html).not.toContain("<form");
    expect(html).not.toContain("Dashboard closed");
  });

  it("shows OIDC errors as fixed messages", async () => {
    oidcOn();
    expect(await render({ error: "domain" })).toContain("That account&#x27;s email domain is not allowed here.");
  });

  it("has no provider button with OIDC off", async () => {
    const html = await render();
    expect(html).not.toContain("/api/oidc/login");
  });

  it("leaves the upload hint out: teammates sign in and find it in the header", async () => {
    oidcOn();
    const html = await render();
    expect(html).toContain("/api/oidc/login");
    expect(html).not.toContain("Upload your metrics");
  });

  it("has no provider button with OIDC misconfigured", async () => {
    oidcOn();
    delete process.env.PUBLIC_URL;
    const html = await render();
    expect(html).not.toContain("/api/oidc/login");
    expect(html).toContain('name="dashboard_key"');
  });
});

describe("header links", () => {
  const ORIGIN = "https://gnomon.example.com";
  const COMMAND = "uvx gnomon-cli --dashboard-url=https://gnomon.example.com";

  it("leads someone signed in with the provider to their own latest month", () => {
    const db = getDb();
    const grace = upsertPerson(db, "grace@example.com", "Grace");
    putUpload(db, grace.id, "2026-05", {});
    putUpload(db, grace.id, "2026-06", {});
    expect(headerLinks(db, { kind: "member", email: "grace@example.com" }, ORIGIN)).toEqual({
      myMetrics: `/p/${grace.id}/2026-06`,
      upload: { command: COMMAND, signIn: { provider: null, token: "ask-manager" } },
    });
  });

  it("leads a manager signed in by email to their own metrics too", () => {
    const db = getDb();
    const grace = upsertPerson(db, "grace@example.com", "Grace");
    putUpload(db, grace.id, "2026-06", {});
    expect(headerLinks(db, { kind: "manager", email: "grace@example.com" }, ORIGIN).myMetrics).toBe(`/p/${grace.id}/2026-06`);
  });

  it("has no own metrics for the dashboard key, or before the first upload", () => {
    const db = getDb();
    upsertPerson(db, "new@example.com", "New");
    expect(headerLinks(db, { kind: "manager" }, ORIGIN)).toEqual({
      myMetrics: null,
      upload: { command: COMMAND, signIn: { provider: null, token: "in-command" } },
    });
    expect(headerLinks(db, { kind: "member", email: "new@example.com" }, ORIGIN).myMetrics).toBeNull();
  });

  it("offers nothing without a session", () => {
    expect(headerLinks(getDb(), null, ORIGIN)).toEqual({ myMetrics: null, upload: null });
  });

  it("gives the upload step the token only the way the viewer may have it", () => {
    oidcOn();
    process.env.OIDC_MANAGER_EMAILS = "ada@example.com";
    const db = getDb();
    expect(headerLinks(db, { kind: "manager", email: "ada@example.com" }, ORIGIN).upload?.signIn).toEqual({ provider: "Google", token: "in-command" });
    expect(headerLinks(db, { kind: "member", email: "grace@example.com" }, ORIGIN).upload?.signIn).toEqual({ provider: "Google", token: "ask-manager" });
    delete process.env.TEAM_TOKEN;
    expect(headerLinks(db, { kind: "manager", email: "ada@example.com" }, ORIGIN).upload?.signIn).toEqual({ provider: "Google", token: "none" });
  });

  it("renders the link and the upload button only when they apply", () => {
    const upload = { command: COMMAND, signIn: { provider: null, token: "none" } } as const;
    const html = renderToStaticMarkup(AppHeader({ months: [], myMetrics: "/p/1/2026-06", upload }));
    expect(html).toContain('href="/p/1/2026-06"');
    expect(html).toContain("My metrics");
    expect(html).toContain("Upload metrics");
    const bare = renderToStaticMarkup(AppHeader({ months: [], myMetrics: null, upload: null }));
    expect(bare).not.toContain("Sign out");
    expect(bare).not.toContain("My metrics");
    expect(bare).not.toContain("Upload metrics");
    expect(bare).not.toContain("<dialog");
  });

  it("offers to sign out to anyone signed in, as a POST to /api/logout", () => {
    const html = renderToStaticMarkup(AppHeader({ months: [], signedIn: true }));
    expect(html).toContain('action="/api/logout"');
    expect(html).toContain('method="POST"');
    expect(html).toContain("Sign out");
  });

  it("renders the button and the dialog it opens together, the dialog outside the dark band", () => {
    const upload = { command: COMMAND, signIn: { provider: null, token: "none" } } as const;
    const html = renderToStaticMarkup(AppHeader({ months: [], upload }));
    const button = html.match(/aria-controls="([^"]+)"/)?.[1];
    expect(button).toBeTruthy();
    expect(html).toContain('aria-haspopup="dialog"');
    expect(html).toContain(`<dialog id="${button}"`);
    // Inside the header the dialog would inherit the band's dark tokens in the light theme.
    expect(html.indexOf("<dialog")).toBeGreaterThan(html.indexOf("</header>"));
  });
});

describe("UploadMetricsDialog", () => {
  const COMMAND = "uvx gnomon-cli --dashboard-url=https://gnomon.example.com";
  const render = (signIn: Parameters<typeof UploadMetricsDialog>[0]["signIn"]) =>
    renderToStaticMarkup(UploadMetricsDialog({ command: COMMAND, signIn }));

  it("shows the command for this server", () => {
    const html = render({ provider: "Google", token: "none" });
    expect(html).toContain("Upload your metrics");
    expect(html).toContain("--dashboard-url=");
    expect(html).toContain("https://gnomon.example.com");
  });

  it("offers the manager the team token behind a reveal, never in the page", () => {
    const html = render({ provider: "Google", token: "reveal" });
    expect(html).toContain("Sign in with Google");
    expect(html).toContain("Reveal team token");
    expect(html).not.toContain(TEST_TEAM_TOKEN);
  });

  it("tells a member to ask the manager for the token", () => {
    const html = render({ provider: "Google", token: "ask-manager" });
    expect(html).toContain("your manager gave you");
    expect(html).not.toContain("Reveal team token");
  });

  it("says nothing about a token when the server has none", () => {
    const withProvider = render({ provider: "Google", token: "none" });
    expect(withProvider).toContain("Sign in with Google there");
    expect(withProvider).not.toMatch(/team token/i);
    // OIDC off with no TEAM_TOKEN: the server refuses every upload, so say that.
    const plain = render({ provider: null, token: "none" });
    expect(plain).toContain("refuses uploads");
    expect(plain).toContain("TEAM_TOKEN");
  });
});
