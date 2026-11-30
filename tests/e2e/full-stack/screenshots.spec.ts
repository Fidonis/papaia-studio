/**
 * Documentation screenshots of every console page: light and dark, desktop
 * and mobile, per user-interface language, written to
 * docs/screenshots/<locale>/<page>-<scheme>-<device>.png (C8).
 * `PAPAIA_STUDIO_E2E_SCREENSHOT_LOCALES` lists the languages (comma separated,
 * default `en`); the German guides link the `de` set.
 *
 * Runs only with PAPAIA_STUDIO_E2E_SCREENSHOTS=1 and only in Chromium (the pages
 * look the same in every engine; one set is enough). The stack must hold
 * synthetic data only: the development realm's fictitious people, the demo
 * connector and the apps the full-stack flow creates. Never point this at a
 * deployment with real data, the images are committed to the repository.
 */
import { mkdirSync } from "node:fs";
import { join } from "node:path";

import { expect, test, type Page } from "@playwright/test";

import { Api, CONSOLE_ROUTES, REPO_ROOT, requireStack, signIn, USERS, type DevUser } from "./stack.ts";

const LOCALES = (process.env["PAPAIA_STUDIO_E2E_SCREENSHOT_LOCALES"] ?? "en")
  .split(",")
  .map((locale) => locale.trim())
  .filter((locale) => /^[a-z]{2}$/u.test(locale));
/** Browser locale per UI language: the console follows the browser's preferred language. */
const BROWSER_LOCALE: Record<string, string> = { de: "de-DE", en: "en-US" };
const outDir = (locale: string): string => join(REPO_ROOT, "docs", "screenshots", locale);
const DEVICES = {
  desktop: { width: 1440, height: 900 },
  mobile: { width: 390, height: 844 },
} as const;

test.describe.configure({ timeout: 300_000 });

test.beforeAll(({ browserName }) => {
  test.skip(process.env["PAPAIA_STUDIO_E2E_SCREENSHOTS"] !== "1", "set PAPAIA_STUDIO_E2E_SCREENSHOTS=1 to refresh docs/screenshots");
  test.skip(browserName !== "chromium", "one engine is enough for documentation images");
  requireStack();
  for (const locale of LOCALES) {
    mkdirSync(outDir(locale), { recursive: true });
  }
});

async function settle(page: Page): Promise<void> {
  await expect(page.locator("main h1").first()).toBeVisible({ timeout: 20_000 });
  await page.waitForLoadState("networkidle");
  await expect(page.locator('[aria-busy="true"]')).toHaveCount(0, { timeout: 15_000 });
  // Let entrance transitions finish so images are stable.
  await page.waitForTimeout(400);
}

const byUser = new Map<DevUser, { path: string; name: string }[]>();
for (const route of CONSOLE_ROUTES) {
  byUser.set(route.user, [...(byUser.get(route.user) ?? []), route]);
}

for (const locale of LOCALES) {
  for (const [device, viewport] of Object.entries(DEVICES)) {
    for (const scheme of ["light", "dark"] as const) {
      const browserLocale = BROWSER_LOCALE[locale] ?? locale;
      for (const [user, routes] of byUser) {
        test(`screenshots ${locale} ${device} ${scheme} as ${user}`, async ({ browser }) => {
          const page = await signIn(browser, user, { colorScheme: scheme, viewport, locale: browserLocale });
          for (const route of routes) {
            await page.goto(route.path);
            await settle(page);
            await expect(page.locator("html")).toHaveAttribute("lang", new RegExp(`^${locale}`, "u"));
            await page.screenshot({ path: join(outDir(locale), `${route.name}-${scheme}-${device}.png`), animations: "disabled" });
          }
          await page.context().close();
        });
      }

      test(`screenshots ${locale} ${device} ${scheme} runner`, async ({ browser }) => {
        const page = await signIn(browser, USERS.hrUser, { colorScheme: scheme, viewport, locale: browserLocale });
        const catalog = await new Api(page).json<{ items: { slug: string }[] }>("GET", "/api/v1/apps?view=catalog&q=Records%20probe");
        const slug = catalog.items[0]?.slug;
        test.skip(slug === undefined, "run full-stack.spec.ts first so a probe app exists");
        await page.goto(`/a/${slug ?? ""}`);
        await expect(page.frameLocator('iframe[name^="ty:"]').locator("body")).toHaveAttribute("data-ready", "true", { timeout: 30_000 });
        await page.waitForTimeout(400);
        await page.screenshot({ path: join(outDir(locale), `runner-${scheme}-${device}.png`), animations: "disabled" });
        await page.context().close();
      });
    }
  }
}
