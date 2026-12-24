/**
 * What the other modules reach in Studio with a person's exchanged token
 * (ADR-0091, ADR-0094): each its few routes, and nothing else.
 */
import { expect, test } from "@playwright/test";

import { Api, BASE_URL, requireStack, signIn, USERS } from "../full-stack/stack.ts";
import { type Answer, asModule, moduleToken, stepApp } from "./suite.ts";

test.describe.configure({ mode: "serial" });

const TASKS = "/api/v1/me/tasks";
const SUMMARY = "/api/v1/me/tasks/summary";
const APPS = "/api/v1/apps/catalog?limit=200";
const PERSON = USERS.reviewer;

interface ToolResult {
  readonly result?: { readonly isError?: boolean; readonly structuredContent?: Record<string, unknown> };
}

/** One tool of the builder MCP server, called like the workplace does. */
async function tool(token: string, name: string, args: Record<string, unknown>): Promise<{ status: number; content: Record<string, unknown> }> {
  const answer = await asModule(token, "/builder/mcp", { method: "POST", data: { jsonrpc: "2.0", id: 1, method: "tools/call", params: { name, arguments: args } } });
  const { result } = answer.body as ToolResult;
  if (answer.status === 200) expect(result?.isError ?? false, JSON.stringify(answer.body)).toBe(false);
  return { status: answer.status, content: result?.structuredContent ?? {} };
}

const statusOf = async (token: string, path: string): Promise<number> => (await asModule(token, path)).status;

test.beforeAll(async ({ browser }) => {
  requireStack();
  await stepApp(browser);
});

for (const caller of ["papaia-me", "papaia-work", "flow-console"] as const) {
  test(`${caller} reads the person's tasks and their number`, async ({ browser }) => {
    const page = await signIn(browser, PERSON);
    const token = await moduleToken(caller, PERSON, "papaia-studio");
    const list = await asModule(token, TASKS);
    expect(list.status, JSON.stringify(list.body)).toBe(200);
    expect((list.body as { format: string }).format).toBe("papaia.task-item/1");
    // The same Studio tasks as in the console: this token names neither groups nor a level.
    const studio = (await new Api(page).json<{ tasks: { source: string }[] }>("GET", "/gw/v1/me/tasks")).tasks.filter((task) => task.source === "studio");
    expect((list.body as { tasks: unknown[] }).tasks).toHaveLength(studio.length);
    const summary = await asModule(token, SUMMARY);
    expect(summary.status).toBe(200);
    expect((summary.body as { open: number }).open).toBe((list.body as { tasks: unknown[] }).tasks.length);
    // Everything else stays closed: the app list is for Flow's console alone.
    expect(await statusOf(token, APPS)).toBe(caller === "flow-console" ? 200 : 403);
    for (const path of ["/api/v1/apps/catalog", "/api/v1/apps/catalog?limit=100", "/api/v1/me", "/api/v1/reviews"]) {
      expect(await statusOf(token, path), path).toBe(403);
    }
    expect((await asModule(token, "/api/v1/apps", { method: "POST", data: {} })).status).toBe(403);
    await page.context().close();
  });
}

test("the app list for Flow holds id, name and description, and the person's rights", async ({ browser }) => {
  const token = await moduleToken("flow-console", PERSON, "papaia-studio");
  const { items } = (await asModule(token, APPS)).body as { items: Record<string, string>[] };
  expect(items.length).toBeGreaterThan(0);
  expect(items.length).toBeLessThanOrEqual(200);
  for (const item of items) expect(Object.keys(item).sort()).toEqual(["description", "id", "name"]);
  // The same apps as in the person's own catalog, although this client sends no groups.
  const page = await signIn(browser, PERSON);
  const own = await new Api(page).json<{ items: { id: string }[] }>("GET", APPS);
  await page.context().close();
  expect(new Set(own.items.map((item) => item.id))).toEqual(new Set(items.map((item) => item["id"] ?? "")));
});

test("the personal area reads its section, other modules do not", async () => {
  const section = await asModule(await moduleToken("papaia-me", PERSON, "papaia-studio-me"), "/api/v1/me/section");
  expect(section.status, JSON.stringify(section.body)).toBe(200);
  expect(await statusOf(await moduleToken("papaia-work", PERSON, "papaia-studio-me"), "/api/v1/me/section")).not.toBe(200);
});

test("the workplace finds apps and reads the person's lists through the builder server", async ({ browser }) => {
  const token = await moduleToken("papaia-work", PERSON, "papaia-studio-builder-mcp");
  const found = await tool(token, "find_apps", { purpose: "Bestellungen entscheiden" });
  expect(found.status).toBe(200);
  expect(found.content["format"]).toBe("papaia.find/1");

  const page = await signIn(browser, PERSON);
  const reviews = (await new Api(page).json<{ tasks: { source: string }[] }>("GET", "/gw/v1/me/tasks")).tasks.filter((task) => task.source === "studio").length;
  const favourites = await new Api(page).json<{ favourites: { id: string }[] }>("GET", "/api/v1/me/apps");
  await page.context().close();
  const apps = await tool(token, "list_my_apps", { which: "favourites" });
  expect((apps.content["items"] as { key: string }[]).map((item) => item.key)).toEqual(favourites.favourites.slice(0, 10).map((app) => app.id));

  const tasks = await tool(token, "list_my_tasks", {});
  expect(tasks.content["count"]).toBe(reviews);
  expect((tasks.content["items"] as unknown[]).length).toBeLessThanOrEqual(10);
});

test("the workplace's token opens nothing else, and no other token opens the builder server", async () => {
  const token = await moduleToken("papaia-work", PERSON, "papaia-studio-builder-mcp");
  for (const path of ["/api/v1/me", TASKS, APPS, "/api/v1/me/section"]) expect(await statusOf(token, path), path).toBeGreaterThanOrEqual(401);
  const refused: Answer[] = [
    // Another module, and the workplace's token for another part of Studio.
    await asModule(await moduleToken("papaia-me", PERSON, "papaia-studio-builder-mcp"), "/builder/mcp", { method: "POST", data: { jsonrpc: "2.0", id: 1, method: "tools/list" } }),
    await asModule(await moduleToken("papaia-work", PERSON, "papaia-studio"), "/builder/mcp", { method: "POST", data: { jsonrpc: "2.0", id: 1, method: "tools/list" } }),
    // The signature belongs to the token.
    await asModule(`${token.slice(0, -8)}AAAAAAAA`, "/builder/mcp", { method: "POST", data: { jsonrpc: "2.0", id: 1, method: "tools/list" } }),
  ];
  expect(refused.map((answer) => answer.status)).toEqual([401, 401, 401]);
});

test("the way back leads to the module that opened the page, never to an address from outside", async ({ browser }) => {
  const page = await signIn(browser, PERSON, { locale: "de-DE" });
  const appId = await stepApp(browser);
  const back = async (from: string): Promise<{ meta: number; html: string }> => {
    await page.goto(`${BASE_URL}/run/${appId}${from}`);
    return { meta: await page.locator('meta[name="papaia-way-back"]').count(), html: await page.content() };
  };
  expect((await back("?from=flow:run:12")).meta).toBe(1);
  await expect(page.getByRole("link", { name: /Flow/u }).first()).toHaveAttribute("href", "https://flow.example.org/runs/12");
  for (const from of ["", "?from=flow:nope:1", "?from=unknown:run:1", "?from=https://evil.example/EVILTEXT", "?from=flow:run:1&from=flow:run:2"]) {
    const { meta, html } = await back(from);
    expect(meta, from).toBe(0);
    expect(html, from).not.toContain("EVILTEXT");
  }
  await page.context().close();
});
