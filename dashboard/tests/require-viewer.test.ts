import { describe, it, expect, beforeEach, afterEach, vi } from "vitest";

// requireViewer reads the request's cookies and ends the request through
// next/navigation; both are stubbed so the gate itself runs.
const jar = new Map<string, string>();
vi.mock("next/headers", () => ({
  cookies: async () => ({ get: (name: string) => (jar.has(name) ? { value: jar.get(name) } : undefined) }),
}));
vi.mock("next/navigation", () => ({
  redirect: (to: string) => {
    throw new Error(`redirect:${to}`);
  },
  notFound: () => {
    throw new Error("notFound");
  },
}));

const { requireViewer } = await import("@/lib/viewer");
const { SESSION_COOKIE, issueMemberSession, issueViewerSession } = await import("@/lib/session");
const { useTempDbEnv } = await import("./helpers/env");

const OIDC = {
  OIDC_ISSUER: "https://idp.example.com",
  OIDC_CLIENT_ID: "client-1",
  OIDC_CLIENT_SECRET: "secret-1",
  OIDC_ALLOWED_DOMAINS: "example.com",
  PUBLIC_URL: "https://gnomon.example.com",
};

describe("requireViewer", () => {
  beforeEach(() => {
    useTempDbEnv();
    Object.assign(process.env, OIDC);
    jar.clear();
  });
  afterEach(() => {
    for (const k of Object.keys(OIDC)) delete process.env[k];
  });

  it("sends a stranger to /login", async () => {
    await expect(requireViewer()).rejects.toThrow("redirect:/login");
  });

  it("admits the manager by default", async () => {
    jar.set(SESSION_COOKIE, await issueViewerSession());
    expect(await requireViewer()).toEqual({ kind: "manager" });
  });

  it("does not admit a member unless the page opts in", async () => {
    jar.set(SESSION_COOKIE, await issueMemberSession("grace@example.com"));
    await expect(requireViewer()).rejects.toThrow("notFound");
    expect(await requireViewer({ members: true })).toEqual({
      kind: "member",
      email: "grace@example.com",
      person: null,
    });
  });
});

describe("requireViewer in demo mode", () => {
  beforeEach(() => {
    useTempDbEnv();
    Object.assign(process.env, OIDC);
    process.env.DEMO_MODE = "1";
    jar.clear();
  });
  afterEach(() => {
    for (const k of [...Object.keys(OIDC), "DEMO_MODE"]) delete process.env[k];
  });

  it("still sends a stranger to /login", async () => {
    await expect(requireViewer()).rejects.toThrow("redirect:/login");
  });

  it("gives a provider sign-in the team view, on manager-only pages too", async () => {
    jar.set(SESSION_COOKIE, await issueMemberSession("visitor@example.com"));
    expect(await requireViewer()).toEqual({ kind: "manager" });
    const { headerLinks, resolveViewer } = await import("@/lib/viewer");
    const { getDb } = await import("@/lib/db");
    expect(resolveViewer(getDb(), { kind: "member", email: "visitor@example.com" })).toEqual({ kind: "manager" });
    expect(headerLinks(getDb(), { kind: "member", email: "visitor@example.com" }, "https://demo.example.com").upload?.signIn.token).toBe("in-command");
  });
});
