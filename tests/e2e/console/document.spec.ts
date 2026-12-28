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
import { expect, type FrameLocator, type Locator, type Page, test } from "@playwright/test";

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
  readonly complete?: boolean;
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

interface AppScreens {
  readonly screens: readonly { readonly title: string; readonly blocks: Record<string, unknown>[] }[];
}
interface AppOptions {
  readonly template?: "document" | "lab";
  readonly waste?: boolean;
  /** Settings of the document block on top of the template. */
  readonly block?: Readonly<Record<string, unknown>>;
}

/** The app opened in the console; `uploads` and `calls` are what reached the platform. */
async function open(page: Page, locale: Locale, truth: Note, { template = "document", waste = false, block = {} }: AppOptions = {}): Promise<{ app: FrameLocator; uploads: Buffer[]; calls: Call[]; blocked: string[] }> {
  // `starterScreens` of the built runtime gives the app the builder would create.
  const runtime = (await import(join(ROOT, "packages", "blocks", "dist", "index.js"))) as { starterScreens(kind: string, options: object): AppScreens };
  const screens = runtime.starterScreens(template, { locale, model: "documents", waste });
  for (const reader of screens.screens.flatMap((s) => s.blocks).filter((b) => b["type"] === "document")) Object.assign(reader, block);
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
        granted_scopes: ["media:photo", "store:write", "llm:documents:data"], media_class: "internal", session_label_ceiling: "internal", killed: null, criticality: "low", frozen: false, llm_notice: true, home_screen: { name: "Notes", icon: "document", color: "blue" },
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
          const values: Readonly<Record<string, string | number | null | undefined>> = { note_no: truth.fields["delivery_note_no"], supplier: truth.fields["sender"], delivered_on: truth.fields["delivery_date"], weight: truth.fields["weight_kg"] ?? null, ...truth.fields };
          const fields = (call.params["fields"] as readonly { name: string }[]).map(({ name }) => {
            const value = values[name] ?? null;
            return [name, value === null ? { status: "not_read", value, in_text: null } : { status: "read", value, in_text: true }];
          });
          const said = call.params["text"];
          const checks = (call.params["checks"] ?? []) as readonly string[];
          return { pages: typeof said === "string" ? [said] : truth.pages, complete: truth.complete ?? true, fields: Object.fromEntries(fields) as unknown, opinions: Object.fromEntries(checks.map((c) => [c, "no"])), model: "documents" };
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
  if (SHOTS !== undefined) await page.screenshot({ animations: "disabled", path: join(SHOTS, `${name}-${test.info().project.name}.png`) });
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
      await expect(finding(app, t.found)).toBeVisible();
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
      await expect(app.locator(".pb-finding")).toContainText(t.decides);
      await shot(page, `document-2-compare-${locale}`);
      await app.locator(".pb-finding").scrollIntoViewIfNeeded();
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
  await expect(finding(app, "Gefahrgut: keine Hinweise gefunden")).toBeVisible();
  await expect(app.locator(".pb-finding")).toContainText("Das heißt nicht, dass kein Gefahrgut dabei ist.");
  expect(uploads).toHaveLength(2);
  await app.locator(".pb-finding").scrollIntoViewIfNeeded();
  await shot(page, "document-4-none-de");
});

test("the page and the fields fit a phone without scrolling sideways", async ({ page }) => {
  await page.setViewportSize({ width: 360, height: 740 });
  const truth = note("01-de-paint");
  const { app } = await open(page, "de", truth);
  await app.getByRole("button", { name: "Dokument auslesen", exact: true }).click();
  await page.getByTestId("document-file").setInputFiles(join(SET, "files", truth.file));
  await page.getByRole("button", { name: "1 Seite verwenden" }).click();
  await expect(finding(app, "Gefahrgut: Hinweise gefunden")).toBeVisible();
  const overflow = await app.locator("html").evaluate((html) => html.scrollWidth - html.clientWidth);
  expect(overflow).toBeLessThanOrEqual(0);
  // The app has the page below the bar of the shell, also without the kit's frame.
  expect((await page.locator('iframe[name^="ty:"]').boundingBox())?.height).toBeGreaterThan(600);
});

/** The document of `truth` chosen in the shell's dialog and read. */
async function readFile(page: Page, app: FrameLocator, truth: Note, pages: number): Promise<void> {
  await app.getByRole("button", { name: "Dokument auslesen", exact: true }).click();
  await page.getByTestId("document-file").setInputFiles(join(SET, "files", truth.file));
  await expect(page.getByRole("dialog").getByRole("listitem")).toHaveCount(pages, { timeout: 30_000 });
}
const use = (page: Page, pages: number): Promise<void> => page.getByRole("button", { name: pages === 1 ? "1 Seite verwenden" : `${String(pages)} Seiten verwenden` }).click();
const finding = (app: FrameLocator, title: string) => app.locator(".pb-finding").filter({ has: app.locator(".pb-finding-title", { hasText: title }) });
const rowsOf = (calls: readonly Call[]): Record<string, unknown>[] => calls.filter((c) => c.method === "store.insert").flatMap((c) => c.params["rows"] as Record<string, unknown>[]);

test("two checks answer two questions: dangerous goods and hazardous waste", async ({ page }) => {
  const paint = note("01-de-paint");
  const { app, calls, blocked } = await open(page, "de", paint, { waste: true });
  await readFile(page, app, paint, 1);
  await shot(page, "de-1-capture");
  await use(page, 1);
  await expect(finding(app, "Gefahrgut: Hinweise gefunden")).toContainText("UN 1263");
  await expect(finding(app, "Gefährlicher Abfall: keine Hinweise gefunden")).toContainText("Das heißt nicht, dass der Abfall ungefährlich ist.");
  // Before the first field: a line per result, on a phone long before the boxes.
  const lines = app.locator(".pb-finding-line");
  await expect(lines).toHaveText([/Gefahrgut: Hinweise gefunden/u, /Gefährlicher Abfall: keine Hinweise gefunden/u]);
  const top = async (locator: Locator): Promise<number> => (await locator.boundingBox())?.y ?? Number.NaN;
  expect(await top(lines.last())).toBeLessThan(await top(app.getByLabel("Lieferschein-Nr.")));
  expect(await top(app.getByLabel("Lieferschein-Nr."))).toBeLessThan(await top(finding(app, "Gefahrgut")));
  await lines.first().click();
  await expect(finding(app, "Gefahrgut").locator(".pb-finding-title")).toBeFocused();
  await expect(finding(app, "Gefahrgut")).toBeInViewport({ ratio: 0.5 });
  const save = app.getByRole("button", { name: "Geprüft, speichern" });
  await expect(save).toHaveAccessibleDescription(/Gefahrgut: Hinweise gefunden/u);
  // A correction reaches line, box and note, and is said once.
  const region = app.locator(".pb-visually-hidden[role=status]");
  await region.evaluate((element) => {
    const said: string[] = [];
    Object.assign(window, { said });
    new MutationObserver(() => { if (element.textContent !== "") said.push(element.textContent); }).observe(element, { childList: true, characterData: true, subtree: true });
  });
  const said = (): Promise<string[]> => region.evaluate(() => (window as unknown as { said: string[] }).said);
  await app.getByLabel("Ware", { exact: true }).pressSequentially("Asbestplatten", { delay: 20 });
  await expect(lines.last()).toContainText("Gefährlicher Abfall: Hinweise gefunden");
  await expect(save).toHaveAccessibleDescription(/Gefährlicher Abfall: Hinweise gefunden/u);
  await expect.poll(said).toEqual(["Gefährlicher Abfall: Hinweise gefunden."]);
  await app.getByLabel("Ware", { exact: true }).fill("");
  await expect(lines.last()).toContainText("keine Hinweise gefunden");
  await expect.poll(said).toHaveLength(2);
  await expect(app.locator(".pb-document-page img")).toBeVisible();
  await app.locator(".pb-document-review").evaluate((e) => { e.scrollIntoView({ block: "start" }); });
  await shot(page, "de-2-compare");
  await lines.first().evaluate((e) => { e.scrollIntoView({ block: "center" }); });
  await shot(page, "de-3-found-lines");
  await finding(app, "Gefahrgut").evaluate((e) => { e.scrollIntoView({ block: "center" }); });
  await shot(page, "de-3-found");
  await save.evaluate((e) => { e.scrollIntoView({ block: "center" }); });
  await shot(page, "de-3-found-save");
  await app.getByRole("button", { name: "Geprüft, speichern" }).click();
  await expect(app.getByText("Der geprüfte Lieferschein ist gespeichert.")).toBeVisible();
  expect(rowsOf(calls)[0]).toMatchObject({ dg_result: "found", waste_result: "none" });
  if (SHOTS === undefined) expect(blocked).toEqual([]);
});

test("a waste code without its asterisk is pointed out", async ({ page }) => {
  const paper = note("32-de-waste-star-missing");
  const { app } = await open(page, "de", paper, { waste: true });
  await readFile(page, app, paper, 1);
  await use(page, 1);
  await expect(finding(app, "Gefährlicher Abfall: Hinweise gefunden")).toContainText("der immer einen Stern hat; hier fehlt er (17 06 03)");
  await expect(finding(app, "Gefahrgut: keine Hinweise gefunden")).toBeVisible();
  await finding(app, "Gefährlicher Abfall").evaluate((e) => { e.scrollIntoView({ block: "center" }); });
  await shot(page, "de-6-waste-found");
});

test("a paper nobody can read has no result", async ({ page }) => {
  const worn = { ...note("27-de-unreadable"), complete: false };
  const { app } = await open(page, "de", worn);
  await readFile(page, app, worn, 1);
  await use(page, 1);
  await expect(finding(app, "Gefahrgut: nicht lesbar")).toContainText("Deshalb gibt es kein Ergebnis.");
  await expect(app.locator(".pb-field-note").filter({ hasText: "Nicht gelesen." })).toHaveCount(5);
  await finding(app, "Gefahrgut").evaluate((e) => { e.scrollIntoView({ block: "center" }); });
  await shot(page, "de-4-not-readable");
});

test("the traffic light follows the author's limits, units and corrections", async ({ page }) => {
  const names: Readonly<Record<string, string>> = { lead: "Zu viel Blei", pah: "Zu viel PAK", hydrocarbons: "Viele Kohlenwasserstoffe", ph: "Alles innerhalb der Testwerte" };
  const rules = (JSON.parse(readFileSync(join(SET, "limits.json"), "utf8")) as { field: string }[]).map((rule) => ({ ...rule, text: names[rule.field] }));
  const report = note("43-de-lab-other-units");
  const { app, calls } = await open(page, "de", report, { template: "lab", block: { limits: { title: "Testgrenzwerte (erfunden)", rules, resultColumn: "light", reasonColumn: "reasons" } } });
  await readFile(page, app, report, 1);
  await use(page, 1);
  const light = app.locator(".pb-finding");
  await expect(light).toContainText("Testgrenzwerte (erfunden): nicht entscheidbar");
  await expect(light).toContainText("Andere Einheit als in der Regel: Blei größer als 1.000 mg/kg");
  await expect(light.locator(".pb-tone-good")).toHaveCount(0);
  await light.evaluate((e) => { e.scrollIntoView({ block: "center" }); });
  await shot(page, "de-5-traffic-light-undecided");
  // The person converts by hand what the app refuses to convert.
  await app.getByLabel("Blei", { exact: true }).fill("1600");
  await app.getByLabel("Einheit Blei", { exact: true }).fill("mg/kg");
  await app.getByLabel("PAK", { exact: true }).fill("0,9");
  await app.getByLabel("Einheit PAK", { exact: true }).fill("mg/kg");
  await expect(light).toContainText("Testgrenzwerte (erfunden): nicht eingehalten");
  await light.evaluate((e) => { e.scrollIntoView({ block: "center" }); });
  await expect(app.locator(".pb-finding-line")).toHaveText(/nicht eingehalten/u);
  await expect(app.getByRole("button", { name: "Geprüft, speichern" })).toHaveAccessibleDescription(/nicht eingehalten/u);
  await shot(page, "de-5-traffic-light-bad");
  await app.locator(".pb-finding-line").evaluate((e) => { e.scrollIntoView({ block: "center" }); });
  await shot(page, "de-5-traffic-light-bad-line");
  await app.getByLabel("Blei", { exact: true }).fill("160");
  await expect(light).toContainText("Testgrenzwerte (erfunden): eingehalten");
  await expect(light.locator(".pb-tone-good")).toHaveCount(1);
  await light.evaluate((e) => { e.scrollIntoView({ block: "center" }); });
  await shot(page, "de-5-traffic-light-good");
  await app.getByRole("button", { name: "Geprüft, speichern" }).click();
  await expect(app.getByText("Der geprüfte Laborbericht ist gespeichert.")).toBeVisible();
  expect(rowsOf(calls)[0]).toMatchObject({ report_no: "PB-1002", lead: 160, lead_unit: "mg/kg", light: "good" });
});

test("the template for laboratory values gives no result before somebody enters limits", async ({ page }) => {
  const report = note("42-de-lab-within");
  const { app, calls } = await open(page, "de", report, { template: "lab" });
  await readFile(page, app, report, 1);
  await use(page, 1);
  await expect(app.locator(".pb-finding")).toContainText("Bewertung nach Ihren Grenzwerten: nicht entscheidbar");
  await expect(app.locator(".pb-finding")).toContainText("noch keine Grenzwerte eingetragen");
  await app.getByRole("button", { name: "Geprüft, speichern" }).click();
  await expect(app.getByText("Der geprüfte Laborbericht ist gespeichert.")).toBeVisible();
  expect(rowsOf(calls)[0]).toMatchObject({ light: "undecided" });
});

test("a typed sentence becomes a draft that a person checks", async ({ page }) => {
  const { app, uploads, calls, blocked } = await open(page, "de", note("01-de-paint"), { block: { input: "both" } });
  const words = "Lieferschein LS-20417 von Farben Beispiel KG, 486,5 kg";
  await app.getByLabel("Text", { exact: true }).fill(words);
  await app.getByRole("button", { name: "Felder ausfüllen lassen" }).click();
  await expect(app.getByText("Bitte vergleichen Sie jedes Feld mit Ihrem Text")).toBeVisible();
  const { params } = calls.find((c) => c.method === "document.read") ?? { params: {} };
  expect(params).toMatchObject({ model: "documents", text: words });
  expect(params).not.toHaveProperty("attachments");
  expect(uploads).toHaveLength(0);
  expect(rowsOf(calls)).toEqual([]);
  await expect(app.getByLabel("Lieferschein-Nr.", { exact: false })).toHaveValue("LS-20417");
  await shot(page, "de-7-text");
  await app.getByRole("button", { name: "Geprüft, speichern" }).click();
  await expect(app.getByText("Der geprüfte Lieferschein ist gespeichert.")).toBeVisible();
  expect(rowsOf(calls)[0]).toMatchObject({ note_no: "LS-20417", full_text: words });
  if (SHOTS === undefined) expect(blocked).toEqual([]);
});
