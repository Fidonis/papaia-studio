/**
 * Entries that go on to a process (ADR-0104), on a phone: drivers record orders
 * with the template "Driver orders", each order starts one run in papaia Flow,
 * and the dispatcher decides. Two drivers and a dispatcher prove who sees what.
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
const PHOTO = join(REPO_ROOT, "tests", "e2e", "full-stack", "fixtures", "photo-with-gps.jpg");
/** The dispatcher's group; it exists for this run only. */
const DISPATCH = `dispatch-${run}`;
const EARLY = `Kranich Bau ${run}`;
const WITH_PHOTO = `Lindengrund ${run}`;
const OFFLINE = `Silberau ${run}`;

const idp = new IdpAdmin();
let groupId = "";
let app: PublishedApp;
let photoOrder = "";
let photoId = "";

const frameOf = (page: Page): FrameLocator => page.frameLocator('iframe[name^="ty:"]');
const entry = (page: Page, customer: string) => frameOf(page).locator(".pb-entry").filter({ hasText: customer });
const phone = (browser: Browser, user: Parameters<typeof signIn>[1]): Promise<Page> => signIn(browser, user, { locale: "de-DE", viewport: PHONE });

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

async function fill(frame: FrameLocator, customer: string): Promise<void> {
  await frame.getByRole("textbox", { name: /^Kunde/u }).fill(customer);
  await frame.getByRole("textbox", { name: /^Abholung/u }).fill("Lager Nord, Tor 3");
  await frame.getByRole("textbox", { name: /^Lieferung/u }).fill("Baustelle Süd");
  await frame.getByLabel(/^Termin/u).fill("2027-01-04");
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
        grants:
          - {who: {kind: owner}, ${everything}}
          - {who: {kind: audience}, ${everything}, rows: own}
          - {who: {kind: group, id: ${DISPATCH}, label: Disposition}, read: true}
  offline:
    tables: [orders]
`,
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
    await expect(entry(page, EARLY)).toContainText("Wartet auf eine Entscheidung", { timeout: 3_000 });
  }).toPass({ timeout: 45_000 });
  await expect(entry(page, EARLY).getByRole("button", { name: /übergeben/u })).toHaveCount(0);
  await page.context().close();
});

test("an order with a photo starts one run in the same step", async ({ browser }, info) => {
  const page = await phone(browser, DRIVER);
  const frame = await openForm(page);
  await fill(frame, WITH_PHOTO);
  await frame.getByRole("button", { name: "Foto aufnehmen" }).click();
  const dialog = page.getByRole("dialog");
  const chooser = page.waitForEvent("filechooser");
  await dialog.getByRole("button", { name: "Foto auswählen" }).click();
  await (await chooser).setFiles(PHOTO);
  const uploaded = page.waitForResponse((r) => r.url().endsWith("/gw/v1/attachments") && r.request().method() === "POST");
  await dialog.getByRole("button", { name: "Foto verwenden" }).click();
  photoId = ((await (await uploaded).json()) as { id: string }).id;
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
  await expect(entry(page, OFFLINE)).toContainText("Wartet auf eine Entscheidung");
  await page.context().close();
});

test("another driver sees neither the orders nor the photo, also with the link", async ({ browser }) => {
  const page = await phone(browser, OTHER_DRIVER);
  await page.goto(`/a/${app.slug}`);
  await expect(frameOf(page).getByText("Noch keine Einträge.")).toBeVisible();
  await page.goto(`/a/${app.slug}/orders/${photoOrder}`);
  await expect(frameOf(page).getByText("Diesen Eintrag gibt es nicht, oder Sie dürfen ihn nicht sehen.")).toBeVisible();
  // The id of the photo opens nothing either: asked with a frame of the app, as the shell would.
  const api = new Api(page);
  const launch = await api.json<{ app_id: string; release_id: string }>("GET", `/api/v1/apps/${app.slug}/launch`);
  const { frame } = await api.json<{ frame: string }>("POST", "/gw/v1/frames", { app_slug: app.slug, version: launch.release_id });
  const response = await api.request("POST", "/gw/v1/rpc", {
    v: 1, id: "photo", app_id: launch.app_id, app_slug: app.slug, version: launch.release_id, method: "media.read", params: { attachment_id: photoId }, frame,
  });
  expect(await response.json()).toMatchObject({ ok: false, error: { code: "not_found" } });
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
  await expect(entry(page, EARLY)).toContainText("Wartet auf eine Entscheidung");
  await expect(entry(page, WITH_PHOTO)).toContainText("Genehmigt");
  await expect(entry(page, OFFLINE)).toContainText("Abgelehnt");
  await shot(page, info, "states-de");
  // Nothing is wider than the phone.
  expect(await frameOf(page).locator("body").evaluate((body) => body.scrollWidth <= body.ownerDocument.documentElement.clientWidth)).toBe(true);
  await page.context().close();
});
