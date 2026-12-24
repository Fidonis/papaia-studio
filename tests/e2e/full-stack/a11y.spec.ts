/**
 * Accessibility of every console route against the running stack:
 * axe-core with the WCAG 2.0/2.1/2.2 A and AA rule sets, in light and dark
 * mode, signed in as a person who may open the route (administration pages
 * as a platform administrator, compliance pages as works council, DPO or
 * ISO). Serious and critical violations fail the test; the report lists
 * rule, impact and the first offending selectors so a failure is
 * actionable without re-running.
 *
 * The runner (`/a/<slug>`) is covered with a private checklist app this
 * spec publishes itself, so it does not depend on another spec having run
 * first; the app's own document is not part of the console and is checked
 * by the template suite.
 */
import AxeBuilder from "@axe-core/playwright";
import { randomInt } from "node:crypto";
import { readFileSync } from "node:fs";
import { join } from "node:path";

import { expect, test, type Browser, type BrowserContext, type Page } from "@playwright/test";

import { Api, BASE_URL, CONSOLE_ROUTES, REPO_ROOT, requireStack, signIn, templateFiles, type DevUser } from "./stack.ts";

/** Publishes a private checklist (tier G, no review) for `api`'s person and returns its slug. */
async function seedRunnerApp(api: Api, scheme: string): Promise<string> {
  const slug = `a11y-${scheme}-${Date.now().toString(36)}${randomInt(1296).toString(36)}`;
  const app = await api.json<{ id: string }>("POST", "/api/v1/apps", { slug, name: "Accessibility checklist", team: "hr", files: templateFiles("checklist"), via: "ui" });
  const draft = await api.json<{ head_commit_id: string }>("GET", `/api/v1/apps/${app.id}/drafts/main`);
  const manifest = readFileSync(join(REPO_ROOT, "templates", "checklist", "papaia-studio.yaml"), "utf8")
    .replace(/^ {2}slug: .*$/mu, `  slug: ${slug}`)
    .replace(/^ {2}team: .*$/mu, "  team: hr");
  await api.json("PUT", `/api/v1/apps/${app.id}/drafts/main/files?path=papaia-studio.yaml`, { content: manifest, base_commit_id: draft.head_commit_id, note: "a11y: own slug" });
  const release = await api.json<{ status: string }>("POST", `/api/v1/apps/${app.id}/releases`, { draft: "main" });
  expect(release.status).toBe("approved");
  return slug;
}

const TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"];

test.describe.configure({ timeout: 180_000 });

test.beforeAll(() => {
  requireStack();
});

/** Waits until the route rendered its main heading (or an error state) and settled. */
async function settle(page: Page): Promise<void> {
  await expect(page.getByRole("heading", { level: 1 }).first()).toBeVisible({ timeout: 20_000 });
  await page.waitForLoadState("networkidle");
  // Skeletons fade out; wait until no loading indicator is left.
  await expect(page.locator('[aria-busy="true"]')).toHaveCount(0, { timeout: 15_000 });
}

async function audit(page: Page, exclude?: string): Promise<string[]> {
  const builder = new AxeBuilder({ page }).withTags(TAGS);
  if (exclude !== undefined) {
    builder.exclude(exclude);
  }
  const results = await builder.analyze();
  return results.violations
    .filter((v) => v.impact === "serious" || v.impact === "critical")
    .map((v) => `${v.id} (${v.impact ?? "?"}): ${v.nodes.slice(0, 3).map((n) => n.target.join(" ")).join(" | ")}`);
}

/**
 * Attempts per audited document. Firefox's content process crashes now and
 * then while axe runs in the live console (a browser crash, not an
 * accessibility finding; it does not happen on a static copy of the same
 * markup, nor in Chromium or WebKit). A crashed document is audited again in a
 * fresh context; any other error, and a crash on every attempt, fails the test.
 */
const CRASH_ATTEMPTS = 6;

async function withCrashRetry<T>(open: () => Promise<{ context: BrowserContext; page: Page }>, run: (page: Page) => Promise<T>): Promise<T> {
  for (let attempt = 1; ; attempt += 1) {
    const { context, page } = await open();
    try {
      return await run(page);
    } catch (error) {
      if (attempt >= CRASH_ATTEMPTS || !String(error).includes("Page crashed")) {
        throw error;
      }
      test.info().annotations.push({ type: "browser-crash", description: `attempt ${attempt.toString()} crashed; retrying in a fresh context` });
    } finally {
      await context.close().catch(() => undefined);
    }
  }
}

async function freshPage(browser: Browser, scheme: "light" | "dark", storageState: Awaited<ReturnType<BrowserContext["storageState"]>>): Promise<{ context: BrowserContext; page: Page }> {
  const context = await browser.newContext({ baseURL: BASE_URL, ignoreHTTPSErrors: true, locale: "en-US", colorScheme: scheme, storageState });
  return { context, page: await context.newPage() };
}

const byUser = new Map<DevUser, { path: string; name: string }[]>();
for (const route of CONSOLE_ROUTES) {
  byUser.set(route.user, [...(byUser.get(route.user) ?? []), route]);
}

for (const scheme of ["light", "dark"] as const) {
  for (const [user, routes] of byUser) {
    test(`axe: ${routes.map((r) => r.name).join(", ")} (${scheme}, ${user})`, async ({ browser }) => {
      const signedIn = await signIn(browser, user, { colorScheme: scheme });
      const storageState = await signedIn.context().storageState();
      await signedIn.context().close();
      const problems: string[] = [];
      for (const route of routes) {
        // A fresh browser context per route with the same session: Firefox's
        // content process crashes more often when axe runs in several
        // documents of one context in a row.
        const violations = await withCrashRetry(
          () => freshPage(browser, scheme, storageState),
          async (page) => {
            await page.goto(route.path);
            await settle(page);
            return audit(page);
          },
        );
        for (const violation of violations) {
          problems.push(`${route.path}: ${violation}`);
        }
      }
      expect(problems, problems.join("\n")).toEqual([]);
    });
  }

  test(`axe: app runner and app details (${scheme})`, async ({ browser }) => {
    const signedIn = await signIn(browser, "q3-builder-special", { colorScheme: scheme });
    const slug = await seedRunnerApp(new Api(signedIn), scheme);
    const storageState = await signedIn.context().storageState();
    await signedIn.context().close();
    const problems = await withCrashRetry(
      () => freshPage(browser, scheme, storageState),
      async (page) => {
        await page.goto(`/a/${slug}`);
        await expect(page.frameLocator('iframe[name^="ty:"]').locator("body")).toBeVisible({ timeout: 30_000 });
        await page.waitForLoadState("networkidle");
        // The app document is not console markup (the template suite checks
        // the starter apps); axe must not be injected into the sandboxed frame.
        return audit(page, 'iframe[name^="ty:"]');
      },
    );
    expect(problems, problems.join("\n")).toEqual([]);
  });
}
