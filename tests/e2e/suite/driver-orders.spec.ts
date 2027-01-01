/**
 * Entries that go on to a process (ADR-0104), on a phone: drivers record orders
 * with the template "Driver orders", each order starts one run in papaia Flow,
 * and the dispatcher decides. The other way, the dispatcher gives an order to a
 * driver, who confirms it. Two drivers and a dispatcher prove who sees what.
 */
import { expect, test } from "@playwright/test";

import { Api, IdpAdmin, type PublishedApp, requireStack, USERS } from "../full-stack/stack.ts";
import { call, driversApp, entry, fill, frameOf, open, openForm, openOrders, phone, reaches, save, shot, takePhoto, today } from "./drivers.ts";
import { APPROVER, enableWorkflow, pairWithFlow, run, stepApp } from "./suite.ts";

test.describe.configure({ mode: "serial" });

const WORKFLOW = "suite-driver-order";
const DRIVER = USERS.authorQ2;
const OTHER_DRIVER = USERS.dataOwner;
/** Their name in the directory of the test realm. */
const OTHER_DRIVER_NAME = "Dora Owner";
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

test.beforeAll(async ({ browser }) => {
  requireStack();
  await pairWithFlow();
  await stepApp(browser);
  groupId = await idp.createGroup(DISPATCH);
  await idp.addToGroup(APPROVER, groupId);
  app = await driversApp(browser, WORKFLOW, DISPATCH, [DRIVER, OTHER_DRIVER]);
});

test.afterAll(async () => {
  if (groupId !== "") await idp.deleteGroup(groupId);
});

test("an order recorded before the workflow is enabled is saved, waits and is handed over later", async ({ browser }, info) => {
  const page = await phone(browser, DRIVER);
  const frame = await openForm(page, app.slug);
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
  await reaches(page, EARLY, "Wartet auf: Fahrauftrag entscheiden");
  await expect(entry(page, EARLY).getByRole("button", { name: /übergeben/u })).toHaveCount(0);
  await page.context().close();
});

test("an order with a photo starts one run in the same step", async ({ browser }, info) => {
  const page = await phone(browser, DRIVER);
  const frame = await openForm(page, app.slug);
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
  const frame = await openForm(page, app.slug);
  await fill(frame, OFFLINE);
  await page.context().setOffline(true);
  await save(frame);
  await expect(frame.getByText(/^Auf diesem Gerät gespeichert\./u)).toBeVisible();
  await shot(page, info, "offline-de");
  await page.context().setOffline(false);
  await expect(page.getByText("Gespeicherte Einträge wurden gesendet.")).toBeVisible({ timeout: 45_000 });
  await page.goto(`/a/${app.slug}`);
  await expect(entry(page, OFFLINE)).toHaveCount(1);
  await reaches(page, OFFLINE, "Wartet auf: Fahrauftrag entscheiden");
  await page.context().close();
});

test("another driver sees neither the orders nor the photo, also with the link", async ({ browser }) => {
  const page = await phone(browser, OTHER_DRIVER);
  await page.goto(`/a/${app.slug}`);
  await expect(frameOf(page).getByRole("region", { name: "Erfasste Aufträge" })).toContainText("Noch keine Einträge.");
  await page.goto(`/a/${app.slug}/orders/${photoOrder}`);
  await expect(frameOf(page).getByText("Diesen Eintrag gibt es nicht, oder Sie dürfen ihn nicht sehen.")).toBeVisible();
  // The id of the photo opens nothing either: asked with a frame of the app, as the shell would.
  expect(await call(page, app.slug, "media.read", { attachment_id: photoId })).toMatchObject({ ok: false, error: { code: "not_found" } });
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
  await expect(entry(page, EARLY)).toContainText("Wartet auf: Fahrauftrag entscheiden");
  await shot(page, info, "states-de");
  // Nothing is wider than the phone.
  expect(await frameOf(page).locator("body").evaluate((body) => body.scrollWidth <= body.ownerDocument.documentElement.clientWidth)).toBe(true);
  await page.context().close();
});

test("the dispatcher records an order for today and gives it to a driver", async ({ browser }, info) => {
  const page = await phone(browser, APPROVER);
  const form = await openForm(page, app.slug);
  await fill(form, GIVEN, await today(page));
  const answered = page.waitForResponse((r) => r.url().endsWith("/gw/v1/rpc") && (r.request().postData() ?? "").includes('"store.insert"'));
  await save(form);
  givenOrder = ((await (await answered).json()) as { result: { ids: string[] } }).result.ids[0] ?? "";
  await expect(form.getByText("Gespeichert und übergeben.", { exact: false })).toBeVisible();

  const list = await open(page, app.slug, "Aufträge zuweisen");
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
  await open(other, app.slug, "Meine Aufträge heute");
  // A page for the dispatcher is of no use to a driver.
  await expect(frameOf(other).getByRole("button", { name: "Aufträge zuweisen", exact: true })).toHaveCount(0);
  await expect(frameOf(other).getByText("Für heute steht nichts an, und von vorher ist nichts offen.")).toBeVisible();
  expect(await call(other, app.slug, "store.query", { table: "orders", where: { id: givenOrder } })).toMatchObject({ ok: true, result: { rows: [] } });
  expect(await call(other, app.slug, "store.assignments", { table: "orders", ids: [givenOrder] })).toMatchObject({ ok: true, result: { items: [] } });
  await other.context().close();

  const page = await phone(browser, OTHER_DRIVER);
  const list = await open(page, app.slug, "Meine Aufträge heute");
  const order = entry(page, GIVEN);
  await expect(order).toContainText("Noch nicht bestätigt");
  await shot(page, info, "my-orders-de");
  await order.getByRole("button", { name: /^Angenommen/u }).click();
  await expect(order).toContainText(/Angenommen: \d/u);
  const proof = await takePhoto(page, /^Foto hinzufügen/u);
  await order.getByRole("button", { name: /^Erledigt/u }).click();
  // With `driver-order-done` enabled (the suite demo seed), "done" is handed over as well.
  await expect(list.getByText(new RegExp(`^„${GIVEN}“: Erledigt(, übergeben)?\\.$`, "u"))).toBeVisible();
  await expect(order).toContainText(/Erledigt: \d/u);
  await shot(page, info, "done-de");
  expect(await frameOf(page).locator("body").evaluate((body) => body.scrollWidth <= body.ownerDocument.documentElement.clientWidth)).toBe(true);

  // Past the building block, with the rights of the driver.
  expect(await call(page, app.slug, "store.update", { table: "orders", where: { id: givenOrder }, set: { goods: "Sand" } })).toMatchObject({ ok: true, result: { count: 0 } });
  expect(await call(page, app.slug, "store.delete", { table: "orders", where: { id: givenOrder } })).toMatchObject({ ok: true, result: { count: 0 } });
  expect(await call(page, app.slug, "store.assign", { table: "orders", id: givenOrder, assignee: null })).toMatchObject({ ok: false, error: { code: "forbidden_or_not_found" } });
  expect(await call(page, app.slug, "store.assignees", { table: "orders" })).toMatchObject({ ok: false, error: { code: "forbidden_or_not_found" } });
  await page.context().close();

  const outsider = await phone(browser, DRIVER);
  expect(await call(outsider, app.slug, "media.read", { attachment_id: proof })).toMatchObject({ ok: false, error: { code: "not_found" } });
  await outsider.context().close();
});

test("the dispatcher sees who confirmed it and when, with the photo", async ({ browser }, info) => {
  const page = await phone(browser, APPROVER);
  const list = await open(page, app.slug, "Aufträge zuweisen");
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
