/**
 * A display app on a screen against the running stack (ADR-0089): it shows its
 * figures in the display view, and nothing in or around it can write. The
 * second half is checked at the gateway with the app's own frame, as hostile
 * code in that frame would call it, not only by looking for missing buttons.
 */
import { randomInt } from "node:crypto";

import { expect, type Page, test } from "@playwright/test";

import { Api, demoRows, type PublishedApp, publishTemplate, recordingOf, requireStack, seedDemoConnector, sendRecording, signIn, USERS } from "./stack.ts";

test.describe.configure({ timeout: 180_000 });

const run = `${Date.now().toString(36)}${randomInt(1296).toString(36)}`;

test.beforeAll(async ({ browser }) => {
  requireStack();
  const admin = await signIn(browser, USERS.admin);
  await seedDemoConnector(new Api(admin));
  await admin.context().close();
});

async function published(browser: Parameters<typeof signIn>[0], slug: string): Promise<{ page: Page; api: Api; app: PublishedApp }> {
  const page = await signIn(browser, USERS.authorQ3, { locale: "de-DE", viewport: { width: 1920, height: 1080 } });
  const api = new Api(page);
  return { page, api, app: await publishTemplate(api, "wall-display", slug) };
}

test("the display view shows the app alone, turns its pages and has a way out", async ({ browser, browserName }) => {
  const { page, api, app } = await published(browser, `wall-${browserName}-${run}`);
  await page.goto(`/a/${app.slug}`);
  await expect(page.locator(".pk-sidebar")).toBeVisible();
  await page.getByRole("button", { name: "Auf Bildschirm zeigen" }).click();
  await expect(page).toHaveURL(/[?&]view=display/u);
  await expect(page.locator(".pk-sidebar")).toBeHidden();
  const bar = page.getByRole("region", { name: "Anzeige" });
  await expect(bar).toBeVisible();

  // The address alone does the same, for the bookmark of the screen.
  await page.goto(`/a/${app.slug}?view=display`);
  await expect(page.locator(".pk-sidebar")).toBeHidden();
  await page.goto(`/run/${app.id}?view=display`);
  await expect(page.locator(".pk-sidebar")).toBeHidden();
  const iframe = page.locator('iframe[name^="ty:"]');
  const frame = page.frameLocator('iframe[name^="ty:"]');
  const open = await demoRows(api, app, "list_invoices", { status: "open", limit: 100 });
  await expect(frame.locator('[data-block-id="open-count"] .pb-kpi-value')).toHaveText(String(open.length), { timeout: 30_000 });
  await expect(frame.locator(".pb-display-as-of")).toContainText("Stand:");
  await expect(frame.locator(".pb-display-clock")).toBeVisible();

  // The frame fills what the bar leaves, and got no new rights for the view.
  const box = await iframe.boundingBox();
  expect(box?.width ?? 0).toBeGreaterThanOrEqual(1900);
  expect(box?.height ?? 0).toBeGreaterThanOrEqual(950);
  const allow = (await iframe.getAttribute("allow")) ?? "";
  for (const feature of ["microphone", "camera", "fullscreen", "screen-wake-lock"]) expect(allow).toContain(`${feature} 'none'`);

  // Arrow keys without a click first; pausing by button.
  const title = frame.locator(".pb-title");
  await expect(title).toHaveText("Rechnungen auf einen Blick");
  await expect(iframe).toBeFocused();
  await page.keyboard.press("ArrowRight");
  await expect(title).toHaveText("Rechnungen mit Handlungsbedarf");
  await page.keyboard.press("ArrowLeft");
  await expect(title).toHaveText("Rechnungen auf einen Blick");
  await frame.getByRole("button", { name: "Seitenwechsel anhalten" }).click();
  await expect(frame.getByRole("button", { name: "Seiten automatisch wechseln" })).toBeVisible();

  // Out by keyboard: the console is back.
  await bar.getByRole("button", { name: "Anzeige beenden" }).focus();
  await page.keyboard.press("Enter");
  await expect(page.locator(".pk-sidebar")).toBeVisible();
  await expect(page).not.toHaveURL(/view=display/u);
  await page.context().close();
});

test("the pages change by themselves, except for people who asked for less motion", async ({ browser, browserName }) => {
  const { page, app } = await published(browser, `turn-${browserName}-${run}`);
  const title = page.frameLocator('iframe[name^="ty:"]').locator(".pb-title");
  await page.goto(`/a/${app.slug}?view=display`);
  await expect(title).toHaveText("Rechnungen auf einen Blick", { timeout: 30_000 });
  await expect(title).toHaveText("Rechnungen mit Handlungsbedarf", { timeout: 45_000 });

  await page.emulateMedia({ reducedMotion: "reduce" });
  // The address keeps the page a display has reached; start at the first one again.
  await page.goto(`/a/${app.slug}?view=display`);
  await expect(title).toHaveText("Rechnungen auf einen Blick", { timeout: 30_000 });
  await expect(page.frameLocator('iframe[name^="ty:"]').getByRole("button", { name: "Seiten automatisch wechseln" })).toBeVisible();
  await page.context().close();
});

test("a display app cannot write, send, export, ask a model or listen", async ({ browser, browserName }) => {
  const { page, api, app } = await published(browser, `readonly-${browserName}-${run}`);
  await page.goto(`/a/${app.slug}?view=display`);
  const frame = page.frameLocator('iframe[name^="ty:"]');
  await expect(frame.locator(".pb-kpi-value").first()).toBeVisible({ timeout: 30_000 });
  // Nothing to enter or to choose on either page; the buttons only turn pages.
  for (const pageTitle of ["Rechnungen auf einen Blick", "Rechnungen mit Handlungsbedarf"]) {
    await expect(frame.locator(".pb-title")).toHaveText(pageTitle);
    await expect(frame.locator("form, input, select, textarea, [contenteditable]")).toHaveCount(0);
    await expect(frame.locator(".pb-grid button")).toHaveCount(0);
    await frame.getByRole("button", { name: "Nächste Seite" }).click();
  }

  // The scopes of the release are the one read permission of its screens.
  const read = await api.rpc(app, "data.call", { connector: "demo", tool: "list_invoices", args: { limit: 1 } });
  expect(read.ok, JSON.stringify(read.error)).toBe(true);
  const calls: readonly (readonly [string, Record<string, unknown>])[] = [
    ["data.call", { connector: "demo", tool: "create_purchase_request", args: { title: "Paper", amount: 10 } }],
    ["store.query", { table: "notes" }],
    ["store.insert", { table: "notes", rows: [{ text: "x" }] }],
    ["store.update", { table: "notes", where: { text: { eq: "x" } }, set: { text: "y" } }],
    ["store.delete", { table: "notes", where: { text: { eq: "x" } } }],
    ["export.create", { format: "csv", rows: [{ a: 1 }], filename: "out" }],
    ["llm.chat", { model: "default", messages: [{ role: "user", content: "x" }] }],
    ["egress.send", { channel: "mail", target: "any", payload: { subject: "x", text: "x" } }],
    ["flow.run", { target: "any", run_id: "1" }],
  ];
  for (const [method, params] of calls) {
    const refused = await api.rpc(app, method, params);
    expect(refused.ok, method).toBe(false);
    // A stack without mail or Flow refuses these before it looks at the app.
    const codes = method === "egress.send" || method === "flow.run" ? ["undeclared", "method_not_allowed"] : ["undeclared"];
    expect(codes, `${method}: ${JSON.stringify(refused.error)}`).toContain(refused.error?.code);
  }
  // The right to listen is missing as well, for a recording that is fine otherwise.
  const speech = await sendRecording(page, app, await api.newFrame(app), recordingOf("Hilfe"));
  expect(speech.status()).toBe(403);
  expect(((await speech.json()) as { error?: { code?: string } }).error?.code).toBe("undeclared");
  await page.context().close();
});

test("a display app that wants to write gets no release", async ({ browser, browserName }) => {
  const { page, api, app } = await published(browser, `refused-${browserName}-${run}`);
  interface Draft {
    readonly head_commit_id: string;
  }
  const file = async (path: string): Promise<string> => (await api.json<{ content: string }>("GET", `/api/v1/apps/${app.id}/drafts/main/files?path=${encodeURIComponent(path)}`)).content;
  const save = async (path: string, content: string): Promise<void> => {
    const draft = await api.json<Draft>("GET", `/api/v1/apps/${app.id}/drafts/main`);
    await api.json("PUT", `/api/v1/apps/${app.id}/drafts/main/files?path=${encodeURIComponent(path)}`, { content, base_commit_id: draft.head_commit_id, note: "e2e" });
  };
  const blocked = async (): Promise<boolean> => (await api.json<{ check_report: { blocked: boolean } }>("GET", `/api/v1/apps/${app.id}/drafts/main/publish-preview`)).check_report.blocked;
  const releases = async (): Promise<number> => (await api.json<{ items: { status: string }[] }>("GET", `/api/v1/apps/${app.id}/releases`)).items.filter((r) => r.status === "approved").length;
  expect(await blocked()).toBe(false);
  expect(await releases()).toBe(1);

  // Past the builder: a permission nobody sees on the screen ...
  const manifest = await file("papaia-studio.yaml");
  await save("papaia-studio.yaml", manifest.replace("tools: [list_invoices]", "tools: [list_invoices, create_purchase_request]"));
  expect(await blocked()).toBe(true);
  await save("papaia-studio.yaml", manifest);
  expect(await blocked()).toBe(false);

  // ... and a table with an action that writes.
  const screens = JSON.parse(await file("app.screens.json")) as { screens: { blocks: unknown[] }[] };
  screens.screens[0]?.blocks.push({ id: "out", type: "table", source: "open", export: true });
  await save("app.screens.json", JSON.stringify(screens));
  expect(await blocked()).toBe(true);
  const refused = await api.request("POST", `/api/v1/apps/${app.id}/releases`, { draft: "main" });
  expect(refused.ok() && ((await refused.json()) as { status: string }).status === "approved").toBe(false);
  expect(await releases()).toBe(1);
  await page.context().close();
});

test("without a connection the figures are marked, and after the session they are gone", async ({ browser, browserName }) => {
  const { page, app } = await published(browser, `ended-${browserName}-${run}`);
  await page.goto(`/a/${app.slug}?view=display`);
  const frame = page.frameLocator('iframe[name^="ty:"]');
  const figure = frame.locator('[data-block-id="open-count"] .pb-kpi-value');
  await expect(figure).toBeVisible({ timeout: 30_000 });
  await expect(frame.locator(".pb-display-problem")).toBeEmpty();

  await page.context().setOffline(true);
  await expect(page.getByRole("region", { name: "Anzeige" })).toContainText("Keine Verbindung");
  await expect(frame.locator(".pb-display-problem")).toContainText("Diese Zahlen sind nicht aktuell.");
  await page.context().setOffline(false);
  await expect(frame.locator(".pb-display-problem")).toBeEmpty({ timeout: 30_000 });
  await expect(page.getByRole("region", { name: "Anzeige" })).not.toContainText("Keine Verbindung");

  // The session ends at the platform; nobody touches the screen.
  await page.context().clearCookies();
  await expect(page.locator(".display-notice")).toBeVisible({ timeout: 40_000 });
  await expect(page.getByRole("link", { name: "Anmelden" })).toBeVisible();
  await expect(page.locator("iframe")).toHaveCount(0);
  await page.context().close();
});
