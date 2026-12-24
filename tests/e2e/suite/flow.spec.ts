/**
 * A request with approval through papaia Flow, from the choice of the workflow
 * to the decision (ADR-0077, ADR-0092, ADR-0095). Flow answers under the
 * address of the platform catalog; no setting of the gateway names it.
 */
import { expect, type FrameLocator, type Page, test } from "@playwright/test";

import { Api, type PublishedApp, requireStack, signIn, USERS } from "../full-stack/stack.ts";
import { APPROVER, enableWorkflow, FOREIGN_TEXT, orderApp, pairWithFlow, run, STARTER, stepApp } from "./suite.ts";

test.describe.configure({ mode: "serial" });

interface Process {
  readonly workflow: string;
  readonly title: { readonly de: string };
  readonly target: string | null;
  readonly requested: boolean;
  readonly declined: { readonly reason: string | null } | null;
  readonly fields: readonly { readonly name: string; readonly type: string; readonly required: boolean; readonly options: readonly string[] }[];
}
interface Listing {
  readonly state: string;
  readonly items: readonly Process[];
}
interface Task {
  /** `flow:task:<n>`, as Flow names the item. */
  readonly id: string;
  readonly source: string;
  readonly title: { readonly de: string };
}

const ITEM = `Monitor ${run}`;
let app: PublishedApp;

const numberOf = (task: Task): string => task.id.slice(task.id.lastIndexOf(":") + 1);
const frameOf = (page: Page): FrameLocator => page.frameLocator('iframe[name^="ty:"]');

async function processNamed(api: Api, workflow: string): Promise<Process> {
  const listing = await api.json<Listing>("GET", "/gw/v1/flow/processes");
  expect(listing.state).toBe("ready");
  expect(JSON.stringify(listing)).not.toContain(FOREIGN_TEXT);
  const found = listing.items.find((item) => item.workflow === workflow);
  if (found === undefined) throw new Error(`${workflow} is not in the list`);
  return found;
}

/** Fills in and sends the order form of the app that is open. */
async function order(frame: FrameLocator, item: string, amount: string): Promise<void> {
  await frame.getByRole("textbox", { name: /^Gegenstand/u }).fill(item);
  await frame.getByRole("combobox", { name: /^Art/u }).selectOption("Kauf");
  await frame.getByRole("textbox", { name: /^Betrag in Euro/u }).fill(amount);
  await frame.getByRole("button", { name: "Bestellung senden" }).click();
}

/** The open Flow tasks of the person, as Studio lists them. */
async function flowTasks(api: Api): Promise<readonly Task[]> {
  const listed = await api.json<{ tasks: readonly Task[] }>("GET", "/gw/v1/me/tasks");
  return listed.tasks.filter((task) => task.source === "flow");
}

/** The one task that was not there before. */
async function newTask(api: Api, known: ReadonlySet<string>): Promise<Task> {
  const added = async (): Promise<readonly Task[]> => (await flowTasks(api)).filter((task) => !known.has(task.id));
  await expect.poll(async () => (await added()).length).toBe(1);
  const [task] = await added();
  if (task === undefined) throw new Error("the new task is gone");
  return task;
}

test.beforeAll(async ({ browser }) => {
  requireStack();
  await pairWithFlow();
  await enableWorkflow(browser, "suite-order");
  await stepApp(browser);
  app = await orderApp(browser);
});

test("an author sees the own workflows with their fields and which of them apps may start", async ({ browser }) => {
  const page = await signIn(browser, USERS.authorQ3);
  const found = await processNamed(new Api(page), "suite-order");
  expect(found.title.de).toBe("Bestellung freigeben");
  expect(found.target).toBe("suite-order");
  expect(found.fields.map((field) => [field.name, field.type, field.required])).toEqual([
    ["item", "text", true],
    ["kind", "choice", true],
    ["amount", "number", true],
    ["needed_by", "date", false],
  ]);
  expect(found.fields[1]?.options).toEqual(["Kauf", "Miete"]);
  await page.context().close();
});

test("a request to enable a workflow reaches the administrators, and the answer comes back", async ({ browser }) => {
  const page = await signIn(browser, USERS.authorQ3);
  const author = new Api(page);
  const before = await processNamed(author, "suite-travel");
  expect(before.target).toBeNull();
  await author.json("POST", "/gw/v1/flow/enable-requests", { workflow: "suite-travel" });
  expect((await processNamed(author, "suite-travel")).requested).toBe(true);
  // Nobody else reads who asked for what.
  expect((await author.request("GET", "/gw/v1/flow/enable-requests")).status()).toBe(403);
  // A workflow outside the own list is not confirmed.
  expect((await author.request("POST", "/gw/v1/flow/enable-requests", { workflow: "suite-unknown" })).status()).toBe(404);

  const adminPage = await signIn(browser, USERS.admin);
  const admin = new Api(adminPage);
  const open = await admin.json<{ items: { id: string; workflow: string; title: string }[] }>("GET", "/gw/v1/flow/enable-requests");
  const request = open.items.find((item) => item.workflow === "suite-travel");
  expect(request?.title).toBe("Dienstreise beantragen");
  await admin.json("POST", `/gw/v1/flow/enable-requests/${request?.id ?? ""}/decline`, { reason: `Nur über das Reiseportal (${run}).` });
  await adminPage.context().close();

  const after = await processNamed(author, "suite-travel");
  expect(after.requested).toBe(false);
  expect(after.declined?.reason).toBe(`Nur über das Reiseportal (${run}).`);
  await page.context().close();
});

test("an order that breaks a rule of the workflow says which one, without a word of Flow", async ({ browser }) => {
  const page = await signIn(browser, STARTER, { locale: "de-DE" });
  await page.goto(`/a/${app.slug}`);
  const frame = frameOf(page);
  await order(frame, ITEM, "9.000");
  await expect(frame.getByText("„Betrag in Euro“ muss zwischen 1 und 5.000 liegen.").first()).toBeVisible();
  await expect(frame.getByRole("textbox", { name: /^Gegenstand/u })).toHaveValue(ITEM);
  expect(await frame.locator("body").innerText()).not.toContain(FOREIGN_TEXT);
  await page.context().close();
});

test("an order waits in the own list, is decided in a Studio app by someone else and reads rejected", async ({ browser }) => {
  const approverPage = await signIn(browser, APPROVER, { locale: "de-DE" });
  const approver = new Api(approverPage);
  const known = new Set((await flowTasks(approver)).map((task) => task.id));

  const page = await signIn(browser, STARTER, { locale: "de-DE" });
  await page.goto(`/a/${app.slug}`);
  const frame = frameOf(page);
  await order(frame, ITEM, "1.200");
  const mine = frame.locator('[data-block-id="mine"]');
  await expect(mine.getByText("Wartet auf eine Entscheidung")).toHaveCount(1);
  // The one who asked has no task.
  expect(await flowTasks(new Api(page))).toEqual([]);

  const task = await newTask(approver, known);
  await approverPage.goto(`/tasks/${numberOf(task)}`);
  const step = frameOf(approverPage);
  await expect(step.locator("#item")).toHaveText(ITEM);
  // Only the business values reach the app, not who else may decide.
  await expect(step.locator("#keys")).toHaveText("amount, item, kind");
  await step.getByRole("button", { name: "Ablehnen" }).click();
  await expect(step.locator("#state")).toHaveText("entschieden: rejected");
  await expect.poll(async () => (await flowTasks(approver)).some((left) => left.id === task.id)).toBe(false);
  await approverPage.context().close();

  await mine.getByRole("button", { name: /^Aktualisieren/u }).click();
  await expect(mine.getByText("Abgelehnt")).toHaveCount(1);
  await expect(mine.getByText("Abgeschlossen")).toHaveCount(0);
  await page.context().close();
});

test("whoever sent an order cannot decide it, and nobody else sees it among the own orders", async ({ browser }) => {
  const other = await signIn(browser, APPROVER);
  const approver = new Api(other);
  const known = new Set((await flowTasks(approver)).map((task) => task.id));
  const page = await signIn(browser, STARTER);
  const api = new Api(page);
  const started = await api.rpc(app, "egress.send", { channel: "flow", target: "suite-order", payload: { item: `${ITEM} b`, kind: "Miete", amount: 10 } });
  expect(started.ok, JSON.stringify(started.error)).toBe(true);

  const task = await newTask(approver, known);
  const refused = await api.request("GET", `/gw/v1/tasks/${numberOf(task)}`);
  expect(refused.status()).toBe(403);
  expect(await refused.text()).toContain("flow_task_not_assigned");
  expect(await refused.text()).not.toContain(FOREIGN_TEXT);

  const runs = await approver.rpc(app, "flow.runs", { target: "suite-order" });
  expect(runs.ok, JSON.stringify(runs.error)).toBe(true);
  expect((runs.result as { items: unknown[] }).items).toEqual([]);
  await other.context().close();
  await page.context().close();
});

test("the task list names the open step with its source, and leads into the app", async ({ browser }) => {
  const page = await signIn(browser, APPROVER, { locale: "de-DE" });
  const [first] = await flowTasks(new Api(page));
  expect(first).toBeDefined();
  // The overview counts it; the list shows it and opens the step in Studio.
  await page.goto("/");
  await expect(page.getByRole("region", { name: "Meine Aufgaben" })).not.toContainText("nicht erreichbar");
  await page.goto("/tasks");
  const link = page.getByRole("link", { name: first?.title.de ?? "" }).first();
  await link.click();
  await expect(page).toHaveURL(/\/tasks\/\d+$/u);
  await expect(frameOf(page).getByRole("button", { name: "Genehmigen" })).toBeVisible();
  await page.context().close();
});

test("the own data name how many workflows were started, without what was entered", async ({ browser }) => {
  const page = await signIn(browser, STARTER, { locale: "de-DE" });
  const own = await new Api(page).json<{ started_workflows: number }>("GET", "/api/v1/me/data");
  expect(own.started_workflows).toBeGreaterThanOrEqual(2);
  expect(JSON.stringify(own)).not.toContain(ITEM);
  await page.goto("/me/data");
  await expect(page.getByText(`Gestartet: ${String(own.started_workflows)}`, { exact: true })).toBeVisible();
  await page.context().close();
});
