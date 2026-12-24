/**
 * User story: "Build a dashboard outside the studio and share it".
 *
 *  1. an administrator registers the invoice key-figure view (a REST source
 *     on the identity probe, service credential only)
 *  2. a Q2 author works on the own machine with the CLI: `init` from the
 *     kpi-dashboard template, edits a file, shares it with the finance group
 *     in the manifest, runs `check`, signs in with the device flow, `push`es
 *     and asks `request-review` what the review covers
 *  3. a bundle that calls `fetch()` is blocked by the same check pipeline
 *     locally and on the server, with a message that says why
 *  4. the author requests the release in the console and cannot approve it;
 *     a reviewer (another person) approves it in the review screen
 *  5. a finance colleague signs in through the IdP in a fresh browser, finds
 *     the dashboard in the catalog, opens it and sees the key figures; a team
 *     colleague of the author sees it too
 *  6. a colleague outside both groups finds nothing and cannot open the link
 *
 * Every engine creates its own app. The CLI runs in every engine, because the
 * device confirmation page is part of the story.
 */
import { randomInt } from "node:crypto";
import { cpSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";

import { expect, test, type FrameLocator, type Page } from "@playwright/test";

import { Api, approveInConsole, Cli, IdpAdmin, REPO_ROOT, requireStack, seedIdentityProbe, signIn, USERS } from "./stack.ts";

interface AppOut {
  readonly id: string;
  readonly slug: string;
}
interface Finding {
  readonly severity: string;
  readonly code: string;
  readonly file: string | null;
  readonly message: string;
}
interface Report {
  readonly blocked: boolean;
  readonly findings: readonly Finding[];
}

test.describe.configure({ mode: "serial", timeout: 180_000 });

const run = `${Date.now().toString(36)}${randomInt(1296).toString(36)}`;
/** Members of `finance` (the group the author shares with): q1-builder, q4-reviewer-2. */
const COLLEAGUE = USERS.financeUser;
/** Member of `purchasing` (the app's team), not an owner of the app. */
const TEAM_COLLEAGUE = USERS.reviewer;
/** In neither group. */
const OUTSIDER = USERS.salesUser;

let slug = "";
let name = "";
let workdir = "";
let appDir = "";
let cli: Cli;
let app: AppOut;
let releaseId = "";

function appFrame(page: Page): FrameLocator {
  return page.frameLocator('iframe[name^="ty:"]');
}

function edit(file: string, from: string | RegExp, to: string): void {
  const before = readFileSync(file, "utf8");
  const after = before.replace(from, to);
  expect(after, `edit of ${file}`).not.toBe(before);
  writeFileSync(file, after);
}

test.beforeAll(({ browserName }) => {
  requireStack();
  slug = `kpi-${browserName.slice(0, 2)}-${run}`.slice(0, 40);
  name = `Invoice KPIs ${run}`;
  workdir = join(REPO_ROOT, "tests", "e2e", "test-results", `story-share-${browserName}-${run}`);
  appDir = join(workdir, slug);
  cli = new Cli(join(workdir, "cli-config"));
});

test("an administrator registers the invoice key-figure view", async ({ browser }) => {
  const admin = new Api(await signIn(browser, USERS.admin));
  await seedIdentityProbe(admin, await new IdpAdmin().userId(USERS.dataOwner));
  const views = await admin.json<{ name: string; aggregating: boolean }[]>("GET", "/api/v1/views");
  expect(views.find((v) => v.name === "invoice-kpis")).toMatchObject({ aggregating: true });
  await admin.page.context().close();
});

test("the author builds the dashboard with the CLI and pushes it", async ({ browser }) => {
  const init = await cli.run(["init", appDir, "--template", "kpi-dashboard", "--name", name, "--slug", slug, "--json"]);
  expect(init.code, init.stderr).toBe(0);

  // A change of the author's own, and the decision to share it with finance.
  edit(join(appDir, "app.js"), 'title: "Invoice dashboard",', `title: "${name}",`);
  const manifest = join(appDir, "papaia-studio.yaml");
  edit(manifest, /^ {2}team: .*$/mu, "  team: purchasing");
  edit(manifest, /^ {4}reach: private$/mu, "    reach: team\n    groups: [finance]");

  const local = await cli.run(["check", appDir, "--json"]);
  expect(local.code, local.stdout + local.stderr).toBe(0);
  expect((JSON.parse(local.stdout) as Report).blocked).toBe(false);

  const page = await signIn(browser, USERS.authorQ2);
  await cli.login(page);
  await page.context().close();

  const pushed = await cli.run(["push", appDir, "--message", "Invoice dashboard for finance", "--json"]);
  expect(pushed.code, pushed.stdout + pushed.stderr).toBe(0);
  expect(JSON.parse(pushed.stdout)).toMatchObject({ created_app: true });

  const review = await cli.run(["request-review", appDir, "--json"]);
  expect(review.code, review.stdout + review.stderr).toBe(0);
  const preview = JSON.parse(review.stdout) as { blocked: boolean; risk_tier: string; risk_tier_source: string; console_url: string };
  expect(preview.blocked).toBe(false);
  // Team reach with an internal view: a team review (spec 6.2).
  expect(preview.risk_tier).toBe("T");
  expect(preview.risk_tier_source).toBe("server");
  expect(preview.console_url).toMatch(/^https:\/\//u);
});

test("a bundle that calls fetch() is blocked locally and on the server", async ({ browser }) => {
  const copy = join(workdir, `${slug}-fetch`);
  cpSync(appDir, copy, { recursive: true });
  edit(
    join(copy, "app.js"),
    "async function load() {",
    'async function legacyTotals() {\n  return (await fetch("https://erp.example.com/api/totals")).json();\n}\n\nasync function load() {',
  );

  const human = await cli.run(["check", copy]);
  expect(human.code).toBe(1);
  expect(human.stdout).toContain("js.network_api");
  const local = JSON.parse((await cli.run(["check", copy, "--json"])).stdout) as Report;
  expect(local.blocked).toBe(true);
  const finding = local.findings.find((f) => f.code === "js.network_api");
  expect(finding).toMatchObject({ severity: "block", file: "app.js" });
  console.log(`check message for fetch(): ${finding?.message ?? ""}`);
  expect(finding?.message ?? "").toMatch(/network|SDK|gateway/iu);

  // The CLI refuses to push it, and says why.
  const refused = await cli.run(["push", copy, "--message", "try fetch", "--json"]);
  expect(refused.code).toBe(1);
  expect(JSON.parse(refused.stdout || refused.stderr)).toMatchObject({ error: { code: "checks_blocked" } });

  // The server runs the same pipeline: a draft edited in the browser is blocked too.
  const page = await signIn(browser, USERS.authorQ2);
  const author = new Api(page);
  const found = (await author.json<{ items: AppOut[] }>("GET", `/api/v1/apps?slug=${slug}`)).items[0];
  if (found === undefined) {
    throw new Error("the pushed app is not in the author's list");
  }
  const draft = await author.json<{ head_sha: string }>("POST", `/api/v1/apps/${found.id}/drafts`, { name: "try-fetch" });
  await author.json("PUT", `/api/v1/apps/${found.id}/drafts/try-fetch/files?path=app.js`, {
    content: readFileSync(join(copy, "app.js"), "utf8"),
    base_commit_id: draft.head_sha,
    note: "try fetch",
  });
  const server = await author.json<{ check_report: Report }>("GET", `/api/v1/apps/${found.id}/drafts/try-fetch/publish-preview`);
  expect(server.check_report.blocked).toBe(true);
  expect(server.check_report.findings.find((f) => f.code === "js.network_api")).toMatchObject({ severity: "block", file: "app.js" });
  await page.context().close();
});

test("the author requests the release and cannot approve it", async ({ browser }) => {
  const page = await signIn(browser, USERS.authorQ2);
  const author = new Api(page);
  const apps = await author.json<{ items: AppOut[] }>("GET", `/api/v1/apps?slug=${slug}`);
  const found = apps.items.find((a) => a.slug === slug);
  if (found === undefined) {
    throw new Error("the pushed app is not in the author's list");
  }
  app = found;

  const preview = await author.json<{ tier: string; check_report: { blocked: boolean } }>("GET", `/api/v1/apps/${app.id}/drafts/main/publish-preview`);
  expect(preview.check_report.blocked).toBe(false);
  expect(preview.tier).toBe("T");

  // Shared apps need an accountable person and a deputy.
  const me = await author.json<{ sub: string }>("GET", "/api/v1/me");
  const deputy = await new IdpAdmin().userId(USERS.authorQ3);
  await author.json("PUT", `/api/v1/apps/${app.id}/owners`, { accountable: me.sub, deputy });
  const release = await author.json<{ status: string; tier: string }>("POST", `/api/v1/apps/${app.id}/releases`, { draft: "main" });
  expect(release).toMatchObject({ status: "pending_review", tier: "T" });

  // The review id comes from the reviewer's queue, so the refusal below is
  // about who asks, not about an id the author could not know.
  const reviewerPage = await signIn(browser, USERS.reviewer);
  const queue = await new Api(reviewerPage).json<{ items: { id: string; app_slug: string }[] }>("GET", "/api/v1/reviews");
  await reviewerPage.context().close();
  const own = queue.items.find((r) => r.app_slug === slug);
  expect(own, "review in the reviewer's queue").toBeDefined();
  const refused = await author.request("POST", `/api/v1/reviews/${own?.id ?? ""}:approve`, { role: "team_reviewer", comment: "own release" });
  expect(refused.status(), await refused.text()).toBe(403);
  const latest = (await author.json<{ items: { status: string }[] }>("GET", `/api/v1/apps/${app.id}/releases`)).items[0];
  expect(latest?.status).toBe("pending_review");
  await page.context().close();
});

test("a reviewer approves it (another person)", async ({ browser }) => {
  await approveInConsole(browser, USERS.reviewer, slug, app.id);
});

test("a finance colleague finds the dashboard in the catalog and sees the figures", async ({ browser }) => {
  const page = await signIn(browser, COLLEAGUE);
  await page.goto(`/catalog?q=${encodeURIComponent(name)}`);
  await page.getByRole("link", { name: `Open ${name}` }).click();
  await page.waitForURL(`**/a/${slug}**`);
  const frame = appFrame(page);
  await expect(frame.locator("body")).toHaveAttribute("data-ready", "true", { timeout: 30_000 });
  await expect(frame.getByRole("heading", { level: 1 })).toHaveText(name);
  await expect(frame.locator(".kpi")).toHaveCount(4);
  await expect(frame.locator('[data-kpi="revenue"] .kpi-value')).toHaveText(/1,284,500/u);
  await expect(frame.locator("#rows tr")).toHaveCount(3);
  await page.context().close();
});

test("a team colleague of the author (not in finance) can open it too", async ({ browser }) => {
  const page = await signIn(browser, TEAM_COLLEAGUE);
  await page.goto(`/a/${slug}`);
  const frame = appFrame(page);
  await expect(frame.locator("body")).toHaveAttribute("data-ready", "true", { timeout: 30_000 });
  await expect(frame.locator('[data-kpi="revenue"] .kpi-value')).toHaveText(/1,284,500/u);
  releaseId = (await new Api(page).json<{ release_id: string }>("GET", `/api/v1/apps/${slug}/launch`)).release_id;
  await page.context().close();
});

test("a colleague outside the group neither finds nor opens it", async ({ browser }) => {
  const page = await signIn(browser, OUTSIDER);
  await page.goto(`/catalog?q=${encodeURIComponent(name)}`);
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  await expect(page.getByRole("link", { name: `Open ${name}` })).toHaveCount(0);
  await page.goto(`/a/${slug}`);
  await expect(page.getByRole("heading", { name: "This app cannot be opened right now" })).toBeVisible();
  await expect(page.locator('iframe[name^="ty:"]')).toHaveCount(0);
  const api = new Api(page);
  expect((await api.request("GET", `/api/v1/apps/${slug}/launch`)).status()).toBe(404);
  // Denials travel as `ok: false` envelopes with HTTP 200 (PROTOCOL.md section 5).
  const frame = (await (await api.request("POST", "/gw/v1/frames", { app_slug: slug, version: releaseId })).json()) as { frame?: string; error?: { code: string } };
  expect(frame.frame).toBeUndefined();
  expect(frame.error?.code).toBeDefined();
  await page.context().close();
});
