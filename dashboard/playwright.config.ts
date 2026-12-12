import { defineConfig } from "@playwright/test";
import path from "node:path";

// Two apps, because the empty state is only reachable with an empty database
// and the rest of the suite needs a seeded one.
export const SEEDED = "http://127.0.0.1:3210";
export const EMPTY = "http://127.0.0.1:3211";
/** The seeded data again, with OIDC on and no TEAM_TOKEN, against e2e/mock-oidc.mjs. */
export const OIDC = "http://127.0.0.1:3212";
export const MOCK_IDP = "http://127.0.0.1:3299";

const RUN_DIR = path.join(process.cwd(), "test-results", "run");
/** The signed-in browser state every flow starts from (written by e2e/auth.setup.ts). */
export const VIEWER_STATE = path.join(RUN_DIR, "viewer.json");
const env = (db: string, port: string) => ({
  GNOMON_DB_PATH: path.join(RUN_DIR, db),
  DATA_DIR: RUN_DIR,
  TEAM_TOKEN: "e2e-team-token",
  DASHBOARD_KEY: "e2e-dashboard-key",
  JWT_SECRET: "e2e-jwt-secret-at-least-32-bytes!",
  PORT: port,
});

export default defineConfig({
  testDir: "./e2e",
  outputDir: "./test-results/artifacts",
  fullyParallel: false,
  workers: 1,
  reporter: [["list"], ["html", { open: "never" }]],
  globalSetup: "./e2e/global-setup.ts",
  use: {
    viewport: { width: 1440, height: 900 },
    screenshot: "only-on-failure",
    trace: "retain-on-failure",
  },
  projects: [
    // Signs in once through the real /login form. Cookies ignore ports, so the
    // one session covers both servers, which share DASHBOARD_KEY and JWT_SECRET.
    { name: "sign-in", testMatch: /auth\.setup\.ts/ },
    {
      name: "flows",
      dependencies: ["sign-in"],
      use: { storageState: VIEWER_STATE },
    },
  ],
  webServer: [
    {
      // The standalone server is what the Docker image runs, so the suite
      // exercises the same entrypoint rather than `next start`.
      command: "node .next/standalone/server.js",
      url: SEEDED,
      timeout: 60_000,
      reuseExistingServer: false,
      env: env("seeded.db", "3210"),
    },
    {
      command: "node .next/standalone/server.js",
      url: EMPTY,
      timeout: 60_000,
      reuseExistingServer: false,
      env: env("empty.db", "3211"),
    },
    {
      command: "node e2e/mock-oidc.mjs",
      url: `${MOCK_IDP}/.well-known/openid-configuration`,
      timeout: 30_000,
      reuseExistingServer: false,
      env: { MOCK_OIDC_PORT: "3299", MOCK_OIDC_CLIENT_ID: "e2e-client", MOCK_OIDC_CLIENT_SECRET: "e2e-client-secret" },
    },
    {
      command: "node .next/standalone/server.js",
      url: OIDC,
      timeout: 60_000,
      reuseExistingServer: false,
      env: {
        ...env("oidc.db", "3212"),
        // OIDC on, TEAM_TOKEN off: the provider alone proves who uploads.
        TEAM_TOKEN: "",
        OIDC_ISSUER: MOCK_IDP,
        OIDC_CLIENT_ID: "e2e-client",
        OIDC_CLIENT_SECRET: "e2e-client-secret",
        OIDC_ALLOWED_DOMAINS: "example.com",
        OIDC_PROVIDER_NAME: "Mock IdP",
        PUBLIC_URL: OIDC,
      },
    },
  ],
});
