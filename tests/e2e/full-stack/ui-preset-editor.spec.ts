/**
 * Preset editor (contract §6 C6) against the running stack.
 *
 * A platform administrator opens Administration → Policies → "New preset
 * from …", lowers `k_min` below its floor (the server's validation names the
 * floor and Propose stays disabled), then makes a weakening but valid change,
 * previews it against the active preset (the change is marked "Weakens
 * protection" in words) and proposes it. The proposal shows up as pending
 * for a second person; the test rejects it as the second administrator so
 * the tenant's state is unchanged. axe (WCAG 2.2 AA) runs on the open
 * editor in light and dark.
 */
import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";

import { Api, requireStack, signIn, USERS, withTenantLock } from "./stack.ts";

test.describe.configure({ timeout: 180_000 });

test.beforeAll(() => {
  requireStack();
});

const TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"];

async function openEditor(page: Page): Promise<void> {
  await page.goto("/admin/policies?tab=presets");
  await expect(page.getByRole("heading", { name: "New preset from …" })).toBeVisible({ timeout: 20_000 });
  await page.getByRole("button", { name: "Open in the editor" }).click();
  await expect(page.getByRole("heading", { name: "Preset editor" })).toBeVisible();
  await expect(page.getByText("The preset passes every check, including the floors.")).toBeVisible({ timeout: 15_000 });
}

async function serious(page: Page): Promise<string[]> {
  const results = await new AxeBuilder({ page }).withTags(TAGS).analyze();
  return results.violations
    .filter((v) => v.impact === "serious" || v.impact === "critical")
    .map((v) => `${v.id}: ${v.nodes.slice(0, 3).map((n) => n.target.join(" ")).join(" | ")}`);
}

// Proposes a preset (tenant-wide, rejected again at the end): under the tenant lock.
test("C6: a floor cannot be undercut, a weakening change is marked and proposed for four eyes", async ({ browser }) =>
  withTenantLock(async () => {
    const page = await signIn(browser, USERS.admin, { locale: "en-GB" });
    await openEditor(page);

    const k = page.getByRole("spinbutton", { name: "k_min" });
    await expect(k).toHaveAttribute("min", "5");
    await k.fill("2");
    await expect(page.getByText("The preset does not pass the checks")).toBeVisible({ timeout: 15_000 });
    await expect(k).toHaveAttribute("aria-invalid", "true");
    await expect(page.getByRole("button", { name: "Propose" })).toBeDisabled();

    await k.fill("5");
    const name = `e2e-editor-${Date.now().toString(36)}`;
    await page.getByRole("textbox", { name: "name", exact: true }).fill(name);
    await page.getByRole("spinbutton", { name: "review_sample_rate" }).fill("0");
    await expect(page.getByText("The preset passes every check, including the floors.")).toBeVisible({ timeout: 15_000 });

    await page.getByRole("button", { name: "Preview changes" }).click();
    await expect(page.getByRole("heading", { name: "Changes against the active preset" })).toBeVisible();
    const row = page.getByRole("row", { name: /review_sample_rate/u });
    await expect(row.getByText("Weakens protection")).toBeVisible();

    await page.getByRole("tab", { name: "YAML" }).click();
    await expect(page.getByRole("textbox", { name: "Preset as YAML" })).toHaveValue(new RegExp(`name: "${name}"`, "u"));

    const api = new Api(page);
    await page.getByRole("button", { name: "Propose" }).click();
    await expect(page.getByText(/Proposal saved/u)).toBeVisible();
    const after = await api.json<{ items: { id: string; name: string; status: string }[] }>("GET", "/api/v1/policies?status=proposed&limit=200");
    const proposal = after.items.find((p) => p.name === name && p.status === "proposed");
    expect(proposal, "the proposal is pending").toBeDefined();

    // The proposer cannot approve; the pending list offers the diff instead.
    const own = await api.request("POST", `/api/v1/policies/${proposal?.id ?? ""}:approve`);
    expect(own.status()).toBeGreaterThanOrEqual(400);
    await page.reload();
    const changes = page.getByRole("button", { name: "Show changes" }).first();
    await expect(changes).toBeVisible({ timeout: 20_000 });

    // Leave the tenant as it was: the second administrator rejects the proposal.
    const second = await signIn(browser, USERS.admin2);
    await new Api(second).json("POST", `/api/v1/policies/${proposal?.id ?? ""}:reject`, { reason: "end-to-end test cleanup" });
    await second.context().close();
    await page.context().close();
  }));

for (const scheme of ["light", "dark"] as const) {
  test(`C6: the open editor has no serious axe violations (${scheme})`, async ({ browser, browserName }) => {
    // Firefox's content process crashes reproducibly while axe's ARIA rules run
    // over the open editor (each part alone audits fine; a browser crash, not a
    // finding, see a11y.spec.ts). Chromium and WebKit audit the same markup.
    test.skip(browserName === "firefox", "Firefox crashes under axe on this page");
    const page = await signIn(browser, USERS.admin, { locale: "en-GB", colorScheme: scheme });
    await openEditor(page);
    expect(await serious(page)).toEqual([]);
    await page.getByRole("tab", { name: "YAML" }).click();
    expect(await serious(page)).toEqual([]);
    await page.context().close();
  });
}
