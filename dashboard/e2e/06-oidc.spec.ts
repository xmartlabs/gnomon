import { test, expect, type Page } from "@playwright/test";
import http from "node:http";
import { OIDC, MOCK_IDP } from "../playwright.config";

const shot = (name: string) => ({ path: `test-results/flows/${name}.png`, fullPage: true });

// A fresh browser: the manager session the other flows share must not stand
// in for a member here (cookies ignore ports).
test.use({ storageState: { cookies: [], origins: [] } });

/** The mock provider's account picker, as a teammate would fill it in. */
async function chooseAccount(page: Page, email: string, name?: string) {
  await expect(page).toHaveURL(new RegExp(`^${MOCK_IDP}/authorize`));
  await page.getByLabel("Email").fill(email);
  if (name) await page.getByLabel("Full name").fill(name);
  await page.getByRole("button", { name: "Continue" }).click();
}

test.describe("Flow 6 · teammates sign in with the company account", () => {
  test("a member signs in and lands on their own latest month, without a way to the team", async ({ page }) => {
    await page.goto(OIDC);
    await expect(page).toHaveURL(/\/login\?next=/);
    await page.screenshot(shot("06-oidc-login"));
    await page.getByRole("link", { name: "Sign in with Mock IdP" }).click();
    await chooseAccount(page, "grace@example.com");

    await expect(page).toHaveURL(/\/p\/\d+\/2026-06$/);
    await expect(page.getByRole("heading", { level: 1 })).toHaveText("Grace Hopper");
    await expect(page.getByRole("link", { name: "← Team" })).toHaveCount(0);
    await page.screenshot(shot("06-oidc-member-profile"));

    // Someone else's profile looks exactly like one that does not exist.
    const graceId = Number(new URL(page.url()).pathname.split("/")[2]);
    const other = graceId === 1 ? 2 : 1;
    const res = await page.goto(`${OIDC}/p/${other}/2026-06`);
    expect(res?.status()).toBe(404);
    // The board sends a member back to their own profile.
    await page.goto(OIDC);
    await expect(page).toHaveURL(new RegExp(`/p/${graceId}/2026-06$`));
  });

  test("an account outside the allowed domains is refused", async ({ page }) => {
    await page.goto(`${OIDC}/login`);
    await page.getByRole("link", { name: "Sign in with Mock IdP" }).click();
    await chooseAccount(page, "grace@gmail.com");

    await expect(page).toHaveURL(/\/login\?error=domain$/);
    await expect(page.getByText("That account's email domain is not allowed here.")).toBeVisible();
    await page.screenshot(shot("06-oidc-domain-refused"));
  });

  test("a member with no uploads gets the upload guide, with no team token in it", async ({ page }) => {
    await page.goto(`${OIDC}/login`);
    await page.getByRole("link", { name: "Sign in with Mock IdP" }).click();
    await chooseAccount(page, "newcomer@example.com");

    await expect(page.getByRole("heading", { name: "Your metrics" })).toBeVisible();
    await expect(page.getByRole("main").getByText("Sign in with Mock IdP", { exact: true })).toBeVisible();
    await expect(page.getByText(/team token/i)).toHaveCount(0);
    await expect(page.getByRole("button", { name: /Reveal/ })).toHaveCount(0);
    await page.screenshot(shot("06-oidc-member-empty"));

    // The header's upload dialog says the same: the provider, and no token.
    await page.getByRole("button", { name: "Upload metrics" }).click();
    const dialog = page.getByRole("dialog", { name: "Upload your metrics" });
    await expect(dialog.getByText("Sign in with Mock IdP", { exact: true })).toBeVisible();
    await expect(dialog.getByText(/team token/i)).toHaveCount(0);
  });
});

test.describe("Flow 6 · the CLI signs in with the company account", () => {
  let callbackPort = 0;
  const received: URL[] = [];
  let loopback: http.Server;

  test.beforeAll(async () => {
    loopback = http.createServer((req, res) => {
      received.push(new URL(req.url!, `http://127.0.0.1:${callbackPort}`));
      res.writeHead(200, { "Content-Type": "text/html" });
      res.end("<h1>CLI got the tokens</h1>");
    });
    await new Promise<void>((resolve) => loopback.listen(0, "127.0.0.1", resolve));
    callbackPort = (loopback.address() as import("node:net").AddressInfo).port;
  });
  test.afterAll(async () => {
    await new Promise((resolve) => loopback.close(resolve));
  });

  test("the provider, not a typed email, says who uploads", async ({ page }) => {
    const callback = `http://127.0.0.1:${callbackPort}/callback`;
    await page.goto(`${OIDC}/cli-auth?redirect_uri=${encodeURIComponent(callback)}&count=2`);

    await expect(page.getByLabel("Name")).toHaveCount(0);
    await expect(page.getByLabel("Email")).toHaveCount(0);
    await expect(page.getByLabel("Team token")).toHaveCount(0);
    await page.screenshot(shot("06-oidc-cli-signin"));
    await page.getByRole("button", { name: "Sign in with Mock IdP" }).click();
    await chooseAccount(page, "Linus@Example.com", "Linus Torvalds");

    await expect(page.getByRole("heading", { name: "CLI got the tokens" })).toBeVisible();
    const back = received.at(-1)!;
    const tokens = JSON.parse(back.searchParams.get("tokens")!) as string[];
    expect(tokens).toHaveLength(2);
    const claims = JSON.parse(Buffer.from(tokens[0].split(".")[1], "base64url").toString());
    expect(claims.email).toBe("linus@example.com");
    expect(claims.name).toBe("Linus Torvalds");
    expect(JSON.parse(back.searchParams.get("uploaded_history")!).outcome).toBe("valid");
  });
});
