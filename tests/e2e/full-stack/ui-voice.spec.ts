/**
 * A voice app operated with the keyboard against the running stack (ADR-0090),
 * in every engine and with or without a speech model: everything that can be
 * said can be typed, and no command saves anything. Spoken input is in
 * `speech.spec.ts`.
 */
import { randomInt } from "node:crypto";

import { expect, type FrameLocator, type Locator, type Page, test } from "@playwright/test";

import { Api, demoRows, type PublishedApp, publishTemplate, recordingOf, requireStack, seedDemoConnector, sendRecording, signIn, USERS } from "./stack.ts";

test.describe.configure({ timeout: 180_000 });

const run = `${Date.now().toString(36)}${randomInt(1296).toString(36)}`;

test.beforeAll(async ({ browser }) => {
  requireStack();
  const admin = await signIn(browser, USERS.admin);
  await seedDemoConnector(new Api(admin));
  await admin.context().close();
});

interface Opened {
  readonly page: Page;
  readonly api: Api;
  readonly app: PublishedApp;
  readonly frame: FrameLocator;
  readonly result: Locator;
  readonly type: (words: string) => Promise<void>;
}

async function open(browser: Parameters<typeof signIn>[0], slug: string): Promise<Opened> {
  const page = await signIn(browser, USERS.authorQ3, { locale: "de-DE" });
  const api = new Api(page);
  const app = await publishTemplate(api, "voice-app", slug);
  await page.goto(`/a/${app.slug}`);
  const frame = page.frameLocator('iframe[name^="ty:"]');
  await expect(frame.locator('[data-block-id="count"] .pb-kpi-value')).toBeVisible({ timeout: 30_000 });
  const field = frame.getByRole("textbox", { name: "Befehl", exact: true });
  const type = async (words: string): Promise<void> => {
    await field.fill(words);
    await field.press("Enter");
  };
  return { page, api, app, frame, result: frame.locator(".pb-voice-result"), type };
}

test("typed commands filter, count and open pages", async ({ browser, browserName }) => {
  const { page, api, app, frame, result, type } = await open(browser, `typed-${browserName}-${run}`);
  const rows = await demoRows(api, app, "search_customers", { limit: 100 });
  const count = frame.locator('[data-block-id="count"] .pb-kpi-value');
  await expect(count).toHaveText(String(rows.length));

  await type("NUR GROSSKUNDEN!");
  const key = rows.filter((row) => row["segment"] === "key_account");
  expect(key.length).toBeGreaterThan(0);
  await expect(result).toContainText("Filter gesetzt: Kundengruppe");
  await expect(count).toHaveText(String(key.length));

  const city = String(key[0]?.["city"]);
  await type(`Kunden in ${city}`);
  await expect(count).toHaveText(String(key.filter((row) => row["city"] === city).length));

  await type("alle Kunden");
  await expect(count).toHaveText(String(rows.length));
  await type("wie viele Kunden");
  await expect(result).toContainText(String(rows.length));

  await type("Notiz anlegen");
  await expect(frame.locator(".pb-title")).toHaveText("Notiz");
  await page.context().close();
});

test("an unknown command changes nothing and offers examples that work", async ({ browser, browserName }) => {
  const { page, frame, result, type } = await open(browser, `unknown-${browserName}-${run}`);
  const count = frame.locator('[data-block-id="count"] .pb-kpi-value');
  const before = await count.textContent();
  await type("lösche alle Rechnungen");
  await expect(result).toContainText("Dafür gibt es keinen Befehl.");
  await expect(count).toHaveText(before ?? "");
  await expect(frame.locator(".pb-title")).toHaveText("Kunden");
  await type("Kunden in Atlantis");
  await expect(result).toContainText("„Ort“ hat keinen Wert „Atlantis“.");
  await expect(count).toHaveText(before ?? "");

  await frame.getByRole("button", { name: "Was kann ich sagen?" }).click();
  const example = frame.locator(".pb-voice-choices").getByRole("button", { name: "Notiz anlegen", exact: true });
  await example.focus();
  await page.keyboard.press("Enter");
  await expect(frame.locator(".pb-title")).toHaveText("Notiz");
  await page.context().close();
});

test("a command fills the form, and only the person saves", async ({ browser, browserName }) => {
  const { page, api, app, frame, result, type } = await open(browser, `fill-${browserName}-${run}`);
  const saved = async (): Promise<unknown[]> => {
    const answer = await api.rpc(app, "store.query", { table: "customer_notes" });
    expect(answer.ok, JSON.stringify(answer.error)).toBe(true);
    return (answer.result as { rows: unknown[] }).rows;
  };
  await type("Notiz für Kranich Logistik");
  await expect(frame.locator(".pb-title")).toHaveText("Notiz");
  await expect(result).toContainText("Bitte prüfen und selbst speichern.");
  const form = frame.locator('[data-block-id="note-form"]');
  await expect(form.getByRole("textbox", { name: /^Kunde/u })).toHaveValue("Kranich Logistik");
  await type("Text Lieferung kommt am Montag");
  await expect(form.getByRole("textbox", { name: /^Notiz/u })).toHaveValue("Lieferung kommt am Montag");
  // Saying what the button is called does not press it.
  await type("Notiz speichern");
  await expect(result).toContainText("Text: „Notiz speichern“");
  expect(await saved()).toHaveLength(0);

  await form.getByRole("button", { name: "Notiz speichern" }).click();
  await expect(frame.locator('[data-block-id="notes"]')).toContainText("Lieferung kommt am Montag");
  expect(await saved()).toHaveLength(1);
  await page.context().close();
});

test("without a speech model there is no microphone, and the text field does everything", async ({ browser, browserName }) => {
  test.skip(process.env["PAPAIA_STUDIO_E2E_SPEECH"] === "1", "this stack has a stand-in for the speech model (make speech-test-up)");
  const { page, api, app, frame, result, type } = await open(browser, `nomodel-${browserName}-${run}`);
  await expect(frame.getByRole("button", { name: "Was kann ich sagen?" })).toBeVisible();
  await expect(frame.getByRole("button", { name: "Sprechen" })).toHaveCount(0);
  await type("Notiz anlegen");
  await expect(frame.locator(".pb-title")).toHaveText("Notiz");
  await expect(frame.getByRole("button", { name: /^Diktieren/u })).toHaveCount(0);
  await expect(result).toContainText("„Notiz“ ist geöffnet.");

  // An app that sends a recording all the same gets a clear answer without the words.
  const refused = await sendRecording(page, app, await api.newFrame(app), recordingOf("Hilfe"));
  expect(refused.ok()).toBe(false);
  const answer = await refused.text();
  expect(answer).toContain("speech_not_set_up");
  expect(answer).not.toContain("Hilfe");
  await page.context().close();
});
