/**
 * A dashboard built from blocks against the running stack (ADR-0088): the
 * figures are compared with the rows the connector returns to the same app, so
 * a filter that shows a wrong number fails, not only one that shows nothing.
 */
import { randomInt } from "node:crypto";

import { expect, type FrameLocator, type Locator, type Page, test } from "@playwright/test";

import { Api, demoRows, type PublishedApp, publishTemplate, requireStack, seedDemoConnector, signIn, USERS } from "./stack.ts";

test.describe.configure({ timeout: 240_000 });

const run = `${Date.now().toString(36)}${randomInt(1296).toString(36)}`;
/** The arguments of the template's source `invoices`. */
const INVOICES = { issued_from: "2026-07-01", limit: 100 };

test.beforeAll(async ({ browser }) => {
  requireStack();
  const admin = await signIn(browser, USERS.admin);
  await seedDemoConnector(new Api(admin));
  await admin.context().close();
});

interface Opened {
  readonly page: Page;
  readonly api: Api;
  readonly app: PublishedApp;
  readonly frame: FrameLocator;
  readonly block: (id: string) => Locator;
}

async function open(browser: Parameters<typeof signIn>[0], slug: string): Promise<Opened> {
  const page = await signIn(browser, USERS.authorQ3, { locale: "de-DE", viewport: { width: 1440, height: 1000 } });
  const api = new Api(page);
  const app = await publishTemplate(api, "management-dashboard", slug);
  await page.goto(`/a/${app.slug}`);
  const frame = page.frameLocator('iframe[name^="ty:"]');
  const block = (id: string): Locator => frame.locator(`[data-block-id="${id}"]`);
  await expect(frame.locator(".pb-state-loading")).toHaveCount(0, { timeout: 30_000 });
  await expect(frame.locator(".pb-state-error")).toHaveCount(0);
  return { page, api, app, frame, block };
}

/** Requests of the app frame that read data, as they pass the shell. */
function countReads(page: Page): () => number {
  let reads = 0;
  page.on("request", (request) => {
    if (new URL(request.url()).pathname === "/gw/v1/rpc" && (request.postData() ?? "").includes('"data.call"')) reads += 1;
  });
  return () => reads;
}

test("filters change every figure of the page to the right number, and a refresh keeps them", async ({ browser, browserName }) => {
  const { page, api, app, frame, block } = await open(browser, `dash-${browserName}-${run}`);
  const rows = await demoRows(api, app, "list_invoices", INVOICES);
  const withStatus = (status: string): number => rows.filter((row) => row["status"] === status).length;
  const count = block("count").locator(".pb-kpi-value");
  expect(withStatus("paid")).toBeGreaterThan(0);
  expect(withStatus("paid")).toBeLessThan(rows.length);
  await expect(count).toHaveText(String(rows.length));

  // By keyboard: open the list, tick one value.
  const filter = block("filter");
  await filter.locator("summary").focus();
  await page.keyboard.press("Enter");
  await filter.getByRole("checkbox", { name: "Bezahlt", exact: true }).focus();
  await page.keyboard.press("Space");
  await expect(count).toHaveText(String(withStatus("paid")));
  await expect(filter.locator("summary")).toHaveText("Status: 1 gewählt");
  await expect(block("list")).toContainText(`${String(withStatus("paid"))} Einträge`);
  await expect(frame.locator('.pb-visually-hidden[role="status"]').last()).toContainText("Status: Bezahlt");

  // A refresh reads the sources again and leaves the choice alone.
  const reads = countReads(page);
  await frame.getByRole("button", { name: "Aktualisieren", exact: true }).click();
  await expect(frame.locator('.pb-visually-hidden[role="status"]').last()).toHaveText("Zahlen aktualisiert.");
  expect(reads()).toBeGreaterThan(0);
  await expect(frame.locator(".pb-data-bar")).toContainText("Stand:");
  await expect(count).toHaveText(String(withStatus("paid")));

  // Two filters together, then back to the start.
  const customer = String(rows.find((row) => row["status"] === "paid")?.["customer_id"]);
  await filter.getByRole("searchbox", { name: "Kundennummer" }).fill(customer);
  await expect(count).toHaveText(String(rows.filter((row) => row["status"] === "paid" && row["customer_id"] === customer).length));
  await filter.getByRole("button", { name: "Filter zurücksetzen" }).click();
  await expect(count).toHaveText(String(rows.length));
  await expect(filter.locator("summary")).toHaveText("Status: alle");
  await page.context().close();
});

test("a value chosen in the table of a chart filters the page and can be taken back", async ({ browser, browserName }) => {
  const { page, api, app, block } = await open(browser, `drill-${browserName}-${run}`);
  const rows = await demoRows(api, app, "list_invoices", INVOICES);
  const open_ = rows.filter((row) => row["status"] === "open").length;
  const chart = block("by-status");
  await chart.locator("summary").click();
  await chart.getByRole("button", { name: "Nach Offen filtern" }).focus();
  await page.keyboard.press("Enter");
  await expect(block("count").locator(".pb-kpi-value")).toHaveText(String(open_));
  await chart.getByRole("button", { name: "Wieder alle zeigen" }).click();
  await expect(block("count").locator(".pb-kpi-value")).toHaveText(String(rows.length));
  await page.context().close();
});

test("the automatic refresh reads again after a minute, and a failed one says so", async ({ browser, browserName }) => {
  const { page, frame, block } = await open(browser, `auto-${browserName}-${run}`);
  const before = await block("count").locator(".pb-kpi-value").textContent();
  const reads = countReads(page);
  await frame.getByRole("combobox", { name: "Automatisch aktualisieren" }).selectOption({ label: "jede Minute" });
  await expect.poll(reads, { timeout: 90_000, intervals: [1_000] }).toBeGreaterThan(0);
  await expect(block("count").locator(".pb-kpi-value")).toHaveText(before ?? "");

  // While one refresh runs the button starts no second one.
  const refresh = frame.getByRole("button", { name: "Aktualisieren", exact: true });
  await expect(refresh).not.toHaveAttribute("aria-disabled", "true");
  // Not by interception: WebKit hides requests from it once the service worker runs.
  await page.context().setOffline(true);
  await refresh.click();
  await expect(frame.locator(".pb-data-partly")).toBeVisible({ timeout: 30_000 });
  await page.context().setOffline(false);
  await refresh.click();
  await expect(frame.locator(".pb-data-partly")).toHaveCount(0, { timeout: 30_000 });
  await page.context().close();
});
