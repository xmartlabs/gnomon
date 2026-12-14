import { describe, it, expect, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import CliAuthPage from "@/app/cli-auth/page";

vi.mock("next/headers", () => ({ headers: async () => new Headers({ host: "gnomon.example.com" }) }));

const CB = "http://127.0.0.1:8799/callback";

const render = async (params: Record<string, string>) =>
  renderToStaticMarkup(await CliAuthPage({ searchParams: Promise.resolve(params) }));

/** The opening tag of the input named `name`. */
const inputTag = (html: string, name: string) =>
  html.match(new RegExp(`<input[^>]*name="${name}"[^>]*>`))?.[0] ?? "";

describe("/cli-auth page", () => {
  it("prefills the team token from ?team_token=", async () => {
    const html = await render({ redirect_uri: CB, team_token: "sekret-team" });
    expect(inputTag(html, "team_token")).toContain('value="sekret-team"');
  });

  it("leaves the team token empty without ?team_token=", async () => {
    const html = await render({ redirect_uri: CB });
    expect(inputTag(html, "team_token")).not.toContain("value=");
  });

  it("shows no form, and so no token, without a loopback callback", async () => {
    const html = await render({ redirect_uri: "https://evil.example/cb", team_token: "sekret-team" });
    expect(html).not.toContain("<form");
    expect(html).not.toContain("sekret-team");
  });

  it("names this server's upload command without a loopback callback", async () => {
    const html = await render({});
    expect(html).toContain("uvx gnomon-cli --dashboard-url=");
    expect(html).toContain("gnomon.example.com");
    expect(html).not.toContain("xl-ai-insights");
  });
});
