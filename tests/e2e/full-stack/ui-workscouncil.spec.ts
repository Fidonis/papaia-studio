/**
 * Works-council feed after the console review (UI-08, UI-09, UI-10, UI-11, UI-16).
 *
 * - UI-08: an item names the app's stated purpose, a translated purpose
 *   category and each data view by its stated purpose, not by raw identifiers.
 * - UI-09: the audience is labelled as the users of the app; the k-minimum
 *   is shown on its own.
 * - UI-16: the effect text follows the publication mode the server reports.
 * - UI-11: a member withdraws their own objection, and the body withdraws all
 *   objections only with the reference of a works-council resolution.
 * - UI-10: switching the works council off in the profile keeps the feed in
 *   the menu while items still hold releases.
 *
 * Tenant-wide profile changes: Chromium only, serial, and under the tenant
 * lock (`acquireTenantLock`) for the whole file, like the M8 blocks of
 * `release-02.spec.ts` and `mail.spec.ts`, because all of them switch the
 * size profile and the works council.
 */
import { expect, test, type Browser, type Page } from "@playwright/test";

import { acquireTenantLock, Api, IdpAdmin, putCatalog, requireStack, seedIdentityProbe, signIn, TENANT_LOCK_WAIT_MS, USERS } from "./stack.ts";

test.describe.configure({ mode: "serial", timeout: 300_000 });

const run = `${Date.now().toString(36)}${Math.floor(Math.random() * 1296).toString(36)}`;
const APP_NAME = `Absence cover ${run}`;
const PURPOSE = "Plan shift cover from aggregated absence figures";
const VIEW_PURPOSE = `Absence figures per department (synthetic ${run})`;

interface Source { name: string; kind: string; purpose?: string | null; k_min?: number | null }
interface FeedItem {
  id: string;
  app: Record<string, string | null>;
  status: string;
  purpose?: string;
  purpose_category: string;
  sources?: Source[];
  feed_mode?: string | null;
  summary: { k_min: number | null; audience_size: number | null };
}

let policyBefore = "";
let itemId = "";
let releaseTenant: (() => void) | undefined;

async function me(api: Api): Promise<{ sub: string; ui_profile?: { works_council_features: boolean; works_council_pending?: number } }> {
  return api.json("GET", "/api/v1/me");
}

/** Proposes the profile and lets the second person (or the works council, RT-10) activate it. */
async function setProfile(browser: Browser, worksCouncil: boolean): Promise<string> {
  const admin = new Api(await signIn(browser, USERS.admin));
  const admin2 = new Api(await signIn(browser, USERS.admin2));
  try {
    const proposed = await admin.request("PUT", "/api/v1/admin/profile", { size_profile: "midsize", works_council_present: worksCouncil });
    expect(proposed.status(), await proposed.text()).toBeLessThan(300);
    const profile = (await proposed.json()) as { pending_policy_id: string | null };
    if (profile.pending_policy_id !== null) {
      const second = await admin2.request("POST", `/api/v1/policies/${profile.pending_policy_id}:approve`);
      if (second.status() === 403 && (await second.text()).includes("works_council_approval_required")) {
        const council = new Api(await signIn(browser, USERS.worksCouncil));
        await council.json("POST", `/api/v1/policies/${profile.pending_policy_id}:approve`);
        await council.page.context().close();
      } else {
        expect(second.status(), await second.text()).toBeLessThan(300);
      }
    }
    return (await admin.json<{ preset_name: string }>("GET", "/api/v1/admin/profile")).preset_name;
  } finally {
    await admin.page.context().close();
    await admin2.page.context().close();
  }
}

async function openItem(page: Page): Promise<ReturnType<Page["getByRole"]>> {
  await page.goto(`/compliance/works-council?item=${itemId}`);
  const drawer = page.getByRole("dialog");
  await expect(drawer.getByRole("heading", { name: APP_NAME })).toBeVisible();
  return drawer;
}

test.beforeEach(({ browserName }) => {
  test.skip(browserName !== "chromium", "tenant-wide profile and feed; one engine at a time");
});

test.beforeAll(async ({ browser, browserName }) => {
  requireStack();
  if (browserName !== "chromium") {
    return;
  }
  test.info().setTimeout(test.info().timeout + TENANT_LOCK_WAIT_MS);
  releaseTenant = await acquireTenantLock();
  const admin = new Api(await signIn(browser, USERS.admin));
  policyBefore = (await admin.json<{ preset_name: string }>("GET", "/api/v1/admin/profile")).preset_name;
  await admin.page.context().close();
  expect(await setProfile(browser, true)).toBe("codetermined");

  const adminPage = await signIn(browser, USERS.admin);
  const adminApi = new Api(adminPage);
  const ownerSub = await new IdpAdmin().userId(USERS.dataOwner);
  await seedIdentityProbe(adminApi, ownerSub);
  const viewName = `wc-ui-${run}`.slice(0, 60);
  await putCatalog(adminApi, `/api/v1/views/${viewName}`, {
    name: viewName,
    source: "idp-probe",
    query: "/views/invoice-kpis",
    rows_path: "rows",
    columns: ["kpi", "current", "n"],
    k_column: "n",
    aggregating: true,
    k_min: 7,
    data_class: "employee",
    owner: ownerSub,
    purpose: VIEW_PURPOSE,
  });
  await adminPage.context().close();

  const author = new Api(await signIn(browser, USERS.authorQ3));
  const slug = `wcui-${run}`.slice(0, 40);
  const manifest = [
    "apiVersion: papaia-studio/v1",
    "kind: App",
    "metadata:",
    `  slug: ${slug}`,
    `  name: ${APP_NAME}`,
    "  team: purchasing",
    `  purpose: ${PURPOSE}`,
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
    name: APP_NAME,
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
  await author.page.context().close();

  const wc = new Api(await signIn(browser, USERS.worksCouncil));
  await expect
    .poll(
      async () => {
        const items = (await wc.json<{ items: FeedItem[] }>("GET", "/api/v1/works-council/feed")).items;
        itemId = items.find((i) => i.app["slug"] === slug)?.id ?? "";
        return itemId;
      },
      { timeout: 15_000 },
    )
    .not.toBe("");
  await wc.page.context().close();
});

test.afterAll(async ({ browser, browserName }) => {
  try {
    if (browserName !== "chromium" || policyBefore === "") {
      return;
    }
    expect(await setProfile(browser, policyBefore === "codetermined")).toBe(policyBefore);
  } finally {
    releaseTenant?.();
  }
});

test("UI-08, UI-09, UI-16: the feed names purpose, sources and users of the app in plain words", async ({ browser }) => {
  const page = await signIn(browser, USERS.worksCouncil);
  const item = await new Api(page).json<FeedItem>("GET", `/api/v1/works-council/feed/${itemId}`);
  expect(item.purpose).toBe(PURPOSE);
  expect(item.feed_mode).toBe("hold_until_deadline");
  expect(item.sources?.[0]).toMatchObject({ kind: "view", purpose: VIEW_PURPOSE, k_min: 7 });

  const drawer = await openItem(page);
  await expect(drawer.getByText(PURPOSE)).toBeVisible();
  await expect(drawer.getByText("Absence statistics (aggregated)").first()).toBeVisible();
  await expect(drawer.getByText("absence_statistics_aggregated")).toHaveCount(0);
  await expect(drawer.getByText(VIEW_PURPOSE)).toBeVisible();
  await expect(drawer.getByText("Users of the app")).toBeVisible();
  await expect(drawer.getByText("People affected")).toHaveCount(0);
  await expect(drawer.getByText("at least 7 people", { exact: true })).toBeVisible();
  await expect(drawer.getByText(/the version is not switched live/u)).toBeVisible();
  await page.context().close();

  const de = await signIn(browser, USERS.worksCouncil, { locale: "de-DE" });
  const deDrawer = await openItem(de);
  await expect(deDrawer.getByText("Nutzende der App")).toBeVisible();
  await expect(deDrawer.getByText("Abwesenheitsstatistik (zusammengefasst)").first()).toBeVisible();
  await expect(deDrawer.getByText("Personenkreis")).toHaveCount(0);
  await de.context().close();
});

test("UI-11: own withdrawal and a withdrawal by works-council resolution", async ({ browser }) => {
  // A second, throwaway works-council member objects too.
  const idp = new IdpAdmin();
  const memberName = `wc-member-${run}`.slice(0, 40);
  const memberId = await idp.createUser(memberName, ["works-council"]);
  try {
    await idp.grantRealmRole(memberId, "works_council");
    const member = new Api(await signIn(browser, memberName));
    await member.json("POST", `/api/v1/works-council/feed/${itemId}:object`, { reason: "Small departments allow conclusions about individuals." });
    await member.page.context().close();

    const page = await signIn(browser, USERS.worksCouncil);
    const api = new Api(page);
    await api.json("POST", `/api/v1/works-council/feed/${itemId}:object`, { reason: "Not covered by the framework agreement yet." });
    const drawer = await openItem(page);
    await expect(drawer.getByRole("button", { name: "Withdraw my objection" })).toBeVisible();
    await drawer.getByRole("button", { name: "Withdraw all objections (2) by works-council resolution" }).click();
    const dialog = page.getByRole("dialog", { name: `Withdraw all objections to ${APP_NAME}` });
    await expect(dialog.getByText(/including those of other members/u)).toBeVisible();
    await dialog.getByRole("button", { name: "Withdraw all" }).click();
    await expect(dialog.getByText("Please name the resolution (at least 3 characters).")).toBeVisible();
    await dialog.getByRole("textbox", { name: /Works-council resolution/u }).fill(`BR resolution ${run}`);
    await dialog.getByRole("button", { name: "Withdraw all" }).click();
    await expect(page.getByText("All objections withdrawn.")).toBeVisible();
    const after = await api.json<{ status: string; objections: { withdrawn_at: string | null }[] }>("GET", `/api/v1/works-council/feed/${itemId}`);
    expect(after.status).toBe("open");
    expect(after.objections.every((o) => o.withdrawn_at !== null)).toBe(true);
    await page.context().close();
  } finally {
    await idp.deleteUser(memberId);
  }
});

test("UI-10: with the works council switched off, the feed stays in the menu while items still hold", async ({ browser }) => {
  expect(await setProfile(browser, false)).toBe("midsize");
  const page = await signIn(browser, USERS.worksCouncil);
  const profile = (await me(new Api(page))).ui_profile;
  expect(profile?.works_council_features).toBe(false);
  expect(profile?.works_council_pending ?? 0).toBeGreaterThan(0);
  await page.goto("/catalog");
  await expect(page.locator('nav a[href="/compliance/works-council"]').first()).toBeAttached();
  await page.goto("/compliance/works-council");
  await expect(page.getByText(/hidden in the menu by the current size profile/u)).toHaveCount(0);
  await page.context().close();
});
