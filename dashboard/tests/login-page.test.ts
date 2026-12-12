import { describe, it, expect, beforeEach, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import LoginPage from "@/app/login/page";
import { useTempDbEnv, TEST_TEAM_TOKEN } from "./helpers/env";

// Hoisted above the imports by vitest. The upload hint prints the command for
// this server, as the browser reached it.
vi.mock("next/headers", () => ({ headers: async () => new Headers({ host: "gnomon.example.com" }) }));

const render = async (params: { next?: string; error?: string } = {}) =>
  renderToStaticMarkup(await LoginPage({ searchParams: Promise.resolve(params) }));

describe("/login page", () => {
  beforeEach(() => useTempDbEnv());

  it("asks for the dashboard key", async () => {
    const html = await render();
    expect(html).toContain('name="dashboard_key"');
    expect(html).toContain("Dashboard key");
    expect(html).not.toContain('name="team_token"');
  });

  it.each([
    ["unset", () => delete process.env.DASHBOARD_KEY],
    ["empty", () => (process.env.DASHBOARD_KEY = "")],
    ["equal to TEAM_TOKEN", () => (process.env.DASHBOARD_KEY = TEST_TEAM_TOKEN)],
  ])("shows a fixed not-configured message and no form while DASHBOARD_KEY is %s", async (_label, unconfigure) => {
    unconfigure();
    const html = await render({ error: "invalid" });
    expect(html).toContain("DASHBOARD_KEY");
    expect(html).toContain("not configured");
    expect(html).not.toContain("<form");
    expect(html).not.toContain("Invalid dashboard key");
  });
});

describe("/login upload hint, without OIDC", () => {
  beforeEach(() => useTempDbEnv());

  it("tells a teammate how to upload, and to ask the manager for the team token", async () => {
    const html = await render();
    expect(html).toContain("Upload your metrics");
    expect(html).toContain("gnomon-cli");
    expect(html).toContain("--dashboard-url=");
    expect(html).toContain("http://gnomon.example.com");
    expect(html).toContain("the team token your manager gave you");
    expect(html).toContain("enter your name and email");
    expect(html).toContain("profile.html");
    // The page is public: never the token itself.
    expect(html).not.toContain(TEST_TEAM_TOKEN);
  });

  it("offers no upload hint when the server has no team token, since every upload would be refused", async () => {
    delete process.env.TEAM_TOKEN;
    const html = await render();
    expect(html).not.toContain("Upload your metrics");
    expect(html).not.toContain("uvx gnomon-cli");
  });

  it("still shows how to upload while the dashboard itself is closed", async () => {
    delete process.env.DASHBOARD_KEY;
    const html = await render();
    expect(html).toContain("Dashboard closed");
    expect(html).toContain("Upload your metrics");
  });
});
