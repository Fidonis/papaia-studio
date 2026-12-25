/**
 * One day of a driver, on a phone, across three parts of Studio: the dispatcher
 * assigns an order (ADR-0104), the driver finds it as a task and confirms it
 * with a photo, reads the delivery note with a model and the rules for
 * dangerous goods (ADR-0103), and hands it over after the shell has asked; the
 * approver opens entry and pages from the link and decides. The model is the
 * stand-in of tests/document-check: it knows the pictures and reads nothing.
 */
import { join } from "node:path";

import { type Browser, expect, type Page, test } from "@playwright/test";

import { Api, IdpAdmin, type PublishedApp, REPO_ROOT, requireStack, signIn, USERS } from "../full-stack/stack.ts";
import { call, deliveryApp, dispatchApp, driversApp, entry, fill, frameOf, open, openForm, openOrders, phone, reaches, save, shot, takePhoto, today } from "./drivers.ts";
import { APPROVER, consoleTasks, enableWorkflow, pairWithFlow, run, stepApp } from "./suite.ts";

test.describe.configure({ mode: "serial" });

const ORDERS = "suite-driver-order";
const NOTES = "suite-delivery-note";
const MODEL = "vision-stub";
const DRIVER = USERS.dataOwner;
const DRIVER_NAME = "Dora Owner";
const OTHER_DRIVER = USERS.authorQ2;
const DISPATCH = `story-${run}`;
const CUSTOMER = `Musterbau ${run}`;
const FILES = join(REPO_ROOT, "tests", "document-check", "files");
const NOTE = [join(FILES, "01-de-paint.jpg"), join(FILES, "20-de-statement.jpg")];
const NOTE_NO = "LS-20417";

const idp = new IdpAdmin();
let groupId = "";
let orders: PublishedApp;
let notes: PublishedApp;
let dispatch: PublishedApp;
let noteId = "";
let pages: readonly string[] = [];

/** Two administrators put the stand-in into the model catalog. */
async function addModel(browser: Browser): Promise<void> {
  const first = await signIn(browser, USERS.admin);
  const spec = { alias: MODEL, backends: [{ id: MODEL, base_url: "http://vision-stub:8099/v1", model: MODEL, location: "local", max_class: "personal", images: true }] };
  const proposed = await new Api(first).request("PUT", `/api/v1/config/llm-models/${MODEL}`, { spec });
  expect(proposed.status(), await proposed.text()).toBeLessThan(300);
  const change = ((await proposed.json()) as { change_id?: string | null }).change_id;
  await first.context().close();
  if (typeof change !== "string") return;
  const second = await signIn(browser, USERS.admin2);
  const approved = await new Api(second).request("POST", `/api/v1/config-changes/${change}:approve`);
  expect([200, 409], await approved.text()).toContain(approved.status());
  await second.context().close();
}

/** The driver's tasks for assigned entries of `app`, as the personal area gets them. */
async function assigned(page: Page, app: PublishedApp): Promise<readonly { readonly id: string }[]> {
  return (await consoleTasks(new Api(page))).filter((task) => task.id.startsWith("studio:assigned_entry:") && JSON.stringify(task).includes(`/a/${app.slug}/`));
}

/** Gives both pages of the delivery note to the open page "Lieferschein prüfen". */
async function readNote(page: Page, chosen: () => Promise<void> = () => Promise.resolve()): Promise<void> {
  await frameOf(page).getByRole("button", { name: "Dokument auslesen", exact: true }).click();
  const dialog = page.getByRole("dialog");
  const chooser = page.waitForEvent("filechooser");
  await dialog.getByRole("button", { name: "Datei auswählen" }).click();
  await (await chooser).setFiles(NOTE);
  await expect(dialog.getByRole("listitem")).toHaveCount(2);
  await chosen();
  await dialog.getByRole("button", { name: "2 Seiten verwenden" }).click();
}

test.beforeAll(async ({ browser }) => {
  requireStack();
  await pairWithFlow();
  await stepApp(browser);
  groupId = await idp.createGroup(DISPATCH);
  await idp.addToGroup(APPROVER, groupId);
  await addModel(browser);
  orders = await driversApp(browser, ORDERS, DISPATCH, [DRIVER, OTHER_DRIVER], "Fahraufträge heute");
  notes = await deliveryApp(browser, NOTES, DISPATCH, MODEL);
  dispatch = await dispatchApp(browser, ORDERS, DISPATCH, MODEL);
  await enableWorkflow(browser, ORDERS);
  await enableWorkflow(browser, NOTES);
});

test.afterAll(async () => {
  if (groupId !== "") await idp.deleteGroup(groupId);
});

test("1: the dispatcher records an order and gives it to a driver", async ({ browser }, info) => {
  const page = await phone(browser, APPROVER);
  const form = await openForm(page, orders.slug);
  await fill(form, CUSTOMER, await today(page));
  await shot(page, info, "01-disposition-erfasst");
  await save(form);
  await expect(form.getByText(/^(Gespeichert und übergeben|Der Eintrag ist gespeichert)/u)).toBeVisible();
  const list = await open(page, orders.slug, "Aufträge zuweisen");
  const order = entry(page, CUSTOMER);
  await order.getByRole("combobox").selectOption({ label: DRIVER_NAME });
  await order.scrollIntoViewIfNeeded();
  await shot(page, info, "02-disposition-waehlt-fahrer");
  await order.getByRole("button", { name: /^Zuweisen/u }).click();
  await expect(list.getByText(`„${CUSTOMER}“ ist ${DRIVER_NAME} zugewiesen.`)).toBeVisible();
  await shot(page, info, "03-disposition-zugewiesen");
  await page.context().close();
});

test("2: the driver finds it among the tasks and confirms it with a photo", async ({ browser }, info) => {
  const page = await phone(browser, DRIVER);
  await expect.poll(async () => (await assigned(page, orders)).length).toBe(1);
  await page.goto("/tasks");
  const task = page.getByRole("link", { name: "Ihnen zugewiesen: Eintrag in Fahraufträge heute" });
  await expect(task).toBeVisible();
  await expect(page.getByText(CUSTOMER)).toHaveCount(0); // the task says nothing of the order
  await shot(page, info, "04-fahrer-aufgabe");
  await task.click();
  await expect(page).toHaveURL(new RegExp(`/a/${orders.slug}/mine$`, "u"));
  const order = entry(page, CUSTOMER);
  await expect(order).toContainText("Noch nicht bestätigt");
  // One line refreshes everything, and the page for assigning is not there.
  await expect(frameOf(page).getByRole("button", { name: "Aktualisieren", exact: true })).toHaveCount(1);
  await expect(frameOf(page).getByRole("button", { name: "Aufträge zuweisen", exact: true })).toHaveCount(0);
  await shot(page, info, "05-fahrer-meine-auftraege");
  await order.getByRole("button", { name: /^Angenommen/u }).click();
  await expect(order).toContainText(/Angenommen: \d/u);
  await expect.poll(async () => (await assigned(page, orders)).length).toBe(0);
  await takePhoto(page, /^Foto hinzufügen/u);
  await order.getByRole("button", { name: /^Erledigt/u }).scrollIntoViewIfNeeded();
  await shot(page, info, "06-fahrer-foto");
  await order.getByRole("button", { name: /^Erledigt/u }).click();
  await expect(order).toContainText(/Erledigt: \d/u);
  await shot(page, info, "07-fahrer-erledigt");
  await page.context().close();
});

test("3: the driver reads the delivery note, and the rules find dangerous goods", async ({ browser }, info) => {
  const page = await phone(browser, DRIVER);
  await page.goto(`/a/${notes.slug}`);
  const app = frameOf(page);
  await expect(app.getByRole("button", { name: "Dokument auslesen", exact: true })).toBeVisible();
  await shot(page, info, "08-fahrer-lieferschein-start");
  await readNote(page, () => shot(page, info, "09-fahrer-seiten"));
  await expect(app.getByLabel(/^Lieferschein-Nr/u)).toHaveValue(NOTE_NO, { timeout: 60_000 });
  await expect(app.getByRole("button", { name: /^Gefahrgut: Hinweise gefunden/u })).toBeVisible();
  await app.getByRole("button", { name: /^Gefahrgut: Hinweise gefunden/u }).scrollIntoViewIfNeeded();
  await shot(page, info, "10-fahrer-gefahrgut");
  // What the model did not read, the person writes.
  await app.getByLabel(/^Ware/u).fill("Kunstharzlack rot, 18 Eimer; Pinselset, 5 Stück");
  const button = app.getByRole("button", { name: "Geprüft, speichern und übergeben" });

  // Declined: nothing is saved and nothing sent.
  await button.click();
  const question = page.getByRole("dialog", { name: "Bitte bestätigen: Ablauf starten" });
  await expect(question).toContainText(NOTE_NO);
  // The driver reads the words of the app; the names of the process stand beside them.
  for (const words of ["Lieferschein-Nr.", "Lieferant", "Gefahrgut-Prüfung", "Hinweise gefunden", "Link zum Eintrag"]) await expect(question).toContainText(words);
  await shot(page, info, "11-fahrer-bestaetigung");
  await question.getByRole("button", { name: "Abbrechen" }).click();
  await expect(app.getByText("Es wurde nichts gespeichert und nichts gesendet. Ihre Eingaben sind noch da.")).toBeVisible();
  expect(await call(page, notes.slug, "store.query", { table: "delivery_notes" })).toMatchObject({ ok: true, result: { rows: [] } });

  await button.click();
  const answered = page.waitForResponse(async (r) => r.url().endsWith("/gw/v1/rpc") && (r.request().postData() ?? "").includes('"store.insert"') && ((await r.json()) as { ok: boolean }).ok);
  await question.getByRole("button", { name: "Ausführen" }).click();
  const answer = (await (await answered).json()) as { result: { ids: string[]; process: { status: string } } };
  expect(answer.result.process.status).toBe("started");
  noteId = answer.result.ids[0] ?? "";
  await expect(app.getByText("Gespeichert und übergeben. Den Stand finden Sie unter Lieferscheine mit Stand der Freigabe.")).toBeVisible();
  await shot(page, info, "12-fahrer-uebergeben");
  const stored = await call(page, notes.slug, "store.query", { table: "delivery_notes" });
  const [row] = (stored.result as { rows: Record<string, unknown>[] }).rows;
  expect(row).toMatchObject({ note_no: NOTE_NO, dg_result: "found" });
  pages = [String(row?.["page"]), String(row?.["page_2"])];
  await page.context().close();

  // Another driver reaches neither the note nor a page.
  const other = await phone(browser, OTHER_DRIVER);
  expect(await call(other, notes.slug, "store.query", { table: "delivery_notes" })).toMatchObject({ ok: true, result: { rows: [] } });
  for (const attachment_id of pages) expect(await call(other, notes.slug, "media.read", { attachment_id })).toMatchObject({ ok: false, error: { code: "not_found" } });
  await other.context().close();
});

test("4: the approver sees entry and pages, and decides", async ({ browser }, info) => {
  const page = await phone(browser, APPROVER);
  await page.goto(`/a/${notes.slug}/notes/${noteId}`);
  const linked = frameOf(page).locator(".pb-entries-linked");
  await expect(linked).toContainText(NOTE_NO);
  await expect(linked).toContainText("Hinweise gefunden");
  await shot(page, info, "13-freigabe-eintrag");
  for (const label of ["Bild der ersten Seite", "Seite 2"]) {
    await linked.getByRole("button", { name: new RegExp(`^${label}: Foto anzeigen`, "u") }).click();
  }
  const images = linked.getByRole("img");
  await expect(images).toHaveCount(2);
  for (const image of await images.all()) expect(await image.evaluate((node: HTMLImageElement) => node.naturalWidth)).toBeGreaterThan(0);
  await images.last().scrollIntoViewIfNeeded();
  await shot(page, info, "14-freigabe-seiten");
  let decided = false;
  for (const task of await openOrders(new Api(page))) {
    await page.goto(`/tasks/${task}`);
    const step = frameOf(page);
    await expect(step.locator("#item")).not.toHaveText("");
    if ((await step.locator("#item").textContent()) !== NOTE_NO) continue;
    await shot(page, info, "15-freigabe-schritt");
    await step.locator('button[value="approved"]').click();
    await expect(step.locator("#state")).toHaveText("entschieden: approved");
    decided = true;
    break;
  }
  expect(decided).toBe(true);
  await page.context().close();
});

test("5: the driver reads the decision", async ({ browser }, info) => {
  const page = await phone(browser, DRIVER);
  await open(page, notes.slug, "Geprüfte Lieferscheine");
  await reaches(page, NOTE_NO, "Genehmigt");
  await entry(page, NOTE_NO).scrollIntoViewIfNeeded();
  await shot(page, info, "16-fahrer-genehmigt");
  expect(await frameOf(page).locator("body").evaluate((body) => body.scrollWidth <= body.ownerDocument.documentElement.clientWidth)).toBe(true);
  await page.context().close();
});

test("6: after a model answer the shell asks before an order is assigned", async ({ browser }, info) => {
  const page = await phone(browser, APPROVER);
  const form = await openForm(page, dispatch.slug);
  const customer = `Nach Lieferschein ${run}`;
  await fill(form, customer, await today(page));
  await save(form);
  // The list on the first page may hold an answer of the model, so the start asks too.
  await page.getByRole("dialog", { name: "Bitte bestätigen: Ablauf starten" }).getByRole("button", { name: "Ausführen" }).click();
  await expect(form.getByText(/^(Gespeichert und übergeben|Der Eintrag ist gespeichert)/u)).toBeVisible();
  // The same open page reads a document and then assigns.
  await form.getByRole("button", { name: "Mehr", exact: true }).click();
  await form.getByRole("button", { name: "Lieferschein prüfen", exact: true }).click();
  await readNote(page);
  await expect(form.getByLabel(/^Lieferschein-Nr/u)).toHaveValue(NOTE_NO, { timeout: 60_000 });
  await form.getByRole("button", { name: "Aufträge zuweisen", exact: true }).click();
  const order = entry(page, customer);
  await order.getByRole("combobox").selectOption({ label: DRIVER_NAME });
  await order.getByRole("button", { name: /^Zuweisen/u }).click();
  const question = page.getByRole("dialog", { name: "Bitte bestätigen: Einen Eintrag einer Person zuweisen" });
  await expect(question).toContainText(DRIVER_NAME);
  await expect(question).toContainText("Zugewiesen an");
  await expect(question.locator('[data-pk-confirm="object"] bdi')).toHaveText(new RegExp(`^${customer}`, "u"));
  await expect(question).not.toContainText("assignee");
  await shot(page, info, "17-disposition-bestaetigung");
  await question.getByRole("button", { name: "Abbrechen" }).click();
  await expect(question).toHaveCount(0);
  const driver = await phone(browser, DRIVER);
  expect(await assigned(driver, dispatch)).toEqual([]);
  await order.getByRole("button", { name: /^Zuweisen/u }).click();
  await question.getByRole("button", { name: "Ausführen" }).click();
  await expect(form.getByText(`„${customer}“ ist ${DRIVER_NAME} zugewiesen.`)).toBeVisible();
  await expect.poll(async () => (await assigned(driver, dispatch)).length).toBe(1);
  await driver.context().close();
  await page.context().close();
});
