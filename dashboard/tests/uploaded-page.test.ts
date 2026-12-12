import { describe, it, expect, beforeEach, afterEach } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import UploadedPage from "@/app/uploaded/page";
import { config } from "@/proxy";
import { useTempDbEnv } from "./helpers/env";

const render = async (params: { next?: string } = {}) =>
  renderToStaticMarkup(await UploadedPage({ searchParams: Promise.resolve(params) }));

describe("/uploaded page", () => {
  beforeEach(() => useTempDbEnv());

  it("confirms the upload without asking for any key", async () => {
    const html = await render({ next: "/p/3/2026-06" });
    expect(html).toContain("Profile uploaded");
    expect(html).not.toContain("<form");
    expect(html).not.toContain('name="dashboard_key"');
  });

  it("links on to the profile for whoever holds the dashboard key", async () => {
    const html = await render({ next: "/p/3/2026-06" });
    expect(html).toContain('href="/p/3/2026-06"');
  });

  it.each(["https://evil.example", "//evil.example", "/\\evil.example"])(
    "never links off the site for next=%s",
    async (next) => {
      const html = await render({ next });
      expect(html).toContain('href="/"');
      expect(html).not.toContain("evil.example");
    }
  );
});

const OIDC_VARS = ["OIDC_ISSUER", "OIDC_CLIENT_ID", "OIDC_CLIENT_SECRET", "OIDC_ALLOWED_DOMAINS", "PUBLIC_URL", "OIDC_PROVIDER_NAME"];

describe("/uploaded page, who the profile link is for", () => {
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

  it("without OIDC, sends the uploader to the team dashboard behind the key", async () => {
    const html = await render({ next: "/p/3/2026-06" });
    expect(html).toContain("Open the team dashboard");
    expect(html).toContain("Needs the dashboard key.");
  });

  it("with OIDC, sends the uploader to their own profile through the provider sign-in", async () => {
    Object.assign(process.env, {
      OIDC_ISSUER: "https://idp.example.com",
      OIDC_CLIENT_ID: "client-1",
      OIDC_CLIENT_SECRET: "secret-1",
      OIDC_ALLOWED_DOMAINS: "example.com",
      PUBLIC_URL: "https://gnomon.example.com",
      OIDC_PROVIDER_NAME: "Google",
    });
    const html = await render({ next: "/p/3/2026-06" });
    expect(html).toContain('href="/p/3/2026-06"');
    expect(html).toContain("Open your profile");
    expect(html).toContain("Sign in with Google to see it.");
    expect(html).not.toContain("dashboard key");
    expect(html).not.toContain("Open the team dashboard");
  });
});

describe("proxy matcher", () => {
  const gated = (path: string) => new RegExp(`^${config.matcher[0]}$`).test(path);

  it("leaves /uploaded public, so an uploader without the dashboard key can open it", () => {
    expect(gated("/uploaded")).toBe(false);
  });

  it("still gates the profile pages and look-alike paths", () => {
    expect(gated("/p/3/2026-06")).toBe(true);
    expect(gated("/uploadedx")).toBe(true);
  });
});
