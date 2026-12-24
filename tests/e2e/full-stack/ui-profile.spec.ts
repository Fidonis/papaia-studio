/**
 * Size profile screen against the running stack (review findings UI-06 and
 * UI-07, ADR-0055).
 *
 * - UI-06: the labels and hints under each profile come from the shipped
 *   presets (role minimums, highest tier, hidden areas), in German and
 *   English; the "Required roles" tile previews the selected card; the
 *   active rule set is shown by name, not as a raw preset id.
 * - UI-07: the dev stack has two platform administrators, so the one-time
 *   activation by the only administrator is not offered and the server
 *   refuses `activate_now` without changing anything. The single-admin path
 *   itself is covered by the control-plane tests (it needs a tenant that
 *   never activated a preset).
 *
 * Nothing here changes tenant state, so it runs in every engine.
 */
import { expect, test } from "@playwright/test";

import { Api, requireStack, signIn, USERS, withTenantLock } from "./stack.ts";

test.describe.configure({ timeout: 120_000 });

test.beforeAll(() => {
  requireStack();
});

interface ProfileAnswer {
  readonly preset_name: string;
  readonly bootstrap_available: boolean;
  readonly options: readonly { readonly size_profile: string; readonly works_council_present: boolean; readonly preset_name: string; readonly hidden_areas: readonly string[]; readonly role_minimums: Record<string, number>; readonly bootstrap_allowed: boolean }[];
}

test("UI-06: profile hints follow the shipped presets and the roles tile previews the choice (en)", async ({ browser }) => {
  const page = await signIn(browser, USERS.admin, { locale: "en-GB" });
  await page.goto("/admin/settings?tab=profile");
  const small = page.getByRole("radio", { name: /Small \(up to about 50 people\)/u });
  await expect(small).toBeVisible();
  await expect(page.getByText(/up to 10 people/u)).toHaveCount(0);
  const group = page.getByRole("group", { name: "Size" });
  await expect(group).toContainText("Minimum role holders: platform administration 2, emergency stop 2.");
  await expect(group).toContainText("Minimum role holders: platform administration 1, emergency stop 1.");
  await expect(group).toContainText("Highest review tier: H.");
  await expect(page.getByText(/Active rule set: (Mid-sized|Mid-sized with works council|Small|Professional practice|Large)\b/u)).toBeVisible();
  await expect(page.getByText(/Active rule set: (midsize|codetermined)$/u)).toHaveCount(0);

  const api = new Api(page);
  const profile = await api.json<ProfileAnswer>("GET", "/api/v1/admin/profile");
  const target = profile.preset_name === "small" ? "Large" : "Small";
  await page.getByRole("radio", { name: new RegExp(`^${target}`, "u") }).check();
  await expect(page.getByText(/Preview for the selected profile/u)).toBeVisible();
  const roles = page.getByRole("table", { name: "Required roles" });
  const adminRow = roles.getByRole("row", { name: /Platform administration/u });
  await expect(adminRow.getByRole("cell").first()).toHaveText(target === "Small" ? "1" : "2");
  await page.context().close();
});

test("UI-06: German labels name the profile sizes of the presets", async ({ browser }) => {
  const page = await signIn(browser, USERS.admin, { locale: "de-DE" });
  await page.goto("/admin/settings?tab=profile");
  await expect(page.getByRole("radio", { name: /Klein \(bis etwa 50 Personen\)/u })).toBeVisible();
  await expect(page.getByRole("group", { name: "Größe" })).toContainText("Mindestzahl der Rolleninhaber: Plattformverwaltung 2, Not-Aus 2.");
  await expect(page.getByText(/bis 10 Personen/u)).toHaveCount(0);
  await page.context().close();
});

// Reads the profile, tries to change it and expects it unchanged: under the
// tenant lock, so no other block switches the profile meanwhile.
test("UI-07: with two administrators the one-time activation is neither offered nor accepted", async ({ browser }) =>
  withTenantLock(async () => {
    // Make sure the second administrator is known to the platform.
    // Only people who reached the API are counted (ADR-0055), so ask once.
    const second = await signIn(browser, USERS.admin2);
    await new Api(second).json("GET", "/api/v1/me");
    await second.context().close();
    const page = await signIn(browser, USERS.admin, { locale: "en-GB" });
    const api = new Api(page);
    const before = await api.json<ProfileAnswer>("GET", "/api/v1/admin/profile");
    expect(before.options).toHaveLength(8);
    expect(before.bootstrap_available).toBe(false);
    expect(before.options.some((o) => o.bootstrap_allowed)).toBe(false);
    const professional = before.options.find((o) => o.size_profile === "professional" && !o.works_council_present);
    const small = before.options.find((o) => o.size_profile === "small" && !o.works_council_present);
    expect(professional?.hidden_areas).toEqual(small?.hidden_areas);
    expect(before.options.find((o) => o.size_profile === "midsize" && !o.works_council_present)?.role_minimums).toMatchObject({ platform_admin: 2, killswitch: 2 });

    const refused = await api.request("PUT", "/api/v1/admin/profile", { size_profile: before.preset_name === "small" ? "professional" : "small", works_council_present: false, activate_now: true });
    expect(refused.status(), await refused.text()).toBe(409);
    expect(((await refused.json()) as { code?: string }).code).toBe("profile_bootstrap_not_allowed");
    const after = await api.json<ProfileAnswer>("GET", "/api/v1/admin/profile");
    expect(after.preset_name).toBe(before.preset_name);

    await page.goto("/admin/settings?tab=profile");
    await expect(page.getByRole("radio", { name: /Small/u })).toBeVisible();
    await expect(page.getByRole("checkbox", { name: /Activate now as the only administrator/u })).toHaveCount(0);
    await page.context().close();
  }));
