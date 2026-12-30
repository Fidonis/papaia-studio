/**
 * The builder's starter "driver orders" on a phone (ADR-0105, ADR-0115): every
 * screen at phone width in Chromium's and WebKit's phone profiles, in German and
 * English. Nothing may be wider than the screen, targets are at least 44 px high
 * and fields have type of at least 16 px, so Safari does not zoom.
 */
import { expect, type FrameLocator, type Page, test } from "@playwright/test";

import { DRIVERS, PHONE_ORIGIN } from "./config.ts";
import { type Lang, signIn } from "./helpers.ts";

const SCREENS: Readonly<Record<Lang, readonly string[]>> = {
  de: ["Aufträge für Fahrer", "Meine Aufträge heute", "Neuer Auftrag", "Aufträge zuweisen"],
  en: ["Driver orders", "My orders today", "New order", "Assign orders"],
};

async function openDrivers(page: Page, lang: Lang): Promise<FrameLocator> {
  await signIn(page, lang);
  await page.goto(`${PHONE_ORIGIN}/a/${DRIVERS.slug}/`);
  const frame = page.frameLocator("iframe.runner__frame");
  await expect(frame.locator(".pb-kpi-value").first()).toBeVisible({ timeout: 20_000 });
  return frame;
}

/** What sticks out of the app's page sideways, and targets and fields that are too small. */
async function problems(frame: FrameLocator): Promise<{ wide: string[]; small: string[]; tiny: string[]; scroll: boolean }> {
  return frame.locator("body").evaluate((body) => {
    const width = document.documentElement.clientWidth;
    const name = (node: Element): string => `${node.tagName.toLowerCase()}[${node.getAttribute("type") ?? ""}].${[...node.classList].join(".")} "${(node.textContent || (node.getAttribute("aria-label") ?? "")).trim().slice(0, 30)}" in ${node.parentElement?.className ?? ""}`;
    const shown = (node: Element): boolean => {
      const box = node.getBoundingClientRect();
      const style = getComputedStyle(node);
      return box.width > 0 && box.height > 0 && style.visibility !== "hidden" && node.closest("[hidden],[inert]") === null;
    };
    const all = [...body.querySelectorAll("*")].filter(shown);
    const wide = all.filter((node) => node.getBoundingClientRect().right > width + 1 && getComputedStyle(node).position !== "fixed").map(name);
    const targets = all.filter((node) => node.matches("button, select, input:not([type=hidden]), textarea, a[href], [role=button], [role=tab]"));
    const small = targets.filter((node) => !node.matches("input[type=checkbox], input[type=radio], input[type=file]") && node.getBoundingClientRect().height < 44).map(name);
    const tiny = targets.filter((node) => node.matches("input:not([type=checkbox]):not([type=radio]):not([type=file]), select, textarea") && parseFloat(getComputedStyle(node).fontSize) < 16).map(name);
    return { wide: [...new Set(wide)], small: [...new Set(small)], tiny: [...new Set(tiny)], scroll: document.documentElement.scrollWidth > width };
  });
}

async function everyScreenFits(page: Page, lang: Lang): Promise<void> {
  const frame = await openDrivers(page, lang);
  const nav = frame.getByRole("navigation");
  for (const title of SCREENS[lang]) {
    const direct = nav.getByRole("button", { name: title, exact: true });
    if ((await direct.count()) > 0) await direct.click();
    else {
      await nav.getByRole("button", { name: lang === "de" ? "Mehr" : "More" }).click();
      await frame.getByRole("button", { name: title, exact: true }).last().click();
    }
    await expect(frame.getByRole("main")).toBeVisible();
    await expect(frame.locator(".pb-state-loading")).toHaveCount(0);
    const found = await problems(frame);
    expect(found, `${title}: ${JSON.stringify(found)}`).toEqual({ wide: [], small: [], tiny: [], scroll: false });
    // The page of the shell does not scroll sideways either.
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth)).toBe(true);
  }
}

for (const lang of ["de", "en"] as const) {
  test(`every screen of the starter fits the phone (${lang})`, async ({ page }) => {
    await everyScreenFits(page, lang);
  });
}

test.describe("on the narrowest phones", () => {
  test.use({ viewport: { width: 320, height: 640 } });

  test("every screen of the starter fits at 320 px", async ({ page }) => {
    await everyScreenFits(page, "de");
  });
});
