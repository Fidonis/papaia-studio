/**
 * Helpers of the full-stack suite: configuration, sign-in through the real
 * identity provider, and a small API client that uses the browser session.
 *
 * Everything goes through the public origin and the reverse proxy, exactly
 * like a person's browser: the API client below reuses the signed-in
 * context's cookies and sends the CSRF double-submit header the console
 * sends. No internal port, no service credential and no database access is
 * used, so a green run proves the deployed wiring, not a test shortcut.
 */
import { type ChildProcess, spawn } from "node:child_process";
import { createHash } from "node:crypto";
import { existsSync, mkdirSync, readdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join, relative } from "node:path";
import { fileURLToPath } from "node:url";

import { expect, request as playwrightRequest, test, type APIResponse, type Browser, type BrowserContext, type Page } from "@playwright/test";

const here = dirname(fileURLToPath(import.meta.url));
export const REPO_ROOT = join(here, "..", "..", "..");

/** Values of the Compose env file, read without evaluating it as shell code. */
function composeEnv(): Record<string, string> {
  const file = process.env["PAPAIA_STUDIO_E2E_ENV_FILE"] ?? join(REPO_ROOT, "deploy", "compose", ".env");
  try {
    const values: Record<string, string> = {};
    for (const line of readFileSync(file, "utf8").split("\n")) {
      const match = /^([A-Z][A-Z0-9_]*)=(.*)$/u.exec(line);
      if (match?.[1] !== undefined && match[2] !== undefined) {
        values[match[1]] = match[2];
      }
    }
    return values;
  } catch {
    return {};
  }
}

const env = composeEnv();

/** One value of the Compose env file (for example the development SCIM token). */
export function stackEnv(name: string): string | undefined {
  return process.env[name] ?? env[name];
}

/** Shell origin of the stack under test (`PAPAIA_STUDIO_E2E_BASE_URL`). */
export const BASE_URL = process.env["PAPAIA_STUDIO_E2E_BASE_URL"] ?? process.env["E2E_BASE_URL"] ?? env["PAPAIA_STUDIO_PUBLIC_URL"] ?? "";

/** User-content origin (app bundles). */
export const USERCONTENT_URL = process.env["PAPAIA_STUDIO_E2E_USERCONTENT_URL"] ?? env["PAPAIA_STUDIO_USERCONTENT_URL"] ?? "";

/**
 * Password of the synthetic development users (deploy/compose/keycloak).
 * Never a real account: the suite refuses to run without the dev realm.
 */
export const DEV_PASSWORD = process.env["PAPAIA_STUDIO_E2E_PASSWORD"] ?? env["PAPAIA_STUDIO_DEV_USER_PASSWORD"] ?? "";

/** Development users by the role they play in the suite (deploy/compose/README.md). */
export const USERS = {
  /** Q2 author: builds low-risk apps. */
  authorQ2: "q2-builder",
  /** Q3 author: may request releases of risk tier H. */
  authorQ3: "q3-builder",
  /** Team reviewer (Q4). */
  reviewer: "q4-reviewer",
  /** Data owner (Q4): approves tier-H releases. */
  dataOwner: "data-owner",
  /** Member of the `hr` group. */
  hrUser: "q3-builder-special",
  /** Not in `hr`. */
  nonHrUser: "q2-builder",
  /** Q1, member of `finance` only. */
  financeUser: "q1-builder",
  /** Q0, member of `sales` only. */
  salesUser: "q0-user",
  worksCouncil: "works-council",
  admin: "platform-admin-1",
  admin2: "platform-admin-2",
  killswitch: "killswitch-1",
  killswitch2: "killswitch-2",
  dpo: "dpo",
  iso: "iso",
} as const;

export type DevUser = (typeof USERS)[keyof typeof USERS];

/** Fails early with a clear message when the stack is not configured. */
export function requireStack(): void {
  if (BASE_URL === "" || DEV_PASSWORD === "") {
    throw new Error(
      "Full-stack suite: set PAPAIA_STUDIO_E2E_BASE_URL and PAPAIA_STUDIO_E2E_PASSWORD, or create deploy/compose/.env " +
        "and start the stack with the dev profile (make compose-up).",
    );
  }
}

/**
 * Keeps the console's guided tour from starting by itself in `context`. The
 * tour opens a modal overlay on a person's first visit of the catalog; the
 * suites are not about it and would find the page behind it inert. The flag
 * lives in browser storage, so contexts made from this context's
 * `storageState()` inherit it.
 */
export async function skipGuidedTour(context: BrowserContext): Promise<void> {
  await context.addInitScript(() => {
    try {
      window.localStorage.setItem("papaia-studio.tour.autostart", "off");
    } catch {
      // Storage unavailable: nothing to turn off.
    }
  });
}

/**
 * Signs in through the identity provider's login form and returns a page on
 * the console. Field names follow Keycloak's login theme.
 */
export async function signIn(browser: Browser, user: string, options: { colorScheme?: "light" | "dark"; locale?: string; viewport?: { width: number; height: number } } = {}): Promise<Page> {
  const context = await browser.newContext({
    baseURL: BASE_URL,
    ignoreHTTPSErrors: true,
    locale: options.locale ?? "en-US",
    colorScheme: options.colorScheme ?? "light",
    ...(options.viewport === undefined ? {} : { viewport: options.viewport }),
  });
  await skipGuidedTour(context);
  const page = await context.newPage();
  // Sign-ins of one synthetic user are spaced across workers and engines.
  // Keycloak's brute-force detection records a login attempt before it checks
  // the password; two attempts of the same user within its quick-login window
  // (one second) disable the account for a minute ("Invalid username or
  // password" with `user_temporarily_disabled` in the IdP log), although no
  // password was wrong. Real people do not sign in as one account from three
  // browsers in the same second; the suite does, so it waits its turn.
  for (let attempt = 1; ; attempt += 1) {
    await page.goto("/gw/v1/auth/login?return_to=/catalog");
    await page.locator("#username").fill(user);
    await page.locator("#password").fill(DEV_PASSWORD);
    try {
      await spacedSignIn(user, async () => {
        await page.locator("#kc-login").click();
        await page.waitForURL(`${BASE_URL}/catalog`, { timeout: attempt === 1 ? 15_000 : 30_000 });
      });
      return page;
    } catch (error) {
      // One retry: a person would simply sign in again.
      if (attempt >= 2) {
        throw error;
      }
    }
  }
}

/** Minimum time between two sign-ins of one user (Keycloak's quick-login check is 1 s). */
const QUICK_LOGIN_GAP_MS = 1_500;

/**
 * Runs `submit` (posting the IdP login form and waiting for the answer) while
 * no other worker signs in as `user`, and keeps the next sign-in of that user
 * at least QUICK_LOGIN_GAP_MS away (see signIn).
 */
export async function spacedSignIn(user: string, submit: () => Promise<void>): Promise<void> {
  const release = await acquireLock(`signin-${user}`, 5 * 60_000);
  const submitted = Date.now();
  try {
    await submit();
  } finally {
    const gap = QUICK_LOGIN_GAP_MS - (Date.now() - submitted);
    if (gap > 0) await new Promise((resolve) => setTimeout(resolve, gap));
    release();
  }
}

/** The CSRF double-submit token of a signed-in context. */
async function csrf(context: BrowserContext): Promise<string> {
  const cookie = (await context.cookies(BASE_URL)).find((c) => c.name === "__Host-ty_csrf");
  if (cookie === undefined) {
    throw new Error("no CSRF cookie: not signed in");
  }
  return cookie.value;
}

let idempotency = 0;

/** Problem or envelope error fields the tests look at. */
export interface ApiError {
  readonly code?: string;
  readonly reason_code?: string;
  readonly reason_codes?: readonly string[];
  readonly decision_id?: string;
}

/**
 * Calls the platform API with the session of `page` (cookies, CSRF header and
 * Origin as the console sends them).
 */
export class Api {
  constructor(readonly page: Page) {}

  async request(method: "GET" | "POST" | "PUT" | "PATCH" | "DELETE", path: string, body?: unknown): Promise<APIResponse> {
    const headers: Record<string, string> = {
      "X-Papaia-Studio-CSRF": await csrf(this.page.context()),
      Origin: BASE_URL,
      Accept: "application/json",
    };
    if (method !== "GET") {
      idempotency += 1;
      headers["Idempotency-Key"] = `e2e-${String(Date.now())}-${String(idempotency)}`;
    }
    return this.page.context().request.fetch(`${BASE_URL}${path}`, {
      method,
      headers,
      ...(body === undefined ? {} : { data: body }),
      failOnStatusCode: false,
    });
  }

  /** Like {@link request} but expects a 2xx answer and returns the JSON body. */
  async json<T>(method: "GET" | "POST" | "PUT" | "PATCH" | "DELETE", path: string, body?: unknown): Promise<T> {
    const response = await this.request(method, path, body);
    const text = await response.text();
    expect(response.status(), `${method} ${path}: ${text.slice(0, 500)}`).toBeLessThan(300);
    return (text === "" ? null : JSON.parse(text)) as T;
  }

  /** Frame tokens per release, one per "iframe" of this session (ADR-0030). */
  private readonly frames = new Map<string, string>();

  /** Starts a new frame for a release, as the runner does when it mounts an iframe. */
  async newFrame(app: { slug: string; releaseId: string }): Promise<string> {
    const created = await this.json<{ frame: string }>("POST", "/gw/v1/frames", { app_slug: app.slug, version: app.releaseId });
    this.frames.set(`${app.slug}@${app.releaseId}`, created.frame);
    return created.frame;
  }

  /** One SDK RPC as the console's bridge would send it for an app frame. */
  async rpc(app: { id: string; slug: string; releaseId: string }, method: string, params: Record<string, unknown>): Promise<{ ok: boolean; result?: unknown; error?: ApiError }> {
    const frame = this.frames.get(`${app.slug}@${app.releaseId}`) ?? (await this.newFrame(app));
    idempotency += 1;
    const response = await this.request("POST", "/gw/v1/rpc", {
      v: 1,
      id: `e2e${String(idempotency)}`,
      app_id: app.id,
      app_slug: app.slug,
      version: app.releaseId,
      method,
      params,
      frame,
    });
    return (await response.json()) as { ok: boolean; result?: unknown; error?: ApiError };
  }
}

/** Data classes of the demo tools as the suite's data owner classifies them. */
const TOOL_CLASSES: Record<string, string> = {
  search_customers: "internal",
  get_customer: "partner_contact",
  list_invoices: "internal",
  search_documents: "internal",
  // The "HR file": confidential and restricted to the `hr` group.
  get_document: "confidential",
  list_purchase_requests: "personal",
  create_purchase_request: "personal",
  employee_absence_stats: "employee",
  list_employee_absences: "employee",
};

interface WireTool {
  readonly name: string;
  readonly description: string | null;
  readonly inputSchema: Record<string, unknown>;
  readonly outputSchema: Record<string, unknown> | null;
}

/**
 * Registers the demo connector and pins its tools (idempotent). The pins come
 * from the committed fixture, which a demo-connector test keeps identical to
 * the published tool definitions.
 */
export async function seedDemoConnector(admin: Api): Promise<void> {
  await putCatalog(admin, "/api/v1/connectors/demo", {
    name: "demo",
    url: "http://demo-connector:8090/mcp",
    auth_mode: "gateway_sts",
    audience: "demo",
    processor_agreement: true,
    location: "local",
  });
  const tools = JSON.parse(readFileSync(join(here, "fixtures", "demo-tools.json"), "utf8")) as WireTool[];
  await putCatalog(admin, "/api/v1/connectors/demo/tools", {
    tools: tools.map((tool) => ({
      name: tool.name,
      data_class: TOOL_CLASSES[tool.name] ?? "special",
      access: tool.name.startsWith("create_") ? "write" : "read",
      description: tool.description,
      input_schema: tool.inputSchema,
      output_schema: tool.outputSchema,
      required_groups: tool.name === "get_document" ? ["hr"] : [],
    })),
  });
}

/** Files of a starter template as `{path, content_base64}` (fixtures and README left out). */
export function templateFiles(template: string): { path: string; content_base64: string }[] {
  const root = join(REPO_ROOT, "templates", template);
  // The SDK copy is generated and git-ignored; without it the uploaded app
  // cannot import the SDK and never becomes ready, which only shows up as a
  // runner timeout much later.
  if (!existsSync(join(root, "vendor", "papaia-studio-sdk", "index.js"))) {
    throw new Error(
      `templates/${template} has no vendored SDK. Run: npm run build -w @papaia-studio/sdk && npm run vendor -w @papaia-studio/templates`,
    );
  }
  const files: { path: string; content_base64: string }[] = [];
  const walk = (dir: string): void => {
    for (const entry of readdirSync(dir, { withFileTypes: true })) {
      const full = join(dir, entry.name);
      if (entry.isDirectory()) {
        if (entry.name !== "fixtures") {
          walk(full);
        }
      } else if (entry.name !== "README.md") {
        files.push({ path: relative(root, full).split("\\").join("/"), content_base64: readFileSync(full).toString("base64") });
      }
    }
  };
  walk(root);
  return files;
}

/** A published app of the suite: what {@link Api.rpc} needs to speak for its frame. */
export interface PublishedApp {
  readonly id: string;
  readonly slug: string;
  readonly releaseId: string;
}

/**
 * A block app template as a private app that is live without a review. With
 * `locale: "en"` the app is built from the template's English screens.
 */
export async function publishTemplate(api: Api, template: string, slug: string, options: { locale?: "de" | "en"; name?: string } = {}): Promise<PublishedApp> {
  let files = templateFiles(template);
  if (options.locale === "en") {
    const screens = readFileSync(join(REPO_ROOT, "templates", template, "app.screens.en.json"), "utf8");
    // The app's own texts follow the language of its page (boot.ts of the block runtime).
    const page = readFileSync(join(REPO_ROOT, "templates", template, "index.html"), "utf8").replace('<html lang="de">', '<html lang="en">');
    const english: Record<string, string> = { "index.html": page, "app.screens.json": screens, "app.screens.js": `export default ${screens.trimEnd()};\n` };
    files = files.map((file) => {
      const text = english[file.path];
      return text === undefined ? file : { ...file, content_base64: Buffer.from(text, "utf8").toString("base64") };
    });
  }
  const name = options.name ?? slug;
  const app = await api.json<{ id: string }>("POST", "/api/v1/apps", { slug, name, team: "purchasing", files, via: "ui" });
  const draft = await api.json<{ head_commit_id: string }>("GET", `/api/v1/apps/${app.id}/drafts/main`);
  const manifest = readFileSync(join(REPO_ROOT, "templates", template, "papaia-studio.yaml"), "utf8")
    .replace(/^ {2}slug: .*$/mu, `  slug: ${slug}`)
    .replace(/^ {2}name: .*$/mu, `  name: ${JSON.stringify(name)}`)
    .replace(/^ {2}team: .*$/mu, "  team: purchasing");
  await api.json("PUT", `/api/v1/apps/${app.id}/drafts/main/files?path=papaia-studio.yaml`, { content: manifest, base_commit_id: draft.head_commit_id, note: "e2e: own slug" });
  const release = await api.json<{ id: string; status: string }>("POST", `/api/v1/apps/${app.id}/releases`, { draft: "main" });
  expect(release.status).toBe("approved");
  return { id: app.id, slug, releaseId: release.id };
}

/** All rows a read tool of the demo connector returns to `app`, for comparing them with what the app shows. */
export async function demoRows(api: Api, app: PublishedApp, tool: string, args: Record<string, unknown>): Promise<Record<string, unknown>[]> {
  const answer = await api.rpc(app, "data.call", { connector: "demo", tool, args });
  expect(answer.ok, JSON.stringify(answer.error)).toBe(true);
  // The answer nests the rows; their list is the only one called `items`.
  const find = (value: unknown): Record<string, unknown>[] | undefined => {
    if (typeof value !== "object" || value === null) return undefined;
    const { items } = value as { items?: unknown };
    if (Array.isArray(items)) return items as Record<string, unknown>[];
    return Object.values(value).map(find).find((rows) => rows !== undefined);
  };
  const rows = find(answer.result);
  expect(rows, `rows of ${tool}`).toBeDefined();
  return rows ?? [];
}

/** One second of silence as WAV; the text for the stand-in follows in a chunk of its own. */
export function recordingOf(text: string): Buffer {
  const rate = 8_000;
  const format = Buffer.alloc(24);
  format.write("fmt ", 0, "latin1");
  format.writeUInt32LE(16, 4);
  format.writeUInt16LE(1, 8);
  format.writeUInt16LE(1, 10);
  format.writeUInt32LE(rate, 12);
  format.writeUInt32LE(rate, 16);
  format.writeUInt16LE(1, 20);
  format.writeUInt16LE(8, 22);
  const chunk = (id: string, body: Buffer): Buffer => {
    const head = Buffer.alloc(8);
    head.write(id, 0, "latin1");
    head.writeUInt32LE(body.length, 4);
    return Buffer.concat([head, body, Buffer.alloc(body.length % 2)]);
  };
  const body = Buffer.concat([Buffer.from("WAVE", "latin1"), format, chunk("data", Buffer.alloc(rate, 0x80)), chunk("note", Buffer.from(`speech-stub:${text}\0`, "utf8"))]);
  return chunk("RIFF", body);
}

/** Sends a recording as the shell does after its dialog. */
export async function sendRecording(page: Page, app: PublishedApp, frame: string, data: Buffer, options: { type?: string; csrf?: string } = {}): Promise<APIResponse> {
  const cookies = await page.context().cookies(BASE_URL);
  return page.context().request.post(`${BASE_URL}/gw/v1/speech`, {
    headers: {
      "Content-Type": options.type ?? "audio/wav",
      Origin: BASE_URL,
      "X-Papaia-Studio-CSRF": options.csrf ?? cookies.find((c) => c.name === "__Host-ty_csrf")?.value ?? "",
      "X-Papaia-Studio-App": app.slug,
      "X-Papaia-Studio-Version": app.releaseId,
      "X-Papaia-Studio-Frame": frame,
      "X-Papaia-Studio-Language": "de",
    },
    data,
    failOnStatusCode: false,
  });
}

/** A file of an app fixture (default: the records probe), with per-run placeholders replaced. */
export function probeFile(name: string, replacements: Record<string, string> = {}, fixture = "records-app"): string {
  let text = readFileSync(join(here, "fixtures", fixture, name), "utf8");
  for (const [key, value] of Object.entries(replacements)) {
    text = text.split(key).join(value);
  }
  return text;
}

/**
 * Console routes with the role that can open them (a11y and screenshots).
 * `/compliance/audit` and `/admin/users` are missing: both belong to the
 * platform's manager (S-25, PLT-77) and answer 404 on a stack without one.
 */
export const CONSOLE_ROUTES: readonly { path: string; user: DevUser; name: string }[] = [
  { path: "/catalog", user: USERS.hrUser, name: "catalog" },
  { path: "/apps", user: USERS.authorQ3, name: "my-apps" },
  { path: "/apps/new", user: USERS.authorQ3, name: "new-app" },
  { path: "/drafts", user: USERS.authorQ3, name: "drafts" },
  { path: "/build/new", user: USERS.authorQ3, name: "builder-home" },
  { path: "/reviews", user: USERS.dataOwner, name: "reviews" },
  { path: "/inventory", user: USERS.admin, name: "inventory" },
  { path: "/qualification", user: USERS.authorQ2, name: "qualification" },
  { path: "/compliance/works-council", user: USERS.worksCouncil, name: "works-council" },
  { path: "/compliance/privacy", user: USERS.dpo, name: "privacy" },
  { path: "/compliance/metrics", user: USERS.admin, name: "metrics" },
  { path: "/about/manager-visibility", user: USERS.nonHrUser, name: "manager-visibility" },
  { path: "/help/why", user: USERS.nonHrUser, name: "why-not" },
  { path: "/device", user: USERS.authorQ2, name: "device" },
  { path: "/admin", user: USERS.admin, name: "admin" },
  { path: "/admin/overview", user: USERS.admin, name: "admin-overview" },
  { path: "/admin/access", user: USERS.admin, name: "admin-access" },
  { path: "/admin/integrations/catalog", user: USERS.admin, name: "admin-catalog" },
  { path: "/admin/integrations", user: USERS.admin, name: "admin-connections" },
  { path: "/admin/data-paths", user: USERS.admin, name: "admin-data-flows" },
  { path: "/admin/emergency-stop", user: USERS.admin, name: "admin-kill-switches" },
  { path: "/admin/approvals", user: USERS.admin, name: "admin-approvals" },
  { path: "/admin/policies", user: USERS.admin, name: "admin-policies" },
  { path: "/admin/clearances", user: USERS.admin, name: "admin-clearances" },
  { path: "/admin/security-events", user: USERS.admin, name: "admin-security-events" },
  { path: "/admin/settings", user: USERS.admin, name: "admin-settings" },
  // Release 0.2 pages.
  { path: "/me/data", user: USERS.authorQ2, name: "my-data" },
  { path: "/admin/kiosk-devices", user: USERS.admin, name: "admin-kiosk-devices" },
];

// ---------------------------------------------------------------------------
// User stories (user-story-*.spec.ts): identity probe, IdP administration, CLI
// ---------------------------------------------------------------------------

/** Tool definitions of the identity probe (deploy/compose/identity-probe). */
export function probeTools(): WireTool[] {
  return JSON.parse(readFileSync(join(REPO_ROOT, "deploy", "compose", "identity-probe", "tools.json"), "utf8")) as WireTool[];
}

/** Issuer of the development IdP (`PAPAIA_STUDIO_OIDC_ISSUER`). */
export const IDP_ISSUER = process.env["PAPAIA_STUDIO_E2E_IDP_ISSUER"] ?? env["PAPAIA_STUDIO_OIDC_ISSUER"] ?? "";

/**
 * PUTs a catalog entry and settles four eyes (B-4EYES, ADR-0035).
 *
 * A new connector, data source or view, and a protection-relevant change,
 * answer with a `pending_change_id`; a second administrator approves it here.
 * New tool pins wait for a data owner, who confirms them here as well.
 * Engines seed in parallel, so a `409 pending_creation` (another worker's
 * creation still waits) is retried, and an approval that another worker
 * already decided (`409`) counts as done.
 */
export async function putCatalog(admin: Api, path: string, body: unknown): Promise<void> {
  for (let attempt = 0; ; attempt += 1) {
    const response = await admin.request("PUT", path, body);
    const text = await response.text();
    if (response.status() === 409 && text.includes("pending_creation") && attempt < 20) {
      await new Promise((resolve) => setTimeout(resolve, 500));
      continue;
    }
    expect(response.status(), `PUT ${path}: ${text.slice(0, 500)}`).toBeLessThan(300);
    const parsed = JSON.parse(text) as unknown;
    if (Array.isArray(parsed)) {
      // Tool pins: a new tool starts at the strictest protection and the
      // requested one waits for a data owner (RT-04, third review round).
      const waiting = waitingTools(parsed);
      if (waiting.length > 0) {
        await approveToolsAsDataOwner(admin, path, waiting);
      }
      return;
    }
    const pending = (parsed as { pending_change_id?: string | null }).pending_change_id;
    if (typeof pending === "string" && pending !== "") {
      await approveAsSecondAdmin(admin, pending);
    }
    return;
  }
}

async function approveToolsAsDataOwner(admin: Api, toolsPath: string, names: string[]): Promise<void> {
  const browser = admin.page.context().browser();
  if (browser === null) {
    throw new Error("four eyes: no browser to sign in the data owner");
  }
  const page = await signIn(browser, USERS.dataOwner);
  try {
    await confirmToolPins(new Api(page), toolsPath, names);
  } finally {
    await page.context().close();
  }
}

/**
 * Confirms the requested protection of newly pinned tools as a data owner
 * (RT-04, third review round): a new pin starts at the strictest class.
 */
export async function confirmToolPins(owner: Api, toolsPath: string, names: string[]): Promise<void> {
  for (const name of names) {
    const response = await owner.request("POST", `${toolsPath}/${encodeURIComponent(name)}:approve-change`);
    expect([200, 409], `approve tool ${name}: ${(await response.text()).slice(0, 300)}`).toContain(response.status());
  }
}

/** Names of pinned tools whose requested protection still waits for a data owner. */
export function waitingTools(pinned: unknown): string[] {
  if (!Array.isArray(pinned)) {
    return [];
  }
  return (pinned as { name: string; pending_change?: unknown }[])
    .filter((tool) => tool.pending_change !== null && tool.pending_change !== undefined)
    .map((tool) => tool.name);
}

async function approveAsSecondAdmin(admin: Api, changeId: string): Promise<void> {
  const browser = admin.page.context().browser();
  if (browser === null) {
    throw new Error("four eyes: no browser to sign in the second administrator");
  }
  const page = await signIn(browser, USERS.admin2);
  try {
    const response = await new Api(page).request("POST", `/api/v1/config-changes/${changeId}:approve`);
    expect([200, 409], `approve ${changeId}: ${(await response.text()).slice(0, 300)}`).toContain(response.status());
  } finally {
    await page.context().close();
  }
}

/**
 * Registers the identity probe three times (idempotent):
 *
 * - connector `idp-sts` (`gateway_sts`, audience `identity-probe-sts`),
 * - connector `idp-tx` (`token_exchange` against the development IdP: the
 *   gateway's client exchanges the person's token for one with audience
 *   `mcp-identity-probe`, RFC 8693),
 * - data source `idp-probe` (REST, service credential) with the views
 *   `idp-team-summary` and `invoice-kpis` (`service_view`).
 */
export async function seedIdentityProbe(admin: Api, viewOwner: string): Promise<void> {
  await new IdpAdmin().allowAudience("papaia-studio-gateway", "mcp-identity-probe");
  const tools = probeTools().map((tool) => ({
    name: tool.name,
    data_class: "internal",
    access: "read",
    description: tool.description,
    input_schema: tool.inputSchema,
    output_schema: tool.outputSchema,
    required_groups: [],
  }));
  await putCatalog(admin, "/api/v1/connectors/idp-sts", {
    name: "idp-sts",
    url: "http://identity-probe:8090/sts/mcp",
    auth_mode: "gateway_sts",
    audience: "identity-probe-sts",
    processor_agreement: true,
    location: "local",
  });
  await putCatalog(admin, "/api/v1/connectors/idp-sts/tools", { tools });
  await putCatalog(admin, "/api/v1/connectors/idp-tx", {
    name: "idp-tx",
    url: "http://identity-probe:8090/tx/mcp",
    auth_mode: "token_exchange",
    audience: "mcp-identity-probe",
    processor_agreement: true,
    location: "local",
    token_exchange: {
      kind: "rfc8693",
      token_endpoint: `${IDP_ISSUER}/protocol/openid-connect/token`,
      client_id: "papaia-studio-gateway",
      client_secret_ref: "env:PAPAIA_STUDIO_SECRET_TOKEN_EXCHANGE",
      audience: "mcp-identity-probe",
    },
  });
  await putCatalog(admin, "/api/v1/connectors/idp-tx/tools", { tools });
  await putCatalog(admin, "/api/v1/data-sources/idp-probe", {
    name: "idp-probe",
    kind: "rest",
    base_url: "http://identity-probe:8090",
    credential_ref: "env:PAPAIA_STUDIO_SECRET_DEV_PROBE",
  });
  await putCatalog(admin, "/api/v1/views/idp-team-summary", {
    name: "idp-team-summary",
    source: "idp-probe",
    query: "/views/team-summary",
    rows_path: "rows",
    columns: ["department", "records", "seen_service", "seen_user"],
    data_class: "internal",
    owner: viewOwner,
    purpose: "Record counts per department for the identity end-to-end test",
  });
  await putCatalog(admin, "/api/v1/views/invoice-kpis", {
    name: "invoice-kpis",
    source: "idp-probe",
    query: "/views/invoice-kpis",
    rows_path: "rows",
    columns: ["kpi", "current", "previous", "month", "revenue", "invoices", "currency", "as_of", "n"],
    k_column: "n",
    aggregating: true,
    k_min: 5,
    data_class: "internal",
    owner: viewOwner,
    purpose: "Aggregated invoice key figures for the kpi-dashboard template",
  });
}

/** Directory of a named cross-worker lock for this stack (one set per base URL). */
function lockDir(name: string): string {
  const stack = createHash("sha256").update(BASE_URL).digest("hex").slice(0, 16);
  return join(tmpdir(), `papaia-studio-e2e-${stack}-${name.replace(/[^a-z0-9-]/giu, "_")}`);
}

function lockHolderAlive(dir: string): boolean {
  let pid: number;
  try {
    pid = Number(readFileSync(join(dir, "pid"), "utf8"));
  } catch {
    // Created but not yet written: treat as held for now.
    return true;
  }
  if (!Number.isInteger(pid) || pid <= 0) return false;
  try {
    process.kill(pid, 0);
    return true;
  } catch {
    return false;
  }
}

/**
 * A named lock shared by all Playwright workers on this machine (a directory
 * created atomically). Call the returned function to release it. A lock left
 * by a crashed worker is taken over once that process is gone.
 */
export async function acquireLock(name: string, maxWaitMs: number): Promise<() => void> {
  const dir = lockDir(name);
  const deadline = Date.now() + maxWaitMs;
  for (;;) {
    try {
      mkdirSync(dir, { mode: 0o700 });
      writeFileSync(join(dir, "pid"), String(process.pid), { mode: 0o600, flag: "wx" });
      let released = false;
      return () => {
        if (!released) {
          released = true;
          rmSync(dir, { recursive: true, force: true });
        }
      };
    } catch (error) {
      if ((error as NodeJS.ErrnoException).code !== "EEXIST") throw error;
    }
    if (!lockHolderAlive(dir)) {
      rmSync(dir, { recursive: true, force: true });
      continue;
    }
    if (Date.now() > deadline) {
      throw new Error(`lock ${dir} still held after ${String(maxWaitMs / 1000)} s`);
    }
    await new Promise((resolve) => setTimeout(resolve, 200));
  }
}

/**
 * Cross-worker lock for tests that change or assert tenant-wide settings: the
 * size profile, the works council and preset proposals. These settings are one
 * per tenant, so two such blocks running at once in different workers (or
 * engines) see each other's changes; the files used to say "do not run in
 * parallel" without enforcing it. Hold the lock for the whole block.
 */
export async function acquireTenantLock(maxWaitMs = 20 * 60_000): Promise<() => void> {
  return acquireLock("tenant", maxWaitMs);
}

/** Extra time a test or hook may spend waiting for the tenant lock. */
export const TENANT_LOCK_WAIT_MS = 20 * 60_000;

/** Runs one test body under the tenant lock (see acquireTenantLock). */
export async function withTenantLock<T>(body: () => Promise<T>): Promise<T> {
  test.info().setTimeout(test.info().timeout + TENANT_LOCK_WAIT_MS);
  const release = await acquireTenantLock();
  try {
    return await body();
  } finally {
    release();
  }
}

/**
 * Deactivates the account Studio keeps of a person whose identity is gone, the
 * way a company's directory does (SCIM). Studio cannot see a deletion at the
 * identity provider; left active, the throwaway people of many runs count as
 * readers of a team and push its apps over the review threshold. Without a SCIM
 * token in the env file nothing happens.
 */
export async function deactivateAccount(sub: string): Promise<void> {
  const token = (stackEnv("PAPAIA_STUDIO_SCIM_TOKENS") ?? "").split(",")[0]?.split("=")[1] ?? "";
  if (token === "") return;
  const client = await playwrightRequest.newContext({
    ignoreHTTPSErrors: true,
    extraHTTPHeaders: { Authorization: `Bearer ${token}`, "Content-Type": "application/scim+json", Accept: "application/scim+json" },
  });
  try {
    const found = await client.get(`${BASE_URL}/scim/v2/Users?filter=${encodeURIComponent(`externalId eq "${sub}"`)}`);
    expect(found.status(), "SCIM search of the throwaway account").toBe(200);
    const id = ((await found.json()) as { Resources?: { id: string }[] }).Resources?.[0]?.id;
    if (id === undefined) {
      // Known from a sign-in only: the directory has not claimed the account yet. It does so by its id.
      const claimed = await client.post(`${BASE_URL}/scim/v2/Users`, {
        data: { schemas: ["urn:ietf:params:scim:schemas:core:2.0:User"], userName: `gone-${sub}`, externalId: sub, active: false },
      });
      expect(claimed.status(), "SCIM deactivation of the throwaway account").toBeLessThan(300);
      return;
    }
    const done = await client.patch(`${BASE_URL}/scim/v2/Users/${id}`, {
      data: { schemas: ["urn:ietf:params:scim:api:messages:2.0:PatchOp"], Operations: [{ op: "replace", path: "active", value: false }] },
    });
    expect(done.status(), "SCIM deactivation of the throwaway account").toBeLessThan(300);
  } finally {
    await client.dispose();
  }
}

/** Administration API of the development IdP (Keycloak), for group changes. */
export class IdpAdmin {
  private token = "";
  /** Epoch milliseconds after which the admin token is fetched again (admin-cli tokens are short-lived). */
  private tokenUntil = 0;
  private readonly base: string;
  private readonly realm: string;

  constructor() {
    const match = /^(https?:\/\/[^/]+)\/realms\/([^/]+)$/u.exec(IDP_ISSUER);
    if (match?.[1] === undefined || match[2] === undefined) {
      throw new Error(`cannot derive the IdP admin URL from issuer '${IDP_ISSUER}'`);
    }
    this.base = match[1];
    this.realm = match[2];
  }

  private async call(method: string, path: string, body?: unknown): Promise<Response> {
    if (this.token === "" || Date.now() >= this.tokenUntil) {
      const form = new URLSearchParams({
        grant_type: "password",
        client_id: "admin-cli",
        username: env["KEYCLOAK_ADMIN_USER"] ?? "admin",
        password: env["KEYCLOAK_ADMIN_PASSWORD"] ?? "",
      });
      const response = await fetch(`${this.base}/realms/master/protocol/openid-connect/token`, { method: "POST", body: form });
      expect(response.status, "IdP admin sign-in (KEYCLOAK_ADMIN_* in the env file)").toBe(200);
      const granted = (await response.json()) as { access_token: string; expires_in: number };
      this.token = granted.access_token;
      this.tokenUntil = Date.now() + (granted.expires_in - 10) * 1000;
    }
    const response = await fetch(`${this.base}/admin/realms/${this.realm}${path}`, {
      method,
      headers: { Authorization: `Bearer ${this.token}`, "Content-Type": "application/json" },
      ...(body === undefined ? {} : { body: JSON.stringify(body) }),
    });
    expect(response.status, `${method} ${path}`).toBeLessThan(300);
    return response;
  }

  async userId(username: string): Promise<string> {
    const users = (await (await this.call("GET", `/users?exact=true&username=${encodeURIComponent(username)}`)).json()) as { id: string }[];
    const id = users[0]?.id;
    if (id === undefined) {
      throw new Error(`no IdP user ${username}`);
    }
    return id;
  }

  /** Id of a top-level group by its exact name. */
  async groupId(name: string): Promise<string> {
    const groups = (await (await this.call("GET", `/groups?exact=true&search=${encodeURIComponent(name)}`)).json()) as { id: string; name: string }[];
    const id = groups.find((g) => g.name === name)?.id;
    if (id === undefined) {
      throw new Error(`no IdP group ${name}`);
    }
    return id;
  }

  /** Creates a top-level group and returns its id. */
  async createGroup(name: string): Promise<string> {
    const response = await this.call("POST", "/groups", { name });
    const location = response.headers.get("location") ?? "";
    return location.slice(location.lastIndexOf("/") + 1);
  }

  async deleteGroup(id: string): Promise<void> {
    await this.call("DELETE", `/groups/${id}`);
  }

  async addToGroup(username: string, groupId: string): Promise<void> {
    await this.call("PUT", `/users/${await this.userId(username)}/groups/${groupId}`);
  }

  async removeFromGroup(username: string, groupId: string): Promise<void> {
    await this.call("DELETE", `/users/${await this.userId(username)}/groups/${groupId}`);
  }

  /**
   * Creates a throwaway synthetic user with the development password and the
   * given groups, for tests that deactivate a person (SCIM leaver). Returns the
   * IdP user id, which is the platform's subject.
   */
  async createUser(username: string, groups: readonly string[] = []): Promise<string> {
    const response = await this.call("POST", "/users", {
      username,
      enabled: true,
      emailVerified: true,
      firstName: "Temporary",
      lastName: "Leaver",
      email: `${username}@example.test`,
      groups: groups.map((g) => `/${g}`),
      credentials: [{ type: "password", value: DEV_PASSWORD, temporary: false }],
    });
    const location = response.headers.get("location") ?? "";
    return location.slice(location.lastIndexOf("/") + 1);
  }

  async deleteUser(id: string): Promise<void> {
    await this.call("DELETE", `/users/${id}`);
    await deactivateAccount(id);
  }

  /** Sets the display name of a (throwaway) user, so a picker can find exactly this person. */
  async setName(userId: string, firstName: string, lastName: string): Promise<void> {
    await this.call("PUT", `/users/${userId}`, { firstName, lastName });
  }

  /**
   * Lets `clientId` ask for tokens with the audience `audience` (idempotent).
   * The gateway requests exactly one audience with `scope=aud-<audience>`, so
   * the realm needs an optional client scope of that name. The development
   * realm file cannot bring it: Keycloak creates its built-in scopes only for
   * an import that lists no client scopes at all.
   */
  async allowAudience(clientId: string, audience: string): Promise<void> {
    const name = `aud-${audience}`;
    const scopeId = async (): Promise<string | undefined> =>
      ((await (await this.call("GET", "/client-scopes")).json()) as { id: string; name: string }[]).find((scope) => scope.name === name)?.id;
    const release = await acquireLock(`scope-${name}`, 60_000);
    try {
      if ((await scopeId()) === undefined) {
        await this.call("POST", "/client-scopes", {
          name,
          protocol: "openid-connect",
          attributes: { "include.in.token.scope": "false", "display.on.consent.screen": "false" },
          protocolMappers: [
            {
              name: "audience",
              protocol: "openid-connect",
              protocolMapper: "oidc-audience-mapper",
              config: { "included.client.audience": audience, "id.token.claim": "false", "access.token.claim": "true" },
            },
          ],
        });
      }
      const client = async (id: string): Promise<{ id: string } | undefined> =>
        ((await (await this.call("GET", `/clients?clientId=${encodeURIComponent(id)}`)).json()) as { id: string }[])[0];
      // A realm imported by an older version does not know the resource server yet.
      if ((await client(audience)) === undefined) {
        await this.call("POST", "/clients", { clientId: audience, protocol: "openid-connect", bearerOnly: true, publicClient: false, standardFlowEnabled: false });
      }
      await this.call("PUT", `/clients/${(await client(clientId))?.id ?? ""}/optional-client-scopes/${(await scopeId()) ?? ""}`);
    } finally {
      release();
    }
  }

  /**
   * Creates the client of another module, or gives an existing one the secret
   * `secret`. It signs development users in by password and exchanges their
   * tokens; its tokens carry the person id and the roles, but no groups, like
   * those of the personal area and the workplace.
   */
  async putModuleClient(clientId: string, secret: string): Promise<void> {
    const mapper = (name: string, protocolMapper: string, config: Record<string, string>): unknown => ({
      name,
      protocol: "openid-connect",
      protocolMapper,
      config: { "claim.name": name, "jsonType.label": "String", "access.token.claim": "true", "id.token.claim": "false", ...config },
    });
    const client = {
      clientId,
      secret,
      protocol: "openid-connect",
      publicClient: false,
      bearerOnly: false,
      standardFlowEnabled: false,
      serviceAccountsEnabled: false,
      directAccessGrantsEnabled: true,
      attributes: { "standard.token.exchange.enabled": "true" },
      protocolMappers: [mapper("person_id", "oidc-usermodel-property-mapper", { "user.attribute": "id" }), mapper("roles", "oidc-usermodel-realm-role-mapper", { multivalued: "true" })],
    };
    const known = ((await (await this.call("GET", `/clients?clientId=${encodeURIComponent(clientId)}`)).json()) as { id: string }[])[0];
    if (known !== undefined) await this.call("DELETE", `/clients/${known.id}`);
    await this.call("POST", "/clients", client);
  }

  /** Gives a (throwaway) user a realm role of the development realm, for example `works_council`. */
  async grantRealmRole(userId: string, role: string): Promise<void> {
    const representation = (await (await this.call("GET", `/roles/${encodeURIComponent(role)}`)).json()) as { id: string; name: string };
    await this.call("POST", `/users/${userId}/role-mappings/realm`, [{ id: representation.id, name: representation.name }]);
  }
}

/** Result of one CLI run. */
export interface CliRun {
  readonly code: number;
  readonly stdout: string;
  readonly stderr: string;
}

/** The `papaia-studio` CLI with its own configuration directory and the proxy's CA. */
export class Cli {
  constructor(readonly configDir: string) {}

  private env(): NodeJS.ProcessEnv {
    return {
      ...process.env,
      PAPAIA_STUDIO_CONFIG_DIR: this.configDir,
      // No keychain entry on the developer's machine: the file fallback (0600).
      PYTHON_KEYRING_BACKEND: "keyring.backends.fail.Keyring",
      SSL_CERT_FILE: process.env["PAPAIA_STUDIO_E2E_CA_FILE"] ?? "",
      NO_COLOR: "1",
      COLUMNS: "400",
      PAPAIA_STUDIO_LANG: "en",
    };
  }

  spawn(args: string[]): ChildProcess {
    return spawn("uv", ["run", "--frozen", "--package", "papaia-studio-cli", "papaia-studio", ...args], { cwd: REPO_ROOT, env: this.env() });
  }

  async run(args: string[]): Promise<CliRun> {
    const child = this.spawn(args);
    let stdout = "";
    let stderr = "";
    child.stdout?.on("data", (chunk: Buffer) => (stdout += chunk.toString()));
    child.stderr?.on("data", (chunk: Buffer) => (stderr += chunk.toString()));
    const code = await new Promise<number>((resolve) => child.on("exit", (c) => { resolve(c ?? -1); }));
    return { code, stdout, stderr };
  }

  /** Device sign-in: the CLI prints a link, the signed-in `page` confirms it. */
  async login(page: Page): Promise<void> {
    if (process.env["PAPAIA_STUDIO_E2E_CA_FILE"] === undefined) {
      throw new Error("set PAPAIA_STUDIO_E2E_CA_FILE to the proxy's root certificate (tests/e2e/README.md)");
    }
    const child = this.spawn(["login", "--server", BASE_URL, "--no-open"]);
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
      child.stdout?.on("data", onData);
      child.stderr?.on("data", onData);
    });
    const finished = new Promise<number>((resolve) => child.on("exit", (code) => { resolve(code ?? -1); }));
    await page.goto(link);
    await expect(page.getByRole("heading", { name: "Confirm sign-in" })).toBeVisible();
    await page.getByRole("button", { name: /allow/u }).click();
    await expect(page.getByRole("heading", { name: "Sign-in confirmed" })).toBeVisible();
    expect(await finished, output).toBe(0);
  }
}

/** Every open review in the person's queue; a stack that has seen many runs has more than one page of them. */
export async function openReviews<T>(api: Api): Promise<T[]> {
  const items: T[] = [];
  let token: string | null = null;
  do {
    const page: { items: T[]; next_page_token: string | null } = await api.json("GET", `/api/v1/reviews?limit=200${token === null ? "" : `&page_token=${encodeURIComponent(token)}`}`);
    items.push(...page.items);
    token = page.next_page_token;
  } while (token !== null);
  return items;
}

/** Approves the open review of `slug` in the review screen, as `reviewer`, and waits for promotion. */
export async function approveInConsole(browser: Browser, reviewer: DevUser, slug: string, appId: string): Promise<void> {
  const page = await signIn(browser, reviewer);
  const api = new Api(page);
  const review = (await openReviews<{ id: string; app_slug: string }>(api)).find((r) => r.app_slug === slug);
  expect(review, `review of ${slug} in the queue of ${reviewer}`).toBeDefined();
  await page.goto(`/reviews/${review?.id ?? ""}`);
  await page.getByRole("button", { name: "Approve", exact: true }).first().click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Reason").fill("Purpose, data access and audience checked for the e2e run.");
  await dialog.getByRole("button", { name: "Approve", exact: true }).click();
  await expect(page.getByText("Approval saved.")).toBeVisible();
  await expect
    .poll(
      async () => {
        const latest = (await api.json<{ items: { status: string; promoted_at: string | null }[] }>("GET", `/api/v1/apps/${appId}/releases`)).items[0];
        return `${latest?.status ?? ""}/${latest?.promoted_at === null || latest?.promoted_at === undefined ? "pending" : "promoted"}`;
      },
      { timeout: 15_000 },
    )
    .toBe("approved/promoted");
  await page.context().close();
}
