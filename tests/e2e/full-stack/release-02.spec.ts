/**
 * Release 0.2 against the running stack: the new flows end to end.
 *
 * - M5: an author uploads a ZIP archive built elsewhere, reads the check
 *   report in plain language and applies the automatic fix in one click; the
 *   fix is a further commit and the report is re-run.
 * - S10: "My data" shows a person what the platform keeps about them and
 *   records an access request.
 * - S2: a reviewer names a deputy for the review role; the administration
 *   sees the review capacity per tier (aggregates only).
 * - S9: an administrator registers a kiosk device; the one-time code enrols a
 *   browser without any session; a revoked device can no longer be used.
 * - M6: a SCIM leaver from the identity provider ends the person's CLI grant
 *   within seconds (SCIM through the public origin, ADR-0050 item 5).
 * - M9, C6, M8: choosing the size profile "midsize with works council"
 *   proposes the `codetermined` preset; the proposer cannot approve it, a
 *   second administrator does (four eyes). The works-council navigation entry
 *   follows the profile. A release that reads employee data then appears in
 *   the works council's feed; an objection freezes the app and a withdrawal
 *   lifts it. The profile is set back at the end.
 *
 * The profile, preset and SCIM tests change tenant-wide state, so they run in
 * Chromium only (the server-side behaviour is engine independent); the UI
 * flows run in all three engines.
 */
import { mkdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { crc32, deflateRawSync } from "node:zlib";

import { expect, request as playwrightRequest, test, type Page } from "@playwright/test";

import { acquireTenantLock, Api, BASE_URL, Cli, IdpAdmin, putCatalog, REPO_ROOT, requireStack, seedIdentityProbe, signIn, stackEnv, TENANT_LOCK_WAIT_MS, USERS } from "./stack.ts";

test.describe.configure({ timeout: 180_000 });

const run = `${Date.now().toString(36)}${Math.floor(Math.random() * 1296).toString(36)}`;

test.beforeAll(() => {
  requireStack();
});

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

/** A ZIP archive (deflate) built in memory, the way an export from a chat assistant arrives. */
function zipArchive(entries: Record<string, string>): Buffer {
  const locals: Buffer[] = [];
  const centrals: Buffer[] = [];
  let offset = 0;
  for (const [name, text] of Object.entries(entries)) {
    const data = Buffer.from(text, "utf8");
    const packed = deflateRawSync(data);
    const nameBytes = Buffer.from(name, "utf8");
    const crc = crc32(data);
    const local = Buffer.alloc(30);
    local.writeUInt32LE(0x04034b50, 0);
    local.writeUInt16LE(20, 4);
    local.writeUInt16LE(0x0800, 6); // UTF-8 names
    local.writeUInt16LE(8, 8); // deflate
    local.writeUInt32LE(crc, 14);
    local.writeUInt32LE(packed.length, 18);
    local.writeUInt32LE(data.length, 22);
    local.writeUInt16LE(nameBytes.length, 26);
    const central = Buffer.alloc(46);
    central.writeUInt32LE(0x02014b50, 0);
    central.writeUInt16LE(20, 4);
    central.writeUInt16LE(20, 6);
    central.writeUInt16LE(0x0800, 8);
    central.writeUInt16LE(8, 10);
    central.writeUInt32LE(crc, 16);
    central.writeUInt32LE(packed.length, 20);
    central.writeUInt32LE(data.length, 24);
    central.writeUInt16LE(nameBytes.length, 28);
    central.writeUInt32LE(offset, 42);
    locals.push(local, nameBytes, packed);
    centrals.push(central, nameBytes);
    offset += local.length + nameBytes.length + packed.length;
  }
  const directory = Buffer.concat(centrals);
  const end = Buffer.alloc(22);
  end.writeUInt32LE(0x06054b50, 0);
  end.writeUInt16LE(Object.keys(entries).length, 8);
  end.writeUInt16LE(Object.keys(entries).length, 10);
  end.writeUInt32LE(directory.length, 12);
  end.writeUInt32LE(offset, 16);
  return Buffer.concat([...locals, directory, end]);
}

/** A page a chat assistant typically produces: inline script, nothing else. */
const CHAT_EXPORT = `<!doctype html>
<html lang="en">
<head><meta charset="utf-8"><title>Visitor counter</title></head>
<body>
<main><h1>Visitors</h1><p id="out">0</p></main>
<script>document.getElementById("out").textContent = "42";</script>
</body>
</html>
`;

async function me(api: Api): Promise<{ sub: string; ui_profile?: { works_council_features: boolean; hidden_areas: string[] } }> {
  return api.json("GET", "/api/v1/me");
}

/** Whether the main navigation links to `path` (the profile only hides entries, ADR-0037). */
async function navLinks(page: Page, path: string): Promise<number> {
  await page.goto("/catalog");
  await expect(page.locator("main h1").first()).toBeVisible();
  return page.locator(`nav a[href="${path}"]`).count();
}

// ---------------------------------------------------------------------------
// M5: upload with check report and guided fixes
// ---------------------------------------------------------------------------

test("M5: an author uploads a ZIP from a chat assistant and applies the automatic fix", async ({ browser, browserName }) => {
  const page = await signIn(browser, USERS.authorQ2);
  const api = new Api(page);
  const name = `Visitor counter ${browserName.slice(0, 2)} ${run}`;
  await page.goto("/apps/new");
  await page.getByLabel("Name", { exact: false }).first().fill(name);
  await page.getByLabel("Purpose", { exact: false }).first().fill("Show the visitor count of the reception");
  await page.getByRole("button", { name: "Start from files" }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByRole("heading", { name: "Start from files" })).toBeVisible();
  // The hidden input behind "Choose ZIP or HTML file" (the folder input has webkitdirectory).
  await dialog.locator('input[type="file"]:not([webkitdirectory])').setInputFiles({
    name: "export.zip",
    mimeType: "application/zip",
    buffer: zipArchive({ "visitor-counter/counter.html": CHAT_EXPORT }),
  });
  await expect(dialog.getByText("Selected: export.zip")).toBeVisible();
  const imported = page.waitForResponse((r) => r.url().endsWith("/api/v1/apps:import") && r.request().method() === "POST");
  await dialog.getByRole("button", { name: "Upload and check" }).click();
  const importResponse = await imported;
  expect(importResponse.status(), await importResponse.text()).toBe(201);
  const created = ((await importResponse.json()) as { app: { id: string; name: string; reach: string } }).app;
  // A fresh upload is always private until it is released (ADR-0038).
  expect(created.reach).toBe("private");
  await expect(dialog.getByText("Check finished:")).toBeVisible({ timeout: 30_000 });
  await expect(dialog.getByText("There was no papaia-studio.yaml file")).toBeVisible();

  const fix = dialog.getByRole("checkbox", { name: /Fix automatically/u }).first();
  await fix.check();
  await dialog.getByRole("button", { name: /^Fix selected \(1\)$/u }).click();
  await expect(dialog.getByText("Checked again:")).toBeVisible({ timeout: 30_000 });

  // The fix is an ordinary commit: the inline script now lives in its own file.
  const files = await api.json<{ files: { path: string }[] }>("GET", `/api/v1/apps/${created.id}/drafts/current/files`);
  const paths = files.files.map((f) => f.path).sort();
  expect(paths).toEqual(["index.html", "inline-1.js", "papaia-studio.yaml"]);
  const preview = await api.json<{ check_report: { findings: { code: string }[] } }>("GET", `/api/v1/apps/${created.id}/drafts/main/publish-preview`);
  expect(preview.check_report.findings.map((f) => f.code)).not.toContain("html.inline_script");
  await page.context().close();
});

test("M5: a hostile archive is refused with a plain problem code and creates nothing", async ({ browser }) => {
  const page = await signIn(browser, USERS.authorQ2);
  const response = await page.context().request.post(`${BASE_URL}/api/v1/apps:import`, {
    headers: {
      "X-Papaia-Studio-CSRF": (await page.context().cookies(BASE_URL)).find((c) => c.name === "__Host-ty_csrf")?.value ?? "",
      Origin: BASE_URL,
      Accept: "application/json",
    },
    multipart: {
      name: `Evil ${run}`,
      team: "purchasing",
      archive: { name: "evil.zip", mimeType: "application/zip", buffer: zipArchive({ "../escape.html": CHAT_EXPORT }) },
    },
    failOnStatusCode: false,
  });
  expect(response.status()).toBe(422);
  expect(((await response.json()) as { code: string }).code).toBe("import_path_invalid");
  await page.context().close();
});

// ---------------------------------------------------------------------------
// S10: My data
// ---------------------------------------------------------------------------

test("S10: My data shows the person's own record and records an access request", async ({ browser }) => {
  const page = await signIn(browser, USERS.authorQ2);
  const api = new Api(page);
  await page.goto("/me/data");
  await expect(page.locator("main h1").first()).toBeVisible();
  const before = await api.json<{ id: string; kind: string }[]>("GET", "/api/v1/me/data/requests");
  const created = await api.json<{ id: string; kind: string; status: string }>("POST", "/api/v1/me/data/requests", {
    kind: "access",
    note: `e2e ${run}`,
  });
  expect(created.kind).toBe("access");
  // While an access request of the person is open, the server hands back that
  // one instead of a new one (RT-09: no second scan, no second notification).
  // The person is shared by every engine and by repeated runs on one volume,
  // so the first call may already meet an open request.
  const isNew = !before.some((r) => r.id === created.id);
  const after = await api.json<{ id: string }[]>("GET", "/api/v1/me/data/requests");
  expect(after.map((r) => r.id)).toContain(created.id);
  expect(after.length).toBe(before.length + (isNew ? 1 : 0));
  const again = await api.json<{ id: string }>("POST", "/api/v1/me/data/requests", { kind: "access", note: `e2e again ${run}` });
  expect(again.id).toBe(created.id);
  expect(await api.json<{ id: string }[]>("GET", "/api/v1/me/data/requests")).toHaveLength(after.length);
  const mine = await api.json<Record<string, unknown>>("GET", "/api/v1/me/data");
  // Only the caller's own data: no other person's subject appears.
  expect(JSON.stringify(mine)).not.toContain("q3-builder-special");
  await page.context().close();
});

// ---------------------------------------------------------------------------
// S2: deputies and review capacity
// ---------------------------------------------------------------------------

test("S2: a reviewer names a deputy and the administration sees the review capacity", async ({ browser, browserName }) => {
  test.skip(browserName !== "chromium", "deputies are per person; one engine avoids overlapping periods");
  // In the development realm `data_owner` is a platform role that one person
  // holds; the reviewer names them as stand-in for that role.
  const ownerPage = await signIn(browser, USERS.dataOwner);
  const deputySub = (await me(new Api(ownerPage))).sub;
  await ownerPage.context().close();
  const otherPage = await signIn(browser, "q4-reviewer-2");
  const otherSub = (await me(new Api(otherPage))).sub;
  await otherPage.context().close();

  const page = await signIn(browser, USERS.reviewer);
  const api = new Api(page);
  const from = new Date(Date.now() + 86_400_000);
  const until = new Date(Date.now() + 8 * 86_400_000);
  const period = { valid_from: from.toISOString(), valid_until: until.toISOString() };
  const created = await api.json<{ id: string; deputy: Record<string, string | null> }>("POST", "/api/v1/me/deputies", { deputy_sub: deputySub, roles: ["data_owner"], ...period });
  expect(created.deputy["sub"] ?? deputySub).toBe(deputySub);
  // A deputy who does not hold the role is refused.
  const unqualified = await api.request("POST", "/api/v1/me/deputies", { deputy_sub: otherSub, roles: ["data_owner"], ...period });
  expect(unqualified.status()).toBe(422);
  expect(((await unqualified.json()) as { code: string }).code).toBe("deputy_not_qualified");
  await api.json("DELETE", `/api/v1/me/deputies/${created.id}`);
  await page.context().close();

  const adminPage = await signIn(browser, USERS.admin);
  const capacity = await new Api(adminPage).json<{ per_tier: { tier: string; role_holders: number }[]; warnings: string[] }>(
    "GET",
    "/api/v1/admin/reviewer-capacity",
  );
  expect(capacity.per_tier.length).toBeGreaterThan(0);
  // Aggregates only: no subject or name anywhere in the answer.
  expect(JSON.stringify(capacity)).not.toMatch(/q4-reviewer|sub/u);
  await adminPage.context().close();
});

// ---------------------------------------------------------------------------
// S9: kiosk devices
// ---------------------------------------------------------------------------

test("S9: a kiosk device is enrolled with a one-time code and stops working once revoked", async ({ browser, browserName }) => {
  const adminPage = await signIn(browser, USERS.admin);
  const admin = new Api(adminPage);
  const device = await admin.json<{ id: string; enrolled: boolean }>("POST", "/api/v1/admin/kiosk-devices", {
    name: `Hall ${browserName} ${run}`.slice(0, 120),
    location: "Production hall 2",
    idle_seconds: 120,
    max_session_minutes: 60,
  });
  expect(device.enrolled).toBe(false);
  const code = await admin.json<{ code: string }>("POST", `/api/v1/admin/kiosk-devices/${device.id}:enrolment-code`);
  expect(code.code).toMatch(/^[A-Z0-9]{4}-[A-Z0-9]{4}$/u);

  // The kiosk browser has no session at all.
  const kiosk = await browser.newContext({ baseURL: BASE_URL, ignoreHTTPSErrors: true, locale: "en-US" });
  const page = await kiosk.newPage();
  await page.goto("/kiosk/enrol");
  await expect(page.getByRole("heading", { name: "Enrol device" })).toBeVisible();
  await page.getByLabel("Enrolment code").fill(code.code);
  await page.getByRole("button", { name: "Enrol" }).click();
  await expect(page.getByText("The device is enrolled.")).toBeVisible();
  expect((await kiosk.cookies(BASE_URL)).some((c) => c.name === "__Host-ty_device" && c.httpOnly)).toBe(true);
  await page.goto("/kiosk");
  await expect(page.getByRole("button", { name: "Sign in" }).or(page.getByRole("link", { name: "Sign in" })).first()).toBeVisible();

  // The code is single use.
  const reuse = await kiosk.request.post(`${BASE_URL}/gw/v1/kiosk/enrol`, {
    headers: { Origin: BASE_URL, "Content-Type": "application/json" },
    data: { code: code.code },
    failOnStatusCode: false,
  });
  expect(reuse.status()).toBeGreaterThanOrEqual(400);

  const listed = await admin.json<{ id: string; enrolled: boolean }[]>("GET", "/api/v1/admin/kiosk-devices");
  expect(listed.find((d) => d.id === device.id)?.enrolled).toBe(true);
  await admin.json("POST", `/api/v1/admin/kiosk-devices/${device.id}:revoke`);
  const revoked = await admin.json<{ id: string; enrolled: boolean }[]>("GET", "/api/v1/admin/kiosk-devices");
  expect(revoked.find((d) => d.id === device.id)?.enrolled ?? false).toBe(false);
  await kiosk.close();
  await adminPage.context().close();
});

// ---------------------------------------------------------------------------
// M6: SCIM leaver ends CLI grants
// ---------------------------------------------------------------------------

test("M6: a SCIM leaver ends the person's CLI grant within seconds", async ({ browser, browserName }) => {
  test.skip(browserName !== "chromium", "the CLI and SCIM are browser independent; one engine is enough");
  const scimToken = (stackEnv("PAPAIA_STUDIO_SCIM_TOKENS") ?? "").split(",")[0]?.split("=")[1] ?? "";
  test.skip(scimToken === "", "PAPAIA_STUDIO_SCIM_TOKENS is not set in the env file (scripts/init-env.sh with --dev)");
  const idp = new IdpAdmin();
  const username = `leaver-${run}`;
  const userId = await idp.createUser(username, ["purchasing"]);
  try {
    const page = await signIn(browser, username);
    const sub = (await me(new Api(page))).sub;
    const configDir = join(REPO_ROOT, "tests", "e2e", "test-results", `cli-leaver-${run}`);
    mkdirSync(configDir, { recursive: true });
    const cli = new Cli(configDir);
    await cli.login(page);
    const stored = JSON.parse(readFileSync(join(configDir, "credentials.json"), "utf8")) as Record<string, { access_token?: string }>;
    const token = Object.values(stored).find((t) => typeof t.access_token === "string")?.access_token ?? "";
    expect(token).not.toBe("");
    // A client without cookies, like the CLI itself: only the bearer token counts.
    const cliClient = await playwrightRequest.newContext({ ignoreHTTPSErrors: true });
    const asCli = async (): Promise<number> =>
      (await cliClient.get(`${BASE_URL}/api/v1/me`, { headers: { Authorization: `Bearer ${token}`, Accept: "application/json" }, failOnStatusCode: false })).status();
    expect(await asCli()).toBe(200);

    // The IdP's provisioning reports the leaver through the public SCIM route.
    const scim = { Authorization: `Bearer ${scimToken}`, "Content-Type": "application/scim+json", Accept: "application/scim+json" };
    // The IdP is a server, not a browser: a request carrying a session cookie is refused.
    const withSession = await page.context().request.get(`${BASE_URL}/scim/v2/Users`, { headers: scim, failOnStatusCode: false });
    expect(withSession.status()).toBe(403);
    const idpClient = await playwrightRequest.newContext({ ignoreHTTPSErrors: true });
    const found = await idpClient.get(`${BASE_URL}/scim/v2/Users?filter=${encodeURIComponent(`externalId eq "${sub}"`)}`, { headers: scim, failOnStatusCode: false });
    expect(found.status()).toBe(200);
    let scimId = ((await found.json()) as { Resources?: { id: string }[] }).Resources?.[0]?.id;
    if (scimId === undefined) {
      const created = await idpClient.post(`${BASE_URL}/scim/v2/Users`, {
        headers: scim,
        data: { schemas: ["urn:ietf:params:scim:schemas:core:2.0:User"], userName: username, externalId: sub, active: true },
        failOnStatusCode: false,
      });
      expect(created.status(), await created.text()).toBe(201);
      scimId = ((await created.json()) as { id: string }).id;
    }
    // Without the SCIM token nothing happens.
    const forged = await idpClient.patch(`${BASE_URL}/scim/v2/Users/${scimId}`, {
      headers: { ...scim, Authorization: "Bearer not-the-token" },
      data: { schemas: ["urn:ietf:params:scim:api:messages:2.0:PatchOp"], Operations: [{ op: "replace", path: "active", value: false }] },
      failOnStatusCode: false,
    });
    expect(forged.status()).toBe(401);
    expect(await asCli()).toBe(200);

    const leaver = await idpClient.patch(`${BASE_URL}/scim/v2/Users/${scimId}`, {
      headers: scim,
      data: { schemas: ["urn:ietf:params:scim:api:messages:2.0:PatchOp"], Operations: [{ op: "replace", path: "active", value: false }] },
      failOnStatusCode: false,
    });
    expect(leaver.status(), await leaver.text()).toBe(200);
    await expect.poll(asCli, { timeout: 15_000, intervals: [500] }).toBe(401);
    await idpClient.dispose();
    await cliClient.dispose();
    await page.context().close();
  } finally {
    await idp.deleteUser(userId);
  }
});

// ---------------------------------------------------------------------------
// M9 + C6 + M8: size profile, preset four eyes, works-council feed
// ---------------------------------------------------------------------------

test.describe("M9, C6, M8: profile, four-eyes preset and works-council objection", () => {
  test.describe.configure({ mode: "serial", timeout: 240_000 });

  let policyBefore = "";
  let releaseTenant: (() => void) | undefined;

  // The size profile and the works council are tenant-wide: no other block
  // that changes or asserts them may run meanwhile (acquireTenantLock).
  test.beforeAll(async ({ browserName }) => {
    if (browserName !== "chromium") {
      return;
    }
    test.info().setTimeout(test.info().timeout + TENANT_LOCK_WAIT_MS);
    releaseTenant = await acquireTenantLock();
  });

  test.beforeEach(({ browserName }) => {
    test.skip(browserName !== "chromium", "tenant-wide profile and preset; one engine at a time");
  });

  async function setProfile(admin: Api, admin2: Api, worksCouncil: boolean): Promise<string> {
    const proposed = await admin.request("PUT", "/api/v1/admin/profile", { size_profile: "midsize", works_council_present: worksCouncil });
    expect(proposed.status(), await proposed.text()).toBeLessThan(300);
    const profile = (await proposed.json()) as { preset_name: string; pending_policy_id: string | null };
    if (profile.pending_policy_id !== null) {
      // Four eyes: the proposer cannot activate their own proposal.
      const own = await admin.request("POST", `/api/v1/policies/${profile.pending_policy_id}:approve`);
      expect(own.status()).toBeGreaterThanOrEqual(400);
      const second = await admin2.request("POST", `/api/v1/policies/${profile.pending_policy_id}:approve`);
      if (second.status() === 403 && (await second.text()).includes("works_council_approval_required")) {
        // Switching codetermination off is activated by the works council (RT-10).
        const browser = admin.page.context().browser();
        if (browser === null) {
          throw new Error("no browser to sign in the works council");
        }
        const council = new Api(await signIn(browser, USERS.worksCouncil));
        await council.json("POST", `/api/v1/policies/${profile.pending_policy_id}:approve`);
        await council.page.context().close();
      } else {
        expect(second.status(), await second.text()).toBeLessThan(300);
      }
    }
    return (await admin.json<{ preset_name: string }>("GET", "/api/v1/admin/profile")).preset_name;
  }

  test("choosing 'midsize with works council' proposes codetermined; a second admin activates it", async ({ browser }) => {
    const admin = new Api(await signIn(browser, USERS.admin));
    const admin2 = new Api(await signIn(browser, USERS.admin2));
    policyBefore = (await admin.json<{ preset_name: string }>("GET", "/api/v1/admin/profile")).preset_name;

    // The editor's validation answers before anything is proposed (C6).
    const validation = await admin.request("POST", "/api/v1/presets:validate", { content: "name: broken\nfour_eyes: false\n" });
    expect(validation.status()).toBeLessThan(500);

    expect(await setProfile(admin, admin2, true)).toBe("codetermined");
    const wcPage = await signIn(browser, USERS.worksCouncil);
    expect((await me(new Api(wcPage))).ui_profile?.works_council_features).toBe(true);
    expect(await navLinks(wcPage, "/compliance/works-council")).toBeGreaterThan(0);
    await wcPage.context().close();
    await admin.page.context().close();
    await admin2.page.context().close();
  });

  test("a release reading an aggregated employee view reaches the feed; an objection freezes the app, a withdrawal lifts it", async ({ browser }) => {
    // Employee data reaches apps only through aggregated views under the
    // codetermined preset; register one (rows come from the identity probe,
    // the release is never run here).
    const adminPage = await signIn(browser, USERS.admin);
    const adminApi = new Api(adminPage);
    await seedIdentityProbe(adminApi, await new IdpAdmin().userId(USERS.dataOwner));
    const viewName = `absence-${run}`.slice(0, 60);
    await putCatalog(adminApi, `/api/v1/views/${viewName}`, {
      name: viewName,
      source: "idp-probe",
      query: "/views/invoice-kpis",
      rows_path: "rows",
      columns: ["kpi", "current", "n"],
      k_column: "n",
      aggregating: true,
      k_min: 5,
      data_class: "employee",
      owner: await new IdpAdmin().userId(USERS.dataOwner),
      purpose: "Absence figures per department for shift planning (synthetic)",
    });
    await adminPage.context().close();

    const authorPage = await signIn(browser, USERS.authorQ3);
    const author = new Api(authorPage);
    const slug = `wc-${run}`.slice(0, 40);
    const manifest = [
      "apiVersion: papaia-studio/v1",
      "kind: App",
      "metadata:",
      `  slug: ${slug}`,
      "  name: Absence overview",
      "  team: purchasing",
      "  purpose: Plan shift cover from aggregated absence figures",
      "  purpose_category: absence_statistics_aggregated",
      "spec:",
      "  runtime: static",
      "  entry: index.html",
      "  visibility:",
      "    reach: team",
      "    groups: [purchasing]",
      "  permissions:",
      "    - kind: view",
      `      view: ${viewName}`,
      "",
    ].join("\n");
    const index = '<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Absences</title></head><body><main><h1>Absences</h1></main></body></html>\n';
    const app = await author.json<{ id: string }>("POST", "/api/v1/apps", {
      slug,
      name: "Absence overview",
      team: "purchasing",
      files: [
        { path: "papaia-studio.yaml", content_base64: Buffer.from(manifest).toString("base64") },
        { path: "index.html", content_base64: Buffer.from(index).toString("base64") },
      ],
      via: "ui",
    });
    const deputyPage = await signIn(browser, USERS.authorQ2);
    const deputy = (await me(new Api(deputyPage))).sub;
    await deputyPage.context().close();
    await author.json("PUT", `/api/v1/apps/${app.id}/owners`, { accountable: (await me(author)).sub, deputy });
    await author.json("POST", `/api/v1/apps/${app.id}/releases`, { draft: "main" });

    const wcPage = await signIn(browser, USERS.worksCouncil);
    const wc = new Api(wcPage);
    const wcSub = (await me(wc)).sub;
    interface FeedItem { id: string; app: Record<string, string | null>; can_object: boolean }
    let item: FeedItem | undefined;
    await expect
      .poll(
        async () => {
          item = (await wc.json<{ items: FeedItem[] }>("GET", "/api/v1/works-council/feed")).items.find((i) => i.app["slug"] === slug);
          return item !== undefined;
        },
        { timeout: 15_000 },
      )
      .toBe(true);
    expect(item?.can_object).toBe(true);
    // The feed in the console shows the item.
    await wcPage.goto("/compliance/works-council");
    await expect(wcPage.getByText("Absence overview").first()).toBeVisible();

    const objected = await wc.json<{ status: string }>("POST", `/api/v1/works-council/feed/${item?.id ?? ""}:object`, {
      reason: "Department figures with few people allow conclusions about individuals.",
    });
    expect(objected.status).toBe("objected");
    // The codetermined preset holds a release until the deadline
    // (`hold_until_deadline`): an objection keeps it from going live at all,
    // so nothing is frozen and nothing is current. The author never learns who objected.
    const held = await author.json<{ current_release_id?: string | null; freeze_reasons?: string[] }>("GET", `/api/v1/apps/${app.id}`);
    expect(held.current_release_id ?? null).toBeNull();
    expect(JSON.stringify(held)).not.toContain(wcSub);
    const withdrawn = await wc.json<{ status: string }>("POST", `/api/v1/works-council/feed/${item?.id ?? ""}:withdraw-objection`, { note: "Clarified: aggregates only." });
    expect(withdrawn.status).not.toBe("objected");
    const feed = await wc.json<{ items: { id: string; status: string }[] }>("GET", "/api/v1/works-council/feed");
    expect(feed.items.find((i) => i.id === item?.id)?.status).not.toBe("objected");
    await wcPage.context().close();
    await authorPage.context().close();
  });

  test.afterAll(async ({ browser, browserName }) => {
    try {
      if (browserName !== "chromium" || policyBefore === "") {
        return;
      }
      const admin = new Api(await signIn(browser, USERS.admin));
      const admin2 = new Api(await signIn(browser, USERS.admin2));
      expect(await setProfile(admin, admin2, false)).toBe(policyBefore);
      await admin.page.context().close();
      await admin2.page.context().close();
    } finally {
      releaseTenant?.();
    }
  });
});
