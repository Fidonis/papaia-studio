/**
 * Console smoke without the Compose stack (ADR-0064): the production build
 * with a fixed API (`console/server.ts`). Every route is audited with axe
 * (WCAG 2.0 to 2.2 A and AA) in light and dark mode, and must reflow at
 * 320 px without horizontal scrolling (WCAG 1.4.10).
 */
import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";

import { CONSOLE_ORIGIN } from "./config.ts";

// Without the frame the console speaks the language of the browser; the names below are German.
test.use({ locale: "de-DE" });

const TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"];

const ROUTES = ["/", "/catalog", "/me/reports", "/apps/new", "/qualification", "/me/data"] as const;

/** Waits until the page heading is there and nothing is loading any more. */
async function settle(page: Page): Promise<void> {
  await expect(page.locator("main h1").first()).toBeVisible({ timeout: 20_000 });
  await page.waitForLoadState("networkidle");
  await expect(page.locator('[aria-busy="true"]')).toHaveCount(0, { timeout: 15_000 });
}

async function audit(page: Page): Promise<string[]> {
  // Colours count once everything has faded in; a dialog that is still half transparent has no contrast.
  await page.evaluate(() => Promise.all(document.getAnimations().filter((a) => a.effect?.getComputedTiming().iterations !== Infinity).map((a) => a.finished.catch(() => undefined))));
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

test.describe("approvals, as an administrator", () => {
  test.beforeEach(async ({ page }) => {
    await page.context().addCookies([{ name: "smoke_state", value: "admin", url: CONSOLE_ORIGIN }]);
    await page.addInitScript(() => {
      window.localStorage.setItem("papaia-studio.tour.autostart", "off");
    });
    await page.goto("/admin/approvals");
    await settle(page);
    await expect(page.getByRole("heading", { name: "Wer stimmt zu?" })).toBeVisible();
  });

  for (const scheme of ["light", "dark"] as const) {
    test(`has no serious axe violations (${scheme})`, async ({ page }, info) => {
      await page.emulateMedia({ colorScheme: scheme });
      expect(await audit(page)).toEqual([]);
      await info.attach(`approvals (${scheme})`, { body: await page.screenshot({ fullPage: true }), contentType: "image/png" });
      // The summary before saving is a page of its own for a reader.
      await page.getByRole("button", { name: "Einfach", exact: true }).click();
      const sensitive = page.getByRole("region", { name: /^Persönliche oder vertrauliche Daten/u });
      await sensitive.getByRole("combobox", { name: "Person, Gruppe oder Rolle suchen" }).click();
      await sensitive.getByRole("option", { name: /Informationssicherheit/u }).click();
      await page.getByRole("button", { name: "Änderung ansehen und speichern" }).click();
      await expect(page.getByRole("dialog", { name: "Das ändert sich" })).toBeVisible();
      expect(await audit(page)).toEqual([]);
    });
  }

  test("works with the keyboard alone", async ({ page }) => {
    const team = page.getByRole("region", { name: "Für ein Team" });
    await team.getByRole("radio", { name: "Sofort nutzbar, danach prüfen" }).focus();
    await page.keyboard.press("ArrowDown");
    await expect(team.getByRole("radio", { name: "Ja, vor der Nutzung" })).toBeChecked();
    const search = team.getByRole("combobox").first();
    await search.focus();
    await page.keyboard.type("Datenschutz");
    await page.keyboard.press("Enter");
    const chip = team.getByRole("button", { name: /^Datenschutzbeauftragte Person entfernen/u });
    await expect(chip).toBeVisible();
    await chip.focus();
    await page.keyboard.press("Enter");
    await expect(chip).toHaveCount(0);
    // The focus stays at the list of names instead of jumping to the top.
    await expect(team.getByRole("group", { name: /Wer gibt frei/u }).first()).toBeFocused();
  });

  test("reflows at 320 px", async ({ page }, info) => {
    await page.setViewportSize({ width: 320, height: 640 });
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    await info.attach("approvals (320 px)", { body: await page.screenshot({ fullPage: true }), contentType: "image/png" });
    expect(overflow).toBeLessThanOrEqual(0);
  });
});

test("a failed submit focuses the error summary", async ({ page }) => {
  await page.goto("/apps/new");
  await settle(page);
  await page.getByRole("button", { name: "Ähnliche Apps prüfen" }).click();
  await expect(page.getByRole("alert", { name: /Bitte korrigieren Sie 2 Angaben/u })).toBeFocused();
});
