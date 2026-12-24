/**
 * Kiosk console fixes of the third review round against the running stack.
 *
 * - UI-13: the device form picks apps by name (no raw ids) and caps the idle
 *   time at the API's 600 seconds before sending anything.
 * - UI-12: every kiosk control is at glove size (at least 56 px high): the
 *   enrolment field and button, "Sign in", "Switch person" and both buttons of
 *   the idle warning; the signed-out start page names the device and where it
 *   stands.
 * - UI-02 is proven in the harness (`kiosk-idle.spec.ts`) and the exfiltration
 *   suite (the real prelude), where input inside the frame can be timed.
 */
import { randomInt } from "node:crypto";

import { expect, test, type Locator, type Page } from "@playwright/test";

import { Api, BASE_URL, DEV_PASSWORD, requireStack, signIn, spacedSignIn, templateFiles, USERS } from "./stack.ts";

test.describe.configure({ timeout: 180_000 });

const run = `${Date.now().toString(36)}${randomInt(1296).toString(36)}`;

/** Glove size (UI-12, `--control-kiosk`). */
const KIOSK_MIN_PX = 56;

test.beforeAll(() => {
  requireStack();
});

async function expectGloveSize(target: Locator): Promise<void> {
  await expect(target).toBeVisible();
  // A dialog grows while it opens: its controls have their size at the end.
  await expect.poll(async () => (await target.boundingBox())?.height ?? 0).toBeGreaterThanOrEqual(KIOSK_MIN_PX - 0.5);
}

/** A released-or-not app with a unique name, created by an author. */
async function authorApp(browser: Parameters<typeof signIn>[0], browserName: string): Promise<{ id: string; name: string }> {
  const page = await signIn(browser, USERS.authorQ2);
  const author = new Api(page);
  const name = `Kiosk checklist ${browserName} ${run}`;
  const slug = `kiosk-${browserName}-${run}`.slice(0, 40);
  const app = await author.json<{ id: string }>("POST", "/api/v1/apps", { slug, name, team: "purchasing", files: templateFiles("checklist"), via: "ui" });
  await page.context().close();
  return { id: app.id, name };
}

test("UI-13: the device form picks apps by name and caps the idle time at 600 seconds", async ({ browser, browserName }) => {
  const app = await authorApp(browser, browserName);
  const adminPage = await signIn(browser, USERS.admin);
  const admin = new Api(adminPage);
  await adminPage.goto("/admin/kiosk-devices");
  await adminPage.getByRole("button", { name: "Add device" }).click();
  const dialog = adminPage.getByRole("dialog", { name: "Add kiosk device" });
  const deviceName = `Picker ${browserName} ${run}`;
  await dialog.getByRole("textbox", { name: /^Name/u }).fill(deviceName);
  // No textarea for raw ids any more.
  await expect(dialog.getByRole("textbox", { name: /Allowed apps/u })).toHaveCount(0);
  const picker = dialog.getByRole("combobox", { name: /Allowed apps/u });
  await picker.fill(app.name);
  await dialog.getByRole("option", { name: new RegExp(app.name, "u") }).click();
  const chosen = dialog.getByRole("list", { name: "Selected apps" });
  await expect(chosen.getByText(app.name, { exact: true })).toBeVisible();
  await expect(chosen.getByText(app.id)).toHaveCount(0);

  const idle = dialog.getByRole("spinbutton", { name: /inactivity/u });
  await idle.fill("900");
  await dialog.getByRole("button", { name: "Save" }).click();
  await expect(dialog.getByText("Please enter a value between 30 and 600 seconds.")).toBeVisible();
  // Nothing was sent.
  const before = await admin.json<{ name: string }[]>("GET", "/api/v1/admin/kiosk-devices");
  expect(before.some((d) => d.name === deviceName)).toBe(false);

  await idle.fill("120");
  await dialog.getByRole("button", { name: "Save" }).click();
  await expect(adminPage.getByText("Device saved.")).toBeVisible();
  const after = await admin.json<{ id: string; name: string; allowed_app_ids: string[] }[]>("GET", "/api/v1/admin/kiosk-devices");
  const saved = after.find((d) => d.name === deviceName);
  expect(saved?.allowed_app_ids).toEqual([app.id]);

  // Editing shows the app by name again.
  await adminPage.getByRole("row", { name: new RegExp(deviceName, "u") }).getByRole("button", { name: "Edit" }).click();
  const edit = adminPage.getByRole("dialog", { name: `Edit ${deviceName}` });
  await expect(edit.getByRole("list", { name: "Selected apps" }).getByText(app.name, { exact: true })).toBeVisible();
  await edit.getByRole("button", { name: /Close|Cancel/u }).first().click().catch(() => undefined);
  if (saved !== undefined) await admin.json("POST", `/api/v1/admin/kiosk-devices/${saved.id}:revoke`);
  await adminPage.context().close();
});

/** Signs a person in at the kiosk start page (forced fresh IdP login). */
async function kioskSignIn(page: Page, user: string): Promise<void> {
  await page.getByRole("link", { name: "Sign in" }).click();
  await page.locator("#username").fill(user);
  await page.locator("#password").fill(DEV_PASSWORD);
  await spacedSignIn(user, async () => {
    await page.locator("#kc-login").click();
    await page.waitForURL(`${BASE_URL}/kiosk`, { timeout: 30_000 });
  });
}

test("UI-12: kiosk controls are glove size and the start page names the device", async ({ browser, browserName }) => {
  const adminPage = await signIn(browser, USERS.admin);
  const admin = new Api(adminPage);
  const name = `Glove ${browserName} ${run}`.slice(0, 120);
  const device = await admin.json<{ id: string }>("POST", "/api/v1/admin/kiosk-devices", {
    name,
    location: "Hall 2, gate B",
    idle_seconds: 30,
    max_session_minutes: 30,
  });
  const code = await admin.json<{ code: string }>("POST", `/api/v1/admin/kiosk-devices/${device.id}:enrolment-code`);

  const kiosk = await browser.newContext({ baseURL: BASE_URL, ignoreHTTPSErrors: true, locale: "en-US", viewport: { width: 1024, height: 768 }, hasTouch: true });
  const page = await kiosk.newPage();
  await page.goto("/kiosk/enrol");
  const field = page.getByLabel("Enrolment code");
  await expectGloveSize(field);
  await expectGloveSize(page.getByRole("button", { name: "Enrol" }));
  await field.fill(code.code);
  await page.getByRole("button", { name: "Enrol" }).click();
  await expect(page.getByText("The device is enrolled.")).toBeVisible();
  await expectGloveSize(page.getByRole("link", { name: "Go to the start page" }));

  // Signed out: the device line and a glove-size "Sign in".
  await page.goto("/kiosk");
  await expect(page.getByTestId("kiosk-device")).toHaveText(`Device: ${name} · Hall 2, gate B`);
  await expectGloveSize(page.getByRole("link", { name: "Sign in" }));

  // An unenrolled browser learns nothing about devices.
  const anonymous = await browser.newContext({ baseURL: BASE_URL, ignoreHTTPSErrors: true });
  const probe = await anonymous.request.get(`${BASE_URL}/gw/v1/kiosk/device`, { failOnStatusCode: false });
  expect(probe.status()).toBe(404);
  await anonymous.close();

  // Signed in: "Switch person" and, once the idle warning shows, both of its buttons.
  await kioskSignIn(page, USERS.salesUser);
  await expect(page.getByRole("heading", { name })).toBeVisible();
  await expectGloveSize(page.getByRole("button", { name: "Switch person" }));
  const warning = page.getByRole("alertdialog", { name: "Session ending soon" });
  await expect(warning).toBeVisible({ timeout: 25_000 });
  await expectGloveSize(warning.getByRole("button", { name: "Continue" }));
  await expectGloveSize(warning.getByRole("button", { name: "Switch person" }));
  await warning.getByRole("button", { name: "Continue" }).click();
  await expect(warning).toBeHidden();

  await kiosk.close();
  await admin.json("POST", `/api/v1/admin/kiosk-devices/${device.id}:revoke`);
  await adminPage.context().close();
});

test("UI-12: the device line is translated", async ({ browser, browserName }) => {
  test.skip(browserName !== "chromium", "texts are engine independent");
  const adminPage = await signIn(browser, USERS.admin);
  const admin = new Api(adminPage);
  const name = `Terminal ${run}`;
  const device = await admin.json<{ id: string }>("POST", "/api/v1/admin/kiosk-devices", { name, location: "Lager", idle_seconds: 60, max_session_minutes: 30 });
  const code = await admin.json<{ code: string }>("POST", `/api/v1/admin/kiosk-devices/${device.id}:enrolment-code`);
  const kiosk = await browser.newContext({ baseURL: BASE_URL, ignoreHTTPSErrors: true, locale: "de-DE" });
  const page = await kiosk.newPage();
  await page.goto("/kiosk/enrol");
  await page.getByLabel("Einrichtungscode").fill(code.code);
  await page.getByRole("button", { name: "Einrichten" }).click();
  await expect(page.getByText("Das Gerät ist eingerichtet.")).toBeVisible();
  await page.goto("/kiosk");
  await expect(page.getByTestId("kiosk-device")).toHaveText(`Gerät: ${name} · Lager`);
  await kiosk.close();
  await admin.json("POST", `/api/v1/admin/kiosk-devices/${device.id}:revoke`);
  await adminPage.context().close();
});
