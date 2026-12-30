/**
 * Apps on phones (ADR-0105) in the phone profiles of Chromium and WebKit: the
 * console's production build in the gateway's frame, a block app in its sandbox.
 *
 * What only a device can show is not claimed here: the entry on the home
 * screen, the start from it, the insets of notch and home indicator, and the
 * camera of the phone.
 */
import AxeBuilder from "@axe-core/playwright";
import { expect, type Locator, type Page, test } from "@playwright/test";
import { join } from "node:path";

import { HIDDEN, ORDERS, PHONE_ORIGIN, STOCK } from "./config.ts";
import { open, signIn } from "./helpers.ts";

test.use({ locale: "de-DE" });

const TEXT = {
  de: { title: "Aufträge für Fahrer", nav: "Seiten", orders: "Aufträge", create: "Neuer Auftrag", more: "Mehr", help: "Hilfe", add: "Als App auf dem Handy speichern", dialog: "App auf dem Handy", customer: "Kunde", edit: "Bearbeiten", sort: "Sortieren nach", refresh: "Aktualisieren", automatic: "Automatisch aktualisieren", off: "aus" },
  en: { title: "Aufträge für Fahrer", nav: "Screens", orders: "Orders", create: "New order", more: "More", help: "Help", add: "Save as an app on the phone", dialog: "App on the phone", customer: "Customer", edit: "Edit", sort: "Sort by", refresh: "Refresh", automatic: "Refresh automatically", off: "off" },
} as const;

/** Screenshots for people, only when asked for: PAPAIA_STUDIO_E2E_PHONE_SHOTS=<folder>. */
async function shot(page: Page, name: string): Promise<void> {
  const folder = process.env["PAPAIA_STUDIO_E2E_PHONE_SHOTS"];
  if (folder !== undefined) await page.screenshot({ path: join(folder, `${test.info().project.name}-${name}.png`) });
}

async function violations(page: Page): Promise<string[]> {
  const { violations: found } = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]).analyze();
  return found.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(" ")).join(" | ")}`);
}

for (const lang of ["de", "en"] as const) {
  const text = TEXT[lang];

  test.describe(lang, () => {
    // The app takes its language from the browser, the console from the frame.
    test.use({ locale: lang === "de" ? "de-DE" : "en-GB" });

    test("the app fills the phone and its navigation is at the lower edge", async ({ page, browserName }) => {
      const frame = await open(page, lang);
      const height = page.viewportSize()?.height ?? 0;
      // One page of the height that is there: only the app scrolls.
      expect(await page.evaluate(() => document.documentElement.scrollHeight - window.innerHeight)).toBeLessThanOrEqual(0);
      await expect(page.locator(".pk-page-header")).toBeHidden();
      await expect(page.getByRole("heading", { level: 1 })).toHaveCount(1);
      const nav = frame.getByRole("navigation", { name: text.nav });
      const box = await nav.locator("ul").boundingBox();
      expect(Math.abs((box?.y ?? 0) + (box?.height ?? 0) - height)).toBeLessThanOrEqual(1);
      const tabs = nav.getByRole("button");
      await expect(tabs).toHaveCount(5);
      for (const tab of await tabs.all()) {
        const size = await tab.boundingBox();
        expect(Math.min(size?.width ?? 0, size?.height ?? 0)).toBeGreaterThanOrEqual(44);
      }
      // One line: refresh, the age of the figures, and the automatic refresh behind a button.
      const bar = frame.locator(".pb-data-bar");
      expect((await bar.boundingBox())?.height ?? 99).toBeLessThanOrEqual(48);
      const refresh = bar.getByRole("button", { name: text.refresh, exact: true });
      expect((await refresh.boundingBox())?.width ?? 0).toBeGreaterThanOrEqual(44);
      const automatic = bar.getByRole("button", { name: `${text.automatic}: ${text.off}` });
      // Safari leaves buttons out of the Tab order unless a setting asks for them, so only Chromium proves the order.
      const next = async (target: Locator): Promise<void> => {
        if (browserName === "webkit") await target.focus();
        else await page.keyboard.press("Tab");
        await expect(target).toBeFocused();
      };
      await refresh.focus();
      await next(automatic);
      const choice = bar.getByRole("combobox", { name: text.automatic });
      await expect(choice).toBeHidden();
      await page.keyboard.press("Enter");
      await next(choice);
      expect((await choice.boundingBox())?.height ?? 0).toBeGreaterThanOrEqual(44);
      await automatic.click();
      await expect(choice).toBeHidden();
      expect(await violations(page)).toEqual([]);
      await shot(page, `${lang}-overview`);
    });

    test("tables are cards that need no sideways scrolling, and the bar stays while one reads", async ({ page }) => {
      const frame = await open(page, lang);
      const nav = frame.getByRole("navigation", { name: text.nav });
      await nav.getByRole("button", { name: text.orders, exact: true }).click();
      const table = frame.getByRole("table");
      await expect(table.getByRole("row")).toHaveCount(12);
      await expect(table.getByRole("rowheader", { name: "Baustoffe Donau GmbH" }).first()).toBeVisible();
      const root = frame.locator("html");
      expect(await root.evaluate((html) => html.scrollWidth - html.clientWidth)).toBeLessThanOrEqual(0);
      expect(await frame.locator(".pb-table-wrap").evaluate((wrap) => wrap.scrollWidth - wrap.clientWidth)).toBeLessThanOrEqual(0);
      // Every value stands with the label of its column.
      expect(await table.locator("tbody tr").first().locator("[data-label]").evaluateAll((cells) => cells.map((cell) => getComputedStyle(cell, "::before").content))).toContain(`"${text.customer}"`);
      await frame.getByLabel(text.sort, { exact: true }).selectOption("-pallets");
      const pallets = (await table.locator("tbody tr td:nth-child(5)").allTextContents()).map(Number);
      expect(pallets).toEqual([...pallets].sort((a, b) => b - a));
      await shot(page, `${lang}-orders`);
      const before = await nav.locator("ul").boundingBox();
      await root.evaluate((html) => {
        html.scrollTop = html.scrollHeight / 2;
      });
      expect(await nav.locator("ul").boundingBox()).toEqual(before);
      expect(await violations(page)).toEqual([]);
      // Another screen starts at its top.
      await nav.getByRole("button", { name: text.create }).click();
      await expect.poll(() => root.evaluate((html) => html.scrollTop)).toBe(0);
    });

    test("fields do not make the page zoom, and the bar never covers the one in use", async ({ page }) => {
      const frame = await open(page, lang);
      await frame.getByRole("navigation").getByRole("button", { name: text.create }).click();
      const fields = frame.locator("form :is(input, select, textarea)");
      await expect(fields.first()).toBeVisible();
      // Nothing to refresh on a screen that only takes entries.
      await expect(frame.locator(".pb-data-bar")).toBeHidden();
      await shot(page, `${lang}-form-top`);
      for (const size of await fields.evaluateAll((all) => all.map((field) => parseFloat(getComputedStyle(field).fontSize)))) expect(size).toBeGreaterThanOrEqual(16);
      const submit = frame.locator("form button[type=submit]");
      await submit.focus();
      const bar = await frame.locator(".pb-nav ul").boundingBox();
      const button = await submit.boundingBox();
      expect((button?.y ?? 0) + (button?.height ?? 0)).toBeLessThanOrEqual((bar?.y ?? 0) + 1);
      await shot(page, `${lang}-form`);
    });

    test("screens without a place in the bar are behind the last entry", async ({ page }) => {
      const frame = await open(page, lang);
      const nav = frame.getByRole("navigation", { name: text.nav });
      await expect(nav.getByRole("button", { name: text.help })).toBeHidden();
      await nav.getByRole("button", { name: text.more }).click();
      await expect(nav.getByRole("button", { name: text.help })).toBeVisible();
      await shot(page, `${lang}-more`);
      expect(await violations(page)).toEqual([]);
      await nav.getByRole("button", { name: text.help }).click();
      await expect(frame.getByRole("heading", { name: text.help }).first()).toBeVisible();
      await expect(nav.getByRole("button", { name: text.help })).toBeHidden();
    });

    test("the way to the home screen is explained", async ({ page }) => {
      await open(page, lang);
      await page.locator(".frame-bar__details-button").click();
      await page.getByRole("button", { name: text.add }).click();
      const dialog = page.getByRole("dialog", { name: text.dialog });
      await expect(dialog.getByRole("listitem")).toHaveCount(3);
      await expect(dialog.getByText("Aufträge", { exact: true })).toBeVisible();
      // The symbol is really there.
      await expect.poll(() => dialog.locator("img").evaluate((image: HTMLImageElement) => image.naturalWidth)).toBe(192);
      // Axe judges the colours of the finished dialog, not of its entrance.
      await dialog.evaluate((node) => Promise.all(node.getAnimations({ subtree: true }).map((animation) => animation.finished)));
      await shot(page, `${lang}-home-screen`);
      expect(await violations(page)).toEqual([]);
    });
  });
}

test("at 320 px nothing needs sideways scrolling", async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 568 });
  const frame = await open(page, "de");
  for (const name of [TEXT.de.orders, TEXT.de.create]) {
    await frame.getByRole("navigation").getByRole("button", { name, exact: true }).click();
    expect(await frame.locator("html").evaluate((html) => html.scrollWidth - html.clientWidth)).toBeLessThanOrEqual(0);
  }
  expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(0);
});

for (const width of [320, 360, 393]) {
  test(`labels of the bar end between words at ${String(width)} px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 640 });
    await signIn(page, "de");
    const lines = async (): Promise<{ readonly word: string; readonly fits: boolean; readonly lines: number }[]> => {
      const nav = page.frameLocator("iframe.runner__frame").getByRole("navigation");
      await expect(nav).toBeVisible({ timeout: 20_000 });
      // Nothing is cut off, neither in the bar nor to the side.
      expect(await nav.locator(".pb-tab-text").evaluateAll((all) => all.filter((node) => node.scrollHeight > node.clientHeight + 1 || node.scrollWidth > node.clientWidth + 1).map((node) => node.textContent))).toEqual([]);
      return nav.locator(".pb-tab-word").evaluateAll((all) =>
        all
          .filter((node) => node.getClientRects().length > 0)
          .map((node) => {
            const place = node.parentElement?.clientWidth ?? 0;
            const height = node.getBoundingClientRect().height;
            (node as HTMLElement).style.cssText = "white-space:nowrap;max-width:none;hyphens:none";
            const natural = node.getBoundingClientRect();
            (node as HTMLElement).style.cssText = "";
            return { word: node.textContent, fits: natural.width <= place, lines: Math.round(height / natural.height) };
          }),
      );
    };
    for (const slug of [ORDERS.slug, STOCK.slug]) {
      await page.goto(`${PHONE_ORIGIN}/a/${slug}/`);
      const words = await lines();
      expect(words.filter((word) => word.fits && word.lines !== 1)).toEqual([]);
      expect(words.some((word) => word.fits)).toBe(true);
      await shot(page, `de-labels-${slug}-${String(width)}`);
    }
  });
}

test("on a wide screen the tabs stay on top and the table stays a table", async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 800 });
  const frame = await open(page, "de");
  await frame.getByRole("navigation").getByRole("button", { name: TEXT.de.orders, exact: true }).click();
  await expect(frame.getByRole("columnheader", { name: /Kunde/u })).toBeVisible();
  await expect(frame.getByLabel(TEXT.de.sort, { exact: true })).toBeHidden();
  await expect(frame.getByRole("combobox", { name: TEXT.de.automatic })).toBeVisible();
  await expect(frame.getByRole("button", { name: TEXT.de.refresh, exact: true })).toHaveText(TEXT.de.refresh);
  await expect(frame.locator(".pb-data-more, .pb-bar-mark").first()).toBeHidden();
  await expect(frame.getByRole("navigation").getByRole("button")).toHaveCount(6);
  const [nav, main] = [await frame.getByRole("navigation").boundingBox(), await frame.getByRole("main").boundingBox()];
  expect((nav?.y ?? 0) + (nav?.height ?? 0)).toBeLessThanOrEqual(main?.y ?? 0);
  await expect(page.locator(".pk-page-header")).toBeVisible();
});

test("a photo goes through the shell's dialog", async ({ page }) => {
  const frame = await open(page, "de");
  await frame.getByRole("navigation").getByRole("button", { name: TEXT.de.create }).click();
  await frame.locator(".pb-photo button").first().click();
  const dialog = page.getByRole("dialog", { name: /Foto für/u });
  await expect(dialog).toBeVisible();
  await dialog.getByTestId("capture-file").setInputFiles(join(import.meta.dirname, "..", "full-stack", "fixtures", "photo-with-gps.jpg"));
  await dialog.getByRole("button", { name: "Foto verwenden" }).click();
  await expect(dialog).toBeHidden();
  await expect(frame.locator(".pb-photo-status")).not.toBeEmpty();
});

test("the manifest reveals an app only to people who may open it", async ({ page, request }) => {
  const manifest = (id: string): string => `${PHONE_ORIGIN}/api/v1/apps/${id}/manifest.webmanifest`;
  expect((await request.get(manifest(ORDERS.id))).status()).toBe(401);
  await signIn(page, "de");
  expect((await page.request.get(manifest(HIDDEN.id))).status()).toBe(404);
  // The document of an app the person may not open names neither the app nor a manifest.
  await page.goto(`${PHONE_ORIGIN}/a/${HIDDEN.slug}/`);
  await expect(page.locator(".launch-failure")).toBeVisible();
  await expect(page.locator('link[rel="manifest"]')).toHaveCount(0);
  await expect(page.locator('meta[name="apple-mobile-web-app-title"]')).toHaveCount(0);
  expect(await page.content()).not.toContain("Geheimer Plan");
});

test("the linked manifest is read without the session, as WebKit reads it", async ({ page, request }) => {
  await open(page, "de");
  const link = page.locator('link[rel="manifest"]');
  expect(await link.getAttribute("crossorigin")).toBeNull();
  const href = await link.evaluate((node) => (node as HTMLLinkElement).href);
  // `request` carries no cookie of the page.
  const answer = await request.get(href);
  expect(answer.status()).toBe(200);
  expect(answer.headers()["content-type"]).toContain("application/manifest+json");
  expect(await answer.json()).toMatchObject({ id: `/run/${ORDERS.id}`, name: "Aufträge", start_url: "/a/orders/", display: "standalone" });
  await expect(page.locator('meta[name="apple-mobile-web-app-title"]')).toHaveAttribute("content", "Aufträge");
});

test("an open app asks for the whole screen and names itself for the home screen", async ({ page }) => {
  await open(page, "de");
  // The kit's document does not ask for it; without it every safe-area inset is zero.
  await expect(page.locator('meta[name="viewport"]')).toHaveAttribute("content", /viewport-fit=cover/u);
  await expect(page.locator('meta[name="viewport"]')).toHaveCount(1);
  await expect(page.locator('meta[name="apple-mobile-web-app-capable"]')).toHaveAttribute("content", "yes");
  await expect(page.locator('meta[name="mobile-web-app-capable"]')).toHaveAttribute("content", "yes");
  await expect(page.locator('meta[name="apple-mobile-web-app-status-bar-style"]')).toHaveAttribute("content", "default");
  // The colour of the symbol, as in the manifest.
  const manifest = await (await page.request.get(await page.locator('link[rel="manifest"]').evaluate((node) => (node as HTMLLinkElement).href))).json() as { readonly theme_color: string };
  await expect(page.locator('meta[name="theme-color"]')).toHaveAttribute("content", manifest.theme_color);
  // The page itself still fits: insets of zero change nothing in an emulator.
  expect(await page.evaluate(() => document.documentElement.scrollHeight - window.innerHeight)).toBeLessThanOrEqual(0);
});

test.describe("on a computer", () => {
  test.use({ userAgent: "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/143.0.0.0 Safari/537.36", viewport: { width: 1280, height: 800 }, isMobile: false, hasTouch: false });

  test("a QR code leads to the phone", async ({ page }) => {
    await open(page, "de");
    await page.getByRole("button", { name: "Als App auf dem Handy speichern" }).click();
    const dialog = page.getByRole("dialog", { name: TEXT.de.dialog });
    await expect(dialog.getByRole("img", { name: `QR-Code mit der Adresse ${PHONE_ORIGIN}/a/${ORDERS.slug}/` })).toBeVisible();
    await dialog.evaluate((node) => Promise.all(node.getAnimations({ subtree: true }).map((animation) => animation.finished)));
    await shot(page, "de-computer");
    expect(await violations(page)).toEqual([]);
  });
});
