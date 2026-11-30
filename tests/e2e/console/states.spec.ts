/**
 * State pages of the console (STU-33, PLT-73, PLT-76 patterns 6 to 8) in the
 * production build with the smoke server's fixed API: the empty catalog and
 * task list, the failures of the situations the gateway reports, and the page
 * "not found or not permitted". Each page is checked for the structure of its
 * pattern and photographed in light and dark mode at the project's viewport
 * (desktop and Pixel 7); the images are attached to the report.
 */
import { expect, test, type Page, type TestInfo } from "@playwright/test";

import { CONSOLE_ORIGIN } from "./config.ts";

const CORRELATION_ID = "0193f2c4-7d1e-7a00-8000-00000000c0de";

const FAILURES = [
  "source-stopped",
  "right-missing",
  "data-stopped",
  "model-unavailable",
  "tool-changed",
  "kill-switch",
  "maintenance",
  "server-error",
] as const;

async function withState(page: Page, state: string): Promise<void> {
  await page.context().addCookies([{ name: "smoke_state", value: state, url: CONSOLE_ORIGIN }]);
}

test.beforeEach(async ({ page }) => {
  // The guided tour would cover the state in the images.
  await page.addInitScript(() => {
    window.localStorage.setItem("papaia-studio.tour.autostart", "off");
  });
});

async function shoot(page: Page, info: TestInfo, name: string): Promise<void> {
  for (const scheme of ["light", "dark"] as const) {
    await page.emulateMedia({ colorScheme: scheme });
    const file = info.outputPath(`${name}-${info.project.name}-${scheme}.png`);
    await page.screenshot({ path: file, fullPage: true });
    await info.attach(`${name} (${scheme})`, { path: file, contentType: "image/png" });
  }
}

test("the empty catalog says what appears there and offers one action", async ({ page }, info) => {
  await withState(page, "empty");
  await page.goto("/catalog");
  const empty = page.locator(".pk-empty[data-pk-state=empty]");
  await expect(empty).toBeVisible({ timeout: 20_000 });
  await expect(empty.locator("p")).toHaveCount(1);
  expect(await empty.locator("a, button").count()).toBeLessThanOrEqual(1);
  await shoot(page, info, "catalog-empty");
});

test("a person who may not build gets one action in the empty catalog too", async ({ page }, info) => {
  await withState(page, "empty-reader");
  await page.goto("/catalog");
  const empty = page.locator(".pk-empty[data-pk-state=empty]");
  await expect(empty).toBeVisible({ timeout: 20_000 });
  await expect(empty.locator("a, button")).toHaveCount(1);
  await expect(empty.locator("a")).toHaveAttribute("href", "/tasks");
  await shoot(page, info, "catalog-empty-reader");
});

test("a catalog read that hangs says it is slow and gives up after 30 s", async ({ page }, info) => {
  test.setTimeout(90_000);
  await withState(page, "hang");
  await page.goto("/catalog");
  await expect(page.getByText("Das dauert länger als üblich.")).toBeVisible({ timeout: 20_000 });
  await shoot(page, info, "catalog-slow");
  const message = page.locator(".pk-error[role=alert]");
  await expect(message).toBeVisible({ timeout: 30_000 });
  await expect(message.locator("[data-pk-part=what]")).toContainText("Die Daten konnten nicht geladen werden.");
  await expect(message.getByRole("button", { name: "Erneut versuchen" })).toBeVisible();
  await shoot(page, info, "catalog-load-timeout");
});

test("the empty task list says what appears there and offers one action", async ({ page }, info) => {
  await withState(page, "empty");
  await page.goto("/tasks");
  const empty = page.locator(".pk-empty[data-pk-state=empty]");
  await expect(empty).toBeVisible({ timeout: 20_000 });
  await expect(empty.locator("p")).toHaveCount(1);
  await expect(empty.locator("a, button")).toHaveCount(1);
  await shoot(page, info, "tasks-empty");
});

for (const failure of FAILURES) {
  test(`${failure}: a message in three parts with the reference of the log`, async ({ page }, info) => {
    await withState(page, failure);
    await page.goto("/catalog");
    const message = page.locator(".pk-error[role=alert]");
    await expect(message).toBeVisible({ timeout: 20_000 });
    const parts = await message.locator(":scope > p").evaluateAll((nodes) => nodes.map((n) => n.getAttribute("data-pk-part")));
    expect(parts).toEqual(["what", "todo", "id"]);
    await expect(message.locator("[data-pk-part=id] code")).toHaveText(CORRELATION_ID);
    await expect(message).not.toContainText(/Traceback|KeyError|app_id|\b[45]\d\d\b/u);
    await shoot(page, info, `catalog-${failure}`);
  });
}

test("an unknown address shows the state page with the kit texts", async ({ page }, info) => {
  await page.goto("/does-not-exist");
  const state = page.locator(".pk-state-page[data-pk-state=not_found]");
  await expect(state).toBeVisible({ timeout: 20_000 });
  await expect(state.locator("h1")).toHaveText("Nicht gefunden oder nicht erlaubt");
  await shoot(page, info, "not-found");
});
