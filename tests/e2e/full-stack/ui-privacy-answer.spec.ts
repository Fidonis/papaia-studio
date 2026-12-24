/**
 * Requests about the own data against the running stack (ADR-0100): the person
 * reads why a request was rejected and nobody else does, and an erasure by two
 * coordinators also removes the lists the platform keeps, for this person only.
 * The people are made for the run and removed at the end.
 */
import { randomInt } from "node:crypto";

import { expect, test } from "@playwright/test";

import { Api, IdpAdmin, publishTemplate, requireStack, signIn, USERS } from "./stack.ts";

test.describe.configure({ mode: "serial", timeout: 180_000 });

const run = `${Date.now().toString(36)}${randomInt(1296).toString(36)}`;
const REASON = `Der Eintrag ist richtig, siehe Beleg ${run}.`;
const idp = new IdpAdmin();
const made: string[] = [];

interface MyRequest {
  readonly id: string;
  readonly kind: string;
  readonly status: string;
  readonly answer: string | null;
}
interface SubjectRequest {
  readonly id: string;
  readonly status: string;
  readonly own_lists: readonly { readonly table: string; readonly entries: number }[];
  readonly matched_accounts: number | null;
}

/** A person of this run; the id at the identity provider is the platform's subject. */
async function person(name: string, groups: readonly string[]): Promise<string> {
  const id = await idp.createUser(name, groups);
  made.push(id);
  return id;
}

test.beforeAll(() => {
  requireStack();
});

test.afterAll(async () => {
  for (const id of made) await idp.deleteUser(id);
});

test("the person reads why a correction was rejected, and nobody else does", async ({ browser, browserName }) => {
  const name = `answer-${browserName}-${run}`;
  await person(name, ["purchasing", "papaia-studio-q2"]);
  const page = await signIn(browser, name, { locale: "de-DE" });
  await page.goto("/me/data");
  await page.getByRole("button", { name: "Berichtigung beantragen" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByRole("textbox", { name: /^Was ist falsch/u }).fill(`Falsches Datum ${run}`);
  await dialog.getByRole("button", { name: "Antrag senden" }).click();
  await expect(page.getByText("Antrag gesendet.")).toBeVisible();

  const coordinator = await signIn(browser, USERS.dpo, { locale: "de-DE" });
  await coordinator.goto("/compliance/privacy");
  const card = coordinator.getByRole("article").filter({ hasText: `Falsches Datum ${run}` });
  await card.getByRole("button", { name: "Mit Grund ablehnen" }).click();
  // Who writes knows who reads it.
  await expect(card.getByText(/liest sie diesen Text unter „Meine Daten“/u)).toBeVisible();
  await card.getByRole("textbox", { name: /^Grund der Ablehnung/u }).fill(REASON);
  await card.getByRole("button", { name: "Ablehnen", exact: true }).click();
  await expect(card.getByRole("button", { name: "Ablehnen", exact: true })).toHaveCount(0);

  await page.reload();
  await expect(page.locator(".request-answer")).toContainText(REASON);
  const [mine] = await new Api(page).json<MyRequest[]>("GET", "/api/v1/me/data/requests");
  expect(mine).toMatchObject({ kind: "rectification", status: "rectification_rejected", answer: REASON });
  // Neither the list of the coordinators nor the trail repeats the text.
  const office = new Api(coordinator);
  expect(JSON.stringify(await office.json("GET", "/api/v1/subjects/requests"))).not.toContain(REASON);
  expect(JSON.stringify(await office.json("GET", `/api/v1/subjects/requests/${mine?.id ?? ""}`))).not.toContain(REASON);
  await coordinator.context().close();
  await page.context().close();
});

test("an erasure removes the person's lists on the platform and nobody else's", async ({ browser, browserName }) => {
  const name = `erase-${browserName}-${run}`;
  const subject = await person(name, ["purchasing", "papaia-studio-q2"]);
  const second = `office-${browserName}-${run}`;
  await idp.grantRealmRole(await person(second, ["privacy-office"]), "privacy_coordinator");

  const favourites = async (api: Api): Promise<string[]> => (await api.json<{ favourites: { id: string }[] }>("GET", "/api/v1/me/apps")).favourites.map((app) => app.id);
  const page = await signIn(browser, name);
  const api = new Api(page);
  const app = await publishTemplate(api, "calculator", `erase-${browserName.slice(0, 2)}-${run}`);
  await api.json("PUT", `/api/v1/me/favourites/${app.id}`);
  expect(await favourites(api)).toEqual([app.id]);
  const other = await signIn(browser, USERS.authorQ3);
  const others = await favourites(new Api(other));

  const first = await signIn(browser, USERS.dpo);
  const office = new Api(first);
  // A name two people may share finds nobody, and that is no error.
  const vague = await office.json<SubjectRequest>("POST", "/api/v1/subjects/search", { reference: `e2e-name-${browserName}-${run}`, identifiers: ["Temporary Leaver"], kind: "access" });
  expect(vague).toMatchObject({ own_lists: [], matched_accounts: 0 });
  const request = await office.json<SubjectRequest>("POST", "/api/v1/subjects/search", { reference: `e2e-${browserName}-${run}`, identifiers: [subject], kind: "erasure" });
  expect(request.matched_accounts).toBe(1);
  expect(request.own_lists).toEqual([{ table: "personal_apps", entries: 1 }]);
  // Two people: the one who opened it cannot approve.
  expect((await office.request("POST", `/api/v1/subjects/requests/${request.id}:approve-erasure`)).status()).toBeGreaterThanOrEqual(400);
  expect(await favourites(api)).toEqual([app.id]);
  const approver = await signIn(browser, second);
  expect((await new Api(approver).json<SubjectRequest>("POST", `/api/v1/subjects/requests/${request.id}:approve-erasure`)).status).toBe("erased");

  expect(await favourites(api)).toEqual([]);
  expect(await favourites(new Api(other))).toEqual(others);
  for (const open of [page, other, first, approver]) await open.context().close();
});
