/**
 * User stories: "Always the signed-in person's rights, never the studio's"
 * and "Access ends when the rights end".
 *
 * The identity probe (deploy/compose/identity-probe, profile `dev`) is a
 * downstream system with its own access rules that reports the claims of
 * every token it receives. One shared app reads it three ways:
 *
 * - connector `idp-sts`, `auth_mode: gateway_sts`: the gateway mints a token
 *   with `sub` = the person and `act` = the app;
 * - connector `idp-tx`, `auth_mode: token_exchange`: the gateway exchanges
 *   the person's IdP token at the development Keycloak (standard token
 *   exchange, RFC 8693) for one with audience `mcp-identity-probe`;
 * - view `idp-team-summary`, `service_view`: the only mode in which the
 *   downstream sees a service credential, and the data-flow register says so.
 *
 * Two people with different groups open the same release: the probe must see
 * each person's own `sub` (never a service account or the gateway's client
 * as subject), an audience for that connector only, and give each person
 * only their own rows. A tool the person may use downstream but the app never
 * declared is refused by the gateway and never reaches the probe
 * (user rights ∩ app permissions).
 *
 * With `token_exchange` the probe also verifies the app context assertion
 * (S1): the downstream learns which app and release asked, bound to that
 * person's token and that one tool.
 *
 * Revocation: a person removed from the sharing group in the IdP loses the
 * app at the next sign-in; a kill switch stops a running app within 2 s.
 */
import { randomInt } from "node:crypto";

import { expect, test, type FrameLocator, type Page } from "@playwright/test";

import { Api, approveInConsole, IdpAdmin, probeFile, requireStack, seedIdentityProbe, signIn, templateFiles, USERCONTENT_URL, USERS } from "./stack.ts";

interface Seen {
  readonly mode: string;
  readonly iss?: string;
  readonly sub: string | null;
  readonly aud?: string | string[];
  readonly azp?: string | null;
  readonly act?: { sub?: string } | null;
  readonly username?: string | null;
  readonly groups?: string[] | null;
  readonly service?: string | null;
  /** App context assertion as the probe verified it (token_exchange only, S1). */
  readonly context?: { app_id?: string; release_id?: string; scope?: string; lifetime?: number; error?: string } | null;
}
interface ToolResult {
  readonly seen: Seen;
  readonly records?: { id: string; department: string }[];
  readonly calls?: Record<string, number>;
}
interface Launch {
  readonly app_id: string;
  readonly release_id: string;
  readonly bundle_path: string;
}
interface Target {
  readonly id: string;
  readonly slug: string;
  readonly releaseId: string;
}

test.describe.configure({ mode: "serial", timeout: 180_000 });

const run = `${Date.now().toString(36)}${randomInt(1296).toString(36)}`;
const AUTHOR = USERS.authorQ3;
/** In `purchasing` (the app's team). */
const PERSON_A = USERS.authorQ2;
/** In `finance`; reaches the app only through the sharing group. */
const PERSON_B = USERS.financeUser;
/** Gateway client of the dev realm: the token-exchange requester, never a subject. */
const GATEWAY_CLIENT = "papaia-studio-gateway";

let slug = "";
let group = "";
let groupId = "";
let appId = "";
let idp: IdpAdmin;

function appFrame(page: Page): FrameLocator {
  return page.frameLocator('iframe[name^="ty:"]');
}

async function openInRunner(page: Page): Promise<FrameLocator> {
  await page.goto(`/a/${slug}`);
  const frame = appFrame(page);
  await expect(frame.locator("body")).toHaveAttribute("data-ready", "true", { timeout: 30_000 });
  return frame;
}

async function target(api: Api): Promise<Target> {
  const launch = await api.json<Launch>("GET", `/api/v1/apps/${slug}/launch`);
  return { id: launch.app_id, slug, releaseId: launch.release_id };
}

async function call(api: Api, app: Target, connector: string, tool: string): Promise<ToolResult> {
  const answer = await api.rpc(app, "data.call", { connector, tool, args: {} });
  expect(answer.ok, `${connector}/${tool}: ${JSON.stringify(answer.error)}`).toBe(true);
  return answer.result as ToolResult;
}

function audiences(seen: Seen): string[] {
  return Array.isArray(seen.aud) ? seen.aud : seen.aud === undefined ? [] : [seen.aud];
}

test.beforeAll(({ browserName }) => {
  requireStack();
  slug = `idp-${browserName.slice(0, 2)}-${run}`.slice(0, 40);
  group = `e2e-share-${browserName.slice(0, 2)}-${run}`;
  idp = new IdpAdmin();
});

test.afterAll(async () => {
  if (groupId !== "") {
    await idp.deleteGroup(groupId);
  }
});

test("setup: the probe is registered and person B is in the sharing group", async ({ browser }) => {
  const admin = new Api(await signIn(browser, USERS.admin));
  await seedIdentityProbe(admin, await idp.userId(USERS.dataOwner));
  const connectors = await admin.json<{ name: string; auth_mode: string }[]>("GET", "/api/v1/connectors");
  expect(connectors.find((c) => c.name === "idp-tx")?.auth_mode).toBe("token_exchange");
  await admin.page.context().close();
  groupId = await idp.createGroup(group);
  await idp.addToGroup(PERSON_B, groupId);
});

test("the author shares the identity app with the group; a reviewer approves it", async ({ browser }) => {
  const page = await signIn(browser, AUTHOR);
  const author = new Api(page);
  const app = await author.json<{ id: string }>("POST", "/api/v1/apps", {
    slug,
    name: `Identity check ${run}`,
    team: "purchasing",
    files: templateFiles("document-search"),
    via: "ui",
  });
  appId = app.id;
  let head = (await author.json<{ head_commit_id: string }>("GET", `/api/v1/apps/${appId}/drafts/main`)).head_commit_id;
  const replacements = { __SLUG__: slug, __TEAM__: "purchasing", __GROUP__: group, __RUN__: run };
  for (const name of ["papaia-studio.yaml", "index.html", "app.js"]) {
    const saved = await author.json<{ sha: string }>("PUT", `/api/v1/apps/${appId}/drafts/main/files?path=${encodeURIComponent(name)}`, {
      content: probeFile(name, replacements, "identity-app"),
      base_commit_id: head,
      note: `e2e: ${name}`,
    });
    head = saved.sha;
  }
  const preview = await author.json<{ tier: string; check_report: { blocked: boolean } }>("GET", `/api/v1/apps/${appId}/drafts/main/publish-preview`);
  expect(preview.check_report.blocked).toBe(false);
  const me = await author.json<{ sub: string }>("GET", "/api/v1/me");
  await author.json("PUT", `/api/v1/apps/${appId}/owners`, { accountable: me.sub, deputy: await idp.userId(USERS.dataOwner) });
  const release = await author.json<{ status: string }>("POST", `/api/v1/apps/${appId}/releases`, { draft: "main" });
  expect(release.status).toBe("pending_review");
  await page.context().close();
  await approveInConsole(browser, USERS.reviewer, slug, appId);
});

test("both people open the same app; the probe sees each person, never the studio", async ({ browser }) => {
  for (const [person, department, other] of [
    [PERSON_A, "purchasing", "finance"],
    [PERSON_B, "finance", "purchasing"],
  ] as const) {
    const page = await signIn(browser, person);
    const api = new Api(page);
    const me = await api.json<{ sub: string }>("GET", "/api/v1/me");
    const frame = await openInRunner(page);
    // What the person sees in the app ...
    await expect(frame.locator("#sts-sub")).toHaveText(me.sub);
    await expect(frame.locator("#tx-sub")).toHaveText(me.sub);
    await expect(frame.locator("#view-identity")).toHaveText("service=papaia-studio-views user=null");

    // ... and exactly what the downstream system received.
    const app = await target(api);
    const sts = await call(api, app, "idp-sts", "team_records");
    expect(sts.seen).toMatchObject({ mode: "gateway_sts", sub: me.sub, azp: null });
    expect(audiences(sts.seen)).toEqual(["identity-probe-sts"]);
    expect(sts.seen.act?.sub).toBe(`app:${app.id}@${app.releaseId}`);

    const tx = await call(api, app, "idp-tx", "team_records");
    expect(tx.seen).toMatchObject({ mode: "token_exchange", sub: me.sub, username: person });
    expect(audiences(tx.seen)).toEqual(["mcp-identity-probe"]);
    // The gateway's client is the party that asked, never the subject.
    expect(tx.seen.azp).toBe(GATEWAY_CLIENT);
    expect(tx.seen.sub).not.toBe(GATEWAY_CLIENT);
    expect(tx.seen.username ?? "").not.toMatch(/^service-account-/u);
    // S1: the probe verified the app context assertion (signature, binding to
    // this bearer token and subject, tool scope). It names the app and the
    // release; it grants nothing, the person's token does.
    expect(tx.seen.context?.error).toBeUndefined();
    expect([app.id, app.slug]).toContain(tx.seen.context?.app_id);
    expect(tx.seen.context?.release_id).toBe(app.releaseId);
    expect(tx.seen.context?.scope ?? "").toMatch(/^tool:[^/]+\/team_records:read$/u);
    expect(tx.seen.context?.lifetime ?? 999).toBeLessThanOrEqual(60);
    // gateway_sts carries the app in `act`; no extra assertion is sent there.
    expect(sts.seen.context).toBeUndefined();

    // Each person gets only the rows the downstream grants them.
    for (const result of [sts, tx]) {
      const departments = new Set((result.records ?? []).map((r) => r.department));
      expect([...departments]).toEqual([department]);
      expect(departments.has(other)).toBe(false);
    }
    await page.context().close();
  }
});

test("the app's permissions still limit the person (intersection)", async ({ browser }) => {
  // Person B may read the finance ledger downstream, but the app never declared it.
  const page = await signIn(browser, PERSON_B);
  const api = new Api(page);
  const app = await target(api);
  for (const connector of ["idp-sts", "idp-tx"]) {
    const denied = await api.rpc(app, "data.call", { connector, tool: "finance_ledger", args: {} });
    expect(denied.ok).toBe(false);
    expect(denied.error?.code).toBe("undeclared");
    // The probe never saw the call.
    const observed = await call(api, app, connector, "observed_calls");
    expect(observed.calls?.["finance_ledger"] ?? 0).toBe(0);
    expect(observed.calls?.["team_records"] ?? 0).toBeGreaterThan(0);
  }
  await page.context().close();
});

test("service_view is the only mode with a service identity, and the register says so", async ({ browser }) => {
  const page = await signIn(browser, PERSON_A);
  const api = new Api(page);
  const app = await target(api);
  const view = await api.rpc(app, "data.view", { view: "idp-team-summary", params: {} });
  expect(view.ok, JSON.stringify(view.error)).toBe(true);
  const rows = (view.result as { rows: { seen_service: string; seen_user: string | null }[] }).rows;
  expect(rows.length).toBeGreaterThan(0);
  for (const row of rows) {
    expect(row).toMatchObject({ seen_service: "papaia-studio-views", seen_user: null });
  }
  await page.context().close();

  const adminPage = await signIn(browser, USERS.admin);
  const admin = new Api(adminPage);
  const flows = await admin.json<{ sources: { scope: string; auth_mode: string | null; downstream_identity: string | null }[] }>("GET", `/api/v1/apps/${appId}/data-flows`);
  const byScope = new Map(flows.sources.map((s) => [s.scope, s]));
  expect(byScope.get("tool:idp-sts/team_records:read")).toMatchObject({ auth_mode: "gateway_sts", downstream_identity: "user" });
  expect(byScope.get("tool:idp-tx/team_records:read")).toMatchObject({ auth_mode: "token_exchange", downstream_identity: "user" });
  expect(byScope.get("view:idp-team-summary")).toMatchObject({ auth_mode: "service_view", downstream_identity: "service" });
  expect(flows.sources.filter((s) => s.downstream_identity === "service").map((s) => s.scope)).toEqual(["view:idp-team-summary"]);

  await adminPage.goto(`/admin/data-paths?app=${appId}`);
  const table = adminPage.getByRole("table", { name: /sources/iu });
  await expect(table.getByRole("row", { name: /view:idp-team-summary/u })).toContainText("Service identity");
  await expect(table.getByRole("row", { name: /tool:idp-tx\/team_records/u })).toContainText("Signed-in person");
  await adminPage.context().close();
});

test("removed from the group in the IdP: no access after the next sign-in", async ({ browser }) => {
  const before = await signIn(browser, PERSON_B);
  await openInRunner(before);
  const release = await target(new Api(before));
  await idp.removeFromGroup(PERSON_B, groupId);

  const after = await signIn(browser, PERSON_B);
  const api = new Api(after);
  expect((await api.request("GET", `/api/v1/apps/${slug}/launch`)).status()).toBe(404);
  await after.goto(`/a/${slug}`);
  await expect(after.getByRole("heading", { name: "This app cannot be opened right now" })).toBeVisible();
  const catalog = await api.json<{ items: { slug: string }[] }>("GET", "/api/v1/apps?view=catalog&mine=false");
  expect(catalog.items.map((a) => a.slug)).not.toContain(slug);
  // The gateway refuses a frame for the release as well (no stale grant).
  // Denials travel as `ok: false` envelopes with HTTP 200 (PROTOCOL.md section 5).
  const frame = (await (await api.request("POST", "/gw/v1/frames", { app_slug: slug, version: release.releaseId })).json()) as { frame?: string; error?: { code: string } };
  expect(frame.frame).toBeUndefined();
  expect(frame.error?.code).toBeDefined();
  console.log(`frame denial after removal: ${frame.error?.code ?? ""}`);
  await before.context().close();
  await after.context().close();
});

/** Access-token lifetime of the dev realm (accessTokenLifespan) plus margin. */
const TOKEN_EXPIRY_MS = 330_000;

test("removed from the group in the IdP: a running session loses access when its token expires", async ({ browser }) => {
  // Slow by nature (one access-token lifetime); opt in with PAPAIA_STUDIO_E2E_SLOW=1.
  test.skip(process.env["PAPAIA_STUDIO_E2E_SLOW"] !== "1", "set PAPAIA_STUDIO_E2E_SLOW=1 to wait for an access-token expiry");
  test.setTimeout(TOKEN_EXPIRY_MS + 60_000);
  await idp.addToGroup(PERSON_B, groupId);
  const page = await signIn(browser, PERSON_B);
  await openInRunner(page);
  const api = new Api(page);
  const app = await target(api);
  await call(api, app, "idp-tx", "team_records");
  await idp.removeFromGroup(PERSON_B, groupId);

  // No new sign-in: the gateway refreshes the expired IdP tokens and re-reads the groups.
  await expect
    .poll(async () => (await api.request("GET", `/api/v1/apps/${slug}/launch`)).status(), { timeout: TOKEN_EXPIRY_MS, intervals: [10_000] })
    .toBe(404);
  const denied = await api.rpc(app, "data.call", { connector: "idp-tx", tool: "team_records", args: {} });
  expect(denied.ok).toBe(false);
  console.log(`running session after expiry: ${denied.error?.code ?? ""}`);
  await page.context().close();
});

test("the kill switch blocks running sessions within two seconds", async ({ browser }) => {
  const page = await signIn(browser, PERSON_A);
  const frame = await openInRunner(page);
  const api = new Api(page);
  const app = await target(api);
  const launch = await api.json<Launch>("GET", `/api/v1/apps/${slug}/launch`);

  const killer = new Api(await signIn(browser, USERS.killswitch));
  const started = Date.now();
  await killer.json("POST", "/api/v1/killswitches", { level: "app", target: appId, reason: `e2e identity kill ${run}` });
  for (const connector of ["idp-sts", "idp-tx"]) {
    await expect
      .poll(async () => (await api.rpc(app, "data.call", { connector, tool: "team_records", args: {} })).error?.code, { timeout: 2_000, intervals: [100] })
      .toBe("killed");
  }
  await expect
    .poll(async () => (await api.rpc(app, "data.view", { view: "idp-team-summary", params: {} })).error?.code, { timeout: 2_000, intervals: [100] })
    .toBe("killed");
  await expect
    .poll(
      async () =>
        (await page.context().request.get(`${USERCONTENT_URL}${launch.bundle_path}`, { headers: { "Sec-Fetch-Dest": "iframe" }, failOnStatusCode: false })).status(),
      { timeout: 2_000, intervals: [100] },
    )
    .toBe(404);
  expect(Date.now() - started).toBeLessThan(2_500);
  await frame.getByRole("button", { name: "Reload" }).click();
  await expect(page.getByRole("heading", { name: /is paused/u })).toBeVisible({ timeout: 5_000 });
  await page.context().close();
  await killer.page.context().close();
});
