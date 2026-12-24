/**
 * Voice input against the running stack (ADR-0090).
 *
 * Needs the speech overlay (`make speech-test-up`): `speech-stub` stands in
 * for a speech model. It recognises nothing. A recording gets a fixed sentence
 * ("Hilfe" or "Help"), or the text a test has written into its file
 * (deploy/compose/speech-stub/stub.py). The suite therefore shows the way of a
 * recording through dialog, gateway, model catalog and app, and the refusals
 * on that way; it says nothing about recognising speech. Runs only with
 * PAPAIA_STUDIO_E2E_SPEECH=1.
 */
import { randomInt } from "node:crypto";

import { expect, type FrameLocator, type Locator, type Page, test } from "@playwright/test";

import { Api, type PublishedApp, publishTemplate, recordingOf, requireStack, seedDemoConnector, sendRecording, signIn, USERS } from "./stack.ts";

test.describe.configure({ timeout: 180_000 });

const ENABLED = process.env["PAPAIA_STUDIO_E2E_SPEECH"] === "1";
const run = `${Date.now().toString(36)}${randomInt(1296).toString(36)}`;

test.beforeAll(async ({ browser }) => {
  test.skip(!ENABLED, "speech overlay not running (PAPAIA_STUDIO_E2E_SPEECH=1, make speech-test-up)");
  requireStack();
  const admin = await signIn(browser, USERS.admin);
  await seedDemoConnector(new Api(admin));
  await admin.context().close();
});

/**
 * The microphone of the shell. On Linux (CI, the Playwright image) it is the
 * fake device of Chromium, which beeps. Headless Chromium on macOS waits for
 * that device forever, so there the shell gets a generated tone. Recorder,
 * dialog and everything behind them are the real ones in both cases. The
 * stream stays reachable for the test, which checks that it was released.
 */
async function useMicrophone(page: Page): Promise<void> {
  await page.addInitScript((generated: boolean) => {
    if (window.top !== window) return;
    const { mediaDevices } = navigator;
    const real = mediaDevices.getUserMedia.bind(mediaDevices);
    const tone = async (): Promise<MediaStream> => {
      const context = new AudioContext();
      const oscillator = context.createOscillator();
      const microphone = context.createMediaStreamDestination();
      oscillator.connect(microphone);
      oscillator.start();
      await context.resume();
      return microphone.stream;
    };
    mediaDevices.getUserMedia = async (constraints) => {
      const stream = generated ? await tone() : await real(constraints);
      (window as { e2eMicrophone?: MediaStream }).e2eMicrophone = stream;
      return stream;
    };
  }, process.platform === "darwin");
}

/** `live` or `ended` for the last microphone stream, `none` when the shell never asked for one. */
function microphoneState(page: Page): Promise<string> {
  return page.evaluate(() => (window as { e2eMicrophone?: MediaStream }).e2eMicrophone?.getTracks()[0]?.readyState ?? "none");
}

interface Opened {
  readonly page: Page;
  readonly api: Api;
  readonly app: PublishedApp;
  readonly frame: FrameLocator;
  readonly result: Locator;
  readonly dialog: Locator;
  /** Recordings the shell has sent so far. */
  readonly sent: () => number;
}

async function open(browser: Parameters<typeof signIn>[0], slug: string): Promise<Opened> {
  const page = await signIn(browser, USERS.authorQ3, { locale: "de-DE" });
  const api = new Api(page);
  const app = await publishTemplate(api, "voice-app", slug);
  let recordings = 0;
  page.on("request", (request) => {
    if (new URL(request.url()).pathname === "/gw/v1/speech") recordings += 1;
  });
  await useMicrophone(page);
  await page.goto(`/a/${app.slug}`);
  const frame = page.frameLocator('iframe[name^="ty:"]');
  await expect(frame.locator('[data-block-id="count"] .pb-kpi-value')).toBeVisible({ timeout: 30_000 });
  return { page, api, app, frame, result: frame.locator(".pb-voice-result"), dialog: page.getByRole("dialog"), sent: () => recordings };
}

async function startRecording(dialog: Locator): Promise<void> {
  await dialog.locator(".listen button").click();
  await expect(dialog.locator('.listen[data-phase="recording"]')).toBeVisible();
  // The level shows that sound arrives; the recorder then needs a moment to
  // write it. A recording without any sound is refused by the gateway.
  // Looked for in every frame: the fake device of Chromium only beeps briefly.
  await dialog.page().waitForFunction(() => document.querySelector(".listen__bar--on") !== null, undefined, { polling: "raf", timeout: 10_000 });
}

/** Presses `button` in the app and records in the dialog of the shell until the text has arrived. */
async function record({ page, dialog }: Opened, button: Locator): Promise<void> {
  await button.click();
  await startRecording(dialog);
  await page.waitForTimeout(1_000);
  await dialog.locator(".listen button").click();
  await expect(dialog).toBeHidden({ timeout: 20_000 });
  expect(await microphoneState(page)).toBe("ended");
}

/** From now on the stand-in hears `words` in whatever is recorded. */
async function willSay(page: Page, words: string): Promise<void> {
  await page.unroute("**/gw/v1/speech");
  await page.route("**/gw/v1/speech", async (route) => {
    await route.continue({ headers: { ...route.request().headers(), "content-type": "audio/wav" }, postData: recordingOf(words) });
  });
}

test("a recording becomes text through the model catalog, and only for an app that may listen", async ({ browser, browserName }) => {
  const page = await signIn(browser, USERS.authorQ3);
  const api = new Api(page);
  const app = await publishTemplate(api, "voice-app", `voice-api-${browserName}-${run}`);
  const frame = await api.newFrame(app);

  const heard = await sendRecording(page, app, frame, recordingOf("Kunden in Musterstadt"));
  expect(heard.status(), await heard.text()).toBe(200);
  expect(await heard.json()).toEqual({ text: "Kunden in Musterstadt", language: "de" });

  const mismatch = await sendRecording(page, app, frame, recordingOf("Hilfe"), { type: "audio/webm" });
  expect(mismatch.ok()).toBe(false);
  const forged = await sendRecording(page, app, frame, recordingOf("Hilfe"), { csrf: "forged" });
  expect(forged.status()).toBe(403);

  const silent = await publishTemplate(api, "calculator", `voice-no-${browserName}-${run}`);
  const refused = await sendRecording(page, silent, await api.newFrame(silent), recordingOf("Hilfe"));
  expect(refused.ok()).toBe(false);
  expect(await refused.text()).not.toContain("Hilfe");
  await page.context().close();
});

test("the dialog can be closed without a recording, and nothing is sent", async ({ browser, browserName }) => {
  const { page, frame, result, dialog, sent } = await open(browser, `voice-close-${browserName}-${run}`);
  await frame.getByRole("button", { name: "Sprechen" }).click();
  await expect(dialog).toBeVisible();
  await dialog.getByRole("button", { name: "Abbrechen" }).click();
  await expect(dialog).toBeHidden();
  await expect(result).toContainText("Es wurde nichts aufgenommen.");
  expect(await microphoneState(page)).toBe("none");
  expect(sent()).toBe(0);
  // Typing goes on as before.
  const field = frame.getByRole("textbox", { name: "Befehl", exact: true });
  await field.fill("Notiz anlegen");
  await field.press("Enter");
  await expect(frame.locator(".pb-title")).toHaveText("Notiz");
  await page.context().close();
});

test.describe("with a microphone", () => {
  test.beforeEach(({ browserName }) => {
    test.skip(browserName !== "chromium", "fake or generated microphone: checked in Chromium only");
  });

  test("the shell records, the app runs the spoken command", async ({ browser, browserName }) => {
    const opened = await open(browser, `voice-ui-${browserName}-${run}`);
    const { page, frame, result } = opened;
    const speak = frame.getByRole("button", { name: "Sprechen" });

    // What the browser records reaches the stand-in, whose fixed answer is the built-in help.
    await record(opened, speak);
    await expect(result).toContainText("Sprechen und Tippen bewirken dasselbe");
    await expect(frame.locator(".pb-voice")).toContainText("nur Großkunden");

    // The same way with a recording that carries a command of the app.
    const segment = frame.getByRole("combobox", { name: "Kundengruppe", exact: true });
    await expect(segment).toHaveValue("");
    await willSay(page, "nur Großkunden");
    await record(opened, speak);
    await expect(result).toContainText("nur Großkunden");
    await expect(segment).toHaveValue("key_account");
    await page.context().close();
  });

  test("an unknown sentence changes nothing and offers examples", async ({ browser, browserName }) => {
    const opened = await open(browser, `voice-unknown-${browserName}-${run}`);
    const { page, frame, result } = opened;
    const count = frame.locator('[data-block-id="count"] .pb-kpi-value');
    const before = await count.textContent();
    await willSay(page, "Bestell bitte Kaffee");
    await record(opened, frame.getByRole("button", { name: "Sprechen" }));
    await expect(result).toContainText("Text: „Bestell bitte Kaffee“");
    await expect(result).toContainText("Dafür gibt es keinen Befehl.");
    await expect(frame.locator(".pb-voice-choices button").first()).toBeVisible();
    await expect(count).toHaveText(before ?? "");
    await expect(frame.locator(".pb-title")).toHaveText("Kunden");
    await page.context().close();
  });

  test("dictated text stands in the field until the person saves it", async ({ browser, browserName }) => {
    const opened = await open(browser, `voice-dictate-${browserName}-${run}`);
    const { page, api, app, frame } = opened;
    const saved = async (): Promise<number> => ((await api.rpc(app, "store.query", { table: "customer_notes" })).result as { rows: unknown[] }).rows.length;
    await frame.getByRole("button", { name: "Notiz", exact: true }).click();
    const form = frame.locator('[data-block-id="note-form"]');
    // The words of a command are plain text here.
    await willSay(page, "Alle Kunden anrufen.");
    await record(opened, form.getByRole("button", { name: "Diktieren: Notiz" }));
    await expect(form.getByRole("textbox", { name: /^Notiz/u })).toHaveValue("Alle Kunden anrufen.");
    await expect(frame.locator(".pb-title")).toHaveText("Notiz");
    expect(await saved()).toBe(0);
    await form.getByRole("textbox", { name: /^Kunde/u }).fill("Kranich Logistik");
    await form.getByRole("button", { name: "Notiz speichern" }).click();
    await expect(frame.locator('[data-block-id="notes"]')).toContainText("Alle Kunden anrufen.");
    expect(await saved()).toBe(1);
    await page.context().close();
  });

  test("a recording cancelled halfway releases the microphone and is not sent", async ({ browser, browserName }) => {
    const { page, frame, result, dialog, sent } = await open(browser, `voice-cancel-${browserName}-${run}`);
    await frame.getByRole("button", { name: "Sprechen" }).click();
    await startRecording(dialog);
    expect(await microphoneState(page)).toBe("live");
    await dialog.getByRole("button", { name: "Abbrechen" }).click();
    await expect(dialog).toBeHidden();
    await expect(result).toContainText("Es wurde nichts aufgenommen.");
    expect(await microphoneState(page)).toBe("ended");
    expect(sent()).toBe(0);
    await page.context().close();
  });
});
