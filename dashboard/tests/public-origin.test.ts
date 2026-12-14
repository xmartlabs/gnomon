import { describe, it, expect, afterEach } from "vitest";
import { publicOrigin, uploadCommand } from "@/lib/public-origin";

const h = (entries: Record<string, string>) => new Headers(entries);

describe("publicOrigin", () => {
  afterEach(() => {
    delete process.env.PUBLIC_URL;
  });

  it("takes PUBLIC_URL over any header, so a forged Host cannot reach the command", () => {
    process.env.PUBLIC_URL = "https://gnomon.example.com/";
    expect(publicOrigin(h({ host: "attacker.example", "x-forwarded-host": "attacker.example" }))).toBe("https://gnomon.example.com");
  });

  it("ignores a PUBLIC_URL that is not a bare http(s) origin", () => {
    for (const bad of ["ftp://gnomon.example.com", "not a url", "https://gnomon.example.com/base", ""]) {
      process.env.PUBLIC_URL = bad;
      expect(publicOrigin(h({ host: "127.0.0.1:3211" }))).toBe("http://127.0.0.1:3211");
    }
  });

  it("uses the host the browser asked for", () => {
    expect(publicOrigin(h({ host: "127.0.0.1:3211" }))).toBe("http://127.0.0.1:3211");
  });

  it("prefers the proxy's forwarded host and scheme, as on Railway", () => {
    const headers = h({
      host: "0.0.0.0:3000",
      "x-forwarded-host": "gnomon-production.up.railway.app",
      "x-forwarded-proto": "https",
    });
    expect(publicOrigin(headers)).toBe("https://gnomon-production.up.railway.app");
  });

  it("takes the first value when a chain of proxies appended theirs", () => {
    const headers = h({ "x-forwarded-host": "team.example.com, internal:3000", "x-forwarded-proto": "https, http" });
    expect(publicOrigin(headers)).toBe("https://team.example.com");
  });

  it("never echoes a host that could break out of the command", () => {
    expect(publicOrigin(h({ host: "evil.com/path?x=1" }))).toBe("http://localhost:3000");
    expect(publicOrigin(h({ host: "a b" }))).toBe("http://localhost:3000");
    expect(publicOrigin(h({ host: "x.com", "x-forwarded-proto": "javascript" }))).toBe("http://x.com");
  });

  it("falls back to localhost when no host arrives", () => {
    expect(publicOrigin(h({}))).toBe("http://localhost:3000");
  });
});

describe("uploadCommand", () => {
  it("is the generic client pointed at this server", () => {
    expect(uploadCommand("https://team.example.com")).toBe("uvx gnomon-cli --dashboard-url=https://team.example.com");
  });
});
