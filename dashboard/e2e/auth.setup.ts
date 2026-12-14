import { test as setup, expect } from "@playwright/test";
import { SEEDED, VIEWER_STATE } from "../playwright.config";

setup("sign in to the dashboard pages", async ({ page }) => {
  await page.goto(SEEDED);
  await expect(page).toHaveURL(/\/login\?next=/);
  await page.getByLabel("Dashboard key").fill("e2e-dashboard-key");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("heading", { name: "People", exact: true })).toBeVisible();
  await page.context().storageState({ path: VIEWER_STATE });
});
