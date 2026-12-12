import { test, expect } from "@playwright/test";
import { EMPTY, SEEDED } from "../playwright.config";

const shot = (name: string) => ({ path: `test-results/flows/${name}.png`, fullPage: true });

test.describe("Flow 1 · a fresh deployment", () => {
  test("an empty dashboard tells you exactly how to fill it", async ({ page }) => {
    await page.goto(EMPTY);

    // The h1 is the screen's identity — it renders even with nobody uploaded.
    await expect(page.getByRole("heading", { level: 1 })).toContainText("Team");

    // The onboarding block carries the exact command to run — not a generic
    // "no data" shrug.
    await expect(page.getByText("Nobody has uploaded sessions yet.")).toBeVisible();
    // ...pointed at this very server, as the browser reached it: never a
    // hard-coded localhost that only works on the operator's own machine.
    // Scoped to the page: the header's closed upload dialog carries the same command.
    await expect(page.getByRole("main").locator("code")).toHaveText(`uvx gnomon-cli --dashboard-url=${EMPTY}`);

    // No table, nothing pretending to have data.
    await expect(page.locator("table")).toHaveCount(0);

    await page.screenshot(shot("01-empty-state"));
  });

  test("the command copies with one click", async ({ page, context }) => {
    await context.grantPermissions(["clipboard-read", "clipboard-write"], { origin: EMPTY });
    await page.goto(EMPTY);

    const copy = page.getByRole("button", { name: "Copy command", exact: true });
    await copy.click();
    await expect(copy).toHaveText("Copied");
    expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(
      `uvx gnomon-cli --dashboard-url=${EMPTY}`
    );
    // The command has no token in it: the manager is reminded whoever runs it needs one.
    await expect(page.getByRole("main").getByRole("status")).toHaveText(
      "Copied without the team token. Whoever runs it pastes the token in step 2."
    );
  });

  test("the manager copies the command with the team token, without it ever showing", async ({ page, context }) => {
    await context.grantPermissions(["clipboard-read", "clipboard-write"], { origin: EMPTY });
    await page.goto(EMPTY);

    const copy = page.getByRole("main").getByRole("button", { name: "Copy command to share, with the team token" });
    await copy.click();
    await expect(copy).toHaveText("Copied");
    expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(
      `uvx gnomon-cli --dashboard-url=${EMPTY} --team-token=e2e-team-token`
    );
    await expect(page.getByText("e2e-team-token")).toHaveCount(0);
  });

  test("the team token stays hidden until asked for, then hides itself again", async ({ page }) => {
    await page.clock.install();
    await page.goto(EMPTY);

    // Never part of the page itself: only the Reveal click fetches it.
    expect(await (await page.request.get(EMPTY)).text()).not.toContain("e2e-team-token");
    await expect(page.getByText("e2e-team-token")).toHaveCount(0);

    await page.getByRole("button", { name: "Reveal team token" }).click();
    await expect(page.locator("code", { hasText: "e2e-team-token" })).toBeVisible();
    await expect(page.getByRole("button", { name: "Copy team token" })).toBeVisible();

    await page.getByRole("button", { name: "Hide team token" }).click();
    await expect(page.getByText("e2e-team-token")).toHaveCount(0);

    await page.getByRole("button", { name: "Reveal team token" }).click();
    await expect(page.locator("code", { hasText: "e2e-team-token" })).toBeVisible();
    await page.clock.fastForward(30_000);
    await expect(page.getByText("e2e-team-token")).toHaveCount(0);
    await expect(page.getByRole("button", { name: "Reveal team token" })).toBeVisible();
  });

  test("revealing after the session is gone asks to sign in again, never shows the token", async ({ page, context }) => {
    await page.goto(EMPTY);
    await context.clearCookies();

    await page.getByRole("button", { name: "Reveal team token" }).click();
    await expect(page.getByRole("alert").filter({ hasText: "Your session expired" })).toHaveText(
      "Your session expired. Reload the page to sign in again."
    );
    await expect(page.getByText("e2e-team-token")).toHaveCount(0);
  });

  test("a seeded dashboard shows the team instead", async ({ page }) => {
    await page.goto(SEEDED);
    await expect(page.getByRole("heading", { name: "People", exact: true })).toBeVisible();
    await expect(page.getByText("Nobody has uploaded sessions yet.")).toHaveCount(0);
  });
});
