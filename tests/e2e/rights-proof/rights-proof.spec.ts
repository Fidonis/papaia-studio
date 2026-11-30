/**
 * Rights proof against the real papaia MCP servers (M2, ADR-0034).
 *
 * Runs only with PAPAIA_STUDIO_E2E_RIGHTS_PROOF=1 against the standalone stack
 * started with the rights-proof overlay (`make rights-proof-up`). It proves
 * that the *source* refuses what a person may not see, not only the gateway:
 *
 *  1. rp-alice reads RP-A (Paperless), the rp-handbook collection (Qdrant)
 *     and Finance/RP-A (wiki);
 *  2. rp-bob gets `downstream_denied` for each, while the gateway's own
 *     decision for those calls is `allow`;
 *  3. refresh endurance: 12 minutes of calls every 30 s with a 60 s
 *     access-token lifespan, zero failures;
 *  4. rp-alice removed from rp-finance: Qdrant and wiki refuse within 5 min;
 *  5. app kill switch: the next call is refused within 2 s.
 *
 * Step 6 of the contract (app context assertion logged by the servers) needs
 * server releases that verify the assertion and is skipped unless
 * PAPAIA_STUDIO_RP_CONTEXT=1. The wiki leg needs PAPAIA_STUDIO_RP_WIKI=1
 * (overlay profile rights-proof-wiki with a local build of the wiki server);
 * without it the leg is reported as skipped, never as passed.
 *
 * Each person publishes the same bundle as a private app: the proof is about
 * what the source returns for a person, which does not depend on who
 * published the app; reach and review flows are covered by the full-stack
 * suite.
 */

import { expect, test, type Browser, type Page } from "@playwright/test";

import { Api, BASE_URL, DEV_PASSWORD, IdpAdmin, USERS, confirmToolPins, skipGuidedTour, waitingTools, type ApiError } from "../full-stack/stack.ts";

const ENABLED = process.env["PAPAIA_STUDIO_E2E_RIGHTS_PROOF"] === "1";
const WIKI = process.env["PAPAIA_STUDIO_RP_WIKI"] === "1";
const CONTEXT = process.env["PAPAIA_STUDIO_RP_CONTEXT"] === "1";
const ENDURANCE_MINUTES = Number(process.env["PAPAIA_STUDIO_RP_ENDURANCE_MINUTES"] ?? "12");

test.skip(!ENABLED, "set PAPAIA_STUDIO_E2E_RIGHTS_PROOF=1 and start the rights-proof overlay");
test.describe.configure({ mode: "serial" });

interface App {
  id: string;
  slug: string;
  releaseId: string;
}

interface Session {
  page: Page;
  api: Api;
  app: App;
}

const TOOLS: Record<string, { name: string; data_class: string }[]> = {
  "rp-paperless": [
    { name: "search_documents", data_class: "internal" },
    { name: "get_document", data_class: "internal" },
  ],
  "rp-qdrant": [{ name: "get_collection_info", data_class: "internal" }],
  "rp-wiki": [{ name: "wiki_get_page", data_class: "internal" }],
};

async function signInAs(browser: Browser, username: string): Promise<Page> {
  const context = await browser.newContext({ baseURL: BASE_URL, ignoreHTTPSErrors: true, locale: "en-US" });
  await skipGuidedTour(context);
  const page = await context.newPage();
  await page.goto("/gw/v1/auth/login?return_to=/catalog");
  await page.locator("#username").fill(username);
  await page.locator("#password").fill(DEV_PASSWORD);
  await page.locator("#kc-login").click();
  await page.waitForURL(`${BASE_URL}/catalog`, { timeout: 30_000 });
  return page;
}

function manifest(slug: string): string {
  const connectors = Object.entries(TOOLS)
    .filter(([connector]) => WIKI || connector !== "rp-wiki")
    .map(([connector, tools]) => `    - {kind: tool, connector: ${connector}, tools: [${tools.map((t) => t.name).join(", ")}], access: read}`)
    .join("\n");
  return `apiVersion: papaia-studio/v1
kind: App
metadata:
  slug: ${slug}
  name: Rights proof
  team: finance
  purpose: Proof that the source system enforces the signed-in person's rights
spec:
  runtime: static
  entry: index.html
  visibility: {reach: private}
  permissions:
${connectors}
`;
}

async function publish(api: Api, owner: string): Promise<App> {
  const slug = `rp-${owner.replace(/[^a-z]/gu, "")}-${String(Date.now()).slice(-8)}`;
  const files = [
    { path: "papaia-studio.yaml", content_base64: Buffer.from(manifest(slug)).toString("base64") },
    {
      path: "index.html",
      content_base64: Buffer.from('<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Rights proof</title></head><body><main>rights proof</main></body></html>').toString("base64"),
    },
  ];
  const created = await api.json<{ id: string }>("POST", "/api/v1/apps", { slug, name: "Rights proof", team: "finance", files });
  await api.json("POST", `/api/v1/apps/${created.id}/releases`, { draft: "main" });
  const launch = await api.json<{ release_id: string }>("GET", `/api/v1/apps/${slug}/launch`);
  return { id: created.id, slug, releaseId: launch.release_id };
}

async function call(session: Session, connector: string, tool: string, args: Record<string, unknown>): Promise<{ ok: boolean; result?: unknown; error?: ApiError }> {
  return session.api.rpc(session.app, "data.call", { connector, tool, args });
}

/** Paperless id of a seeded document as its owner sees it. */
async function documentId(session: Session, title: string): Promise<number> {
  const answer = await call(session, "rp-paperless", "search_documents", { query: title });
  expect(answer.ok, JSON.stringify(answer.error)).toBe(true);
  const match = new RegExp(`"id":\\s*(\\d+)[^{}]*"title":\\s*"${title}"`, "u").exec(JSON.stringify(answer.result).replace(/\\"/gu, '"'));
  expect(match, `${title} visible to its owner`).not.toBeNull();
  return Number(match?.[1]);
}

/**
 * Pins what the servers actually serve (ADR-0023).
 *
 * The suite pins each tool with a placeholder schema; the gateway compares the
 * live definition with the pin on every call and refuses a mismatch as
 * `schema_drift`. A warm-up call per tool makes the gateway report the live
 * definition, and the administrator accepts it with `:pin`, as an operator
 * would after checking it. Releases published afterwards carry the accepted
 * pins. Without this step every call of the suite is refused before it
 * reaches a source system, which proves nothing about the source's rights.
 */
async function acceptLiveDefinitions(browser: Browser): Promise<void> {
  const page = await signInAs(browser, "rp-alice");
  const api = new Api(page);
  const warm: Session = { page, api, app: await publish(api, "rp-alice") };
  for (const [connector, tools] of Object.entries(TOOLS)) {
    if (!WIKI && connector === "rp-wiki") {
      continue;
    }
    for (const tool of tools) {
      await call(warm, connector, tool.name, {});
    }
    await expect
      .poll(async () => (await admin.json<{ drifted: string[] }>("GET", `/api/v1/connectors/${connector}/drift`)).drifted.length, { timeout: 15_000 })
      .toBe(tools.length);
    for (const tool of tools) {
      await admin.json("POST", `/api/v1/connectors/${connector}/tools/${tool.name}:pin`);
    }
  }
  await page.context().close();
}

let admin: Api;
let alice: Session;
let bob: Session;
let rpA = 0;

test.beforeAll(async ({ browser }) => {
  const adminPage = await signInAs(browser, USERS.admin);
  admin = new Api(adminPage);
  // Connectors come from the overlay's catalog seed; tools are pinned here.
  for (const [connector, tools] of Object.entries(TOOLS)) {
    if (!WIKI && connector === "rp-wiki") {
      continue;
    }
    const pins = tools.map((t) => ({ ...t, access: "read", input_schema: { type: "object" } }));
    const response = await admin.request("PUT", `/api/v1/connectors/${connector}/tools`, { tools: pins });
    expect(response.status(), `${connector}: is the rights-proof catalog seeded?`).toBe(200);
    const waiting = waitingTools(await response.json());
    if (waiting.length > 0) {
      // A new pin starts at the strictest class until a data owner confirms it (RT-04).
      const ownerPage = await signInAs(browser, USERS.dataOwner);
      await confirmToolPins(new Api(ownerPage), `/api/v1/connectors/${connector}/tools`, waiting);
      await ownerPage.context().close();
    }
  }
  await acceptLiveDefinitions(browser);
  for (const [name, assign] of [
    ["rp-alice", (s: Session): void => void (alice = s)],
    ["rp-bob", (s: Session): void => void (bob = s)],
  ] as const) {
    const page = await signInAs(browser, name);
    const api = new Api(page);
    assign({ page, api, app: await publish(api, name) });
  }
  rpA = await documentId(alice, "RP-A");
});

test("1. the owner reads her document, collection and page", async () => {
  expect((await call(alice, "rp-paperless", "get_document", { id: rpA })).ok).toBe(true);
  expect((await call(alice, "rp-qdrant", "get_collection_info", { collection: "rp-handbook" })).ok).toBe(true);
  if (WIKI) {
    expect((await call(alice, "rp-wiki", "wiki_get_page", { title: "Finance/RP-A" })).ok).toBe(true);
  }
});

test("2. the source refuses the other person; the gateway allowed the call", async () => {
  // Paperless hides documents a person may not see: the server answers
  // `not_found` under the person's own token, exactly as for a document that
  // does not exist (no existence oracle). The gateway cannot tell the two
  // apart and reports `unavailable`; what proves the right is that the owner
  // reads the same id (test 1) and the other person, through the same
  // allowed release, does not. Qdrant refuses with HTTP 403, which the
  // gateway reports as `downstream_denied` (ADR-0052).
  const refusals: { answer: Awaited<ReturnType<typeof call>>; codes: string[]; policy: string }[] = [
    { answer: await call(bob, "rp-paperless", "get_document", { id: rpA }), codes: ["downstream_denied", "unavailable"], policy: "hides" },
    { answer: await call(bob, "rp-qdrant", "get_collection_info", { collection: "rp-handbook" }), codes: ["downstream_denied"], policy: "refuses" },
  ];
  if (WIKI) {
    refusals.push({ answer: await call(bob, "rp-wiki", "wiki_get_page", { title: "Finance/RP-A" }), codes: ["downstream_denied"], policy: "refuses" });
  }
  for (const { answer, codes, policy } of refusals) {
    expect(answer.ok).toBe(false);
    expect(codes).toContain(answer.error?.code);
    const decisionId = answer.error?.decision_id ?? "";
    expect(decisionId).not.toBe("");
    const logged = await admin.request("GET", `/gw/v1/admin/decisions?decision_id=${decisionId}`);
    const text = await logged.text();
    expect(logged.status()).toBe(200);
    // Never a platform refusal: the call passed the gateway's policy.
    expect(text).not.toMatch(/"(scope_not_granted|class_ceiling|ifc_[a-z_]+|killed|schema_drift)"/u);
    expect(text).toMatch(/unavailable|downstream_denied/u);
    if (policy === "refuses") {
      expect(text).toContain("allow");
      expect(text).toContain("downstream_denied");
    }
  }
  if (!WIKI) {
    test.info().annotations.push({ type: "skipped", description: "wiki leg: PAPAIA_STUDIO_RP_WIKI is not 1" });
  }
});

test("3. sessions survive access-token expiry (refresh endurance)", async () => {
  test.setTimeout((ENDURANCE_MINUTES + 3) * 60_000);
  const rounds = Math.round((ENDURANCE_MINUTES * 60) / 30);
  let failures = 0;
  for (let round = 0; round < rounds; round += 1) {
    const answer = await call(alice, "rp-qdrant", "get_collection_info", { collection: "rp-handbook" });
    if (!answer.ok) {
      failures += 1;
    }
    await new Promise((resolve) => setTimeout(resolve, 30_000));
  }
  expect(failures, `${String(failures)} of ${String(rounds)} calls failed`).toBe(0);
});

test("4. removing the group takes effect at the source within five minutes", async () => {
  const idp = new IdpAdmin();
  // Admin credentials come from the same env file as the rest of the suite
  // (PAPAIA_STUDIO_E2E_ENV_FILE), never from a fixed deploy/compose/.env.
  const groupId = await idp.groupId("rp-finance");
  await idp.removeFromGroup("rp-alice", groupId);
  try {
    await expect
      .poll(async () => (await call(alice, "rp-qdrant", "get_collection_info", { collection: "rp-handbook" })).error?.code, {
        timeout: 5 * 60_000,
        intervals: [15_000],
      })
      .toBe("downstream_denied");
    if (WIKI) {
      await expect
        .poll(async () => (await call(alice, "rp-wiki", "wiki_get_page", { title: "Finance/RP-A" })).error?.code, { timeout: 5 * 60_000, intervals: [15_000] })
        .toBe("downstream_denied");
    }
  } finally {
    await idp.addToGroup("rp-alice", groupId);
  }
});

test("5. an app kill switch stops the next call within two seconds", async ({ browser }) => {
  const killerPage = await signInAs(browser, USERS.killswitch);
  await new Api(killerPage).json("POST", "/api/v1/killswitches", { level: "app", target: alice.app.id, reason: "rights proof" });
  await expect
    .poll(async () => (await call(alice, "rp-qdrant", "get_collection_info", { collection: "rp-handbook" })).error?.code, { timeout: 2_000, intervals: [100] })
    .toBe("killed");
  await killerPage.context().close();
});

test("6. the servers log the app context assertion", () => {
  test.skip(!CONTEXT, "needs MCP server releases that verify the assertion (PAPAIA_STUDIO_RP_CONTEXT=1)");
  // The servers' logs are outside the platform; the manual protocol
  // (docs/operations/rights-proof-acceptance.md, step 6) reads them.
  expect(CONTEXT).toBe(true);
});
