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
