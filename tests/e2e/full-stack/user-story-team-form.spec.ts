/**
 * User story: "A shared form works for the team" (ADR-0093).
 *
 *  1. an author shares a block app with the team; each person adds entries and
 *     sees only their own
 *  2. a team member who did not build it fills in the form, saves and reads
 *     the own entry, but not the author's
 *  3. the author sees every entry
 *  4. a colleague outside the team can neither open the app nor read or write
 *     its table
 *
 * The rights are written into the manifest of the draft, as the share dialog
 * does; the dialog itself is covered by the console's component tests. Every
 * engine creates its own app.
 */
import { randomInt } from "node:crypto";
import { readFileSync } from "node:fs";
import { join } from "node:path";

import { expect, test } from "@playwright/test";

import { Api, approveInConsole, IdpAdmin, type PublishedApp, REPO_ROOT, requireStack, signIn, templateFiles, USERS } from "./stack.ts";

test.describe.configure({ mode: "serial", timeout: 180_000 });

const run = `${Date.now().toString(36)}${randomInt(1296).toString(36)}`;
/** Member of `purchasing`, the app's team, and not an owner of the app. */
const COLLEAGUE = USERS.reviewer;
/** Not a member of the team. */
const OUTSIDER = USERS.salesUser;
const TABLE = "reports";

let app: PublishedApp;

interface Rows {
  readonly rows: readonly { readonly subject: string }[];
}

async function subjects(api: Api): Promise<string[]> {
  const answer = await api.rpc(app, "store.query", { table: TABLE });
  expect(answer.ok, JSON.stringify(answer.error)).toBe(true);
  return (answer.result as Rows).rows.map((row) => row.subject);
}

test.beforeAll(() => {
  requireStack();
});

test("the author shares the form with the team", async ({ browser, browserName }) => {
  const slug = `team-form-${browserName.slice(0, 2)}-${run}`.slice(0, 40);
  const page = await signIn(browser, USERS.authorQ2);
  const author = new Api(page);
  const created = await author.json<{ id: string }>("POST", "/api/v1/apps", { slug, name: slug, team: "purchasing", files: templateFiles("block-app"), via: "ui" });
  const draft = await author.json<{ head_commit_id: string }>("GET", `/api/v1/apps/${created.id}/drafts/main`);
  const rights = "read: true, insert: true, update: true, delete: true";
  const manifest = readFileSync(join(REPO_ROOT, "templates", "block-app", "papaia-studio.yaml"), "utf8")
    .replace(/^ {2}slug: .*$/mu, `  slug: ${slug}`)
    .replace(/^ {2}name: .*$/mu, `  name: ${slug}`)
    .replace(/^ {2}team: .*$/mu, "  team: purchasing")
    .replace(/^ {4}reach: private$/mu, "    reach: team\n    groups: [purchasing]")
    .replace(
      /^ {6}- name: reports$/mu,
      `      - name: reports\n        grants:\n          - {who: {kind: owner}, ${rights}}\n          - {who: {kind: group, id: purchasing}, ${rights}, rows: own}`,
    );
  expect(manifest).toContain("rows: own");
  await author.json("PUT", `/api/v1/apps/${created.id}/drafts/main/files?path=papaia-studio.yaml`, { content: manifest, base_commit_id: draft.head_commit_id, note: "e2e: share with the team" });

  // The choice is part of what the reviewer sees, and nothing is unreachable.
  const preview = await author.json<{ capability_diff: { kind: string; subject: string }[]; check_report: { findings: { code: string }[] } }>("GET", `/api/v1/apps/${created.id}/drafts/main/publish-preview`);
  expect(preview.capability_diff).toContainEqual(expect.objectContaining({ kind: "store_grant", subject: "reports:group:purchasing" }));
  expect(preview.check_report.findings.map((f) => f.code)).not.toContain("store.unreachable");

  const me = await author.json<{ sub: string }>("GET", "/api/v1/me");
  await author.json("PUT", `/api/v1/apps/${created.id}/owners`, { accountable: me.sub, deputy: await new IdpAdmin().userId(USERS.authorQ3) });
  const release = await author.json<{ id: string }>("POST", `/api/v1/apps/${created.id}/releases`, { draft: "main" });
  app = { id: created.id, slug, releaseId: release.id };
  await approveInConsole(browser, USERS.reviewer, slug, created.id);

  const saved = await author.rpc(app, "store.insert", { table: TABLE, rows: [{ subject: "From the author", area: "Lager" }] });
  expect(saved.ok, JSON.stringify(saved.error)).toBe(true);
  await page.context().close();
});

test("a second team member saves in the form and reads only the own entry", async ({ browser }) => {
  const page = await signIn(browser, COLLEAGUE);
  await page.goto(`/a/${app.slug}`);
  const frame = page.frameLocator('iframe[name^="ty:"]');
  await frame.getByRole("textbox", { name: /^Betreff/u }).fill("From the colleague");
  await frame.getByRole("group", { name: /^Bereich/u }).getByRole("radio", { name: "Lager" }).check();
  await frame.getByRole("button", { name: "Meldung absenden" }).click();
  await expect(frame.getByText("Danke! Ihre Meldung ist eingegangen.")).toBeVisible();
  await expect(frame.locator('[data-block-id="report-list"]').getByText("From the colleague")).toBeVisible();
  await expect(frame.getByText("From the author")).toHaveCount(0);
  expect(await subjects(new Api(page))).toEqual(["From the colleague"]);
  await page.context().close();
});

test("the author sees every entry", async ({ browser }) => {
  const page = await signIn(browser, USERS.authorQ2);
  expect((await subjects(new Api(page))).sort()).toEqual(["From the author", "From the colleague"]);
  await page.context().close();
});

test("a colleague outside the team can neither open the app nor reach its table", async ({ browser }) => {
  const page = await signIn(browser, OUTSIDER);
  await page.goto(`/a/${app.slug}`);
  await expect(page.getByRole("heading", { name: "This app cannot be opened right now" })).toBeVisible();
  const api = new Api(page);
  expect((await api.request("GET", `/api/v1/apps/${app.slug}/launch`)).status()).toBe(404);
  // Without a frame there is no way to the table; the gateway refuses to open one.
  const opened = (await (await api.request("POST", "/gw/v1/frames", { app_slug: app.slug, version: app.releaseId })).json()) as { frame?: string };
  expect(opened.frame).toBeUndefined();
  for (const [method, params] of [
    ["store.query", { table: TABLE }],
    ["store.insert", { table: TABLE, rows: [{ subject: "From outside", area: "Lager" }] }],
  ] as const) {
    const answer = (await (await api.request("POST", "/gw/v1/rpc", { v: 1, id: `out-${method}`, app_id: app.id, app_slug: app.slug, version: app.releaseId, method, params })).json()) as { ok: boolean };
    expect(answer.ok).toBe(false);
  }
  await page.context().close();
});
