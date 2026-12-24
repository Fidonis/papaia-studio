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
import { readFileSync } from "node:fs";
import { join } from "node:path";

import { type APIResponse, expect, type Page, test } from "@playwright/test";

import { Api, BASE_URL, REPO_ROOT, requireStack, seedDemoConnector, signIn, templateFiles, USERS } from "./stack.ts";

test.describe.configure({ timeout: 180_000 });

const ENABLED = process.env["PAPAIA_STUDIO_E2E_SPEECH"] === "1";
const run = `${Date.now().toString(36)}${Math.floor(Math.random() * 1296).toString(36)}`;

interface App {
  readonly slug: string;
  readonly releaseId: string;
}

test.beforeAll(async ({ browser }) => {
  test.skip(!ENABLED, "speech overlay not running (PAPAIA_STUDIO_E2E_SPEECH=1, make speech-test-up)");
  requireStack();
  const admin = await signIn(browser, USERS.admin);
  await seedDemoConnector(new Api(admin));
  await admin.context().close();
});

/** A template as a private app that is live without a review. */
async function publish(api: Api, template: string, slug: string): Promise<App> {
  const app = await api.json<{ id: string }>("POST", "/api/v1/apps", { slug, name: slug, team: "purchasing", files: templateFiles(template), via: "ui" });
  const draft = await api.json<{ head_commit_id: string }>("GET", `/api/v1/apps/${app.id}/drafts/main`);
  const manifest = readFileSync(join(REPO_ROOT, "templates", template, "papaia-studio.yaml"), "utf8")
    .replace(/^ {2}slug: .*$/mu, `  slug: ${slug}`)
    .replace(/^ {2}name: .*$/mu, `  name: ${slug}`)
    .replace(/^ {2}team: .*$/mu, "  team: purchasing");
  await api.json("PUT", `/api/v1/apps/${app.id}/drafts/main/files?path=papaia-studio.yaml`, { content: manifest, base_commit_id: draft.head_commit_id, note: "e2e: own slug" });
  const release = await api.json<{ id: string; status: string }>("POST", `/api/v1/apps/${app.id}/releases`, { draft: "main" });
  expect(release.status).toBe("approved");
  return { slug, releaseId: release.id };
}

/** One second of silence as WAV; the text for the stand-in follows in a chunk of its own. */
function recordingOf(text: string): Buffer {
  const rate = 8_000;
  const format = Buffer.alloc(24);
  format.write("fmt ", 0, "latin1");
  format.writeUInt32LE(16, 4);
  format.writeUInt16LE(1, 8);
  format.writeUInt16LE(1, 10);
  format.writeUInt32LE(rate, 12);
  format.writeUInt32LE(rate, 16);
  format.writeUInt16LE(1, 20);
  format.writeUInt16LE(8, 22);
  const chunk = (id: string, body: Buffer): Buffer => {
    const head = Buffer.alloc(8);
    head.write(id, 0, "latin1");
    head.writeUInt32LE(body.length, 4);
    return Buffer.concat([head, body, Buffer.alloc(body.length % 2)]);
  };
  const body = Buffer.concat([Buffer.from("WAVE", "latin1"), format, chunk("data", Buffer.alloc(rate, 0x80)), chunk("note", Buffer.from(`speech-stub:${text}\0`, "utf8"))]);
  return chunk("RIFF", body);
}

/**
 * Gives the shell a generated tone as microphone. The browser's own fake
 * device does not answer on every host (headless Chromium on macOS waits for
 * it forever); recorder, dialog and everything behind them stay the real ones.
 */
async function useGeneratedMicrophone(page: Page): Promise<void> {
  await page.addInitScript(() => {
    if (window.top !== window) return;
    navigator.mediaDevices.getUserMedia = async () => {
      const context = new AudioContext();
      const tone = context.createOscillator();
      const microphone = context.createMediaStreamDestination();
      tone.connect(microphone);
      tone.start();
      await context.resume();
      return microphone.stream;
    };
  });
}

/** Sends a recording as the shell does after its dialog. */
async function send(page: Page, app: App, frame: string, data: Buffer, options: { type?: string; csrf?: string } = {}): Promise<APIResponse> {
  const cookies = await page.context().cookies(BASE_URL);
  return page.context().request.post(`${BASE_URL}/gw/v1/speech`, {
    headers: {
      "Content-Type": options.type ?? "audio/wav",
      Origin: BASE_URL,
      "X-Papaia-Studio-CSRF": options.csrf ?? cookies.find((c) => c.name === "__Host-ty_csrf")?.value ?? "",
      "X-Papaia-Studio-App": app.slug,
      "X-Papaia-Studio-Version": app.releaseId,
      "X-Papaia-Studio-Frame": frame,
      "X-Papaia-Studio-Language": "de",
    },
    data,
    failOnStatusCode: false,
  });
}

test("a recording becomes text through the model catalog, and only for an app that may listen", async ({ browser, browserName }) => {
  const page = await signIn(browser, USERS.authorQ3);
  const api = new Api(page);
  const app = await publish(api, "voice-app", `voice-api-${browserName}-${run}`);
  const frame = await api.newFrame(app);

  const heard = await send(page, app, frame, recordingOf("Kunden in Musterstadt"));
  expect(heard.status(), await heard.text()).toBe(200);
  expect(await heard.json()).toEqual({ text: "Kunden in Musterstadt", language: "de" });

  const mismatch = await send(page, app, frame, recordingOf("Hilfe"), { type: "audio/webm" });
  expect(mismatch.ok()).toBe(false);
  const forged = await send(page, app, frame, recordingOf("Hilfe"), { csrf: "forged" });
  expect(forged.status()).toBe(403);

  const silent = await publish(api, "calculator", `voice-no-${browserName}-${run}`);
  const refused = await send(page, silent, await api.newFrame(silent), recordingOf("Hilfe"));
  expect(refused.ok()).toBe(false);
  expect(await refused.text()).not.toContain("Hilfe");
  await page.context().close();
});

test("the shell records, the app runs the spoken command", async ({ browser, browserName }) => {
  test.skip(browserName !== "chromium", "generated microphone: checked in Chromium only");
  const page = await signIn(browser, USERS.authorQ3, { locale: "de-DE" });
  const app = await publish(new Api(page), "voice-app", `voice-ui-${browserName}-${run}`);
  await useGeneratedMicrophone(page);
  await page.goto(`/a/${app.slug}`);
  const frame = page.frameLocator('iframe[name^="ty:"]');
  const result = frame.locator(".pb-voice-result");

  const speak = async (): Promise<void> => {
    await frame.getByRole("button", { name: "Sprechen" }).click();
    const dialog = page.getByRole("dialog");
    await dialog.locator(".listen button").click();
    await expect(dialog.locator('.listen[data-phase="recording"]')).toBeVisible();
    // The level shows that sound arrives; the recorder then needs a moment to
    // write it. A recording without any sound is refused by the gateway.
    await expect(dialog.locator(".listen__bar--on").first()).toBeAttached();
    await page.waitForTimeout(1_000);
    await dialog.locator(".listen button").click();
    await expect(dialog).toBeHidden({ timeout: 20_000 });
  };

  // What the browser records reaches the stand-in, whose fixed answer is the built-in help.
  await speak();
  await expect(result).toContainText("Sprechen und Tippen bewirken dasselbe");
  await expect(frame.locator(".pb-voice")).toContainText("nur Großkunden");

  const segment = frame.getByRole("combobox", { name: "Kundengruppe", exact: true });
  await expect(segment).toHaveValue("");

  // The same way with a recording that carries a command of the app.
  await page.route("**/gw/v1/speech", async (route) => {
    await route.continue({ headers: { ...route.request().headers(), "content-type": "audio/wav" }, postData: recordingOf("nur Großkunden") });
  });
  await speak();
  await expect(result).toContainText("nur Großkunden");
  await expect(segment).not.toHaveValue("");
  await page.context().close();
});
