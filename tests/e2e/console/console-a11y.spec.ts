/**
 * Console smoke without the Compose stack (ADR-0064): the production build
 * with a fixed API (`console/server.ts`). Every route is audited with axe
 * (WCAG 2.0 to 2.2 A and AA) in light and dark mode, and must reflow at
 * 320 px without horizontal scrolling (WCAG 1.4.10).
 */
import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";

const TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"];

const ROUTES = ["/", "/catalog", "/me/reports", "/apps/new", "/qualification", "/me/data"] as const;

/** Waits until the page heading is there and nothing is loading any more. */
async function settle(page: Page): Promise<void> {
  await expect(page.locator("main h1").first()).toBeVisible({ timeout: 20_000 });
  await page.waitForLoadState("networkidle");
  await expect(page.locator('[aria-busy="true"]')).toHaveCount(0, { timeout: 15_000 });
}

async function audit(page: Page): Promise<string[]> {
  const results = await new AxeBuilder({ page }).withTags(TAGS).analyze();
  return results.violations
    .filter((v) => v.impact === "serious" || v.impact === "critical")
    .map((v) => `${v.id} (${v.impact ?? "?"}): ${v.nodes.slice(0, 3).map((n) => n.target.join(" ")).join(" | ")}`);
}

for (const route of ROUTES) {
  for (const scheme of ["light", "dark"] as const) {
    test(`${route} has no serious axe violations (${scheme})`, async ({ page }) => {
      await page.emulateMedia({ colorScheme: scheme });
      await page.goto(route);
      await settle(page);
      expect(await audit(page)).toEqual([]);
    });
  }

  test(`${route} reflows at 320 px`, async ({ page }) => {
    await page.setViewportSize({ width: 320, height: 640 });
    await page.goto(route);
    await settle(page);
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    expect(overflow).toBeLessThanOrEqual(0);
  });
}

test("a failed submit focuses the error summary", async ({ page }) => {
  await page.goto("/apps/new");
  await settle(page);
  await page.getByRole("button", { name: "Ähnliche Apps prüfen" }).click();
  await expect(page.getByRole("alert", { name: /Bitte korrigieren Sie 2 Angaben/u })).toBeFocused();
});
