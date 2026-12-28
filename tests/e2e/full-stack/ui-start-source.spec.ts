/**
 * The start of a dashboard or display (ADR-0098) against the running stack: the
 * source is asked for before anything is created, the first page names the real
 * fields of the demo connector, an amount becomes euros after the author took
 * the proposal over, and a display over an own table becomes an app in which
 * somebody can enter something.
 */
import AxeBuilder from "@axe-core/playwright";
import { randomInt } from "node:crypto";

import { expect, type Locator, type Page, test } from "@playwright/test";

import { Api, demoRows, requireStack, seedDemoConnector, signIn, USERS } from "./stack.ts";

test.describe.configure({ timeout: 180_000 });

const run = `${Date.now().toString(36)}${randomInt(1296).toString(36)}`;
const TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"];
const FUNCTION = "demo/list_invoices";

interface Screens {
  readonly display?: unknown;
  readonly formats?: Record<string, { kind: string; unit?: string }>;
  readonly screens: readonly { readonly blocks: readonly { readonly type: string }[] }[];
}

test.beforeAll(async ({ browser }) => {
  requireStack();
  const admin = await signIn(browser, USERS.admin);
  await seedDemoConnector(new Api(admin));
  await admin.context().close();
});

async function ask(page: Page, tile: "Dashboard" | "Anzeige"): Promise<Locator> {
  await page.goto("/build/new");
  await page.getByRole("button", { name: new RegExp(`^${tile}`, "u") }).click();
  const question = page.getByRole("region", { name: "Woher kommen die Zahlen?" });
  await expect(question.getByRole("radio", { name: /^Eigene Tabelle mit Formular/u })).toBeVisible();
  return question;
}

/** Clicks "App erstellen" and returns the id of the app the workspace opens. */
async function create(page: Page, question: Locator): Promise<string> {
  await question.getByRole("button", { name: "App erstellen" }).click();
  await page.waitForURL((url) => url.pathname.startsWith("/build/") && url.pathname !== "/build/new", { timeout: 30_000 });
  return new URL(page.url()).pathname.split("/")[2] ?? "";
}

async function screensOf(api: Api, appId: string): Promise<Screens> {
  const file = await api.json<{ content: string }>("GET", `/api/v1/apps/${appId}/drafts/main/files?path=app.screens.json`);
  return JSON.parse(file.content) as Screens;
}

const blocksOf = (screens: Screens): string[] => screens.screens.flatMap((screen) => screen.blocks.map((block) => block.type));
const appCount = async (api: Api): Promise<number> => (await api.json<{ items: unknown[] }>("GET", "/api/v1/apps?limit=200")).items.length;
/** No horizontal scrolling of the page. */
const overflow = (page: Page): Promise<number> => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);

test("a dashboard over a function names its fields, and an amount takes the proposed currency", async ({ browser, browserName }) => {
  const page = await signIn(browser, USERS.authorQ3, { locale: "de-DE", viewport: { width: 1440, height: 1000 } });
  const api = new Api(page);
  const before = await appCount(api);
  const question = await ask(page, "Dashboard");
  // Nothing is created without a choice, and the page says what is missing.
  await question.getByRole("button", { name: "App erstellen" }).click();
  await expect(question.getByText("Bitte wählen Sie, woher die Zahlen kommen.")).toBeVisible();
  expect(await appCount(api)).toBe(before);

  await question.getByText("Funktion eines verbundenen Systems", { exact: true }).click();
  const functions = question.getByRole("combobox", { name: /^Funktion/u });
  await functions.selectOption(FUNCTION);
  await expect(question.getByText(/^Felder: .*Gross.*Issue date/u)).toBeVisible();
  // Writing functions are not offered.
  await expect(functions.locator("option", { hasText: "create_purchase_request" })).toHaveCount(0);
  const appId = await create(page, question);

  const canvas = page.locator(".simple-canvas__app");
  await expect(canvas.getByText("Summe: Gross", { exact: true })).toBeVisible({ timeout: 30_000 });
  await expect(canvas.getByText("Einträge nach Status").first()).toBeVisible();
  const screens = await screensOf(api, appId);
  expect(screens.display).toBeUndefined();
  expect(screens.formats).toBeUndefined();
  expect(blocksOf(screens)).toEqual(["filter", "kpi", "kpi", "chart", "chart", "table"]);

  // The proposal has an example and changes nothing before the click.
  await page.getByRole("tab", { name: "Daten" }).click();
  const amount = page.getByRole("listitem", { name: "Zahlenformat von „gross“" });
  await expect(amount).toContainText(/Vorschlag: Betrag mit Währung, zum Beispiel 26\.455,43\s€/u);
  await expect(amount.getByRole("combobox", { name: "Format" })).toHaveValue("");
  await amount.getByRole("button", { name: /^Vorschlag übernehmen/u }).click();
  await expect(amount.getByRole("combobox", { name: "Format" })).toHaveValue("currency");
  await expect(canvas.locator(".pb-kpi-value").nth(1)).toContainText("€");
  await expect.poll(async () => (await screensOf(api, appId)).formats, { timeout: 30_000 }).toEqual({ gross: { kind: "currency", unit: "EUR" } });

  // Published for the author alone: the real figure of the connector, in euros.
  const release = await api.json<{ id: string; status: string }>("POST", `/api/v1/apps/${appId}/releases`, { draft: "main" });
  expect(release.status).toBe("approved");
  const { slug } = await api.json<{ slug: string }>("GET", `/api/v1/apps/${appId}`);
  // The start asks for as many entries as the function gives, not for its short standard page.
  const rows = await demoRows(api, { id: appId, slug, releaseId: release.id }, "list_invoices", { limit: 100 });
  const total = rows.reduce((all, row) => all + Math.round(Number(row["gross"]) * 100), 0) / 100;
  await page.goto(`/a/${slug}`);
  const figures = page.frameLocator('iframe[name^="ty:"]').locator(".pb-kpi-value");
  await expect(figures.nth(0)).toHaveText(String(rows.length), { timeout: 30_000 });
  await expect(figures.nth(1)).toHaveText(new Intl.NumberFormat("de-DE", { style: "currency", currency: "EUR" }).format(total));
  test.info().annotations.push({ type: "app", description: `${browserName} ${run}: ${slug}` });
  await page.context().close();
});

test("a display over an own table becomes an app with a page for entries", async ({ browser }) => {
  const page = await signIn(browser, USERS.authorQ3, { locale: "de-DE" });
  const question = await ask(page, "Anzeige");
  await question.getByText("Eigene Tabelle mit Formular", { exact: true }).click();
  await expect(question.getByText(/In einer Anzeige kann niemand etwas eintragen/u)).toBeVisible();
  const appId = await create(page, question);
  await expect(page.getByText(/wählen „Auf Bildschirm zeigen“/u)).toBeVisible({ timeout: 30_000 });
  const screens = await screensOf(new Api(page), appId);
  expect(screens.display).toBeUndefined();
  expect(blocksOf(screens)).toContain("form");
  await page.context().close();
});

for (const scheme of ["light", "dark"] as const) {
  test(`the question for the source is readable on a phone (${scheme})`, async ({ browser, browserName }) => {
    // The engine crashes (null pointer) in every run when a script reads this page
    // after a query by role, without any axe rule; the page alone stays up. See C6 in
    // ui-preset-editor.spec.ts. Chromium and WebKit check the same markup.
    test.skip(browserName === "firefox", "Firefox crashes when a script reads this page after a query by role");
    const page = await signIn(browser, USERS.authorQ3, { locale: "de-DE", colorScheme: scheme, viewport: { width: 360, height: 780 } });
    const question = await ask(page, "Dashboard");
    // On a wide page the three ways stand in one line.
    await page.setViewportSize({ width: 1440, height: 1000 });
    const tops = await question.locator(".choice-group--cards .choice").evaluateAll((all) => all.map((card) => Math.round(card.getBoundingClientRect().top)));
    expect(new Set(tops).size).toBe(1);
    await page.setViewportSize({ width: 360, height: 780 });
    await question.getByText("Funktion eines verbundenen Systems", { exact: true }).click();
    await question.getByRole("combobox", { name: /^Funktion/u }).selectOption(FUNCTION);
    expect(await overflow(page)).toBeLessThanOrEqual(0);
    const { violations } = await new AxeBuilder({ page }).withTags(TAGS).analyze();
    expect(violations.filter((v) => v.impact === "serious" || v.impact === "critical").map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(" ")).join(" | ")}`)).toEqual([]);
    await page.context().close();
  });
}
