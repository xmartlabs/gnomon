import { test, expect } from "@playwright/test";
import { SEEDED } from "../playwright.config";

const shot = (name: string) => ({ path: `test-results/flows/${name}.png`, fullPage: true });

test.describe("Flow 5 · from the board into one person's report", () => {
  test("a name on the board opens that person's window", async ({ page }) => {
    await page.goto(SEEDED);
    await page.getByRole("button", { name: /Grace Hopper/ }).click();

    await expect(page).toHaveURL(/\/p\/\d+\/2026-06$/);
    await expect(page.getByRole("heading", { level: 1 })).toHaveText("Grace Hopper");
    await expect(page.getByText("grace@example.com", { exact: false })).toBeVisible();

    // The sections the design promises, all present, in the right order.
    for (const section of ["Scorecard", "How they operate agents", "Explore", "Usage this month"]) {
      await expect(page.getByRole("heading", { name: new RegExp(section) })).toBeVisible();
    }
    // Suggestions are gated on LLM_API_KEY, unset in this suite — the column
    // collapses entirely rather than leaving an empty heading behind.
    await expect(page.getByRole("heading", { name: "Suggestions" })).toHaveCount(0);

    await page.screenshot(shot("05-profile"));
  });

  test("level history renders each of the person's own past months, most recent emphasised", async ({ page }) => {
    // Grace runs 70 (abr) → 74 (may) → 81 (jun) — the chart carries a plain
    // human label (design system default), not a data dump, so the individual
    // values are checked as visible bar-column text instead of the aria-label.
    await page.goto(SEEDED);
    await page.getByRole("button", { name: /Grace Hopper/ }).click();

    const chart = page.getByRole("img", { name: /Grace Hopper's AQ/ });
    await expect(chart).toBeVisible();
    for (const value of ["70", "74", "81"]) {
      await expect(chart.getByText(value, { exact: true })).toBeVisible();
    }
  });

  test("back returns to the board", async ({ page }) => {
    await page.goto(SEEDED);
    await page.getByRole("button", { name: /Ada Lovelace/ }).click();
    await page.getByRole("link", { name: "← Team" }).click();
    await expect(page.getByRole("heading", { name: "People", exact: true })).toBeVisible();
  });

  test("a person with a single window still gets a level chart, not a crash", async ({ page }) => {
    await page.goto(SEEDED);
    await page.getByRole("button", { name: /Katherine J\./ }).click();

    await expect(page.getByRole("heading", { name: "Level over time" })).toBeVisible();
    await expect(page.getByRole("img", { name: /Katherine J\.'s AQ/ })).toBeVisible();

    await page.screenshot(shot("05-profile-single-window"));
  });

  test("unknown people and windows 404 instead of rendering an empty report", async ({ page }) => {
    for (const path of ["/p/9999/2026-06", "/p/3/2026-01", "/p/not-a-number/2026-06"]) {
      const res = await page.goto(`${SEEDED}${path}`);
      expect(res?.status(), path).toBe(404);
    }
  });

  test("each pillar says what it is and points at the axis that loses the most points", async ({ page }) => {
    await page.goto(SEEDED);
    await page.getByRole("button", { name: /Grace Hopper/ }).click();

    await expect(page.getByText(/^The quality of how work is done/)).toBeVisible();
    // Grace's Craft axes: Verification loses 10.2 of 47, Compounding 7.7, Context Intelligence 7.0.
    const rows = page.getByRole("button", { name: /^(Verification|Compounding|Context intelligence)\b.*what it measures/ });
    await expect(rows).toHaveText([/^Start here\s*Verification/, /^Compounding/, /^Context intelligence/]);
  });

  test("an axis opens a sheet with its level, next move, measured terms and docs link", async ({ page }) => {
    await page.goto(SEEDED);
    await page.getByRole("button", { name: /Grace Hopper/ }).click();

    const row = page.getByRole("button", { name: "Verification, start here: what it measures and how to improve" });
    await row.click();
    const sheet = page.getByRole("dialog", { name: "Verification" });
    await expect(sheet).toBeVisible();
    await expect(sheet.getByText(/^Verification measures the share of eligible change sessions/)).toBeVisible();
    // 36.8 of 47 points is a fill of 78: Advanced.
    await expect(sheet.getByRole("list", { name: "Level on Verification: 78 of 100, Advanced" })).toBeVisible();
    await expect(sheet.getByText("Advanced · you are here")).toBeVisible();
    await expect(sheet.getByText("Changes are tested and often reviewed.")).toBeVisible();
    await expect(sheet.getByText("Your next move")).toBeVisible();
    await expect(sheet.getByText("Review every non-trivial change.")).toBeVisible();
    const testCoverage = sheet.getByRole("listitem").filter({ hasText: "Test coverage" });
    await expect(testCoverage).toContainText("78%");
    await expect(sheet.getByRole("link", { name: "How Verification is scored →" })).toHaveAttribute(
      "href",
      "https://xmartlabs.github.io/gnomon/metrics/craft/verification/",
    );
    await page.screenshot({ path: "test-results/flows/05-profile-axis-sheet.png", animations: "disabled" });

    await sheet.getByRole("button", { name: "Close" }).click();
    await expect(sheet).toBeHidden();
    await expect(row).toBeFocused();

    await row.click();
    await expect(sheet).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(sheet).toBeHidden();
  });

  test("selecting text and releasing over the backdrop keeps the sheet; a backdrop click closes it", async ({ page }) => {
    await page.goto(SEEDED);
    await page.getByRole("button", { name: /Grace Hopper/ }).click();
    await page.getByRole("button", { name: "Verification, start here: what it measures and how to improve" }).click();
    const sheet = page.getByRole("dialog", { name: "Verification" });
    await expect(sheet).toBeVisible();

    const box = (await sheet.getByText(/^Verification measures the share/).boundingBox())!;
    await page.mouse.move(box.x + box.width - 4, box.y + 4);
    await page.mouse.down();
    await page.mouse.move(40, box.y + 4, { steps: 8 });
    await page.mouse.up();
    await expect(sheet).toBeVisible();

    await page.mouse.click(40, 200);
    await expect(sheet).toBeHidden();
  });

  test("an axis at the top has no next move, and a term the upload lacks says so", async ({ page }) => {
    await page.goto(SEEDED);
    await page.getByRole("button", { name: /Grace Hopper/ }).click();

    await page.getByRole("button", { name: /^Orchestration: what it measures/ }).click();
    const sheet = page.getByRole("dialog", { name: "Orchestration" });
    await expect(sheet.getByText("Elite · you are here")).toBeVisible();
    await expect(sheet.getByText("Your next move")).toHaveCount(0);
    await expect(sheet.getByRole("listitem").filter({ hasText: "Team sessions" })).toContainText("Not in this upload");
  });
});
