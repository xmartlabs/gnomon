import http from "node:http";
import crypto from "node:crypto";
import type { AddressInfo } from "node:net";
import { SignJWT, exportJWK, generateKeyPair } from "jose";

/**
 * A minimal OpenID provider on 127.0.0.1, so tests run openid-client's real
 * discovery, PKCE, state, nonce and ID token validation. A test drives the
 * authorization step itself: it reads the authorize URL the app built, then
 * `grant()`s a code carrying the claims it wants the provider to vouch for.
 */
export type FakeProvider = {
  issuer: string;
  clientId: string;
  clientSecret: string;
  /** Register an authorization code; the token endpoint answers it once. */
  grant(code: string, opts: GrantOptions): void;
  /** Token requests received, for asserting what the app sent. */
  tokenRequests: URLSearchParams[];
  close(): Promise<void>;
};

export type GrantOptions = {
  /** The code_challenge from the authorize URL; the token endpoint checks the verifier against it. */
  codeChallenge: string;
  claims: Record<string, unknown>;
  /** Defaults to the client id. */
  audience?: string;
  /** Defaults to the provider's own issuer. */
  issuer?: string;
  /** Sign with a key the provider does not publish. */
  foreignKey?: boolean;
};

export type ProviderOptions = {
  /** What discovery advertises in token_endpoint_auth_methods_supported. */
  authMethods?: string[];
  /**
   * Whether Basic credentials are form-urlencoded before Base64, as RFC 6749
   * 2.3.1 says. Google does not decode them, so `-` sent as `%2D` is a
   * different client there.
   */
  basicDecodes?: boolean;
};

export async function startFakeProvider(opts: ProviderOptions = {}): Promise<FakeProvider> {
  const authMethods = opts.authMethods ?? ["client_secret_basic"];
  const basicDecodes = opts.basicDecodes ?? true;
  const { privateKey, publicKey } = await generateKeyPair("RS256");
  const foreign = await generateKeyPair("RS256");
  const jwk = { ...(await exportJWK(publicKey)), kid: "k1", alg: "RS256", use: "sig" };
  const codes = new Map<string, GrantOptions>();
  const tokenRequests: URLSearchParams[] = [];
  const clientId = "gnomon-test-client";
  const clientSecret = "gnomon-test-secret";
  let issuer = "";

  const json = (res: http.ServerResponse, status: number, body: unknown) => {
    res.writeHead(status, { "content-type": "application/json" });
    res.end(JSON.stringify(body));
  };

  const server = http.createServer(async (req, res) => {
    const url = new URL(req.url ?? "/", issuer);
    if (url.pathname === "/.well-known/openid-configuration") {
      return json(res, 200, {
        issuer,
        authorization_endpoint: `${issuer}/authorize`,
        token_endpoint: `${issuer}/token`,
        jwks_uri: `${issuer}/jwks`,
        response_types_supported: ["code"],
        subject_types_supported: ["public"],
        id_token_signing_alg_values_supported: ["RS256"],
        code_challenge_methods_supported: ["S256"],
        token_endpoint_auth_methods_supported: authMethods,
      });
    }
    if (url.pathname === "/jwks") return json(res, 200, { keys: [jwk] });
    if (url.pathname === "/token" && req.method === "POST") {
      let body = "";
      for await (const chunk of req) body += chunk;
      const form = new URLSearchParams(body);
      tokenRequests.push(form);
      let user: string | null = null;
      let pass: string | null = null;
      if (req.headers.authorization) {
        // RFC 6749 2.3.1: id and secret are form-urlencoded before Base64.
        [user, pass] = Buffer.from(req.headers.authorization.replace(/^Basic /, ""), "base64")
          .toString()
          .split(":")
          .map((part) => (basicDecodes ? decodeURIComponent(part.replace(/\+/g, " ")) : part));
      } else if (authMethods.includes("client_secret_post")) {
        user = form.get("client_id");
        pass = form.get("client_secret");
      }
      if (user !== clientId || pass !== clientSecret) return json(res, 401, { error: "invalid_client" });
      const grant = codes.get(form.get("code") ?? "");
      codes.delete(form.get("code") ?? "");
      if (!grant) return json(res, 400, { error: "invalid_grant" });
      const challenge = crypto.createHash("sha256").update(form.get("code_verifier") ?? "").digest("base64url");
      if (challenge !== grant.codeChallenge) return json(res, 400, { error: "invalid_grant" });
      const idToken = await new SignJWT(grant.claims)
        .setProtectedHeader({ alg: "RS256", kid: "k1" })
        .setIssuer(grant.issuer ?? issuer)
        .setAudience(grant.audience ?? clientId)
        .setSubject(String(grant.claims.sub ?? "user-1"))
        .setIssuedAt()
        .setExpirationTime("5m")
        .sign(grant.foreignKey ? foreign.privateKey : privateKey);
      return json(res, 200, { access_token: "at", token_type: "Bearer", expires_in: 300, id_token: idToken });
    }
    json(res, 404, { error: "not_found" });
  });

  await new Promise<void>((resolve) => server.listen(0, "127.0.0.1", resolve));
  issuer = `http://127.0.0.1:${(server.address() as AddressInfo).port}`;

  return {
    issuer,
    clientId,
    clientSecret,
    tokenRequests,
    grant: (code, opts) => codes.set(code, opts),
    close: () => new Promise((resolve) => server.close(() => resolve())),
  };
}
