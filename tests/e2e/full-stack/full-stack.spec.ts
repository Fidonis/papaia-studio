/**
 * Full-stack flow against a running deployment (Compose dev profile):
 *
 *  1. the data owner's catalog: the demo connector with an HR-only tool
 *  2. a Q3 author creates an app from the document-search template through
 *     the builder files API, edits it, runs the checks and requests review
 *  3. the author cannot approve (separation of duties); the data owner can;
 *     a person who holds the reviewer role cannot approve their own release;
 *     a Q1 author cannot share with the team (qualification on the server)
 *  4. the HR user runs it in the runner and reads the HR file; a colleague
 *     outside HR runs the same release and is refused, by the gateway
 *  5. store rows written after reading HR data are invisible to the
 *     colleague, also through a fresh session (information-flow labels)
 *  6. a Q2 author builds and publishes a low-risk app in the console builder
 *  7. the kill switch stops the running app within two seconds
 *  8. the CLI signs in with the device flow against the running stack; its
 *     token reads but can never publish or approve
 *  9. the governance trail of the run verifies offline and names nobody
 *
 * Every project (Chromium, Firefox, WebKit) creates its own apps, so the
 * engines can run in parallel without sharing state.
 */
import { spawn, spawnSync } from "node:child_process";
import { randomInt } from "node:crypto";
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";

import { expect, test, type FrameLocator, type Page } from "@playwright/test";

import { Api, BASE_URL, probeFile, REPO_ROOT, requireStack, seedDemoConnector, signIn, templateFiles, USERCONTENT_URL, USERS } from "./stack.ts";

interface AppOut {
  readonly id: string;
  readonly slug: string;
}
interface ReleaseOut {
  readonly id: string;
  readonly status: string;
  readonly tier: string;
  readonly promoted_at: string | null;
}
interface ReviewOut {
  readonly id: string;
  readonly app_slug: string;
  readonly status: string;
}
interface Launch {
  readonly app_id: string;
  readonly release_id: string;
  readonly digest: string;
  readonly bundle_path: string;
  readonly data_access: readonly { kind: string; scope: string | null; label: string | null; granted: boolean; reason_code: string }[];
}
interface Me {
  readonly sub: string;
}

test.describe.configure({ mode: "serial", timeout: 120_000 });

const run = `${Date.now().toString(36)}${randomInt(1296).toString(36)}`;
let slug = "";
let app: AppOut;
let release: ReleaseOut;

/** The app frame of the runner (named `ty:<nonce>` by the console). */
function appFrame(page: Page): FrameLocator {
  return page.frameLocator('iframe[name^="ty:"]');
}

async function openInRunner(page: Page): Promise<FrameLocator> {
  await page.goto(`/a/${slug}`);
  const frame = appFrame(page);
  await expect(frame.locator("body")).toHaveAttribute("data-ready", "true", { timeout: 30_000 });
  return frame;
}

test.beforeAll(({ browserName }) => {
  requireStack();
  slug = `probe-${browserName.slice(0, 2)}-${run}`.slice(0, 40);
});

test("admin registers the demo connector with an HR-only tool", async ({ browser }) => {
  const admin = new Api(await signIn(browser, USERS.admin));
  await seedDemoConnector(admin);
  const tools = await admin.json<{ name: string; required_groups: string[]; data_class: string }[]>("GET", "/api/v1/connectors/demo/tools");
  expect(tools.find((t) => t.name === "get_document")).toMatchObject({ required_groups: ["hr"], data_class: "confidential" });
  await admin.page.context().close();
});

test("author creates an app from a template via the files API, checks it and requests review", async ({ browser }) => {
  const page = await signIn(browser, USERS.authorQ3);
  const author = new Api(page);
  // Start from the document-search template, exactly the files the console's
  // "new app" dialog uploads.
  app = await author.json<AppOut>("POST", "/api/v1/apps", {
    slug,
    name: "Records probe",
    team: "purchasing",
    files: templateFiles("document-search"),
    via: "ui",
  });
  // Builder edits through the draft files API (the editor's save path).
  const draft = await author.json<{ head_commit_id: string }>("GET", `/api/v1/apps/${app.id}/drafts/main`);
  let head = draft.head_commit_id;
  for (const name of ["papaia-studio.yaml", "index.html", "app.js"]) {
    const saved = await author.json<{ sha: string }>(
      "PUT",
      `/api/v1/apps/${app.id}/drafts/main/files?path=${encodeURIComponent(name)}`,
      { content: probeFile(name, { __SLUG__: slug, __TEAM__: "purchasing" }), base_commit_id: head, note: `e2e: ${name}` },
    );
    head = saved.sha;
  }
  // The builder page shows the edited files and the check results.
  await page.goto(`/build/${app.id}`);
  await expect(page.getByText("app.js", { exact: true }).first()).toBeVisible();
  await expect(page.getByText("papaia-studio.yaml", { exact: true }).first()).toBeVisible();

  // Checks and the capability diff, without writing anything.
  const preview = await author.json<{ tier: string; check_report: { blocked: boolean }; capability_diff: { subject: string }[]; approvers: string[] }>(
    "GET",
    `/api/v1/apps/${app.id}/drafts/main/publish-preview`,
  );
  expect(preview.check_report.blocked).toBe(false);
  expect(preview.tier).toBe("H");
  expect(preview.approvers).toContain("data_owner");
  expect(preview.capability_diff.map((d) => d.subject)).toContain("tool:demo/get_document:read");

  // Shared apps need an accountable person and a deputy.
  const me = await author.json<Me>("GET", "/api/v1/me");
  const deputyPage = await signIn(browser, USERS.authorQ2);
  const deputy = await new Api(deputyPage).json<Me>("GET", "/api/v1/me");
  await deputyPage.context().close();
  await author.json("PUT", `/api/v1/apps/${app.id}/owners`, { accountable: me.sub, deputy: deputy.sub });

  release = await author.json<ReleaseOut>("POST", `/api/v1/apps/${app.id}/releases`, { draft: "main" });
  expect(release.status).toBe("pending_review");
  expect(release.tier).toBe("H");

  await page.context().close();
});

test("the data owner approves in the review screen (a different person)", async ({ browser }) => {
  const page = await signIn(browser, USERS.dataOwner);
  const owner = new Api(page);
  const review = (await owner.json<{ items: (ReviewOut & { required_roles: string[] })[] }>("GET", "/api/v1/reviews")).items.find((r) => r.app_slug === slug);
  expect(review, "review in the data owner's queue").toBeDefined();
  expect(review?.required_roles).toContain("data_owner");

  // Separation of duties: the author, given the real review id, cannot approve
  // under any role the review needs.
  const authorPage = await signIn(browser, USERS.authorQ3);
  const author = new Api(authorPage);
  for (const role of review?.required_roles ?? []) {
    const refused = await author.request("POST", `/api/v1/reviews/${review?.id ?? ""}:approve`, { role, comment: "own release" });
    expect(refused.status(), await refused.text()).toBe(403);
  }
  const stillPending = (await author.json<{ items: ReleaseOut[] }>("GET", `/api/v1/apps/${app.id}/releases`)).items[0];
  expect(stillPending?.status).toBe("pending_review");
  expect(stillPending?.promoted_at ?? null).toBeNull();
  await authorPage.context().close();

  await page.goto(`/reviews/${review?.id ?? ""}`);
  await expect(page.getByRole("heading", { level: 1 })).toContainText("Records probe");
  await page.getByRole("button", { name: "Approve", exact: true }).first().click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Reason").fill("Purpose, data access and presentation checked for the e2e run.");
  await dialog.getByRole("button", { name: "Approve", exact: true }).click();
  await expect(page.getByText("Approval saved.")).toBeVisible();
  // promote_on_approval (the default): the approval makes the release live.
  await expect
    .poll(
      async () => {
        const latest = (await owner.json<{ items: ReleaseOut[] }>("GET", `/api/v1/apps/${app.id}/releases`)).items[0];
        return `${latest?.status ?? ""}/${latest?.promoted_at === null || latest?.promoted_at === undefined ? "pending" : "promoted"}`;
      },
      { timeout: 15_000 },
    )
    .toBe("approved/promoted");
  await page.context().close();
});

/** The checklist template as a team app of `team` (template manifests start private). */
function checklistManifest(appSlug: string, team: string): string {
  const text = readFileSync(join(REPO_ROOT, "templates", "checklist", "papaia-studio.yaml"), "utf8");
  return text
    .replace(/^ {2}slug: .*$/mu, `  slug: ${appSlug}`)
    .replace(/^ {2}team: .*$/mu, `  team: ${team}`)
    .replace(/^ {4}reach: private$/mu, `    reach: team\n    groups: [${team}]`);
}

/** Creates a checklist app shared with `team` and returns it. */
async function teamChecklist(api: Api, appSlug: string, team: string): Promise<AppOut> {
  const created = await api.json<AppOut>("POST", "/api/v1/apps", { slug: appSlug, name: "Team checklist", team, files: templateFiles("checklist"), via: "ui" });
  const draft = await api.json<{ head_commit_id: string }>("GET", `/api/v1/apps/${created.id}/drafts/main`);
  await api.json("PUT", `/api/v1/apps/${created.id}/drafts/main/files?path=papaia-studio.yaml`, {
    content: checklistManifest(appSlug, team),
    base_commit_id: draft.head_commit_id,
    note: "e2e: share with the team",
  });
  return created;
}

test("a person who holds the reviewer role cannot approve their own release", async ({ browser }) => {
  // data-owner is Q4 in purchasing: a team reviewer for any other author's app.
  const page = await signIn(browser, USERS.dataOwner);
  const self = new Api(page);
  const own = await teamChecklist(self, `own-${slug}`.slice(0, 40), "purchasing");
  const me = await self.json<Me>("GET", "/api/v1/me");
  const deputyPage = await signIn(browser, USERS.authorQ3);
  const deputy = await new Api(deputyPage).json<Me>("GET", "/api/v1/me");
  await deputyPage.context().close();
  await self.json("PUT", `/api/v1/apps/${own.id}/owners`, { accountable: me.sub, deputy: deputy.sub });
  const requested = await self.json<ReleaseOut>("POST", `/api/v1/apps/${own.id}/releases`, { draft: "main" });
  expect(requested.status).toBe("pending_review");

  const reviewerPage = await signIn(browser, USERS.reviewer);
  const queue = (await new Api(reviewerPage).json<{ items: (ReviewOut & { required_roles: string[] })[] }>("GET", "/api/v1/reviews")).items;
  await reviewerPage.context().close();
  const review = queue.find((r) => r.app_slug === own.slug);
  expect(review, "review in the team reviewer's queue").toBeDefined();
  expect(review?.required_roles).toContain("team_reviewer");

  const refused = await self.request("POST", `/api/v1/reviews/${review?.id ?? ""}:approve`, { role: "team_reviewer", comment: "own release" });
  expect(refused.status()).toBe(403);
  expect(((await refused.json()) as { reason_code?: string }).reason_code).toBe("separation_of_duties");
  const latest = (await self.json<{ items: ReleaseOut[] }>("GET", `/api/v1/apps/${own.id}/releases`)).items[0];
  expect(latest?.status).toBe("pending_review");
  await page.context().close();
});

test("a Q1 author cannot share an app with the team, whatever the client", async ({ browser }) => {
  const page = await signIn(browser, USERS.financeUser);
  const q1 = new Api(page);
  const shared = await teamChecklist(q1, `q1-${slug}`.slice(0, 40), "finance");
  const preview = await q1.json<{ outcome: string }>("GET", `/api/v1/apps/${shared.id}/drafts/main/publish-preview`);
  expect(preview.outcome).toBe("blocked");
  const refused = await q1.request("POST", `/api/v1/apps/${shared.id}/releases`, { draft: "main" });
  expect(refused.status()).toBe(403);
  expect(((await refused.json()) as { reason_code?: string }).reason_code).toBe("qualification_required");
  expect((await q1.json<{ items: ReleaseOut[] }>("GET", `/api/v1/apps/${shared.id}/releases`)).items).toEqual([]);
  await page.context().close();
});

test("HR user sees the HR file, a colleague outside HR does not (same release)", async ({ browser }) => {
  const hrPage = await signIn(browser, USERS.hrUser);
  const hr = await openInRunner(hrPage);
  await expect(hr.locator("#document")).toContainText("granted:");
  await expect(hr.locator("#search-count")).not.toHaveText("-");

  const otherPage = await signIn(browser, USERS.nonHrUser);
  const other = await openInRunner(otherPage);
  await expect(other.locator("#document")).toHaveText("denied: user_forbidden");
  // The launch descriptor tells the colleague up front that one source is
  // refused, without naming the resource they may not know about.
  const launch = await new Api(otherPage).json<Launch>("GET", `/api/v1/apps/${slug}/launch`);
  const refused = launch.data_access.filter((d) => !d.granted);
  expect(refused).toHaveLength(1);
  expect(refused[0]).toMatchObject({ kind: "tool", scope: null, label: null, reason_code: "user_forbidden" });
  expect(JSON.stringify(launch)).not.toContain("get_document");
  const hrLaunch = await new Api(hrPage).json<Launch>("GET", `/api/v1/apps/${slug}/launch`);
  expect(hrLaunch.data_access.find((d) => d.scope === "tool:demo/get_document:read")).toMatchObject({ granted: true });

  // The refusal is a gateway decision with a decision id, not a missing UI element.
  const target = { id: hrLaunch.app_id, slug, releaseId: hrLaunch.release_id };
  const denied = await new Api(otherPage).rpc(target, "data.call", { connector: "demo", tool: "get_document", args: { document_id: "DOC-0001" } });
  expect(denied.ok).toBe(false);
  expect(denied.error?.code).toBe("user_forbidden");
  expect(denied.error?.decision_id).toMatch(/^[0-9a-f]{32}$/u);
  await hrPage.context().close();
  await otherPage.context().close();
});

test("a note written after reading HR data is not readable by the colleague", async ({ browser }) => {
  const hrPage = await signIn(browser, USERS.hrUser);
  const hr = await openInRunner(hrPage);
  const secret = `HR note ${run}`;
  await hr.getByRole("textbox", { name: "Note" }).fill(secret);
  await hr.getByRole("button", { name: "Add note" }).click();
  await expect(hr.locator("#notes")).toContainText(secret);

  const otherPage = await signIn(browser, USERS.nonHrUser);
  const other = await openInRunner(otherPage);
  await expect(other.locator("#notes-count")).not.toHaveText("-");
  await expect(other.locator("#notes")).not.toContainText(secret);
  // Also not through a direct RPC, nor through a filter on the text.
  const launch = await new Api(otherPage).json<Launch>("GET", `/api/v1/apps/${slug}/launch`);
  const target = { id: launch.app_id, slug, releaseId: launch.release_id };
  const direct = await new Api(otherPage).rpc(target, "store.query", { table: "notes", where: { text: { eq: secret } } });
  expect(direct.ok).toBe(true);
  expect(JSON.stringify(direct.result)).not.toContain(secret);
  // A note the colleague writes is visible to HR (labels only ever rise).
  const visible = `Shared note ${run}`;
  await other.getByRole("textbox", { name: "Note" }).fill(visible);
  await other.getByRole("button", { name: "Add note" }).click();
  await expect(other.locator("#notes")).toContainText(visible);
  await hr.getByRole("button", { name: "Reload notes" }).click();
  await expect(hr.locator("#notes")).toContainText(visible);
  await hrPage.context().close();
  await otherPage.context().close();
});

test("a Q2 author builds a low-risk app in the console builder and runs the checks", async ({ browser }) => {
  const page = await signIn(browser, USERS.authorQ2);
  const author = new Api(page);
  const checklist = await author.json<AppOut>("POST", "/api/v1/apps", {
    slug: `list-${slug}`.slice(0, 40),
    name: "Team checklist",
    team: "purchasing",
    files: templateFiles("checklist"),
    via: "ui",
  });
  await page.goto(`/build/${checklist.id}`);
  await expect(page.getByText("papaia-studio.yaml", { exact: true }).first()).toBeVisible();
  const preview = await author.json<{ tier: string; check_report: { blocked: boolean } }>("GET", `/api/v1/apps/${checklist.id}/drafts/main/publish-preview`);
  expect(preview.check_report.blocked).toBe(false);
  // Q2 may not publish tier H; a private checklist stays below that.
  expect(["T", "G"]).toContain(preview.tier);
  await page.context().close();
});

test("a Q2 author publishes a private app without review", async ({ browser }) => {
  const page = await signIn(browser, USERS.authorQ2);
  const author = new Api(page);
  const privateSlug = `mine-${slug}`.slice(0, 40);
  const own = await author.json<AppOut>("POST", "/api/v1/apps", { slug: privateSlug, name: "My checklist", team: "purchasing", files: templateFiles("checklist"), via: "ui" });
  const draft = await author.json<{ head_commit_id: string }>("GET", `/api/v1/apps/${own.id}/drafts/main`);
  const manifest = readFileSync(join(REPO_ROOT, "templates", "checklist", "papaia-studio.yaml"), "utf8")
    .replace(/^ {2}slug: .*$/mu, `  slug: ${privateSlug}`)
    .replace(/^ {2}team: .*$/mu, "  team: purchasing");
  await author.json("PUT", `/api/v1/apps/${own.id}/drafts/main/files?path=papaia-studio.yaml`, { content: manifest, base_commit_id: draft.head_commit_id, note: "e2e: own slug" });
  const released = await author.json<ReleaseOut>("POST", `/api/v1/apps/${own.id}/releases`, { draft: "main" });
  expect(released.tier).toBe("G");
  expect(released.status).toBe("approved");
  expect(released.promoted_at).not.toBeNull();
  await page.context().close();
});

test("the kill switch stops the running app within two seconds", async ({ browser }) => {
  const hrPage = await signIn(browser, USERS.hrUser);
  const hr = await openInRunner(hrPage);
  const launch = await new Api(hrPage).json<Launch>("GET", `/api/v1/apps/${slug}/launch`);
  const target = { id: launch.app_id, slug, releaseId: launch.release_id };

  const killerPage = await signIn(browser, USERS.killswitch);
  const killer = new Api(killerPage);
  const started = Date.now();
  await killer.json("POST", "/api/v1/killswitches", { level: "app", target: app.id, reason: `e2e kill switch ${run}` });

  // The gateway refuses data calls ...
  await expect
    .poll(async () => (await new Api(hrPage).rpc(target, "store.query", { table: "notes" })).error?.code, { timeout: 2_000, intervals: [100] })
    .toBe("killed");
  // ... the app-host stops serving the bundle ...
  await expect
    .poll(
      async () => {
        const response = await hrPage.context().request.get(`${USERCONTENT_URL}${launch.bundle_path}`, {
          headers: { "Sec-Fetch-Dest": "iframe" },
          failOnStatusCode: false,
        });
        return response.status();
      },
      { timeout: 2_000, intervals: [100] },
    )
    .toBe(404);
  expect(Date.now() - started).toBeLessThan(2_500);
  // ... and the open app is replaced by the notice on its next call.
  await hr.getByRole("button", { name: "Reload notes" }).click();
  await expect(hrPage.getByRole("heading", { name: /is paused/u })).toBeVisible({ timeout: 5_000 });
  await hrPage.context().close();
  await killerPage.context().close();
});

test("the CLI signs in with the device flow against the running stack", async ({ browser, browserName, request }) => {
  test.skip(browserName !== "chromium", "the CLI is browser independent; one engine is enough");
  const page = await signIn(browser, USERS.authorQ2);
  const configDir = join(REPO_ROOT, "tests", "e2e", "test-results", `cli-${run}`);
  const cliEnv = {
    ...process.env,
    PAPAIA_STUDIO_CONFIG_DIR: configDir,
    // No keychain entry on the developer's machine: the file fallback (0600).
    PYTHON_KEYRING_BACKEND: "keyring.backends.fail.Keyring",
    SSL_CERT_FILE: process.env["PAPAIA_STUDIO_E2E_CA_FILE"] ?? "",
    NO_COLOR: "1",
    COLUMNS: "400",
    PAPAIA_STUDIO_LANG: "en",
  };
  const cli = (args: string[]): ReturnType<typeof spawn> =>
    spawn("uv", ["run", "--frozen", "--package", "papaia-studio-cli", "papaia-studio", ...args], { cwd: REPO_ROOT, env: cliEnv });

  const login = cli(["login", "--server", BASE_URL, "--no-open"]);
  let output = "";
  const link = await new Promise<string>((resolve, reject) => {
    const timer = setTimeout(() => {
      reject(new Error(`no device link in CLI output: ${output}`));
    }, 60_000);
    const onData = (chunk: Buffer): void => {
      output += chunk.toString();
      const match = /(https:\/\/\S+user_code=[A-Z0-9-]+)/u.exec(output);
      if (match?.[1] !== undefined) {
        clearTimeout(timer);
        resolve(match[1]);
      }
    };
    login.stdout?.on("data", onData);
    login.stderr?.on("data", onData);
  });
  const finished = new Promise<number>((resolve) => login.on("exit", (code) => { resolve(code ?? -1); }));

  await page.goto(link);
  await expect(page.getByRole("heading", { name: "Confirm sign-in" })).toBeVisible();
  // Deny is first in reading order; approve is never pre-focused.
  const buttons = page.getByRole("button");
  await expect(buttons.first()).toHaveText("Deny");
  await page.getByRole("button", { name: /allow/u }).click();
  await expect(page.getByRole("heading", { name: "Sign-in confirmed" })).toBeVisible();
  expect(await finished, output).toBe(0);

  const whoami = cli(["whoami", "--server", BASE_URL, "--json"]);
  let me = "";
  whoami.stdout?.on("data", (chunk: Buffer) => (me += chunk.toString()));
  expect(await new Promise<number>((resolve) => whoami.on("exit", (code) => { resolve(code ?? -1); }))).toBe(0);
  expect(me).toContain('"Q2"');

  // CLI tokens can never approve or publish, whatever the person's roles.
  const stored = JSON.parse(readFileSync(join(configDir, "credentials.json"), "utf8")) as Record<string, { access_token?: string }>;
  const token = Object.values(stored).find((t) => typeof t.access_token === "string")?.access_token ?? "";
  expect(token, "the CLI stored its token in the file fallback").not.toBe("");
  const bearer = { Authorization: `Bearer ${token}`, Accept: "application/json" };
  const fetchAs = async (method: string, path: string): Promise<number> =>
    (await request.fetch(`${BASE_URL}${path}`, { method, headers: bearer, data: method === "GET" ? undefined : {}, failOnStatusCode: false })).status();
  expect(await fetchAs("GET", "/api/v1/me")).toBe(200);
  expect(await fetchAs("POST", `/api/v1/apps/${app.id}/releases`)).toBe(403);
  expect(await fetchAs("POST", `/api/v1/apps/${app.id}/releases/${release.id}:promote`)).toBe(403);
  expect(await fetchAs("POST", "/api/v1/reviews/00000000-0000-0000-0000-000000000000:approve")).toBe(403);
  expect(await fetchAs("POST", "/api/v1/killswitches")).toBe(403);
  const logout = cli(["logout", "--server", BASE_URL, "--json"]);
  expect(await new Promise<number>((resolve) => logout.on("exit", (code) => { resolve(code ?? -1); }))).toBe(0);
  // Logging out revokes the token on the server, not only locally.
  expect(await fetchAs("GET", "/api/v1/me")).toBe(401);
  await page.context().close();
});

test("a denied device sign-in leaves the CLI without a token", async ({ browser, browserName }) => {
  test.skip(browserName !== "chromium", "the CLI is browser independent; one engine is enough");
  const page = await signIn(browser, USERS.authorQ2);
  const configDir = join(REPO_ROOT, "tests", "e2e", "test-results", `cli-deny-${run}`);
  const cliEnv = {
    ...process.env,
    PAPAIA_STUDIO_CONFIG_DIR: configDir,
    PYTHON_KEYRING_BACKEND: "keyring.backends.fail.Keyring",
    SSL_CERT_FILE: process.env["PAPAIA_STUDIO_E2E_CA_FILE"] ?? "",
    NO_COLOR: "1",
    COLUMNS: "400",
    PAPAIA_STUDIO_LANG: "en",
  };
  const login = spawn("uv", ["run", "--frozen", "--package", "papaia-studio-cli", "papaia-studio", "login", "--server", BASE_URL, "--no-open"], { cwd: REPO_ROOT, env: cliEnv });
  let output = "";
  const link = await new Promise<string>((resolve, reject) => {
    const timer = setTimeout(() => {
      reject(new Error(`no device link in CLI output: ${output}`));
    }, 60_000);
    const onData = (chunk: Buffer): void => {
      output += chunk.toString();
      const match = /(https:\/\/\S+user_code=[A-Z0-9-]+)/u.exec(output);
      if (match?.[1] !== undefined) {
        clearTimeout(timer);
        resolve(match[1]);
      }
    };
    login.stdout.on("data", onData);
    login.stderr.on("data", onData);
  });
  const finished = new Promise<number>((resolve) => login.on("exit", (code) => { resolve(code ?? -1); }));
  await page.goto(link);
  await page.getByRole("button", { name: "Deny" }).click();
  await expect(page.getByRole("heading", { name: "Sign-in denied" })).toBeVisible();
  expect(await finished, output).not.toBe(0);
  const readStored = (): string => {
    try {
      return readFileSync(join(configDir, "credentials.json"), "utf8");
    } catch {
      return "";
    }
  };
  expect(readStored()).not.toContain("access_token");
  await page.context().close();
});

/** Recomputes the hash chain of a trail export with the platform's own verifier, outside the stack. */
const VERIFY_EXPORT = `
import json, sys
from papaia_studio_core.trail import GENESIS_HASH, compute_event_hash
previous = None
count = 0
for raw in open(sys.argv[1], encoding="utf-8"):
    line = json.loads(raw)
    if previous is None:
        previous = line["prev_hash"]
        assert line["seq"] == 1 and previous == GENESIS_HASH, "export does not start at the genesis"
    assert line["prev_hash"] == previous, f"chain broken at {line['seq']}"
    assert compute_event_hash(previous, line["body"]) == line["hash"], f"hash mismatch at {line['seq']}"
    previous = line["hash"]
    count += 1
print(count)
`;

interface TrailLine {
  readonly seq: number;
  readonly body: { readonly type: string; readonly actor: string | null; readonly subject: Record<string, string>; readonly data: Record<string, unknown> };
}

test("the governance trail of the run verifies offline and names nobody", async ({ browser, browserName }) => {
  test.skip(browserName !== "chromium", "the trail is browser independent; one engine is enough");
  const page = await signIn(browser, USERS.admin);
  const admin = new Api(page);
  const response = await admin.request("GET", "/api/v1/trail/export");
  expect(response.status()).toBe(200);
  expect(response.headers()["content-type"]).toContain("application/x-ndjson");
  const text = await response.text();
  const dir = join(REPO_ROOT, "tests", "e2e", "test-results", `trail-${run}`);
  mkdirSync(dir, { recursive: true });
  const file = join(dir, "trail.ndjson");
  writeFileSync(file, text);
  const verified = spawnSync("uv", ["run", "--frozen", "--package", "papaia-studio-core", "python", "-I", "-c", VERIFY_EXPORT, file], { cwd: REPO_ROOT, encoding: "utf8" });
  expect(verified.status, verified.stderr).toBe(0);
  const lines = text.trim().split("\n").map((l) => JSON.parse(l) as TrailLine);
  expect(Number(verified.stdout.trim())).toBe(lines.length);

  // This run's release, approval and kill switch are in the chain ...
  const ofApp = lines.filter((l) => l.body.subject["app_id"] === app.id);
  const types = new Set(ofApp.map((l) => l.body.type));
  for (const expected of ["app.created", "release.requested", "review.created", "release.promoted"]) {
    expect(types.has(expected), `${expected} for ${app.id}`).toBe(true);
  }
  expect(lines.some((l) => l.body.type === "review.approved" && l.body.subject["release_id"] === release.id)).toBe(true);
  expect(lines.some((l) => l.body.type === "kill.triggered" && l.body.subject["target"] === app.id)).toBe(true);
  // ... and the person who approved is a pseudonym, not a subject or a user name.
  const ownerPage = await signIn(browser, USERS.dataOwner);
  const ownerSub = (await new Api(ownerPage).json<Me>("GET", "/api/v1/me")).sub;
  await ownerPage.context().close();
  const approval = lines.find((l) => l.body.type === "review.approved" && l.body.subject["release_id"] === release.id);
  expect(approval?.body.actor).toBeTruthy();
  expect(approval?.body.actor).not.toBe(ownerSub);
  // User names (role names such as "dpo" double as user names; skip those).
  for (const name of Object.values(USERS).filter((n) => n.includes("-"))) {
    expect(text).not.toContain(`"${name}"`);
  }
  expect(text).not.toContain(ownerSub);
  await page.context().close();
});
