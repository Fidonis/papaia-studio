/**
 * A platform update (ADR-0100): while the core holds its write lock, reading
 * goes on and nothing is saved, with a quiet notice instead of an error; the
 * first request after the lock is gone works again, without a restart.
 */
import { randomUUID } from "node:crypto";
import { mkdirSync, renameSync, rmSync, writeFileSync } from "node:fs";
import { join } from "node:path";

import { type APIResponse, expect, type FrameLocator, type Page, test } from "@playwright/test";

import { Api, type PublishedApp, publishTemplate, REPO_ROOT, requireStack, signIn, USERS } from "../full-stack/stack.ts";
import { run } from "./suite.ts";

test.describe.configure({ mode: "serial" });

const STATE = join(REPO_ROOT, "deploy", "compose", "suite-double", "run", "state");
const LOCK = join(STATE, "write-lock.json");
const NOTICE_DE = "Die Plattform wird gerade aktualisiert. Lesen geht weiter; Speichern ist in Kürze wieder möglich.";
/** The console asks every ten seconds. */
const NOTICED = { timeout: 20_000 };

/** The lock as the core writes it: complete, then put in place by a rename. */
function lock(active: boolean): void {
  mkdirSync(STATE, { recursive: true });
  const document = { schema: "papaia.write-lock/1", active, since: Math.floor(Date.now() / 1000), upgrade_id: "e2e", from: "1.15.0", to: "1.16.0", message: "e2e" };
  writeFileSync(`${LOCK}.new`, `${JSON.stringify(document)}\n`, { mode: 0o644 });
  renameSync(`${LOCK}.new`, LOCK);
}
const unlock = (): void => {
  rmSync(LOCK, { force: true });
};
const frameOf = (page: Page): FrameLocator => page.frameLocator('iframe[name^="ty:"]');

async function refused(answer: APIResponse): Promise<void> {
  expect(answer.status()).toBe(503);
  expect(answer.headers()["retry-after"]).toBe("60");
  expect(await answer.json()).toMatchObject({ code: "platform_update", module_code: "STUDIO-HALT-003", message_key: "gateway.platform_update" });
}

let app: PublishedApp;
let handover: PublishedApp;

test.beforeAll(async ({ browser }) => {
  requireStack();
  unlock();
  const page = await signIn(browser, USERS.authorQ3);
  const api = new Api(page);
  app = await publishTemplate(api, "block-app", `suite-update-${run}`.slice(0, 40));
  handover = await publishTemplate(api, "shift-checklist", `suite-handover-${run}`.slice(0, 40));
  await page.context().close();
});

test.afterAll(unlock);

test("saving is refused with the reason, reading goes on, and work continues right after", async ({ browser }) => {
  const page = await signIn(browser, USERS.authorQ3, { locale: "de-DE" });
  const api = new Api(page);
  const row = { subject: `Vor dem Update ${run}`, area: "Lager" };
  expect((await api.rpc(app, "store.insert", { table: "reports", rows: [row] })).ok).toBe(true);
  await page.goto(`/a/${app.slug}`);
  const frame = frameOf(page);
  await expect(frame.getByText(row.subject)).toBeVisible({ timeout: 30_000 });
  const field = frame.getByRole("textbox", { name: /^Betreff/u });
  await field.fill(`Im Update ${run}`);

  lock(true);
  const insert = await api.rpc(app, "store.insert", { table: "reports", rows: [row] });
  expect(insert.error).toMatchObject({ code: "unavailable", message_key: "gateway.platform_update" });
  await refused(await api.request("POST", "/api/v1/apps", { slug: `never-${run}`, name: "Never", team: "purchasing", via: "ui" }));
  await refused(await api.request("PUT", `/api/v1/me/favourites/${app.id}`));
  await refused(await api.request("POST", `/api/v1/reviews/${randomUUID()}:approve`, { role: "team_reviewer", comment: "never" }));
  expect((await api.rpc(app, "store.query", { table: "reports" })).ok).toBe(true);
  expect((await api.rpc(app, "store.aggregate", { table: "reports", queries: [{}] })).ok).toBe(true);
  expect((await api.request("GET", "/api/v1/apps")).status()).toBe(200);

  // One quiet line above the app, whose frame stays as it is.
  const notice = page.locator(".platform-update");
  await expect(notice).toHaveText(NOTICE_DE, NOTICED);
  await expect(page.getByRole("alert").filter({ hasText: NOTICE_DE })).toHaveCount(0);
  await expect(field).toHaveValue(`Im Update ${run}`);
  await frame.getByRole("group", { name: /^Bereich/u }).getByRole("radio", { name: "Lager" }).check();
  await frame.getByRole("button", { name: "Meldung absenden" }).click();
  await expect(frame.getByText(/Die Plattform wird gerade aktualisiert/u).first()).toBeVisible();
  await expect(field).toHaveValue(`Im Update ${run}`);
  // Somebody else can still sign in.
  const other = await signIn(browser, USERS.authorQ2);
  await other.context().close();

  unlock();
  // The very next request, without waiting for anything.
  expect((await api.rpc(app, "store.insert", { table: "reports", rows: [{ subject: "Nach dem Update", area: "Lager" }] })).ok).toBe(true);
  await frame.getByRole("button", { name: "Meldung absenden" }).click();
  await expect(frame.getByText("Danke! Ihre Meldung ist eingegangen.")).toBeVisible();
  await expect(notice).toHaveCount(0, NOTICED);
  await page.context().close();
});

test("an entry with offline capture waits on the device and is stored once", async ({ browser }) => {
  const page = await signIn(browser, USERS.authorQ3, { locale: "de-DE" });
  await page.goto(`/a/${handover.slug}`);
  const frame = frameOf(page);
  await expect(frame.locator("body")).toHaveAttribute("data-ready", "true", { timeout: 30_000 });
  const note = `Band 2 quietscht ${run}`;
  lock(true);
  await frame.locator("#area").selectOption("line-2");
  await frame.locator("#shift-late").check();
  await frame.locator("#open").fill(note);
  await frame.getByRole("button", { name: /^(Hand over shift|Schicht übergeben)$/u }).click();
  await expect(page.getByRole("button", { name: /1 Eintrag wartet auf das Senden/u }).first()).toBeVisible();
  // Tried again meanwhile, it still waits.
  await page.waitForTimeout(3_000);
  await expect(page.getByRole("button", { name: /1 Eintrag wartet auf das Senden/u }).first()).toBeVisible();

  unlock();
  await expect(page.getByRole("button", { name: /auf das Senden/u })).toHaveCount(0, { timeout: 90_000 });
  await page.reload();
  await expect(frame.locator("body")).toHaveAttribute("data-ready", "true", { timeout: 30_000 });
  await expect(frame.getByText(note)).toHaveCount(1);
  await page.context().close();
});

test("a lock that is off locks nothing, a damaged one locks, and a stop can be set meanwhile", async ({ browser }) => {
  const page = await signIn(browser, USERS.authorQ3);
  const api = new Api(page);
  const saves = async (): Promise<boolean> => (await api.rpc(app, "store.insert", { table: "reports", rows: [{ subject: "x", area: "Lager" }] })).ok;
  lock(false);
  expect(await saves()).toBe(true);
  writeFileSync(LOCK, "{");
  expect(await saves()).toBe(false);

  const officer = await signIn(browser, USERS.killswitch);
  const stop = await new Api(officer).request("POST", "/api/v1/killswitches", { level: "app", target: app.id, reason: "Suite test: stop during an update" });
  expect(stop.status(), await stop.text()).toBeLessThan(300);
  await expect.poll(async () => (await api.rpc(app, "store.query", { table: "reports" })).ok).toBe(false);
  unlock();
  await officer.context().close();
  await page.context().close();
});
