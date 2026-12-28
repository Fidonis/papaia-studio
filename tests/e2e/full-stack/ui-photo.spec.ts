/**
 * Photo capture through the shell (contract S6) against the running stack.
 *
 * The inspection template asks for a photo with `studio.media.capturePhoto()`.
 * The console opens its own dialog on the shell origin: Chromium takes the
 * picture from a fake camera, Firefox and WebKit use the file-input fallback
 * with a camera file that carries GPS and device EXIF data. What the shell
 * uploads is a re-encoded JPEG of at most 2048 px without any of it, bound
 * to the app's frame; the app shows the stored photo.
 */
import { randomInt } from "node:crypto";
import { readFileSync } from "node:fs";
import { join } from "node:path";

import { expect, type Page, test } from "@playwright/test";

import { Api, REPO_ROOT, requireStack, signIn, templateFiles, USERS } from "./stack.ts";

test.describe.configure({ timeout: 180_000 });

const run = `${Date.now().toString(36)}${randomInt(1296).toString(36)}`;
const FIXTURE = join(REPO_ROOT, "tests", "e2e", "full-stack", "fixtures", "photo-with-gps.jpg");

test.beforeAll(() => {
  requireStack();
});

/**
 * The inspection template as a private app. The signature column is not
 * marked personal here, so the release is tier G and needs no reviewer; the
 * photo flow is the same.
 */
async function seedInspection(api: Api, browserName: string): Promise<{ slug: string; name: string }> {
  const slug = `photo-${browserName}-${run}`.slice(0, 40);
  const name = `Inspection ${browserName} ${run}`;
  const app = await api.json<{ id: string }>("POST", "/api/v1/apps", { slug, name, team: "purchasing", files: templateFiles("form-capture"), via: "ui" });
  const draft = await api.json<{ head_commit_id: string }>("GET", `/api/v1/apps/${app.id}/drafts/main`);
  const manifest = readFileSync(join(REPO_ROOT, "templates", "form-capture", "papaia-studio.yaml"), "utf8")
    .replace(/^ {2}slug: .*$/mu, `  slug: ${slug}`)
    .replace(/^ {2}name: .*$/mu, `  name: ${name}`)
    .replace(/^ {2}team: .*$/mu, "  team: purchasing")
    .replace(", personal: true}", "}");
  await api.json("PUT", `/api/v1/apps/${app.id}/drafts/main/files?path=papaia-studio.yaml`, { content: manifest, base_commit_id: draft.head_commit_id, note: "e2e: own slug" });
  const release = await api.json<{ status: string }>("POST", `/api/v1/apps/${app.id}/releases`, { draft: "main" });
  expect(release.status).toBe("approved");
  return { slug, name };
}

/** True when a JPEG has an APP1 (EXIF/XMP) or COM segment before the image data. */
function hasMetadata(bytes: Buffer): boolean {
  let i = 2;
  while (i + 4 <= bytes.length && bytes[i] === 0xff) {
    const marker = bytes[i + 1] ?? 0;
    if (marker === 0xda) return false;
    if (marker === 0xe1 || marker === 0xfe) return true;
    i += 2 + bytes.readUInt16BE(i + 2);
  }
  return false;
}

async function openInspection(page: Page, slug: string): Promise<ReturnType<Page["frameLocator"]>> {
  await page.goto(`/a/${slug}`);
  const frame = page.frameLocator('iframe[name^="ty:"]');
  await expect(frame.locator("body")).toHaveAttribute("data-ready", "true", { timeout: 30_000 });
  return frame;
}

test("S6: the shell takes the photo, strips EXIF and GPS, and stores it for the app", async ({ browser, browserName }) => {
  const page = await signIn(browser, USERS.authorQ3);
  const { slug, name } = await seedInspection(new Api(page), browserName);
  const frame = await openInspection(page, slug);

  await frame.getByRole("button", { name: /^(Add photo|Foto hinzufügen): / }).first().click();
  const dialog = page.getByRole("dialog", { name: `Photo for ${name}` });
  await expect(dialog).toBeVisible();
  await expect(dialog).toContainText("Internal");

  if (browserName === "chromium") {
    // Live camera (fake device, prompt auto-accepted), keyboard only.
    await dialog.getByRole("button", { name: "Use camera" }).focus();
    await page.keyboard.press("Enter");
    const take = dialog.getByRole("button", { name: "Take photo" });
    await expect(take).toBeEnabled({ timeout: 15_000 });
    await take.press("Enter");
  } else {
    const chooser = page.waitForEvent("filechooser");
    await dialog.getByRole("button", { name: "Choose photo" }).click();
    await (await chooser).setFiles(FIXTURE);
    expect(readFileSync(FIXTURE).includes("SecretCam")).toBe(true);
  }
  await expect(dialog.getByText(/pixels, location and device data removed/u)).toBeVisible();

  const uploaded = page.waitForRequest((r) => r.url().endsWith("/gw/v1/attachments") && r.method() === "POST");
  const stored = page.waitForResponse((r) => r.url().endsWith("/gw/v1/attachments") && r.request().method() === "POST");
  const readBack = page.waitForResponse((r) => r.url().endsWith("/gw/v1/rpc") && (r.request().postData() ?? "").includes('"media.read"'));
  await dialog.getByRole("button", { name: "Use photo" }).click();
  const headers = await (await uploaded).allHeaders();
  expect(headers["x-papaia-studio-app"]).toBe(slug);
  expect(headers["x-papaia-studio-frame"]).toMatch(/^[A-Za-z0-9_-]{20,}$/u);
  const response = await stored;
  expect(response.status()).toBe(201);
  const receipt = (await response.json()) as { id: string; width: number; height: number };
  expect(Math.max(receipt.width, receipt.height)).toBeLessThanOrEqual(2048);
  if (browserName !== "chromium") {
    // The 2600 x 1300 camera file, scaled to the requested 2048 px edge.
    expect(receipt).toMatchObject({ width: 2048, height: 1024 });
  }

  // The stored photo as the app reads it back (`media.read`): a JPEG without any metadata.
  const answer = (await (await readBack).json()) as { ok: boolean; result?: { data: string } };
  expect(answer.ok).toBe(true);
  const bytes = Buffer.from(answer.result?.data ?? "", "base64");
  expect(bytes.subarray(0, 3).equals(Buffer.from([0xff, 0xd8, 0xff]))).toBe(true);
  expect(hasMetadata(bytes)).toBe(false);
  for (const marker of ["SecretCam", "Erika Mustermann", "taken at home", "Exif"]) {
    expect(bytes.includes(marker), marker).toBe(false);
  }

  await expect(dialog).toBeHidden();
  await expect(frame.getByRole("img", { name: /^(Photo for|Foto zu): / })).toBeVisible();
  await page.context().close();
});

test("S6: closing the dialog with Escape answers the app with no photo", async ({ browser, browserName }) => {
  const page = await signIn(browser, USERS.authorQ3);
  const { slug, name } = await seedInspection(new Api(page), `${browserName}-esc`);
  const frame = await openInspection(page, slug);
  await frame.getByRole("button", { name: /^(Add photo|Foto hinzufügen): / }).first().click();
  const dialog = page.getByRole("dialog", { name: `Photo for ${name}` });
  await expect(dialog).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(dialog).toBeHidden();
  await expect(frame.locator("#status")).toHaveText(/No photo taken\.|Kein Foto aufgenommen\./u);
  await page.context().close();
});
