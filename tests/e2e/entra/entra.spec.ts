/**
 * Entra ID directly, against the mock Entra ID and Graph (S7).
 *
 * Runs only with PAPAIA_STUDIO_E2E_ENTRA=1 against the standalone stack with
 * the overlay docker-compose.entra-mock.yml (`make entra-mock-up`):
 *
 *  1. direct sign-in through the mock's login form (code flow with PKCE);
 *  2. the person is identified by `oid`, not by Entra's pairwise `sub`;
 *  3. groups come from the token for a normal user and from Graph
 *     (`getMemberObjects`, paged) for the overage user;
 *  4. an `entra_obo` connector reaches the identity probe with a token
 *     obtained on behalf of the person.
 *
 * What is untested: a real tenant (conditional access, consent, national
 * clouds, token encryption). docs/guides/entra-id.md says so as well.
 */
import { createHash } from "node:crypto";

import { expect, test, type Browser, type Page } from "@playwright/test";

import { Api, BASE_URL, DEV_PASSWORD, confirmToolPins, skipGuidedTour, waitingTools } from "../full-stack/stack.ts";

const ENABLED = process.env["PAPAIA_STUDIO_E2E_ENTRA"] === "1";
test.skip(!ENABLED, "set PAPAIA_STUDIO_E2E_ENTRA=1 and start the mock Entra overlay");
test.describe.configure({ mode: "serial" });

/** Same derivation as deploy/compose/mock-entra/mock_entra.py (uuid5, URL namespace). */
function uuid5(name: string): string {
  const namespace = Buffer.from("6ba7b8119dad11d180b400c04fd430c8", "hex");
  const hash = createHash("sha1").update(Buffer.concat([namespace, Buffer.from(name)])).digest();
  hash[6] = ((hash[6] ?? 0) & 0x0f) | 0x50;
  hash[8] = ((hash[8] ?? 0) & 0x3f) | 0x80;
  const hex = hash.subarray(0, 16).toString("hex");
  return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
}

const oid = (user: string): string => uuid5(`papaia-studio-mock-entra/user/${user}`);
const group = (name: string): string => uuid5(`papaia-studio-mock-entra/group/${name}`);

interface Me {
  sub: string;
  groups: string[];
  roles: string[];
}

async function signInAs(browser: Browser, username: string): Promise<Page> {
  const context = await browser.newContext({ baseURL: BASE_URL, ignoreHTTPSErrors: true, locale: "en-US" });
  await skipGuidedTour(context);
  const page = await context.newPage();
  await page.goto("/gw/v1/auth/login?return_to=/catalog");
  await expect(page.getByRole("heading", { name: /mock Entra ID/u })).toBeVisible();
  await page.locator("#username").fill(username);
  await page.locator("#password").fill(DEV_PASSWORD);
  await page.locator("#kc-login").click();
  await page.waitForURL(`${BASE_URL}/catalog`, { timeout: 30_000 });
  return page;
}

test("direct sign-in identifies the person by oid and takes groups from the token", async ({ browser }) => {
  const page = await signInAs(browser, "entra-user");
  const me = await new Api(page).json<Me>("GET", "/api/v1/me");
  expect(me.sub).toBe(oid("entra-user"));
  expect(me.groups).toEqual(expect.arrayContaining([group("purchasing"), group("papaia-studio-q2")]));
  await page.context().close();
});

test("group overage is resolved through Graph, across pages", async ({ browser }) => {
  const page = await signInAs(browser, "entra-overage");
  const me = await new Api(page).json<Me>("GET", "/api/v1/me");
  expect(me.sub).toBe(oid("entra-overage"));
  // 232 groups at 100 per page: the last ones are only on the third page.
  expect(me.groups).toEqual(expect.arrayContaining([group("finance"), group("bulk-229")]));
  expect(me.groups.length).toBeGreaterThan(200);
  await page.context().close();
});

test("an entra_obo connector reaches the identity probe on behalf of the person", async ({ browser }) => {
  const adminPage = await signInAs(browser, "entra-admin");
  const admin = new Api(adminPage);
  const pinned = await admin.request("PUT", "/api/v1/connectors/idp-obo/tools", {
    tools: [{ name: "team_records", access: "read", data_class: "internal", input_schema: { type: "object" } }],
  });
  expect(pinned.status(), "is the mock-entra catalog seed mounted?").toBe(200);
  await adminPage.context().close();
  const waiting = waitingTools(await pinned.json());
  if (waiting.length > 0) {
    // A new pin starts at the strictest class until a data owner confirms it (RT-04).
    const ownerPage = await signInAs(browser, "entra-owner");
    await confirmToolPins(new Api(ownerPage), "/api/v1/connectors/idp-obo/tools", waiting);
    await ownerPage.context().close();
  }

  const page = await signInAs(browser, "entra-user");
  const api = new Api(page);
  const slug = `entra-${String(Date.now()).slice(-8)}`;
  const manifest = `apiVersion: papaia-studio/v1
kind: App
metadata:
  slug: ${slug}
  name: Entra check
  team: purchasing
  purpose: Entra on-behalf-of check with synthetic data
spec:
  runtime: static
  entry: index.html
  visibility: {reach: private}
  permissions:
    - {kind: tool, connector: idp-obo, tools: [team_records], access: read}
`;
  const index = '<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Entra</title></head><body><main>entra</main></body></html>';
  const created = await api.json<{ id: string }>("POST", "/api/v1/apps", {
    slug,
    name: "Entra check",
    team: "purchasing",
    files: [
      { path: "papaia-studio.yaml", content_base64: Buffer.from(manifest).toString("base64") },
      { path: "index.html", content_base64: Buffer.from(index).toString("base64") },
    ],
  });
  await api.json("POST", `/api/v1/apps/${created.id}/releases`, { draft: "main" });
  const launch = await api.json<{ release_id: string }>("GET", `/api/v1/apps/${slug}/launch`);
  const answer = await api.rpc({ id: created.id, slug, releaseId: launch.release_id }, "data.call", { connector: "idp-obo", tool: "team_records", args: {} });
  expect(answer.ok, JSON.stringify(answer.error)).toBe(true);
  const seen = (answer.result as { seen?: { mode?: string; aud?: unknown; oid?: string } } | undefined)?.seen;
  expect(seen?.mode).toBe("token_exchange");
  expect(JSON.stringify(seen?.aud)).toContain("api://identity-probe");
  await page.context().close();
});
