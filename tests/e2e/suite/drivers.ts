/**
 * What the specs about drivers share (ADR-0103, ADR-0104, ADR-0105): apps from
 * the builder's templates, and the steps of a person on a phone.
 */
import { join } from "node:path";

import { type Browser, expect, type FrameLocator, type Locator, type Page, type TestInfo } from "@playwright/test";

import { Api, type DevUser, type PublishedApp, REPO_ROOT, signIn, USERS } from "../full-stack/stack.ts";
import { APPROVER, blockApp, consoleTasks, run } from "./suite.ts";

const PHONE = { width: 390, height: 844 };
const PHOTO = join(REPO_ROOT, "tests", "e2e", "full-stack", "fixtures", "photo-with-gps.jpg");

export const frameOf = (page: Page): FrameLocator => page.frameLocator('iframe[name^="ty:"]');
/** The card of an entry in a list. */
export const entry = (page: Page, customer: string): Locator => frameOf(page).locator(".pb-entry").filter({ hasText: customer });
export const phone = (browser: Browser, user: Parameters<typeof signIn>[1]): Promise<Page> => signIn(browser, user, { locale: "de-DE", viewport: PHONE });

/** The state of an order once papaia Flow has got that far; the list reads it again on request. */
export async function reaches(page: Page, customer: string, state: string): Promise<void> {
  await expect(async () => {
    await frameOf(page).getByRole("button", { name: "Aktualisieren", exact: true }).click();
    await expect(entry(page, customer)).toContainText(state, { timeout: 2_000 });
  }).toPass({ timeout: 45_000 });
}

export async function shot(page: Page, info: TestInfo, name: string): Promise<void> {
  await info.attach(name, { body: await page.screenshot({ animations: "disabled" }), contentType: "image/png" });
}

export async function openForm(page: Page, slug: string): Promise<FrameLocator> {
  await page.goto(`/a/${slug}`);
  const frame = frameOf(page);
  await frame.getByRole("button", { name: "Neuer Auftrag", exact: true }).click();
  await expect(frame.getByRole("textbox", { name: /^Kunde/u })).toBeVisible();
  return frame;
}

/** One call of the app, as the shell would send it for the person of `page`. */
export async function call(page: Page, slug: string, method: string, params: object): Promise<{ ok: boolean; result?: unknown; error?: { code: string } }> {
  const api = new Api(page);
  const launch = await api.json<{ app_id: string; release_id: string }>("GET", `/api/v1/apps/${slug}/launch`);
  const { frame } = await api.json<{ frame: string }>("POST", "/gw/v1/frames", { app_slug: slug, version: launch.release_id });
  const response = await api.request("POST", "/gw/v1/rpc", { v: 1, id: "probe", app_id: launch.app_id, app_slug: slug, version: launch.release_id, method, params, frame });
  return (await response.json()) as { ok: boolean; result?: unknown; error?: { code: string } };
}

export async function takePhoto(page: Page, button: string | RegExp, file = PHOTO): Promise<string> {
  await frameOf(page).getByRole("button", { name: button }).click();
  const dialog = page.getByRole("dialog");
  const chooser = page.waitForEvent("filechooser");
  await dialog.getByRole("button", { name: "Foto auswählen" }).click();
  await (await chooser).setFiles(file);
  const uploaded = page.waitForResponse((r) => r.url().endsWith("/gw/v1/attachments") && r.request().method() === "POST");
  await dialog.getByRole("button", { name: "Foto verwenden" }).click();
  return ((await (await uploaded).json()) as { id: string }).id;
}

export async function open(page: Page, slug: string, screen: string): Promise<FrameLocator> {
  await page.goto(`/a/${slug}`);
  await frameOf(page).getByRole("button", { name: screen, exact: true }).click();
  return frameOf(page);
}

/** Today in the time zone of the browser, as a date field takes it. */
export const today = (page: Page): Promise<string> => page.evaluate(() => new Date().toLocaleDateString("sv-SE"));

export async function fill(frame: FrameLocator, customer: string, due = "2027-01-04"): Promise<void> {
  await frame.getByRole("textbox", { name: /^Kunde/u }).fill(customer);
  await frame.getByRole("textbox", { name: /^Abholung/u }).fill("Lager Nord, Tor 3");
  await frame.getByRole("textbox", { name: /^Lieferung/u }).fill("Baustelle Süd");
  await frame.getByLabel(/^Termin/u).fill(due);
  await frame.getByRole("textbox", { name: /^Ware/u }).fill("Farbe, 20 Eimer");
  await frame.getByRole("textbox", { name: /^Paletten/u }).fill("3");
  await frame.getByRole("radio", { name: "Ja" }).check();
}

export const save = (frame: FrameLocator): Promise<void> => frame.getByRole("button", { name: "Auftrag speichern und übergeben" }).click();

/** Orders the approver can decide, by the name the step shows. */
export async function openOrders(api: Api): Promise<readonly string[]> {
  return (await consoleTasks(api)).filter((task) => task.source === "flow").map((task) => task.id.slice(task.id.lastIndexOf(":") + 1));
}

interface Screens {
  readonly screens: readonly unknown[];
  readonly tables: readonly unknown[];
  readonly sources: object;
  readonly labels?: object;
}
interface Blocks {
  readonly starterScreens: (kind: string, options: object) => Screens;
  readonly deriveManifestSpec: (screens: Screens) => { readonly permissions: unknown; readonly store: { readonly tables: readonly { readonly name: string }[] }; readonly offline?: unknown };
}

const EVERYTHING = { read: true, insert: true, update: true, delete: true };

/**
 * An app from a template of the builder, with the manifest the builder derives
 * from its screens. The process gets its name in this suite, and `grants` say who may do what.
 */
export async function templateApp(
  browser: Browser,
  options: { readonly slug: string; readonly name: string; readonly kind: string; /** A second template whose screens and tables join the app. */ readonly also?: string; readonly starter?: object; readonly target: readonly [string, string]; readonly grants: (table: string) => readonly object[]; readonly deputy: DevUser },
): Promise<PublishedApp> {
  const { starterScreens, deriveManifestSpec } = (await import("@papaia-studio/blocks")) as unknown as Blocks;
  const [from, to] = options.target;
  const [first, ...others] = [options.kind, ...(options.also === undefined ? [] : [options.also])].map((kind, at) => JSON.parse(JSON.stringify(starterScreens(kind, { locale: "de", ...options.starter })).replaceAll('"intro"', at === 0 ? '"intro"' : '"intro-2"')) as Screens);
  const joined = others.reduce(
    (all, more) => ({ ...all, ...more, sources: { ...all?.sources, ...more.sources }, labels: { ...all?.labels, ...more.labels }, tables: [...(all?.tables ?? []), ...more.tables], screens: [...(all?.screens ?? []), ...more.screens] }),
    first,
  );
  const screens = JSON.parse(JSON.stringify(joined).replaceAll(`"${from}"`, `"${to}"`)) as Screens;
  const { permissions, store, offline } = deriveManifestSpec(screens);
  const tables = store.tables.map((table) => ({ ...table, grants: options.grants(table.name) }));
  // JSON is YAML: the parts stand in the manifest as they were derived.
  const spec = `  permissions: ${JSON.stringify(permissions)}\n  store: ${JSON.stringify({ tables })}\n${offline === undefined ? "" : `  offline: ${JSON.stringify(offline)}\n`}`;
  return blockApp(browser, options.slug.slice(0, 40), options.name, screens, spec, [], options.deputy);
}

/** Second owner of the apps; owners see every entry, so no driver may be one. */
const DEPUTY = USERS.hrUser;

/**
 * The app "Fahraufträge": everybody sees their own and assigned orders, the
 * group `dispatch` sees all of them and assigns. The directory knows a person
 * from the first sign-in on, as an owner and to be given an order.
 */
export async function driversApp(browser: Browser, workflow: string, dispatch: string, drivers: readonly DevUser[], name = "Fahraufträge"): Promise<PublishedApp> {
  for (const user of [...drivers, APPROVER, DEPUTY]) await (await signIn(browser, user)).context().close();
  return templateApp(browser, {
    slug: `suite-${dispatch}`,
    name,
    kind: "orders",
    target: ["driver-orders", workflow],
    deputy: DEPUTY,
    grants: () => [
      { who: { kind: "owner" }, ...EVERYTHING },
      { who: { kind: "audience" }, ...EVERYTHING, rows: "involved" },
      { who: { kind: "group", id: dispatch, label: "Disposition" }, ...EVERYTHING, assign: true },
    ],
  });
}

/** The app "Lieferschein prüfen": everybody keeps their own notes, the group sees all of them. */
export async function deliveryApp(browser: Browser, workflow: string, dispatch: string, model: string): Promise<PublishedApp> {
  return templateApp(browser, {
    slug: `suite-note-${run}`,
    name: "Lieferscheine",
    kind: "document",
    starter: { handOver: true, model },
    target: ["delivery-note", workflow],
    deputy: DEPUTY,
    grants: (table) => [
      { who: { kind: "owner" }, ...EVERYTHING },
      { who: { kind: "audience" }, ...(table === "delivery_notes" ? { ...EVERYTHING, rows: "own" } : { read: true }) },
      { who: { kind: "group", id: dispatch, label: "Disposition" }, read: true },
    ],
  });
}

/** Orders and delivery notes in one app, for a dispatcher who reads a document and assigns in the same page. */
export async function dispatchApp(browser: Browser, workflow: string, dispatch: string, model: string): Promise<PublishedApp> {
  return templateApp(browser, {
    slug: `suite-office-${run}`,
    name: "Disposition",
    kind: "orders",
    also: "document",
    starter: { model },
    target: ["driver-orders", workflow],
    deputy: DEPUTY,
    grants: (table) => [
      { who: { kind: "owner" }, ...EVERYTHING },
      { who: { kind: "audience" }, ...EVERYTHING, rows: table === "orders" ? "involved" : "own" },
      { who: { kind: "group", id: dispatch, label: "Disposition" }, ...EVERYTHING, ...(table === "orders" ? { assign: true } : {}) },
    ],
  });
}
