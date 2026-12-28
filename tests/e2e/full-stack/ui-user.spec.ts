/**
 * Console fixes of the third review round, person-facing part, against the
 * running stack:
 *
 * - UI-03: after "Fix selected" the upload dialog still knows the app it
 *   created: a second fix and "Open in the editor" keep working, and the
 *   summary names the fix commit, not a second import.
 * - UI-04: closing the dialog after the upload created an app moves on to
 *   that app's editor; the new-app form warns about an app of the same name
 *   instead of letting the same export create a second app.
 * - UI-14: a data owner names a deputy by picking a person by name (no
 *   identity provider account id); the section is linked from the review queue.
 * - UI-15: "My data" names platform roles in words and leaves out the
 *   identity provider's technical roles.
 * - RT-11: a data source that hands the person to row-level security by
 *   `email` is flagged to the second administrator who confirms it.
 */
import { randomInt } from "node:crypto";
import { crc32, deflateRawSync } from "node:zlib";

import { expect, test } from "@playwright/test";

import { Api, IdpAdmin, requireStack, signIn, USERS } from "./stack.ts";

test.describe.configure({ timeout: 180_000 });

const run = `${Date.now().toString(36)}${randomInt(1296).toString(36)}`;

test.beforeAll(() => {
  requireStack();
});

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
    local.writeUInt16LE(0x0800, 6);
    local.writeUInt16LE(8, 8);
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

/** Two inline scripts: one automatic fix at a time leaves a second one to fix. */
const TWO_SCRIPTS = `<!doctype html>
<html lang="en">
<head><meta charset="utf-8"><title>Shift board</title></head>
<body>
<main><h1>Shift board</h1><p id="a">-</p><p id="b">-</p></main>
<script>document.getElementById("a").textContent = "early";</script>
<script>document.getElementById("b").textContent = "late";</script>
</body>
</html>
`;

test("UI-03, UI-04: fixes keep the created app, closing moves to its editor, the same name is flagged", async ({ browser, browserName }) => {
  const page = await signIn(browser, USERS.authorQ2);
  const api = new Api(page);
  const name = `Shift board ${browserName.slice(0, 2)} ${run}`;
  await page.goto("/apps/new");
  await page.getByLabel("Name", { exact: false }).first().fill(name);
  await page.getByLabel("Purpose", { exact: false }).first().fill("Show who works the early and the late shift");
  await page.getByRole("button", { name: "Start from files" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.locator('input[type="file"]:not([webkitdirectory])').setInputFiles({
    name: "export.zip",
    mimeType: "application/zip",
    buffer: zipArchive({ "shift-board/index.html": TWO_SCRIPTS }),
  });
  const imported = page.waitForResponse((r) => r.url().endsWith("/api/v1/apps:import") && r.request().method() === "POST");
  await dialog.getByRole("button", { name: "Upload and check" }).click();
  const response = await imported;
  expect(response.status(), await response.text()).toBe(201);
  const created = ((await response.json()) as { app: { id: string } }).app;
  await expect(dialog.getByText("Check finished:")).toBeVisible({ timeout: 30_000 });
  await expect(dialog.getByText(`The app “${name}” now exists as your private draft`)).toBeVisible();

  // First fix: one inline script.
  await dialog.getByRole("checkbox", { name: /Fix automatically/u }).first().check();
  await dialog.getByRole("button", { name: /^Fix selected \(1\)$/u }).click();
  await expect(dialog.getByText("Checked again:")).toBeVisible({ timeout: 30_000 });
  await expect(dialog.getByText(/^Fixes applied:/u)).toBeVisible();
  await expect(dialog.getByText(/^Imported:/u)).toHaveCount(0);
  await expect(dialog.getByRole("button", { name: "Open in the editor" })).toBeVisible();

  // Second fix still reaches the same draft (the first answer has no `app`).
  const remaining = dialog.getByRole("checkbox", { name: /Fix automatically/u });
  if ((await remaining.count()) > 0) {
    await remaining.first().check();
    const second = page.waitForResponse((r) => r.url().includes(`/api/v1/apps/${created.id}/drafts/`) && r.url().endsWith(":apply-fixes"));
    await dialog.getByRole("button", { name: /^Fix selected \(1\)$/u }).click();
    expect((await second).status()).toBeLessThan(300);
    await expect(dialog.getByRole("button", { name: "Open in the editor" })).toBeVisible();
  }

  // Closing moves on to the created app instead of leaving the filled form behind.
  await dialog.getByRole("button", { name: "Close" }).first().click();
  await expect(page).toHaveURL(new RegExp(`/build/${created.id}`, "u"));

  // Starting again with the same name warns and links the existing app.
  await page.goto("/apps/new");
  await page.getByLabel("Name", { exact: false }).first().fill(name);
  await expect(page.getByText(`You already have an app named “${name}”`)).toBeVisible();
  await expect(page.getByRole("link", { name: `Open “${name}”` })).toHaveAttribute("href", `/build/${created.id}`);
  // Asked by name: the plain list is one page, oldest first, and the author
  // accumulates apps across runs.
  const mine = await api.json<{ items: { name: string }[] }>("GET", `/api/v1/apps?view=mine&q=${encodeURIComponent(name)}`);
  expect(mine.items.filter((a) => a.name === name)).toHaveLength(1);
  await page.context().close();
});

test("UI-14: a deputy is picked by name from the review queue link", async ({ browser, browserName }) => {
  test.skip(browserName !== "chromium", "deputies are per person; one engine avoids overlapping periods");
  // In the development realm one person holds `data_owner`; a throwaway
  // second holder with a unique name is the deputy to pick. They sign in
  // once so the platform knows them.
  const idp = new IdpAdmin();
  const username = `deputy-${run}`.slice(0, 40);
  const last = `Deputy${run}`;
  const userId = await idp.createUser(username);
  try {
    await idp.setName(userId, "Dina", last);
    await idp.grantRealmRole(userId, "data_owner");
    const deputyPage = await signIn(browser, username);
    const deputySub = (await new Api(deputyPage).json<{ sub: string }>("GET", "/api/v1/me")).sub;
    await deputyPage.context().close();

    const page = await signIn(browser, USERS.dataOwner);
    const api = new Api(page);
    await page.goto("/reviews");
    await page.getByRole("link", { name: /Name a deputy/u }).click();
    await expect(page).toHaveURL(/\/qualification#deputies$/u);
    const section = page.locator("#deputies");
    await expect(section.getByRole("heading", { name: "Deputies" })).toBeVisible();
    // No raw account id, no "email address" hint.
    await expect(section.getByText(/Account ID|email address/u)).toHaveCount(0);
    const picker = section.getByRole("combobox", { name: /Deputy/u });
    await picker.fill(last);
    // The shell's route focus must not close the list or drop the text typed
    // right after the navigation (it once moved focus to the heading 60 ms
    // later, and this click waited for the whole test timeout).
    await page.getByRole("option", { name: new RegExp(`Dina ${last}`, "u") }).click({ timeout: 15_000 });
    const from = new Date(Date.now() + 30 * 86_400_000).toISOString().slice(0, 10);
    const until = new Date(Date.now() + 33 * 86_400_000).toISOString().slice(0, 10);
    await section.getByLabel("From").fill(from);
    await section.getByLabel("Until and including").fill(until);
    const added = page.waitForResponse((r) => r.url().endsWith("/api/v1/me/deputies") && r.request().method() === "POST");
    await section.getByRole("button", { name: "Record deputy" }).click();
    const response = await added;
    expect(response.status(), await response.text()).toBe(201);
    const deputy = (await response.json()) as { id: string; deputy: { sub: string } };
    expect(deputy.deputy.sub).toBe(deputySub);
    await expect(page.getByText("Deputy recorded.")).toBeVisible();
    await api.json("DELETE", `/api/v1/me/deputies/${deputy.id}`);
    // An id that names nobody gets its own answer.
    const unknown = await api.request("POST", "/api/v1/me/deputies", {
      deputy_sub: `nobody-${run}@example.org`,
      roles: ["data_owner"],
      valid_from: new Date(Date.now() + 86_400_000).toISOString(),
      valid_until: new Date(Date.now() + 2 * 86_400_000).toISOString(),
    });
    expect(unknown.status()).toBe(422);
    expect(((await unknown.json()) as { code: string }).code).toBe("deputy_unknown");
    await page.context().close();
  } finally {
    await idp.deleteUser(userId);
  }
});

test("UI-15: My data names platform roles in words, without identity-provider internals", async ({ browser }) => {
  for (const [locale, role, relation] of [
    ["en-US", "Data owner", "My data"],
    ["de-DE", "Datenverantwortung", "Meine Daten"],
  ] as const) {
    const page = await signIn(browser, USERS.dataOwner, { locale });
    await page.goto("/me/data");
    await expect(page.getByRole("heading", { level: 1, name: relation })).toBeVisible();
    const main = page.locator("main");
    await expect(main.getByText(role, { exact: true })).toBeVisible();
    await expect(main.getByText(/default-roles|offline_access|uma_authorization/u)).toHaveCount(0);
    await page.context().close();
  }
});

test("RT-11: a user-context source by email is flagged to the confirming administrator", async ({ browser, browserName }) => {
  test.skip(browserName !== "chromium", "creates a pending catalog change; one engine is enough");
  const adminPage = await signIn(browser, USERS.admin);
  const admin = new Api(adminPage);
  const name = `rls-${run}`;
  const created = await admin.json<{ pending_change_id?: string | null }>("PUT", `/api/v1/data-sources/${name}`, {
    name,
    kind: "postgres",
    dsn_ref: "env:PAPAIA_STUDIO_SECRET_E2E_RLS",
    identity: "user_context",
    user_context: { user_claim: "email" },
  });
  const changeId = created.pending_change_id;
  expect(typeof changeId).toBe("string");
  await adminPage.context().close();

  const page = await signIn(browser, USERS.admin2);
  const api = new Api(page);
  try {
    await page.goto("/admin/policies?tab=changes");
    const row = page.getByRole("row").filter({ hasText: `data-sources/${name}` });
    await row.getByRole("button", { name: "Approve" }).click();
    const dialog = page.getByRole("dialog");
    await expect(dialog.getByText("Row-level security by a changeable name")).toBeVisible();
    await expect(dialog.getByText(/by “email”/u)).toBeVisible();
    await dialog.getByRole("button", { name: "Cancel" }).click();
  } finally {
    await api.request("POST", `/api/v1/config-changes/${String(changeId)}:reject`, { reason: "e2e cleanup" });
    await page.context().close();
  }
});
