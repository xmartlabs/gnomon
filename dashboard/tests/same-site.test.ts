import { describe, it, expect, afterEach } from "vitest";
import { fromThisSite } from "@/lib/same-site";

const req = (headers: Record<string, string>) => new Request("http://test/api/logout", { method: "POST", headers });

describe("fromThisSite", () => {
  afterEach(() => {
    delete process.env.PUBLIC_URL;
  });

  it("trusts the browser's fetch metadata when it sends it", () => {
    expect(fromThisSite(req({ "sec-fetch-site": "same-origin" }))).toBe(true);
    expect(fromThisSite(req({ "sec-fetch-site": "cross-site", origin: "http://gnomon.example.com", host: "gnomon.example.com" }))).toBe(false);
  });

  it("without fetch metadata, accepts an Origin equal to the host the request came in on, PUBLIC_URL set or not", () => {
    expect(fromThisSite(req({ host: "gnomon.example.com", origin: "http://gnomon.example.com" }))).toBe(true);
    // A second address for the same server (a platform default domain) keeps working with PUBLIC_URL set.
    process.env.PUBLIC_URL = "https://gnomon.example.com";
    expect(fromThisSite(req({ host: "gnomon-production.up.railway.app", "x-forwarded-proto": "https", origin: "https://gnomon-production.up.railway.app" }))).toBe(true);
  });

  it("without fetch metadata, accepts an Origin equal to PUBLIC_URL", () => {
    process.env.PUBLIC_URL = "https://gnomon.example.com/";
    expect(fromThisSite(req({ host: "0.0.0.0:3000", origin: "https://gnomon.example.com" }))).toBe(true);
  });

  it("refuses another site's Origin, and a request with neither header", () => {
    process.env.PUBLIC_URL = "https://gnomon.example.com";
    expect(fromThisSite(req({ host: "gnomon.example.com", origin: "https://evil.example" }))).toBe(false);
    expect(fromThisSite(req({ host: "gnomon.example.com" }))).toBe(false);
  });
});
