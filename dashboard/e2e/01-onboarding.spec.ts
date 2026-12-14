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
    // The manager's copy carries the team token, masked on the page.
    await expect(page.getByRole("main").locator("code").first()).toHaveText(
      `uvx gnomon-cli --dashboard-url=${EMPTY} --team-token=••••••••`
    );

    // No table, nothing pretending to have data.
    await expect(page.locator("table")).toHaveCount(0);

    await page.screenshot(shot("01-empty-state"));
  });

  test("the command copies with one click, with the team token in it, without it ever showing", async ({ page, context }) => {
    await context.grantPermissions(["clipboard-read", "clipboard-write"], { origin: EMPTY });
    await page.goto(EMPTY);

    const copy = page.getByRole("main").getByRole("button", { name: "Copy command with the team token" });
    const before = await copy.boundingBox();
    await copy.click();
    await expect(copy.locator(".gn-copy-label")).toHaveText("Copied");
    // "Copied" is wider than "Copy": the button keeps its width, so the
    // command beside it doesn't rewrap on click.
    expect((await copy.boundingBox())?.width).toBeCloseTo(before?.width ?? 0, 1);
    expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(
      `uvx gnomon-cli --dashboard-url=${EMPTY} --team-token=e2e-team-token`
    );
    await expect(page.getByText("e2e-team-token")).toHaveCount(0);
  });

  test("with the clipboard refused, the team token is revealed on demand, then hides itself again", async ({ page }) => {
    // Plain HTTP has no Clipboard API: the copied command can't carry the token,
    // so the guide offers it on its own, and only then.
    await page.addInitScript(() => Object.defineProperty(navigator, "clipboard", { configurable: true, value: undefined }));
    await page.clock.install();
    await page.goto(EMPTY);

    // Never part of the page itself, and no Reveal while the copy carries it.
    expect(await (await page.request.get(EMPTY)).text()).not.toContain("e2e-team-token");
    await expect(page.getByText("e2e-team-token")).toHaveCount(0);
    await expect(page.getByRole("button", { name: "Reveal team token" })).toHaveCount(0);

    await page.getByRole("main").getByRole("button", { name: "Copy command with the team token" }).click();
    await expect(page.getByRole("alert").filter({ hasText: "Couldn't copy" })).toBeVisible();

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

  test("copying after the session is gone asks to sign in again, never shows the token", async ({ page, context }) => {
    await context.grantPermissions(["clipboard-read", "clipboard-write"], { origin: EMPTY });
    await page.goto(EMPTY);
    await context.clearCookies();

    await page.getByRole("main").getByRole("button", { name: "Copy command with the team token" }).click();
    await expect(page.getByRole("alert").filter({ hasText: "Your session expired" })).toHaveText(
      "Your session expired. Reload the page to sign in again."
    );
    // The token could not be had, so a Reveal would only fail the same way.
    await expect(page.getByRole("button", { name: "Reveal team token" })).toHaveCount(0);
    await expect(page.getByText("e2e-team-token")).toHaveCount(0);
  });

  test("a seeded dashboard shows the team instead", async ({ page }) => {
    await page.goto(SEEDED);
    await expect(page.getByRole("heading", { name: "People", exact: true })).toBeVisible();
    await expect(page.getByText("Nobody has uploaded sessions yet.")).toHaveCount(0);
  });
});
