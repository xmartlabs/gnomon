import { describe, it, expect, beforeEach } from "vitest";
import { POST } from "@/app/api/logout/route";
import { SESSION_COOKIE, issueViewerSession } from "@/lib/session";
import { useTempDbEnv } from "./helpers/env";

const post = async (headers: Record<string, string>) => {
  const req = new Request("http://test/api/logout", {
    method: "POST",
    headers: { cookie: `${SESSION_COOKIE}=${await issueViewerSession()}`, ...headers },
  });
  return POST(req);
};

describe("POST /api/logout", () => {
  beforeEach(() => useTempDbEnv());

  it("ends the session and lands on the sign-in page", async () => {
    const res = await post({ "sec-fetch-site": "same-origin" });
    expect(res.status).toBe(303);
    expect(res.headers.get("location")).toBe("/login");
    const cookie = res.headers.get("set-cookie") ?? "";
    expect(cookie).toContain(`${SESSION_COOKIE}=;`);
    expect(cookie).toMatch(/Max-Age=0/i);
    expect(cookie).toMatch(/HttpOnly/i);
    expect(res.headers.get("cache-control")).toBe("no-store");
  });

  it("clears a Secure cookie behind an https proxy, a chain of proxies included", async () => {
    const secure = await post({ "sec-fetch-site": "same-origin", "x-forwarded-proto": "https, http" });
    expect(secure.headers.get("set-cookie")).toMatch(/; Secure/i);
    const plain = await post({ "sec-fetch-site": "same-origin" });
    expect(plain.headers.get("set-cookie")).not.toMatch(/Secure/i);
  });

  it("accepts a browser without fetch metadata when the Origin is this site", async () => {
    const res = await post({ host: "gnomon.example.com", origin: "http://gnomon.example.com" });
    expect(res.status).toBe(303);
  });

  it("refuses another site's form, so a link elsewhere cannot sign anyone out", async () => {
    const attempts: Record<string, string>[] = [
      { "sec-fetch-site": "cross-site" },
      { host: "gnomon.example.com", origin: "https://evil.example" },
      {},
    ];
    for (const headers of attempts) {
      const res = await post(headers);
      expect(res.status).toBe(403);
      expect(res.headers.get("set-cookie")).toBeNull();
    }
  });
});
