import { test, expect } from "@playwright/test";
import { SEEDED } from "../playwright.config";

const shot = (name: string) => ({ path: `test-results/flows/${name}.png`, fullPage: true });

// A browser that has never signed in: the flows project's stored session is
// dropped for this file only.
test.use({ storageState: { cookies: [], origins: [] } });

test.describe("Flow 0 · the pages need the dashboard key", () => {
  test("a profile link opens the sign-in form, and signing in lands on that profile", async ({ page }) => {
    await page.goto(SEEDED);
    await expect(page).toHaveURL(/\/login\?next=%2F$/);
    await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();
    // Nothing from the board leaks onto the sign-in page.
    await expect(page.getByText("Ada Lovelace")).toHaveCount(0);
    await page.screenshot(shot("00-login"));

    await page.goto(`${SEEDED}/?month=2026-06`);
    await expect(page).toHaveURL(/next=%2F%3Fmonth%3D2026-06/);
    await page.getByLabel("Dashboard key").fill("e2e-dashboard-key");
    await page.getByRole("button", { name: "Sign in" }).click();
    await expect(page).toHaveURL(`${SEEDED}/?month=2026-06`);
    await expect(page.getByRole("heading", { name: "People", exact: true })).toBeVisible();
  });

  test("a wrong key stays on the form with an error", async ({ page }) => {
    await page.goto(`${SEEDED}/login`);
    await page.getByLabel("Dashboard key").fill("not-the-key");
    await page.getByRole("button", { name: "Sign in" }).click();
    await expect(page).toHaveURL(/\/login\?/);
    await expect(page.getByText("Invalid dashboard key")).toBeVisible();
    await page.screenshot(shot("00-login-error"));
  });

  test("the team token the CLI uploads with does not open the pages", async ({ page }) => {
    await page.goto(`${SEEDED}/login`);
    await page.getByLabel("Dashboard key").fill("e2e-team-token");
    await page.getByRole("button", { name: "Sign in" }).click();
    await expect(page).toHaveURL(/\/login\?/);
    await expect(page.getByText("Invalid dashboard key")).toBeVisible();
    await page.goto(SEEDED);
    await expect(page).toHaveURL(/\/login\?next=%2F$/);
  });

  test("no request shape reaches page data without a session", async ({ request }) => {
    const gated: { path: string; headers: Record<string, string> }[] = [
      { path: "/", headers: {} },
      // The App Router's own navigation fetches, which skip the layout.
      { path: "/", headers: { RSC: "1" } },
      { path: "/p/1/2026-06", headers: { RSC: "1" } },
      { path: "/p/1/2026-06/", headers: {} },
      // Prefixes of public routes are not public routes.
      { path: "/loginx", headers: {} },
      { path: "/cli-authx", headers: {} },
      { path: "/uploadedx", headers: {} },
    ];
    for (const { path, headers } of gated) {
      const res = await request.get(`${SEEDED}${path}`, { headers, maxRedirects: 0 });
      expect([307, 308], `${path} ${JSON.stringify(headers)}`).toContain(res.status());
      expect(res.headers()["location"], path).toMatch(/\/login\?next=|\/p\/1\/2026-06$/);
      expect(await res.text(), path).not.toContain("Ada Lovelace");
    }
  });

  test("the health check is public and reveals nothing", async ({ request }) => {
    const res = await request.get(`${SEEDED}/api/health`, { maxRedirects: 0 });
    expect(res.status()).toBe(200);
    expect(await res.json()).toEqual({ ok: true });
  });

  test("the CLI's sign-in page and upload endpoint need no page session", async ({ page, request }) => {
    await page.goto(`${SEEDED}/cli-auth?redirect_uri=${encodeURIComponent("http://127.0.0.1:9/callback")}&count=1`);
    await expect(page.getByRole("heading", { name: "Authorize upload" })).toBeVisible();
    // The ingest endpoint answers with its own auth error, not a page redirect.
    const res = await request.post(`${SEEDED}/api/gnomon/ingest`, { data: {}, maxRedirects: 0 });
    expect(res.status()).toBe(401);
  });
});
