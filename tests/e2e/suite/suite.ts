/**
 * Helpers of the suite tests: the clients of the other modules at the
 * development identity provider, a person's exchanged token as such a module
 * presents it, the platform catalog of the stack, and apps with a Flow target.
 */
import { createHash, randomBytes } from "node:crypto";
import { readFileSync, renameSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

import { type Browser, expect, request as playwrightRequest } from "@playwright/test";

import { Api, BASE_URL, DEV_PASSWORD, type DevUser, IDP_ISSUER, IdpAdmin, openReviews, type PublishedApp, REPO_ROOT, signIn, templateFiles, USERS } from "../full-stack/stack.ts";

const here = dirname(fileURLToPath(import.meta.url));

/** The one who decides the approval step (`SUITE_APPROVER_ID` of the overlay). */
export const APPROVER = USERS.reviewer;
/** Builds the order app; a release for the team needs level Q3. */
const AUTHOR = USERS.authorQ3;
/** A colleague of the team, who starts an order. */
export const STARTER = USERS.authorQ2;
/** What the stand-in writes into every answer for Flow's own people. */
export const FOREIGN_TEXT = "FLOW-INTERNAL-TEXT";
export const STEP_APP = "suite-approval";

export const run = `${Date.now().toString(36)}${Math.floor(Math.random() * 1296).toString(36)}`;

// ---------------------------------------------------------------------------
// Other modules at the identity provider
// ---------------------------------------------------------------------------

const secrets = new Map<string, string>();

/** Lets the gateway exchange for Flow, as a confirmed pairing does in the papaia stack. */
export async function pairWithFlow(): Promise<void> {
  await new IdpAdmin().allowAudience("papaia-studio-gateway", "flow");
}

/** The client of another module that may exchange for `audience`; its secret lives in this process only. */
async function moduleClient(clientId: string, audience: string): Promise<string> {
  const idp = new IdpAdmin();
  let secret = secrets.get(clientId);
  if (secret === undefined) {
    secret = randomBytes(24).toString("hex");
    await idp.putModuleClient(clientId, secret);
    secrets.set(clientId, secret);
  }
  await idp.allowAudience(clientId, audience);
  return secret;
}

async function tokenOf(form: Record<string, string>): Promise<string> {
  const response = await fetch(`${IDP_ISSUER}/protocol/openid-connect/token`, { method: "POST", body: new URLSearchParams(form) });
  const body = (await response.json()) as { access_token?: string; error?: string };
  expect(response.status, `token endpoint: ${body.error ?? ""}`).toBe(200);
  return body.access_token ?? "";
}

/** The person's token as the module `clientId` presents it: exchanged for exactly `audience` (RFC 8693). */
export async function moduleToken(clientId: string, user: DevUser, audience: string): Promise<string> {
  const secret = await moduleClient(clientId, audience);
  const client = { client_id: clientId, client_secret: secret };
  const own = await tokenOf({ ...client, grant_type: "password", scope: "openid", username: user, password: DEV_PASSWORD });
  return tokenOf({
    ...client,
    grant_type: "urn:ietf:params:oauth:grant-type:token-exchange",
    subject_token: own,
    subject_token_type: "urn:ietf:params:oauth:token-type:access_token",
    requested_token_type: "urn:ietf:params:oauth:token-type:access_token",
    audience,
    scope: `aud-${audience}`,
  });
}

export interface Answer {
  readonly status: number;
  readonly body: unknown;
}

/** One call of another module: a bearer token, no cookie. */
export async function asModule(token: string, path: string, init: { method?: "GET" | "POST"; data?: unknown } = {}): Promise<Answer> {
  const client = await playwrightRequest.newContext({ ignoreHTTPSErrors: true });
  try {
    const response = await client.fetch(`${BASE_URL}${path}`, {
      method: init.method ?? "GET",
      headers: { Authorization: `Bearer ${token}`, Accept: "application/json, text/event-stream" },
      ...(init.data === undefined ? {} : { data: init.data }),
      failOnStatusCode: false,
    });
    const text = await response.text();
    let body: unknown = text;
    try {
      body = JSON.parse(text);
    } catch {
      // A refusal without a document.
    }
    return { status: response.status(), body };
  } finally {
    await client.dispose();
  }
}

export interface Task {
  /** `<source>:<kind>:<n>`, for a step of Flow `flow:task:<n>`. */
  readonly id: string;
  readonly source: string;
  readonly title: { readonly de: string };
}

/** The person's list "My tasks" in the console. The suite asks faster than a person, so it waits when told to. */
export async function consoleTasks(api: Api): Promise<readonly Task[]> {
  for (let attempt = 1; ; attempt += 1) {
    const response = await api.request("GET", "/gw/v1/me/tasks");
    if (response.status() !== 429 || attempt === 20) {
      expect(response.status(), await response.text()).toBe(200);
      return ((await response.json()) as { tasks: readonly Task[] }).tasks;
    }
    await new Promise((resolve) => setTimeout(resolve, 1_500));
  }
}

// ---------------------------------------------------------------------------
// The platform catalog of the stack
// ---------------------------------------------------------------------------

const CATALOG = join(REPO_ROOT, "deploy", "compose", "suite-double", "run", "services.json");

/** Canonical JSON of the catalog contract (RFC 8785): sorted keys, no spaces. Enough for this file, which holds no fractions. */
function canonical(value: unknown): string {
  if (Array.isArray(value)) return `[${value.map(canonical).join(",")}]`;
  if (typeof value !== "object" || value === null) return JSON.stringify(value);
  const entries = Object.entries(value).sort(([a], [b]) => (a < b ? -1 : 1));
  return `{${entries.map(([key, member]) => `${JSON.stringify(key)}:${canonical(member)}`).join(",")}}`;
}

/** Rewrites the state of a module's entries, as the core does when a module stops or starts. */
export function setModuleState(provider: string, state: "running" | "stopped"): void {
  const catalog = JSON.parse(readFileSync(CATALOG, "utf8")) as { services: { provider: string; state: string; content_hash?: string }[] };
  for (const entry of catalog.services) {
    if (entry.provider !== provider) continue;
    entry.state = state;
    delete entry.content_hash;
    // A reader refuses the whole file when a hash does not match its entry.
    entry.content_hash = `sha256:${createHash("sha256").update(canonical(entry), "utf8").digest("hex")}`;
  }
  // Replaced by a rename, like the core: a reader never sees half a file.
  writeFileSync(`${CATALOG}.new`, `${JSON.stringify(catalog, null, 2)}\n`);
  renameSync(`${CATALOG}.new`, CATALOG);
}

// ---------------------------------------------------------------------------
// Targets and apps
// ---------------------------------------------------------------------------

/** Enables a workflow for apps: proposed without address, approved by a second administrator (ADR-0092). */
export async function enableWorkflow(browser: Browser, workflow: string): Promise<void> {
  const first = await signIn(browser, USERS.admin);
  const spec = { channel: "flow", target: workflow, workflow, mode: "start", max_class: "internal", audience_groups: ["purchasing"] };
  const proposed = await new Api(first).request("PUT", `/api/v1/config/egress-targets/${workflow}`, { spec });
  expect(proposed.status(), await proposed.text()).toBeLessThan(300);
  const change = ((await proposed.json()) as { change_id?: string | null }).change_id;
  await first.context().close();
  // Unchanged since an earlier run: nothing to approve.
  if (typeof change !== "string") return;
  const second = await signIn(browser, USERS.admin2);
  const approved = await new Api(second).request("POST", `/api/v1/config-changes/${change}:approve`);
  expect([200, 409], await approved.text()).toContain(approved.status());
  await second.context().close();
}

const encoded = (text: string): string => Buffer.from(text, "utf8").toString("base64");

/** The SDK as the templates vendor it. */
function sdkFiles(): { path: string; content_base64: string }[] {
  return templateFiles("block-app").filter((file) => file.path.startsWith("vendor/papaia-studio-sdk/"));
}

/** The app that serves the approval step. Its short name stands in the workflow, so there is one per stack. */
export async function stepApp(browser: Browser): Promise<string> {
  const page = await signIn(browser, APPROVER);
  const api = new Api(page);
  try {
    const known = await api.request("GET", `/api/v1/apps/${STEP_APP}/launch`);
    if (known.status() === 200) return ((await known.json()) as { app_id: string }).app_id;
    const own = ["papaia-studio.yaml", "index.html", "app.js"].map((path) => ({ path, content_base64: encoded(readFileSync(join(here, "fixtures", "step-app", path), "utf8")) }));
    const app = await api.json<{ id: string }>("POST", "/api/v1/apps", { slug: STEP_APP, name: "Bestellungen entscheiden", team: "purchasing", files: [...own, ...sdkFiles()], via: "ui" });
    const release = await api.json<{ status: string }>("POST", `/api/v1/apps/${app.id}/releases`, { draft: "main" });
    expect(release.status).toBe("approved");
    return app.id;
  } finally {
    await page.context().close();
  }
}

/** Screens of an order form with the person's own orders below it, as the builder writes them. */
export const ORDER_SCREENS = {
  version: 1,
  screens: [
    {
      id: "main",
      title: "Bestellung",
      blocks: [
        {
          id: "order",
          type: "workflow",
          target: "suite-order",
          title: "Bestellung freigeben lassen",
          label: "Bestellung senden",
          fields: [
            { name: "item", label: "Gegenstand", type: "text", required: true },
            { name: "kind", label: "Art", type: "choice", required: true, options: ["Kauf", "Miete"] },
            { name: "amount", label: "Betrag in Euro", type: "number", required: true },
            { name: "needed_by", label: "Benötigt bis", type: "date" },
          ],
        },
        { id: "mine", type: "requests", target: "suite-order" },
      ],
    },
  ],
};

/** Who decides which review role in the development realm. */
const REVIEWERS: Readonly<Record<string, DevUser>> = { team_reviewer: USERS.reviewer, data_owner: USERS.dataOwner, iso: USERS.iso, dpo: USERS.dpo };

/** Approves every role the open review of `slug` asks for: an exit to another module needs more than one. */
async function approveRelease(browser: Browser, slug: string): Promise<void> {
  let asked = 0;
  for (const role of Object.keys(REVIEWERS)) {
    const page = await signIn(browser, REVIEWERS[role] ?? USERS.reviewer);
    const api = new Api(page);
    const queue = await openReviews<{ id: string; app_slug: string; required_roles: string[] }>(api);
    const review = queue.find((item) => item.app_slug === slug);
    if (review?.required_roles.includes(role) === true) {
      await api.json("POST", `/api/v1/reviews/${review.id}:approve`, { role, comment: "Target, class and purpose checked for the suite tests." });
      asked += 1;
    }
    await page.context().close();
  }
  expect(asked, `approvals of ${slug}`).toBeGreaterThan(0);
}

/** A block app from {@link ORDER_SCREENS}, shared with the team and released after a review. */
export function orderApp(browser: Browser): Promise<PublishedApp> {
  return blockApp(browser, `suite-order-${run}`.slice(0, 40), "Bestellungen", ORDER_SCREENS, `  permissions:
    - {kind: egress, channel: flow, targets: [suite-order]}
`);
}

/** A block app shared with the team purchasing and `groups`, released after a review; `spec` is the rest of the manifest. */
export async function blockApp(browser: Browser, slug: string, name: string, document: object, spec: string, groups: readonly string[] = [], deputy: DevUser = USERS.authorQ2): Promise<PublishedApp> {
  const page = await signIn(browser, AUTHOR);
  const api = new Api(page);
  const screens = JSON.stringify(document, null, 2);
  const manifest = `apiVersion: papaia-studio/v1
kind: App
metadata:
  slug: ${slug}
  name: ${name}
  description: Sends orders for approval and shows them with their state.
  team: purchasing
  purpose: Send orders for approval
  criticality: low
  report_relevant: false
  retention_days: 365
  labels: [blocks]
spec:
  runtime: static
  entry: index.html
  sdk: "^0.2"
  visibility:
    reach: team
    groups: [${["purchasing", ...groups].join(", ")}]
${spec}`;
  const own: Record<string, string> = { "papaia-studio.yaml": manifest, "app.screens.json": screens, "app.screens.js": `export default ${screens};\n` };
  const files = [...templateFiles("block-app").filter((file) => own[file.path] === undefined), ...Object.entries(own).map(([path, text]) => ({ path, content_base64: encoded(text) }))];
  const app = await api.json<{ id: string }>("POST", "/api/v1/apps", { slug, name, team: "purchasing", files, via: "ui" });
  const me = await api.json<{ sub: string }>("GET", "/api/v1/me");
  await api.json("PUT", `/api/v1/apps/${app.id}/owners`, { accountable: me.sub, deputy: await new IdpAdmin().userId(deputy) });
  const release = await api.json<{ id: string; status: string }>("POST", `/api/v1/apps/${app.id}/releases`, { draft: "main" });
  if (release.status !== "approved") await approveRelease(browser, slug);
  await expect.poll(async () => (await api.request("GET", `/api/v1/apps/${slug}/launch`)).status(), { timeout: 30_000 }).toBe(200);
  await page.context().close();
  return { id: app.id, slug, releaseId: release.id };
}
