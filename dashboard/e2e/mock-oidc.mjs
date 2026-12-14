// A stand-in OpenID provider for the e2e suite: discovery, JWKS, a one-field
// "choose an account" page and a token endpoint that checks client auth and
// PKCE. The browser really leaves the dashboard and comes back, so the suite
// exercises the same redirects, cookies and ID token checks a real provider
// would. Never ships: only playwright.config.ts starts it.
import http from "node:http";
import crypto from "node:crypto";
import { SignJWT, exportJWK, generateKeyPair } from "jose";

const PORT = Number(process.env.MOCK_OIDC_PORT ?? 3299);
const ISSUER = `http://127.0.0.1:${PORT}`;
const CLIENT_ID = process.env.MOCK_OIDC_CLIENT_ID ?? "e2e-client";
const CLIENT_SECRET = process.env.MOCK_OIDC_CLIENT_SECRET ?? "e2e-client-secret";

const { privateKey, publicKey } = await generateKeyPair("RS256");
const jwk = { ...(await exportJWK(publicKey)), kid: "e2e", alg: "RS256", use: "sig" };
/** code -> what the token endpoint will vouch for */
const codes = new Map();

const escape = (s) => String(s).replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);
const json = (res, status, body) => {
  res.writeHead(status, { "content-type": "application/json" });
  res.end(JSON.stringify(body));
};
const readBody = async (req) => {
  let body = "";
  for await (const chunk of req) body += chunk;
  return new URLSearchParams(body);
};

const server = http.createServer(async (req, res) => {
  const url = new URL(req.url ?? "/", ISSUER);

  if (url.pathname === "/.well-known/openid-configuration") {
    return json(res, 200, {
      issuer: ISSUER,
      authorization_endpoint: `${ISSUER}/authorize`,
      token_endpoint: `${ISSUER}/token`,
      jwks_uri: `${ISSUER}/jwks`,
      response_types_supported: ["code"],
      subject_types_supported: ["public"],
      id_token_signing_alg_values_supported: ["RS256"],
      code_challenge_methods_supported: ["S256"],
      token_endpoint_auth_methods_supported: ["client_secret_basic"],
    });
  }
  if (url.pathname === "/jwks") return json(res, 200, { keys: [jwk] });

  if (url.pathname === "/authorize" && req.method === "GET") {
    const p = url.searchParams;
    if (p.get("client_id") !== CLIENT_ID) return json(res, 400, { error: "unauthorized_client" });
    const hidden = ["redirect_uri", "state", "nonce", "code_challenge"]
      .map((k) => `<input type="hidden" name="${k}" value="${escape(p.get(k) ?? "")}">`)
      .join("");
    res.writeHead(200, { "content-type": "text/html" });
    return res.end(`<!doctype html><title>Mock IdP</title>
      <h1>Choose an account</h1>
      <form method="POST" action="/authorize">${hidden}
        <label>Email <input name="email" type="email" required></label>
        <label>Full name <input name="name" type="text"></label>
        <button type="submit">Continue</button>
      </form>`);
  }

  if (url.pathname === "/authorize" && req.method === "POST") {
    const form = await readBody(req);
    const code = crypto.randomBytes(16).toString("hex");
    codes.set(code, {
      challenge: form.get("code_challenge"),
      nonce: form.get("nonce"),
      email: form.get("email"),
      name: form.get("name") || undefined,
    });
    const back = new URL(form.get("redirect_uri"));
    back.searchParams.set("code", code);
    back.searchParams.set("state", form.get("state"));
    res.writeHead(302, { location: back.toString() });
    return res.end();
  }

  if (url.pathname === "/token" && req.method === "POST") {
    const form = await readBody(req);
    const [user, pass] = Buffer.from((req.headers.authorization ?? "").replace(/^Basic /, ""), "base64")
      .toString()
      .split(":")
      .map((part) => decodeURIComponent(part.replace(/\+/g, " ")));
    if (user !== CLIENT_ID || pass !== CLIENT_SECRET) return json(res, 401, { error: "invalid_client" });
    const grant = codes.get(form.get("code"));
    codes.delete(form.get("code"));
    if (!grant) return json(res, 400, { error: "invalid_grant" });
    const challenge = crypto.createHash("sha256").update(form.get("code_verifier") ?? "").digest("base64url");
    if (challenge !== grant.challenge) return json(res, 400, { error: "invalid_grant" });
    const idToken = await new SignJWT({
      nonce: grant.nonce,
      email: grant.email,
      email_verified: true,
      ...(grant.name ? { name: grant.name } : {}),
    })
      .setProtectedHeader({ alg: "RS256", kid: "e2e" })
      .setIssuer(ISSUER)
      .setAudience(CLIENT_ID)
      .setSubject(grant.email)
      .setIssuedAt()
      .setExpirationTime("5m")
      .sign(privateKey);
    return json(res, 200, { access_token: "e2e", token_type: "Bearer", expires_in: 300, id_token: idToken });
  }

  json(res, 404, { error: "not_found" });
});

server.listen(PORT, "127.0.0.1", () => console.log(`mock OIDC provider on ${ISSUER}`));
