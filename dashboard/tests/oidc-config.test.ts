import { describe, it, expect, beforeEach, afterEach, vi } from "vitest";
import {
  OIDC_REQUIRED,
  _resetOidcConfigForTests,
  allowsAnyDomain,
  emailDomainAllowed,
  isCompanyAddress,
  oidcState,
} from "@/lib/oidc-config";

const FULL = {
  OIDC_ISSUER: "https://accounts.example.com",
  OIDC_CLIENT_ID: "client-1",
  OIDC_CLIENT_SECRET: "client-secret",
  OIDC_ALLOWED_DOMAINS: "Example.com, xmartlabs.com",
  PUBLIC_URL: "https://gnomon.example.com/",
};

const ALL = [...OIDC_REQUIRED, "OIDC_PROVIDER_NAME", "OIDC_MANAGER_EMAILS"];

describe("oidcState", () => {
  let saved: Record<string, string | undefined>;
  beforeEach(() => {
    saved = Object.fromEntries(ALL.map((k) => [k, process.env[k]]));
    for (const k of ALL) delete process.env[k];
  });
  afterEach(() => {
    for (const k of ALL) {
      if (saved[k] === undefined) delete process.env[k];
      else process.env[k] = saved[k];
    }
  });

  it("is off when no OIDC variable is set", () => {
    expect(oidcState()).toEqual({ mode: "off" });
  });

  it("is off when every OIDC variable is empty", () => {
    for (const k of OIDC_REQUIRED) process.env[k] = "";
    expect(oidcState()).toEqual({ mode: "off" });
  });

  it("is on with all five set, normalizing domains and the public URL", () => {
    Object.assign(process.env, FULL);
    const state = oidcState();
    expect(state.mode).toBe("on");
    if (state.mode !== "on") return;
    expect(state.settings).toEqual({
      issuer: "https://accounts.example.com",
      clientId: "client-1",
      clientSecret: "client-secret",
      allowedDomains: ["example.com", "xmartlabs.com"],
      publicUrl: "https://gnomon.example.com",
      callbackUrl: "https://gnomon.example.com/api/oidc/callback",
      providerName: "your company account",
      managerEmails: [],
    });
  });

  it("is on with OIDC_ALLOWED_DOMAINS=*, which lets any domain sign in", () => {
    Object.assign(process.env, FULL, { OIDC_ALLOWED_DOMAINS: " * " });
    const state = oidcState();
    expect(state.mode === "on" && state.settings.allowedDomains).toEqual(["*"]);
  });

  it("still counts an empty OIDC_ALLOWED_DOMAINS as missing, never as any domain", () => {
    Object.assign(process.env, FULL, { OIDC_ALLOWED_DOMAINS: " " });
    expect(oidcState()).toEqual({ mode: "misconfigured", missing: ["OIDC_ALLOWED_DOMAINS"] });
  });

  it("uses OIDC_PROVIDER_NAME as the button label when set", () => {
    Object.assign(process.env, FULL, { OIDC_PROVIDER_NAME: "Google" });
    const state = oidcState();
    expect(state.mode === "on" && state.settings.providerName).toBe("Google");
  });

  it.each(OIDC_REQUIRED.map((k) => [k]))("is misconfigured, naming %s, when only it is missing", (missing) => {
    Object.assign(process.env, FULL);
    delete process.env[missing];
    expect(oidcState()).toEqual({ mode: "misconfigured", missing: [missing] });
  });

  it("names every missing variable when only one is set", () => {
    process.env.OIDC_CLIENT_ID = "client-1";
    expect(oidcState()).toEqual({
      mode: "misconfigured",
      missing: ["OIDC_ISSUER", "OIDC_CLIENT_SECRET", "OIDC_ALLOWED_DOMAINS", "PUBLIC_URL"],
    });
  });

  it("logs a misconfiguration once, naming the variables and never their values", () => {
    _resetOidcConfigForTests();
    const warn = vi.spyOn(console, "warn").mockImplementation(() => {});
    process.env.OIDC_CLIENT_ID = "client-1";
    process.env.OIDC_CLIENT_SECRET = "very-secret-value";
    oidcState();
    oidcState();
    expect(warn).toHaveBeenCalledTimes(1);
    const line = String(warn.mock.calls[0][0]);
    expect(line).toContain("OIDC_ISSUER");
    expect(line).toContain("PUBLIC_URL");
    expect(line).not.toContain("very-secret-value");
    expect(line).not.toContain("client-1");
    warn.mockRestore();
  });

  it("is misconfigured when the allowlist holds no domain", () => {
    Object.assign(process.env, FULL, { OIDC_ALLOWED_DOMAINS: " , " });
    expect(oidcState()).toEqual({ mode: "misconfigured", missing: ["OIDC_ALLOWED_DOMAINS"] });
  });

  it.each([["not a url"], ["ftp://gnomon.example.com"], ["https://gnomon.example.com/base"]])(
    "is misconfigured when PUBLIC_URL is %s",
    (url) => {
      Object.assign(process.env, FULL, { PUBLIC_URL: url });
      expect(oidcState()).toEqual({ mode: "misconfigured", missing: ["PUBLIC_URL"] });
    }
  );

  it.each([["accounts.example.com"], ["ftp://accounts.example.com"]])(
    "is misconfigured when OIDC_ISSUER is %s",
    (issuer) => {
      Object.assign(process.env, FULL, { OIDC_ISSUER: issuer });
      expect(oidcState()).toEqual({ mode: "misconfigured", missing: ["OIDC_ISSUER"] });
    }
  );
});

describe("emailDomainAllowed", () => {
  const domains = ["example.com", "xmartlabs.com"];

  it("allows an exact domain, ignoring case", () => {
    expect(emailDomainAllowed("Grace@Example.COM", domains)).toBe(true);
  });

  it("refuses another domain, a subdomain and a lookalike suffix", () => {
    expect(emailDomainAllowed("grace@gmail.com", domains)).toBe(false);
    expect(emailDomainAllowed("grace@eng.example.com", domains)).toBe(false);
    expect(emailDomainAllowed("grace@notexample.com", domains)).toBe(false);
  });

  it("uses the part after the last @", () => {
    expect(emailDomainAllowed("a@example.com@gmail.com", domains)).toBe(false);
  });

  it("refuses an address with more than one @", () => {
    expect(emailDomainAllowed("a@b@example.com", domains)).toBe(false);
  });

  it("refuses non-ASCII addresses, which lowercasing could fold onto an allowed one", () => {
    // U+212A KELVIN SIGN lowercases to a plain "k".
    expect(emailDomainAllowed("g@\u212Aelvin.com", ["kelvin.com"])).toBe(false);
    expect(emailDomainAllowed("gr\u00e5ce@example.com", domains)).toBe(false);
  });

  it("refuses an address without a domain", () => {
    expect(emailDomainAllowed("grace", domains)).toBe(false);
    expect(emailDomainAllowed("grace@", domains)).toBe(false);
  });
});

describe("OIDC_ALLOWED_DOMAINS=*", () => {
  it("allows a verified email on any domain", () => {
    expect(allowsAnyDomain(["*"])).toBe(true);
    expect(emailDomainAllowed("grace@gmail.com", ["*"])).toBe(true);
    expect(emailDomainAllowed("Ana@Some-Company.io", ["*"])).toBe(true);
  });

  it("still refuses lookalikes, a second @ and an address without a domain", () => {
    expect(emailDomainAllowed("g@\u212Aelvin.com", ["*"])).toBe(false);
    expect(emailDomainAllowed("a@b@example.com", ["*"])).toBe(false);
    expect(emailDomainAllowed("grace@", ["*"])).toBe(false);
  });

  it("treats every typed email as a company address, so the team token sign-in has no outsiders", () => {
    expect(isCompanyAddress("grace@gmail.com", ["*"])).toBe(true);
  });

  it("is only the bare *: a pattern like *.example.com matches nothing", () => {
    expect(allowsAnyDomain(["*.example.com"])).toBe(false);
    expect(emailDomainAllowed("grace@eng.example.com", ["*.example.com"])).toBe(false);
  });

  it("leaves a plain domain list exact, as before", () => {
    expect(allowsAnyDomain(["example.com"])).toBe(false);
    expect(emailDomainAllowed("grace@gmail.com", ["example.com"])).toBe(false);
  });
});
