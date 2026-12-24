/**
 * Chat clients (ADR-0099) from the device sign-in to a function of the builder
 * MCP server: an own id with an own name, switched off for running connections
 * by one administrator, on again only by two, while other programs go on.
 */
import { type Browser, expect, request as playwrightRequest, test } from "@playwright/test";

import { Api, BASE_URL, requireStack, signIn, USERS } from "../full-stack/stack.ts";
import { asModule } from "./suite.ts";

test.describe.configure({ mode: "serial" });

/** One registration per stack: the id stays in the list, the name says what it is for. */
const CLIENT = "e2e-desk-assistant";
const NAME = "Desk assistant (test)";
const BUILTIN = "papaia-studio-builder";
/** The gateway learns of a change with the next look at the policy version. */
const FOLLOWS = { timeout: 30_000, intervals: [1_000] };
const DEVICE_GRANT = "urn:ietf:params:oauth:grant-type:device_code";
const PERSON = USERS.authorQ3;

interface Tokens {
  readonly access_token: string;
  readonly refresh_token: string;
  readonly ty_class_ceiling: string;
}
interface Applied {
  readonly status: string;
  readonly change_id?: string | null;
}

async function oauth(path: string, form: Record<string, string>): Promise<{ status: number; body: Record<string, unknown> }> {
  const client = await playwrightRequest.newContext({ ignoreHTTPSErrors: true });
  try {
    const response = await client.post(`${BASE_URL}/gw/v1/oauth/${path}`, { form, failOnStatusCode: false });
    return { status: response.status(), body: (await response.json()) as Record<string, unknown> };
  } finally {
    await client.dispose();
  }
}

/** Device sign-in of the program `clientId`, confirmed by the person in the browser. */
async function connect(browser: Browser, clientId: string, name: string | RegExp): Promise<Tokens> {
  const started = await oauth("device_authorization", { client_id: clientId, resource: `${BASE_URL}/builder/mcp` });
  expect(started.status, JSON.stringify(started.body)).toBe(200);
  const page = await signIn(browser, PERSON);
  await page.goto(String(started.body["verification_uri_complete"]));
  await expect(page.getByRole("heading", { name: "Confirm sign-in" })).toBeVisible();
  await expect(page.getByRole("main")).toContainText(name);
  await page.getByRole("button", { name: /allow/iu }).first().click();
  await expect(page.getByRole("heading", { name: "Sign-in confirmed" })).toBeVisible();
  await page.context().close();
  const issued = await oauth("token", { grant_type: DEVICE_GRANT, device_code: String(started.body["device_code"]), client_id: clientId });
  expect(issued.status, JSON.stringify(issued.body)).toBe(200);
  return issued.body as unknown as Tokens;
}

/** The answer of a building function: its text, and whether it refused. */
async function buildRules(token: string): Promise<{ refused: boolean; text: string }> {
  const answer = await asModule(token, "/builder/mcp", { method: "POST", data: { jsonrpc: "2.0", id: 1, method: "tools/call", params: { name: "get_build_rules", arguments: {} } } });
  expect(answer.status, JSON.stringify(answer.body)).toBe(200);
  const result = (answer.body as { result?: { isError?: boolean } }).result;
  return { refused: result?.isError === true, text: JSON.stringify(answer.body) };
}

async function register(browser: Browser, spec: { enabled: boolean; class_ceiling: "public" | "internal" }, id = CLIENT, name = NAME): Promise<Applied> {
  const page = await signIn(browser, USERS.admin);
  const answer = await new Api(page).json<Applied>("PUT", `/api/v1/config/builder-clients/${id}`, { spec: { name, ...spec } });
  await page.context().close();
  return answer;
}

/** The second administrator agrees to a change that opens something. */
async function agree(browser: Browser, change: Applied): Promise<void> {
  if (typeof change.change_id !== "string") return;
  const page = await signIn(browser, USERS.admin2);
  await new Api(page).json("POST", `/api/v1/config-changes/${change.change_id}:approve`);
  await page.context().close();
}

const starts = async (): Promise<number> => (await oauth("device_authorization", { client_id: CLIENT })).status;

test.beforeAll(async ({ browser }) => {
  requireStack();
  // A run that broke off may have left the registration on.
  await register(browser, { enabled: false, class_ceiling: "public" });
});

test.afterAll(async ({ browser }) => {
  await register(browser, { enabled: false, class_ceiling: "public" });
});

test("an id nobody registered is refused, and the names of the platform cannot be taken", async ({ browser }) => {
  const unknown = await oauth("device_authorization", { client_id: "e2e-nobody" });
  expect([unknown.status, unknown.body["error"]]).toEqual([401, "invalid_client"]);
  const page = await signIn(browser, USERS.admin);
  for (const id of ["papaia-studio-cli", "papaia-studio-builder-mcp", "papaia-work"]) {
    const refused = await new Api(page).request("PUT", `/api/v1/config/builder-clients/${id}`, { spec: { name: "Taken", class_ceiling: "internal", enabled: true } });
    expect(refused.status(), id).toBe(422);
    expect(await refused.text()).toContain("builder_client_reserved");
  }
  await page.context().close();
});

test("a registered program works under its own name until one administrator switches it off", async ({ browser }) => {
  const change = await register(browser, { enabled: true, class_ceiling: "internal" });
  expect(change.status).toBe("pending_confirmation");
  // Opening something waits for the second person.
  await agree(browser, change);
  const own = await connect(browser, CLIENT, NAME);
  const other = await connect(browser, BUILTIN, "papaia Studio");
  expect(own.ty_class_ceiling).toBe("internal");
  expect((await buildRules(own.access_token)).refused).toBe(false);

  // Switched off on the page of the console, by one person.
  const page = await signIn(browser, USERS.admin, { locale: "de-DE" });
  await page.goto("/admin/settings?tab=clients");
  const row = page.getByRole("row", { name: new RegExp(NAME.replace(/[()]/gu, "\\$&"), "u") });
  await expect(row).toContainText("Eingeschaltet");
  await row.getByRole("button", { name: /ausschalten$/u }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Ausschalten", exact: true }).click();
  await expect(row).toContainText("Ausgeschaltet");
  await page.context().close();

  await expect.poll(async () => (await buildRules(own.access_token)).refused, FOLLOWS).toBe(true);
  const { text } = await buildRules(own.access_token);
  expect(text).toMatch(/this program|diesem Programm/u);
  expect(text).not.toMatch(/your organisation|Ihrer Organisation/u);
  const renewed = await oauth("token", { grant_type: "refresh_token", refresh_token: own.refresh_token, client_id: CLIENT });
  expect([renewed.status, renewed.body["error"]]).toEqual([400, "access_denied"]);
  expect((await buildRules(other.access_token)).refused).toBe(false);

  // Switched on again by two, the connection goes on without a new sign-in.
  await agree(browser, await register(browser, { enabled: true, class_ceiling: "internal" }));
  await expect.poll(async () => (await buildRules(own.access_token)).refused, FOLLOWS).toBe(false);
});

test("a lower class applies at once to a running connection, a higher one waits", async ({ browser }) => {
  const own = await connect(browser, CLIENT, NAME);
  const refresh = async (token: string): Promise<Tokens> => {
    const renewed = await oauth("token", { grant_type: "refresh_token", refresh_token: token, client_id: CLIENT });
    expect(renewed.status, JSON.stringify(renewed.body)).toBe(200);
    return renewed.body as unknown as Tokens;
  };
  expect((await register(browser, { enabled: true, class_ceiling: "public" })).status).toBe("applied");
  let current: Tokens = own;
  await expect
    .poll(async () => {
      current = await refresh(current.refresh_token);
      return current.ty_class_ceiling;
    }, FOLLOWS)
    .toBe("public");
  const higher = await register(browser, { enabled: true, class_ceiling: "internal" });
  expect(higher.status).toBe("pending_confirmation");
  expect((await refresh(current.refresh_token)).ty_class_ceiling).toBe("public");
});

test("a program that is switched off gets no new sign-in through", async ({ browser }) => {
  expect((await register(browser, { enabled: false, class_ceiling: "public" })).status).toBe("applied");
  await expect
    .poll(async () => {
      if ((await starts()) !== 200) return "refused";
      const started = await oauth("device_authorization", { client_id: CLIENT });
      const page = await signIn(browser, PERSON);
      await page.goto(String(started.body["verification_uri_complete"]));
      const text = await page.locator("body").innerText();
      await page.context().close();
      return text.includes("switched off building apps from this program") ? "refused" : text;
    }, FOLLOWS)
    .toBe("refused");
});
