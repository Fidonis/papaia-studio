/**
 * "Check a delivery note" in a browser (ADR-0103): the production build of the
 * console with its Content-Security-Policy, the real bridge, the real block
 * runtime in a sandboxed frame, the real PDF reader and the notes of the test set.
 *
 * What stands in: the platform's answers. The reading of the model comes from the
 * true text of the test set, so nothing here says how well a model reads. That the
 * gateway gives such an answer is shown by `services/gateway/tests/test_documents_stub.py`.
 *
 * With PAPAIA_STUDIO_E2E_DOCUMENT_SHOTS=<folder> every step is kept as a picture.
 */
import { readFileSync } from "node:fs";
import { extname, join, resolve } from "node:path";

import { AxeBuilder } from "@axe-core/playwright";
import { expect, type FrameLocator, type Page, test } from "@playwright/test";

import { CONSOLE_ORIGIN } from "./config.ts";

const ROOT = resolve(import.meta.dirname, "../../..");
const SET = join(ROOT, "tests", "document-check");
const BUNDLE = join(ROOT, "templates", "block-app");
const FRAMES = "http://localhost:4731";
const SHOTS = process.env["PAPAIA_STUDIO_E2E_DOCUMENT_SHOTS"];
const TYPES: Readonly<Record<string, string>> = { ".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8" };
/** As the app host sends it to every app. */
const APP_CSP = `default-src 'none'; script-src ${FRAMES}; style-src ${FRAMES}; img-src ${FRAMES} data: blob:; connect-src 'none'; form-action 'none'`;

// Requests that pass a service worker never reach the fixed answers below in WebKit.
test.use({ serviceWorkers: "block" });

type Locale = "de" | "en";
interface Note {
  readonly id: string;
  readonly file: string;
  readonly pages: readonly string[];
  readonly fields: Readonly<Record<string, string | number | null>>;
}
const NOTES = JSON.parse(readFileSync(join(SET, "cases.json"), "utf8")) as readonly Note[];
const note = (id: string): Note => {
  const found = NOTES.find((n) => n.id === id);
  if (found === undefined) throw new Error(`no note ${id}`);
  return found;
};

interface Call {
  readonly method: string;
  readonly params: Readonly<Record<string, unknown>>;
}

/** The app opened in the console; `uploads` and `calls` are what reached the platform. */
async function open(page: Page, locale: Locale, truth: Note): Promise<{ app: FrameLocator; uploads: Buffer[]; calls: Call[]; blocked: string[] }> {
  // `starterScreens` of the built runtime gives the app the builder would create.
  const runtime = (await import(join(ROOT, "packages", "blocks", "dist", "index.js"))) as { starterScreens(kind: string, options: object): { screens: { title: string }[] } };
  const screens = runtime.starterScreens("document", { locale, model: "documents" });
  const uploads: Buffer[] = [];
  const calls: Call[] = [];
  const blocked: string[] = [];
  page.on("console", (message) => {
    if (/Content Security Policy|violates the following/iu.test(message.text())) blocked.push(message.text());
  });
  // Playwright shows no Blob bodies in WebKit, so the page itself keeps what it sends.
  await page.addInitScript(() => {
    const sent: string[] = [];
    Object.assign(window, { sentPages: sent });
    const send = window.fetch.bind(window);
    window.fetch = async (input, init) => {
      if (init?.body instanceof Blob) {
        const bytes = new Uint8Array(await init.body.arrayBuffer());
        let text = "";
        for (const byte of bytes) text += String.fromCharCode(byte);
        sent.push(btoa(text));
      }
      return send(input, init);
    };
  });
  await page.context().addCookies([{ name: "smoke_csp", value: "1", url: CONSOLE_ORIGIN }]);

  await page.route(`${FRAMES}/**`, async (route) => {
    const path = new URL(route.request().url()).pathname.replace(/^\/a\/default\/note\//u, "");
    const file = path === "app.screens.js" ? Buffer.from(`export default ${JSON.stringify(screens)};`) : readFileSync(join(BUNDLE, path));
    // The builder writes the author's language into the page.
    const body = path === "index.html" ? file.toString("utf8").replace('lang="de"', `lang="${locale}"`) : file;
    await route.fulfill({ body, headers: { "Content-Type": TYPES[extname(path)] ?? "application/octet-stream", "Access-Control-Allow-Origin": "*", "Content-Security-Policy": APP_CSP } });
  });
  await page.route("**/gw/v1/session", (route) => route.fulfill({ json: { user: { display_name: "Erika Beispiel", locale, roles: [], qualification: 2, department: "Einkauf" }, csrf_token: "smoke-csrf" } }));
  await page.route("**/api/v1/**/launch**", (route) =>
    route.fulfill({
      json: {
        app_id: "app-1", slug: "delivery-notes", name: screens.screens[0]?.title, owner: { display_name: "Erika Beispiel" }, team: "Einkauf", status: "reviewed", state: "released",
        release_id: "rel-1", release_number: 1, bundle_path: "/a/default/note/index.html", bundle_url: null, digest: "note", entry: "index.html", data_access: [],
        granted_scopes: ["media:photo", "store:write", "llm:documents:data"], media_class: "internal", session_label_ceiling: "internal", killed: null, criticality: "low", frozen: false, llm_notice: true,
        frame_policy: { sandbox: "", allow: "", network: "none", referrer_policy: "no-referrer", csp_connect_src: "'self'" }, link_policy: { allow_hosts: [], allow_unlisted: false },
        issued_at: "2026-12-25T08:00:00Z", expires_at: "2027-12-25T08:05:00Z", signature: "sig",
      },
    }),
  );
  await page.route("**/gw/v1/frames", (route) => route.fulfill({ status: 201, json: { frame: "f".repeat(43), expires_at: "2027-12-25T12:00:00Z", label: { class: "public", readers: [] } } }));
  await page.route("**/gw/v1/security-events", (route) => route.fulfill({ status: 204 }));
  await page.route("**/gw/v1/attachments", async (route) => {
    const data = await page.evaluate(() => (window as unknown as { sentPages: string[] }).sentPages.at(-1) ?? "");
    const body = Buffer.from(data, "base64");
    uploads.push(body);
    await route.fulfill({ status: 201, json: { id: `00000000-0000-4000-8000-${String(uploads.length).padStart(12, "0")}`, width: 10, height: 10, bytes: body.length } });
  });
  await page.route("**/gw/v1/rpc", async (route) => {
    const call = route.request().postDataJSON() as Call;
    calls.push(call);
    const answer = (): unknown => {
      switch (call.method) {
        case "user.me":
          return { display_name: "Erika Beispiel", locale };
        case "app.info":
          return { slug: "delivery-notes", name: "Notes", version: "rel-1", status: "reviewed", speech: false, image_models: ["documents"] };
        case "store.query":
          return { rows: [], next_page_token: null };
        case "store.insert":
          return { ids: ["row-1"] };
        case "media.read": {
          const data = uploads[Number(String(call.params["attachment_id"]).slice(-12)) - 1] ?? Buffer.alloc(0);
          return { attachment_id: call.params["attachment_id"], mime: "image/jpeg", width: 10, height: 10, bytes: data.length, data: data.toString("base64") };
        }
        case "document.read": {
          const values: Readonly<Record<string, string | number | null | undefined>> = { note_no: truth.fields["delivery_note_no"], supplier: truth.fields["sender"], delivered_on: truth.fields["delivery_date"], weight: truth.fields["weight_kg"] };
          const fields = (call.params["fields"] as readonly { name: string }[]).map(({ name }) => {
            const value = values[name] ?? null;
            return [name, value === null ? { status: "not_read", value, in_text: null } : { status: "read", value, in_text: true }];
          });
          return { pages: truth.pages, complete: true, fields: Object.fromEntries(fields) as unknown, opinions: { dangerous_goods: "no" }, model: "documents" };
        }
        default:
          return null;
      }
    };
    await route.fulfill({ json: { ok: true, result: answer() } });
  });
  await page.goto("/a/delivery-notes");
  return { app: page.frameLocator('iframe[name^="ty:"]'), uploads, calls, blocked };
}

async function shot(page: Page, name: string): Promise<void> {
  if (SHOTS !== undefined) await page.screenshot({ path: join(SHOTS, `${name}-${test.info().project.name}.png`) });
}

/** Size of a JPEG and how many of its pixels are dark: a white sheet has none. */
function look(page: Page, jpeg: Buffer): Promise<{ width: number; height: number; dark: number }> {
  return page.evaluate(async (data) => {
    const bitmap = await createImageBitmap(new Blob([Uint8Array.from(atob(data), (c) => c.charCodeAt(0))], { type: "image/jpeg" }));
    const canvas = new OffscreenCanvas(bitmap.width, bitmap.height);
    const context = canvas.getContext("2d");
    if (context === null) throw new Error("no canvas");
    context.drawImage(bitmap, 0, 0);
    const pixels = context.getImageData(0, 0, bitmap.width, bitmap.height).data;
    let dark = 0;
    for (let i = 0; i < pixels.length; i += 4) if ((pixels[i] ?? 255) < 128) dark += 1;
    return { width: bitmap.width, height: bitmap.height, dark };
  }, jpeg.toString("base64"));
}

const TEXT = {
  de: { read: "Dokument auslesen", choose: "Datei auswählen", use: "3 Seiten verwenden", found: "Gefahrgut: Hinweise gefunden", notRead: "Nicht gelesen.", goods: "Ware", save: "Geprüft, speichern", saved: "Der geprüfte Lieferschein ist gespeichert.", decides: "entscheidet eine dafür ausgebildete Person" },
  en: { read: "Read document", choose: "Choose file", use: "Use 3 pages", found: "Dangerous goods: signs found", notRead: "Not read.", goods: "Goods", save: "Checked, save", saved: "The checked delivery note is saved.", decides: "A qualified person decides" },
} as const;

for (const locale of ["de", "en"] as const) {
  const t = TEXT[locale];
  test.describe(locale, () => {
    test.use({ locale: locale === "de" ? "de-DE" : "en-GB" });
    test(`a PDF of three pages is read, compared and saved (${locale})`, async ({ page }) => {
      const truth = note("09-en-last-page");
      const { app, uploads, calls, blocked } = await open(page, locale, truth);
      await app.getByRole("button", { name: t.read, exact: true }).click();
      const dialog = page.getByRole("dialog");
      await expect(dialog.getByRole("button", { name: t.choose })).toBeVisible();
      await page.getByTestId("document-file").setInputFiles(join(SET, "files", truth.file));
      await expect(dialog.getByRole("listitem")).toHaveCount(3, { timeout: 30_000 });
      await shot(page, `document-1-dialog-${locale}`);
      expect((await new AxeBuilder({ page }).include("dialog").analyze()).violations).toEqual([]);
      await dialog.getByRole("button", { name: t.use }).click();

      // Pictures only, drawn by this browser: A4 at 2048 pixels.
      await expect(app.getByText(t.found)).toBeVisible();
      expect(uploads).toHaveLength(3);
      for (const upload of uploads) {
        const { width, height, dark } = await look(page, upload);
        expect(height).toBe(2048);
        expect(width).toBeGreaterThan(1440);
        // The text was drawn, with fonts the PDF does not carry.
        expect(dark).toBeGreaterThan(3_000);
      }
      expect(calls.find((c) => c.method === "document.read")?.params["attachments"]).toHaveLength(3);
      await expect(app.locator(".pb-document-page img")).toBeVisible();
      await expect(app.getByText("UN 1133", { exact: false }).first()).toBeVisible();
      await expect(app.locator(".pb-field-note").filter({ hasText: t.notRead })).toHaveCount(1);
      await expect(app.locator(".pb-dangerous")).toContainText(t.decides);
      await shot(page, `document-2-compare-${locale}`);
      await app.locator(".pb-dangerous").scrollIntoViewIfNeeded();
      await shot(page, `document-3-check-${locale}`);

      // Nothing was saved yet; the person fills in what was not read.
      expect(calls.some((c) => c.method === "store.insert")).toBe(false);
      await app.getByLabel(t.goods, { exact: true }).fill("Contact adhesive");
      await app.getByRole("button", { name: t.save }).click();
      await expect(app.getByText(t.saved)).toBeVisible();
      const row = (calls.find((c) => c.method === "store.insert")?.params["rows"] as Record<string, unknown>[] | undefined)?.[0];
      expect(row).toMatchObject({ note_no: "DN-10077", delivered_on: "2026-11-24", weight: 803.4, goods: "Contact adhesive", dg_result: "found" });
      expect(row?.["full_text"]).toContain("page 3");
      // A screenshot adds a style of its own, which the policy of the app rightly refuses in WebKit.
      if (SHOTS === undefined) expect(blocked).toEqual([]);
    });
  });
}

test("a photo and a scanned PDF go together; a PDF that is too long is refused as a whole", async ({ page }) => {
  const truth = note("17-de-screws");
  const { app, uploads } = await open(page, "de", truth);
  await app.getByRole("button", { name: "Dokument auslesen", exact: true }).click();
  const input = page.getByTestId("document-file");
  const pages = page.getByRole("dialog").getByRole("listitem");
  await input.setInputFiles([join(SET, "files", truth.file), join(SET, "files", note("24-en-two-pages").file)]);
  await expect(pages).toHaveCount(3, { timeout: 30_000 });
  await input.setInputFiles(join(SET, "files", note("09-en-last-page").file));
  await expect(page.getByRole("alert")).toContainText("Das Dokument hat 6 Seiten, diese App liest höchstens 4.");
  await expect(pages).toHaveCount(3);
  await page.getByRole("button", { name: "Seite 3 entfernen" }).click();
  await page.getByRole("button", { name: "2 Seiten verwenden" }).click();
  await expect(app.getByText("Gefahrgut: keine Hinweise gefunden")).toBeVisible();
  await expect(app.locator(".pb-dangerous")).toContainText("Das heißt nicht, dass kein Gefahrgut dabei ist.");
  expect(uploads).toHaveLength(2);
  await app.locator(".pb-dangerous").scrollIntoViewIfNeeded();
  await shot(page, "document-4-none-de");
});

test("the page and the fields fit a phone without scrolling sideways", async ({ page }) => {
  await page.setViewportSize({ width: 360, height: 740 });
  const truth = note("01-de-paint");
  const { app } = await open(page, "de", truth);
  await app.getByRole("button", { name: "Dokument auslesen", exact: true }).click();
  await page.getByTestId("document-file").setInputFiles(join(SET, "files", truth.file));
  await page.getByRole("button", { name: "1 Seite verwenden" }).click();
  await expect(app.getByText("Gefahrgut: Hinweise gefunden")).toBeVisible();
  const overflow = await app.locator("html").evaluate((html) => html.scrollWidth - html.clientWidth);
  expect(overflow).toBeLessThanOrEqual(0);
});
