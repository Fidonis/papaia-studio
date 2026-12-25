/**
 * Entries that go on to a process (ADR-0104), on a phone: drivers record orders
 * with the template "Driver orders", each order starts one run in papaia Flow,
 * and the dispatcher decides. The other way, the dispatcher gives an order to a
 * driver, who confirms it. Two drivers and a dispatcher prove who sees what.
 */
import { join } from "node:path";

import { type Browser, expect, type FrameLocator, type Page, test, type TestInfo } from "@playwright/test";

import { Api, IdpAdmin, type PublishedApp, REPO_ROOT, requireStack, signIn, USERS } from "../full-stack/stack.ts";
import { APPROVER, blockApp, consoleTasks, enableWorkflow, pairWithFlow, run, stepApp } from "./suite.ts";

test.describe.configure({ mode: "serial" });

const PHONE = { width: 390, height: 844 };
const WORKFLOW = "suite-driver-order";
const DRIVER = USERS.authorQ2;
const OTHER_DRIVER = USERS.dataOwner;
/** Their name in the directory of the test realm. */
const OTHER_DRIVER_NAME = "Dora Owner";
/** Second owner of the app; owners see every entry, so neither driver may be one. */
const DEPUTY = USERS.hrUser;
const PHOTO = join(REPO_ROOT, "tests", "e2e", "full-stack", "fixtures", "photo-with-gps.jpg");
/** The dispatcher's group; it exists for this run only. */
const DISPATCH = `dispatch-${run}`;
const EARLY = `Kranich Bau ${run}`;
const WITH_PHOTO = `Lindengrund ${run}`;
const OFFLINE = `Silberau ${run}`;
const GIVEN = `Ahornhof ${run}`;

const idp = new IdpAdmin();
let groupId = "";
let app: PublishedApp;
let photoOrder = "";
let photoId = "";
let givenOrder = "";

const frameOf = (page: Page): FrameLocator => page.frameLocator('iframe[name^="ty:"]');
const entry = (page: Page, customer: string) => frameOf(page).locator(".pb-entry").filter({ hasText: customer });
const phone = (browser: Browser, user: Parameters<typeof signIn>[1]): Promise<Page> => signIn(browser, user, { locale: "de-DE", viewport: PHONE });

/** The state of an order once papaia Flow has got that far; the list reads it again on request. */
async function reaches(page: Page, customer: string, state: string): Promise<void> {
  await expect(async () => {
    await frameOf(page).getByRole("button", { name: "Aktualisieren: Erfasste Aufträge" }).click();
    await expect(entry(page, customer)).toContainText(state, { timeout: 2_000 });
  }).toPass({ timeout: 45_000 });
}

async function shot(page: Page, info: TestInfo, name: string): Promise<void> {
  await info.attach(name, { body: await page.screenshot(), contentType: "image/png" });
}

/** The screens the builder's template makes, with the target of this suite. */
async function template(): Promise<object> {
  const { starterScreens } = (await import("@papaia-studio/blocks")) as { starterScreens: (kind: string, options: object) => object };
  return JSON.parse(JSON.stringify(starterScreens("orders", { locale: "de" })).replaceAll("driver-orders", WORKFLOW)) as object;
}

async function openForm(page: Page): Promise<FrameLocator> {
  await page.goto(`/a/${app.slug}`);
  const frame = frameOf(page);
  await frame.getByRole("button", { name: "Neuer Auftrag" }).click();
  await expect(frame.getByRole("textbox", { name: /^Kunde/u })).toBeVisible();
  return frame;
}

/** One call of the app, as the shell would send it for the person of `page`. */
async function call(page: Page, method: string, params: object): Promise<{ ok: boolean; result?: unknown; error?: { code: string } }> {
  const api = new Api(page);
  const launch = await api.json<{ app_id: string; release_id: string }>("GET", `/api/v1/apps/${app.slug}/launch`);
  const { frame } = await api.json<{ frame: string }>("POST", "/gw/v1/frames", { app_slug: app.slug, version: launch.release_id });
  const response = await api.request("POST", "/gw/v1/rpc", { v: 1, id: "probe", app_id: launch.app_id, app_slug: app.slug, version: launch.release_id, method, params, frame });
  return (await response.json()) as { ok: boolean; result?: unknown; error?: { code: string } };
}

async function takePhoto(page: Page, button: string | RegExp): Promise<string> {
  await frameOf(page).getByRole("button", { name: button }).click();
  const dialog = page.getByRole("dialog");
  const chooser = page.waitForEvent("filechooser");
  await dialog.getByRole("button", { name: "Foto auswählen" }).click();
  await (await chooser).setFiles(PHOTO);
  const uploaded = page.waitForResponse((r) => r.url().endsWith("/gw/v1/attachments") && r.request().method() === "POST");
  await dialog.getByRole("button", { name: "Foto verwenden" }).click();
  return ((await (await uploaded).json()) as { id: string }).id;
}

async function open(page: Page, screen: string): Promise<FrameLocator> {
  await page.goto(`/a/${app.slug}`);
  await frameOf(page).getByRole("button", { name: screen, exact: true }).click();
  return frameOf(page);
}

/** Today in the time zone of the browser, as a date field takes it. */
const today = (page: Page): Promise<string> => page.evaluate(() => new Date().toLocaleDateString("sv-SE"));

async function fill(frame: FrameLocator, customer: string, due = "2027-01-04"): Promise<void> {
  await frame.getByRole("textbox", { name: /^Kunde/u }).fill(customer);
  await frame.getByRole("textbox", { name: /^Abholung/u }).fill("Lager Nord, Tor 3");
  await frame.getByRole("textbox", { name: /^Lieferung/u }).fill("Baustelle Süd");
  await frame.getByLabel(/^Termin/u).fill(due);
  await frame.getByRole("textbox", { name: /^Ware/u }).fill("Farbe, 20 Eimer");
  await frame.getByRole("textbox", { name: /^Paletten/u }).fill("3");
  await frame.getByRole("radio", { name: "Ja" }).check();
}

const save = (frame: FrameLocator): Promise<void> => frame.getByRole("button", { name: "Auftrag speichern und übergeben" }).click();

/** Orders the approver can decide, by the name the step shows. */
async function openOrders(api: Api): Promise<readonly string[]> {
  return (await consoleTasks(api)).filter((task) => task.source === "flow").map((task) => task.id.slice(task.id.lastIndexOf(":") + 1));
}

test.beforeAll(async ({ browser }) => {
  requireStack();
  await pairWithFlow();
  await stepApp(browser);
  // The directory knows a person from the first sign-in on: as an owner, and to be given an order.
  for (const user of [DRIVER, OTHER_DRIVER, APPROVER, DEPUTY]) await (await signIn(browser, user)).context().close();
  groupId = await idp.createGroup(DISPATCH);
  await idp.addToGroup(APPROVER, groupId);
  const screens = await template();
  const everything = "read: true, insert: true, update: true, delete: true";
  app = await blockApp(
    browser,
    `suite-driver-${run}`.slice(0, 40),
    "Fahraufträge",
    screens,
    `  permissions:
    - {kind: egress, channel: flow, targets: [${WORKFLOW}]}
    - {kind: store, tables: [orders]}
    - {kind: media, capture: [photo], class: internal}
  store:
    tables:
      - name: orders
        class: internal
        columns:
          - {name: customer, type: text}
          - {name: pickup, type: text}
          - {name: delivery, type: text}
          - {name: due_on, type: date}
          - {name: goods, type: text}
          - {name: pallets, type: integer}
          - {name: dangerous, type: text}
          - {name: photo, type: attachment}
          - {name: accepted_at, type: datetime}
          - {name: done_at, type: datetime}
          - {name: done_photo, type: attachment}
        assignment: {confirm: [accepted_at, done_at, done_photo]}
        grants:
          - {who: {kind: owner}, ${everything}}
          - {who: {kind: audience}, ${everything}, rows: involved}
          - {who: {kind: group, id: ${DISPATCH}, label: Disposition}, ${everything}, assign: true}
  offline:
    tables: [orders]
`,
    [],
    DEPUTY,
  );
});

test.afterAll(async () => {
  if (groupId !== "") await idp.deleteGroup(groupId);
});

test("an order recorded before the workflow is enabled is saved, waits and is handed over later", async ({ browser }, info) => {
  const page = await phone(browser, DRIVER);
  const frame = await openForm(page);
  await fill(frame, EARLY);
  await shot(page, info, "form-de");
  await save(frame);
  await expect(frame.getByText("Der Ablauf ist noch nicht eingerichtet. Der Eintrag bleibt hier stehen und lässt sich später übergeben.")).toBeVisible();
  await page.goto(`/a/${app.slug}`);
  await expect(entry(page, EARLY)).toContainText("Gespeichert, noch nicht übergeben");
  await shot(page, info, "waiting-de");

  await enableWorkflow(browser, WORKFLOW);
  await expect(async () => {
    await entry(page, EARLY).getByRole("button", { name: /^Jetzt übergeben/u }).click();
    await expect(entry(page, EARLY)).toContainText("Übergeben am", { timeout: 5_000 });
  }).toPass({ timeout: 45_000 });
  await reaches(page, EARLY, "Wartet auf eine Entscheidung");
  await expect(entry(page, EARLY).getByRole("button", { name: /übergeben/u })).toHaveCount(0);
  await page.context().close();
});

test("an order with a photo starts one run in the same step", async ({ browser }, info) => {
  const page = await phone(browser, DRIVER);
  const frame = await openForm(page);
  await fill(frame, WITH_PHOTO);
  photoId = await takePhoto(page, "Foto aufnehmen");
  await expect(frame.getByText("Foto hinzugefügt.").first()).toBeVisible();
  const answered = page.waitForResponse((r) => r.url().endsWith("/gw/v1/rpc") && (r.request().postData() ?? "").includes('"store.insert"'));
  await save(frame);
  const answer = (await (await answered).json()) as { result: { ids: string[]; process: { status: string } } };
  expect(answer.result.process.status).toBe("started");
  photoOrder = answer.result.ids[0] ?? "";
  await expect(frame.getByText("Gespeichert und übergeben. Den Stand finden Sie unter Erfasste Aufträge.")).toBeVisible();
  await shot(page, info, "handed-over-de");
  await page.context().close();
});

test("an order recorded without a connection waits on the device and is stored and started once", async ({ browser }, info) => {
  const page = await phone(browser, DRIVER);
  const frame = await openForm(page);
  await fill(frame, OFFLINE);
  await page.context().setOffline(true);
  await save(frame);
  await expect(frame.getByText(/^Auf diesem Gerät gespeichert\./u)).toBeVisible();
  await shot(page, info, "offline-de");
  await page.context().setOffline(false);
  await expect(page.getByText("Gespeicherte Einträge wurden gesendet.")).toBeVisible({ timeout: 45_000 });
  await page.goto(`/a/${app.slug}`);
  await expect(entry(page, OFFLINE)).toHaveCount(1);
  await reaches(page, OFFLINE, "Wartet auf eine Entscheidung");
  await page.context().close();
});

test("another driver sees neither the orders nor the photo, also with the link", async ({ browser }) => {
  const page = await phone(browser, OTHER_DRIVER);
  await page.goto(`/a/${app.slug}`);
  await expect(frameOf(page).getByRole("region", { name: "Erfasste Aufträge" })).toContainText("Noch keine Einträge.");
  await page.goto(`/a/${app.slug}/orders/${photoOrder}`);
  await expect(frameOf(page).getByText("Diesen Eintrag gibt es nicht, oder Sie dürfen ihn nicht sehen.")).toBeVisible();
  // The id of the photo opens nothing either: asked with a frame of the app, as the shell would.
  expect(await call(page, "media.read", { attachment_id: photoId })).toMatchObject({ ok: false, error: { code: "not_found" } });
  await page.context().close();
});

test("the dispatcher sees all orders, opens order and photo through the link, and decides", async ({ browser }, info) => {
  const page = await phone(browser, APPROVER);
  await page.goto(`/a/${app.slug}`);
  for (const customer of [EARLY, WITH_PHOTO, OFFLINE]) await expect(entry(page, customer)).toContainText("Übergeben");
  // Only whoever recorded an order hands it over.
  await expect(frameOf(page).getByRole("button", { name: /^(Jetzt übergeben|Erneut prüfen)/u })).toHaveCount(0);

  await page.goto(`/a/${app.slug}/orders/${photoOrder}`);
  const linked = frameOf(page).locator(".pb-entries-linked");
  await expect(linked).toContainText(WITH_PHOTO);
  await linked.getByRole("button", { name: /Foto anzeigen/u }).click();
  const image = linked.getByRole("img", { name: `Foto zu ${WITH_PHOTO}` });
  await expect(image).toBeVisible();
  expect(await image.evaluate((node: HTMLImageElement) => node.naturalWidth)).toBeGreaterThan(0);
  await shot(page, info, "dispatcher-photo-de");

  const api = new Api(page);
  const decisions: Readonly<Record<string, string>> = { [WITH_PHOTO]: "approved", [OFFLINE]: "rejected" };
  const seen: string[] = [];
  for (const task of await openOrders(api)) {
    await page.goto(`/tasks/${task}`);
    const step = frameOf(page);
    await expect(step.locator("#item")).not.toHaveText("");
    const customer = (await step.locator("#item").textContent()) ?? "";
    seen.push(customer);
    const decision = decisions[customer];
    if (decision === undefined) continue;
    await step.locator(`button[value="${decision}"]`).click();
    await expect(step.locator("#state")).toHaveText(`entschieden: ${decision}`);
  }
  // One run per order, whatever happened on the way.
  for (const customer of [EARLY, WITH_PHOTO, OFFLINE]) expect(seen.filter((name) => name === customer)).toHaveLength(1);
  await page.context().close();
});

test("the driver reads what became of each order", async ({ browser }, info) => {
  const page = await phone(browser, DRIVER);
  await page.goto(`/a/${app.slug}`);
  await reaches(page, WITH_PHOTO, "Genehmigt");
  await reaches(page, OFFLINE, "Abgelehnt");
  await expect(entry(page, EARLY)).toContainText("Wartet auf eine Entscheidung");
  await shot(page, info, "states-de");
  // Nothing is wider than the phone.
  expect(await frameOf(page).locator("body").evaluate((body) => body.scrollWidth <= body.ownerDocument.documentElement.clientWidth)).toBe(true);
  await page.context().close();
});

test("the dispatcher records an order for today and gives it to a driver", async ({ browser }, info) => {
  const page = await phone(browser, APPROVER);
  const form = await openForm(page);
  await fill(form, GIVEN, await today(page));
  const answered = page.waitForResponse((r) => r.url().endsWith("/gw/v1/rpc") && (r.request().postData() ?? "").includes('"store.insert"'));
  await save(form);
  givenOrder = ((await (await answered).json()) as { result: { ids: string[] } }).result.ids[0] ?? "";
  await expect(form.getByText("Gespeichert und übergeben.", { exact: false })).toBeVisible();

  const list = await open(page, "Aufträge zuweisen");
  const order = entry(page, GIVEN);
  await order.getByRole("combobox").selectOption({ label: OTHER_DRIVER_NAME });
  await order.getByRole("button", { name: /^Zuweisen/u }).click();
  await expect(list.getByText(`„${GIVEN}“ ist ${OTHER_DRIVER_NAME} zugewiesen.`)).toBeVisible();
  await expect(order).toHaveCount(0); // no longer among those nobody has
  await list.getByRole("button", { name: "Zugewiesen", exact: true }).click();
  await expect(order).toContainText(`${OTHER_DRIVER_NAME} zugewiesen`);
  await shot(page, info, "assigned-de");
  await page.context().close();
});

test("only this driver sees it, confirms it with a photo and can do nothing else with it", async ({ browser }, info) => {
  const other = await phone(browser, DRIVER);
  await open(other, "Meine Aufträge heute");
  await expect(frameOf(other).getByText("Für heute steht nichts an, und von vorher ist nichts offen.")).toBeVisible();
  expect(await call(other, "store.query", { table: "orders", where: { id: givenOrder } })).toMatchObject({ ok: true, result: { rows: [] } });
  expect(await call(other, "store.assignments", { table: "orders", ids: [givenOrder] })).toMatchObject({ ok: true, result: { items: [] } });
  await other.context().close();

  const page = await phone(browser, OTHER_DRIVER);
  const list = await open(page, "Meine Aufträge heute");
  const order = entry(page, GIVEN);
  await expect(order).toContainText("Noch nicht bestätigt");
  await shot(page, info, "my-orders-de");
  await order.getByRole("button", { name: /^Angenommen/u }).click();
  await expect(order).toContainText(/Angenommen: \d/u);
  const proof = await takePhoto(page, /^Foto hinzufügen/u);
  await order.getByRole("button", { name: /^Erledigt/u }).click();
  await expect(list.getByText(`„${GIVEN}“: Erledigt.`)).toBeVisible();
  await expect(order).toContainText(/Erledigt: \d/u);
  await shot(page, info, "done-de");
  expect(await frameOf(page).locator("body").evaluate((body) => body.scrollWidth <= body.ownerDocument.documentElement.clientWidth)).toBe(true);

  // Past the building block, with the rights of the driver.
  expect(await call(page, "store.update", { table: "orders", where: { id: givenOrder }, set: { goods: "Sand" } })).toMatchObject({ ok: true, result: { count: 0 } });
  expect(await call(page, "store.delete", { table: "orders", where: { id: givenOrder } })).toMatchObject({ ok: true, result: { count: 0 } });
  expect(await call(page, "store.assign", { table: "orders", id: givenOrder, assignee: null })).toMatchObject({ ok: false, error: { code: "forbidden_or_not_found" } });
  expect(await call(page, "store.assignees", { table: "orders" })).toMatchObject({ ok: false, error: { code: "forbidden_or_not_found" } });
  await page.context().close();

  const outsider = await phone(browser, DRIVER);
  expect(await call(outsider, "media.read", { attachment_id: proof })).toMatchObject({ ok: false, error: { code: "not_found" } });
  await outsider.context().close();
});

test("the dispatcher sees who confirmed it and when, with the photo", async ({ browser }, info) => {
  const page = await phone(browser, APPROVER);
  const list = await open(page, "Aufträge zuweisen");
  await list.getByRole("button", { name: "Zugewiesen", exact: true }).click();
  const order = entry(page, GIVEN);
  await expect(order).toContainText(/Erledigt: \d/u);
  await order.getByText("Verlauf").click();
  await expect(order.locator("details li")).toHaveCount(3);
  await expect(order.locator("details li").last()).toContainText(/Erledigt, bestätigt von \S/u);
  await order.getByRole("button", { name: /Foto der Lieferung: Foto anzeigen/u }).click();
  await expect(order.getByRole("img", { name: `Foto zu ${GIVEN}` })).toBeVisible();
  await shot(page, info, "history-de");
  await page.context().close();
});
