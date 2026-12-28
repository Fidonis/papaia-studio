import { expect, type FrameLocator, type Page } from "@playwright/test";

import { ORDERS, PHONE_ORIGIN, SESSION } from "./config.ts";

export type Lang = "de" | "en";

export async function signIn(page: Page, lang: Lang): Promise<void> {
  await page.context().addCookies([{ name: SESSION, value: lang, url: PHONE_ORIGIN, sameSite: "Lax" }]);
}

export async function open(page: Page, lang: Lang): Promise<FrameLocator> {
  await signIn(page, lang);
  await page.goto(`${PHONE_ORIGIN}/a/${ORDERS.slug}/`);
  const frame = page.frameLocator("iframe.runner__frame");
  await expect(frame.locator(".pb-kpi-value").first()).toBeVisible({ timeout: 20_000 });
  return frame;
}
