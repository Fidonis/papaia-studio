/**
 * Offline inserts through the shell (contract C2) against the running stack.
 *
 * The shift handover template lists its table under `spec.offline.tables`.
 * With the browser offline, a new handover is kept by the shell (encrypted on
 * the shell origin, never in the app frame), the shell shows how many entries
 * wait, and once the browser is online again the entry is sent and appears
 * in the app exactly once. (Requests of a page under the shell's service
 * worker are not all visible to Playwright, so the replay is checked by its
 * effect; the request body is covered by the console tests.) Runs in Chromium, Firefox and WebKit.
 */
import { readFileSync } from "node:fs";
import { join } from "node:path";

import { expect, type Page, test } from "@playwright/test";

import { Api, REPO_ROOT, requireStack, signIn, templateFiles, USERS } from "./stack.ts";

test.describe.configure({ timeout: 180_000 });

const run = `${Date.now().toString(36)}${Math.floor(Math.random() * 1296).toString(36)}`;

test.beforeAll(() => {
  requireStack();
});

async function seedHandover(api: Api, browserName: string): Promise<string> {
  const slug = `offline-${browserName}-${run}`.slice(0, 40);
  const app = await api.json<{ id: string }>("POST", "/api/v1/apps", { slug, name: `Handover ${browserName} ${run}`, team: "purchasing", files: templateFiles("shift-checklist"), via: "ui" });
  const draft = await api.json<{ head_commit_id: string }>("GET", `/api/v1/apps/${app.id}/drafts/main`);
  const manifest = readFileSync(join(REPO_ROOT, "templates", "shift-checklist", "papaia-studio.yaml"), "utf8")
    .replace(/^ {2}slug: .*$/mu, `  slug: ${slug}`)
    .replace(/^ {2}team: .*$/mu, "  team: purchasing");
  await api.json("PUT", `/api/v1/apps/${app.id}/drafts/main/files?path=papaia-studio.yaml`, { content: manifest, base_commit_id: draft.head_commit_id, note: "e2e: own slug" });
  const release = await api.json<{ status: string }>("POST", `/api/v1/apps/${app.id}/releases`, { draft: "main" });
  expect(release.status).toBe("approved");
  return slug;
}

async function handOver(page: Page, note: string): Promise<void> {
  const frame = page.frameLocator('iframe[name^="ty:"]');
  await frame.locator("#area").selectOption("line-2");
  await frame.locator("#shift-late").check();
  await frame.locator("#open").fill(note);
  await frame.getByRole("button", { name: /^(Hand over shift|Schicht übergeben)$/u }).click();
}

test("C2: an insert made offline is kept, shown and sent once the browser is online again", async ({ browser, browserName }) => {
  const page = await signIn(browser, USERS.authorQ3);
  const slug = await seedHandover(new Api(page), browserName);
  await page.goto(`/a/${slug}`);
  const frame = page.frameLocator('iframe[name^="ty:"]');
  await expect(frame.locator("body")).toHaveAttribute("data-ready", "true", { timeout: 30_000 });
  const note = `Conveyor belt squeaks ${run}`;

  await page.context().setOffline(true);
  await handOver(page, note);
  await expect(frame.locator("#status")).toHaveText(/saved on this device|auf diesem Gerät gespeichert/u);
  const badge = page.getByRole("button", { name: /1 (entry waiting to be sent|Eintrag wartet auf das Senden)/u });
  await expect(badge.first()).toBeVisible();
  // Nothing about the entry is kept by the app frame (opaque origin) or in
  // clear text by the shell.
  const stored = await page.evaluate(async () => {
    const open = indexedDB.open("papaia-studio-shell");
    const db = await new Promise<IDBDatabase>((resolve, reject) => {
      open.onsuccess = () => {
        resolve(open.result);
      };
      open.onerror = () => {
        reject(open.error ?? new Error("open failed"));
      };
    });
    const all = db.transaction("offline-queue").objectStore("offline-queue").getAll();
    return new Promise<string>((resolve) => {
      all.onsuccess = () => {
        resolve(JSON.stringify(all.result, (_key, value: unknown) => (value instanceof ArrayBuffer ? new TextDecoder().decode(value) : value)));
      };
    });
  });
  expect(stored).toContain('"table":"handovers"');
  expect(stored).not.toContain("Conveyor belt squeaks");

  await page.context().setOffline(false);
  await expect(page.getByRole("button", { name: /waiting to be sent|wartet auf das Senden|warten auf das Senden/u })).toHaveCount(0, { timeout: 45_000 });
  await expect(page.getByText(/Saved entries were sent\.|Gespeicherte Einträge wurden gesendet\./u)).toBeVisible();

  // The app sees the handover after a reload.
  await page.reload();
  await expect(frame.locator("body")).toHaveAttribute("data-ready", "true", { timeout: 30_000 });
  // Exactly once: the replay carried its entry id, and the shell removed the entry after sending.
  await expect(frame.getByText(note)).toHaveCount(1);
  await page.context().close();
});

test("C2: signing out drops what waits on the device", async ({ browser, browserName }) => {
  const page = await signIn(browser, USERS.authorQ3);
  const slug = await seedHandover(new Api(page), `${browserName}-so`);
  await page.goto(`/a/${slug}`);
  const frame = page.frameLocator('iframe[name^="ty:"]');
  await expect(frame.locator("body")).toHaveAttribute("data-ready", "true", { timeout: 30_000 });
  await page.context().setOffline(true);
  await handOver(page, `Signed out before sending ${run}`);
  await expect(page.getByRole("button", { name: /1 (entry waiting|Eintrag wartet)/u }).first()).toBeVisible();

  // Still offline: back to the catalog inside the single-page app, then sign out.
  await page.getByRole("link", { name: /Back to the catalog|Zurück zum Katalog/u }).click();
  await page.getByRole("button", { name: /User menu|Benutzermenü/u }).click();
  await page.getByRole("menuitem", { name: /Sign out|Abmelden/u }).click();
  // The queue is cleared before the sign-out request, which fails offline.
  await page.waitForTimeout(1000);
  await page.context().setOffline(false);
  // The shell's pending redirect to the signed-out page may still run; land on "/" afterwards.
  for (let attempt = 1; attempt <= 3; attempt += 1) {
    try {
      await page.goto("/");
      break;
    } catch (error) {
      if (attempt === 3) throw error;
      await page.waitForTimeout(1000);
    }
  }
  const left = await page.evaluate(async () => {
    const open = indexedDB.open("papaia-studio-shell");
    const db = await new Promise<IDBDatabase>((resolve, reject) => {
      open.onsuccess = () => {
        resolve(open.result);
      };
      open.onerror = () => {
        reject(open.error ?? new Error("open failed"));
      };
    });
    if (!db.objectStoreNames.contains("offline-queue")) return 0;
    const count = db.transaction("offline-queue").objectStore("offline-queue").count();
    return new Promise<number>((resolve) => {
      count.onsuccess = () => {
        resolve(count.result);
      };
    });
  });
  expect(left).toBe(0);
  await page.context().close();
});
