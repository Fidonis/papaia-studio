/**
 * Administration additions of release 0.2: size profile and required roles
 * (M9), menu hiding with the "hidden in this profile" note, ending all
 * sessions of a person (M6), kiosk devices (S9), four eyes for new catalog
 * entries (B-4EYES) and the department fallback (B-DEPT).
 */
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import type { Profile, ProfileOption } from "../../src/api/contract02";
import { KIOSK_BOUNDS, KioskAppPicker, kioskInput } from "../../src/features/admin/kiosk/KioskDevicesPage";
import { PLATFORM_ROLES } from "../../src/features/admin/permissions";
import { profileHint, shortRoles } from "../../src/features/admin/profile/ProfilePanel";
import { newEndpoints, PendingCreationBadge } from "../../src/features/admin/shared/pending";
import { departmentLabel } from "../../src/features/admin/shared/people";
import { hiddenItemIds, visibleNavigation } from "../../src/layout/navigation";
import { createTranslator } from "../../src/i18n";
import { axe, renderApp, renderWithProviders, sessionWith } from "../utils";

const ADMIN = sessionWith([PLATFORM_ROLES.platformAdmin], 4);

const PROFILE: Profile = {
  size_profile: "small",
  works_council_present: false,
  preset_name: "small",
  pending_policy_id: null,
  hidden_areas: ["data-flows", "quotas"],
  role_minimums: { platform_admin: 1, killswitch: 1, team_reviewer: 1, data_owner: 1, dpo: 1 },
  role_counts: { platform_admin: 1, killswitch: 0, team_reviewer: 2, data_owner: 1, dpo: 1 },
  unmet: ["killswitch"],
};

const HIDDEN = ["data-flows", "llm-models", "policies", "quotas", "security-events"] as const;

/** The eight choices as the server derives them from the shipped presets. */
function options(bootstrap: readonly string[] = []): ProfileOption[] {
  const base = [
    { size_profile: "small", preset_name: "small", hidden_areas: HIDDEN, role_minimums: { platform_admin: 1, killswitch: 1 }, max_tier: "H", post_review: true, works_council_features: false },
    { size_profile: "professional", preset_name: "professional", hidden_areas: HIDDEN, role_minimums: { platform_admin: 1, killswitch: 2 }, max_tier: "K", post_review: true, works_council_features: false },
    { size_profile: "midsize", preset_name: "midsize", hidden_areas: [], role_minimums: { platform_admin: 2, killswitch: 2 }, max_tier: "K", post_review: false, works_council_features: false },
    { size_profile: "large", preset_name: "large", hidden_areas: [], role_minimums: { platform_admin: 2, killswitch: 2 }, max_tier: "K", post_review: false, works_council_features: true },
  ] as const;
  return base.flatMap((o) => [false, true].map((wc) => {
    const preset = o.size_profile === "midsize" && wc ? "codetermined" : o.preset_name;
    return { ...o, works_council_present: wc, preset_name: preset, works_council_features: o.works_council_features || preset === "codetermined", bootstrap_allowed: bootstrap.includes(preset) };
  }));
}

describe("size profile", () => {
  it("names roles below the minimum", () => {
    expect(shortRoles(PROFILE)).toEqual(["killswitch"]);
  });

  it("hides the profile's areas and the works council from the menu, never the kill switches", () => {
    const hidden = hiddenItemIds({ size_profile: "small", hidden_areas: ["data-flows", "llm-models"], works_council_features: false });
    const targets = visibleNavigation([PLATFORM_ROLES.platformAdmin, PLATFORM_ROLES.worksCouncil], 4, undefined, hidden).flatMap((s) => s.items.map((i) => i.id));
    expect(targets).not.toContain("data-flows");
    expect(targets).not.toContain("llm");
    expect(targets).not.toContain("works-council");
    expect(targets).toContain("kill-switches");
    expect(targets).toContain("access-simulator");
    expect(hiddenItemIds(null).size).toBe(0);
  });

  it("never calls a role nobody holds enough, even without a minimum (F12)", async () => {
    renderApp("/admin/settings?tab=profile", {
      session: ADMIN,
      routes: {
        "GET /api/v1/admin/profile": { ...PROFILE, role_minimums: { ...PROFILE.role_minimums, dpo: 0 }, role_counts: { ...PROFILE.role_counts, dpo: 0 } },
        "GET /api/v1/admin/settings": { version: 1, settings: {} },
      },
    });
    const table = await screen.findByRole("table", { name: "Required roles" });
    const row = within(table).getByRole("rowheader", { name: /DPO|Data protection/u }).closest("tr");
    expect(row).not.toBeNull();
    expect(within(row as HTMLElement).getByText("Nobody")).toBeInTheDocument();
    expect(within(row as HTMLElement).queryByText("Enough")).toBeNull();
  });

  it("proposes a profile change for four eyes and shows the required roles", async () => {
    const { calls, container } = renderApp("/admin/settings?tab=profile", {
      session: ADMIN,
      routes: { "GET /api/v1/admin/profile": PROFILE, "PUT /api/v1/admin/profile": PROFILE, "GET /api/v1/admin/settings": { version: 1, settings: {} } },
    });
    const size = await screen.findByRole("radio", { name: /Mid-sized/u });
    expect(screen.getByRole("table", { name: "Required roles" })).toBeInTheDocument();
    expect(screen.getByText("Too few")).toBeInTheDocument();
    expect(await axe(container)).toHaveNoViolations();
    await userEvent.click(size);
    await userEvent.click(screen.getByRole("button", { name: "Propose change" }));
    expect(await screen.findByText(/Proposal saved/u)).toBeInTheDocument();
    expect(calls.find((c) => c.method === "PUT")?.body).toEqual({ size_profile: "midsize", works_council_present: false });
  });

  it("reads the hints from the presets and previews the selected profile's roles (UI-06)", async () => {
    const tr = createTranslator("en");
    expect(profileHint(tr, "professional", options()[2])).toContain("Hidden in the menu: Data paths, Language models, Policies, Quotas, and Security events.");
    expect(profileHint(tr, "midsize", options()[4])).toContain("Minimum role holders: platform administration 2, emergency stop 2.");
    expect(tr.label("adminArea.profile.sizes", "small")).toBe("Small (up to about 50 people)");
    expect(createTranslator("de").label("adminArea.profile.sizes", "small")).toBe("Klein (bis etwa 50 Personen)");
    renderApp("/admin/settings?tab=profile", {
      session: ADMIN,
      routes: { "GET /api/v1/admin/profile": { ...PROFILE, preset_name: "codetermined", options: options() }, "GET /api/v1/admin/settings": { version: 1, settings: {} } },
    });
    const midsize = await screen.findByRole("radio", { name: /Mid-sized \(150 to 1000 people\)/u });
    expect(screen.getByText(/Active rule set: Mid-sized with works council/u)).toBeInTheDocument();
    await userEvent.click(midsize);
    const table = screen.getByRole("table", { name: "Required roles" });
    expect(within(table).getByRole("row", { name: /Platform administration/u })).toHaveTextContent(/2/u);
    expect(screen.getByText(/Preview for the selected profile \(Mid-sized\)/u)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("checkbox", { name: /There is a works council/u }));
    await userEvent.click(screen.getByRole("radio", { name: /Small/u }));
    expect(screen.getByText(/This profile has no works-council features/u)).toBeInTheDocument();
  });

  it("lets the only administrator activate small once and says so (UI-07, ADR-0055)", async () => {
    const lone: Profile = {
      ...PROFILE,
      size_profile: null,
      preset_name: "midsize",
      role_counts: { platform_admin: 1, killswitch: 1 },
      bootstrap_available: true,
      options: options(["small", "professional"]),
    };
    const { calls, container } = renderApp("/admin/settings?tab=profile", {
      session: ADMIN,
      routes: { "GET /api/v1/admin/profile": lone, "PUT /api/v1/admin/profile": { ...lone, preset_name: "small" }, "GET /api/v1/admin/settings": { version: 1, settings: {} } },
    });
    await userEvent.click(await screen.findByRole("radio", { name: /Mid-sized/u }));
    expect(screen.getByText(/needs at least two platform administrators/u)).toBeInTheDocument();
    expect(screen.queryByRole("checkbox", { name: /Activate now/u })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("radio", { name: /Small/u }));
    expect(screen.getByText(/You are the only platform administrator/u)).toBeInTheDocument();
    expect(screen.getByText(/recorded in the audit log/u)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("checkbox", { name: /Activate now as the only administrator/u }));
    expect(await axe(container)).toHaveNoViolations();
    await userEvent.click(screen.getByRole("button", { name: "Activate profile" }));
    expect(await screen.findByText(/Profile activated/u)).toBeInTheDocument();
    expect(calls.find((c) => c.method === "PUT")?.body).toEqual({ size_profile: "small", works_council_present: false, activate_now: true });
  });

  it("tells a lone administrator that later changes need a second person", async () => {
    renderApp("/admin/settings?tab=profile", {
      session: ADMIN,
      routes: { "GET /api/v1/admin/profile": { ...PROFILE, role_counts: { platform_admin: 1 }, bootstrap_available: false, options: options() }, "GET /api/v1/admin/settings": { version: 1, settings: {} } },
    });
    expect(await screen.findByText(/changes need a second platform administrator/u)).toBeInTheDocument();
    expect(screen.queryByRole("checkbox", { name: /Activate now/u })).not.toBeInTheDocument();
  });

  it("asks a lone administrator for nobody else while four eyes are off", async () => {
    renderApp("/admin/settings?tab=profile", {
      session: ADMIN,
      routes: { "GET /api/v1/me": { groups: [], four_eyes: "off" }, "GET /api/v1/admin/profile": { ...PROFILE, role_counts: { platform_admin: 1 }, bootstrap_available: false, options: options() }, "GET /api/v1/admin/settings": { version: 1, settings: {} } },
    });
    expect(await screen.findByText(/^The change is saved as a proposal/u)).toBeInTheDocument();
    await waitFor(() => {
      expect(screen.queryByText(/changes need a second platform administrator/u)).not.toBeInTheDocument();
    });
  });

  it("explains on a hidden page that only the menu hides it", async () => {
    renderApp("/admin/data-paths", {
      session: ADMIN,
      routes: { "GET /api/v1/me": { groups: [], ui_profile: { size_profile: "small", hidden_areas: ["data-flows"], works_council_features: true } } },
    });
    expect(await screen.findByText(/hidden in the menu by the current size profile/u)).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Data paths" })).not.toBeInTheDocument();
  });
});

describe("kiosk devices", () => {
  const STATE = { name: "Hall 3", location: "", apps: ["app-1", "app-2", "app-1"], idle: "120", session: "60", allowExport: false };

  it("validates bounds before sending", () => {
    expect(kioskInput(STATE)).toEqual({ input: { name: "Hall 3", location: "", allowed_app_ids: ["app-1", "app-2"], idle_seconds: 120, max_session_minutes: 60, allow_export: false } });
    expect(kioskInput({ ...STATE, idle: String(KIOSK_BOUNDS.idleMin - 1) })).toEqual({ error: "idle" });
    expect(kioskInput({ ...STATE, session: "721" })).toEqual({ error: "session" });
    expect(kioskInput({ ...STATE, apps: [] })).toEqual({ error: "apps" });
    expect(kioskInput({ ...STATE, apps: Array.from({ length: 51 }, (_, i) => `app-${String(i)}`) })).toEqual({ error: "apps" });
  });

  it("caps the idle time at the API's 600 seconds (UI-13)", () => {
    expect(KIOSK_BOUNDS.idleMax).toBe(600);
    expect(kioskInput({ ...STATE, idle: "600" })).toHaveProperty("input");
    expect(kioskInput({ ...STATE, idle: "900" })).toEqual({ error: "idle" });
  });

  it("picks apps by name instead of raw ids (UI-13)", async () => {
    const choices = [
      { id: "11111111-1111-1111-1111-111111111111", name: "Shift checklist", slug: "shift-checklist", released: true },
      { id: "22222222-2222-2222-2222-222222222222", name: "Hall board", slug: "hall-board", released: false },
    ];
    const { calls } = renderApp("/admin/kiosk-devices", {
      session: ADMIN,
      routes: {
        "GET /api/v1/admin/kiosk-devices": [],
        "GET /api/v1/admin/kiosk-devices/app-choices": choices,
        "POST /api/v1/admin/kiosk-devices": { id: "k-2", name: "Hall 4", location: "", allowed_app_ids: [choices[0]?.id], idle_seconds: 120, max_session_minutes: 60, allow_export: false, created_at: "2026-11-16T08:00:00Z", revoked_at: null, enrolled: false },
      },
    });
    await userEvent.click(await screen.findByRole("button", { name: "Add device" }));
    const dialog = await screen.findByRole("dialog", { name: "Add kiosk device" });
    expect(within(dialog).queryByRole("textbox", { name: /IDs/u })).toBeNull();
    await userEvent.type(within(dialog).getByRole("textbox", { name: /^Name/u }), "Hall 4");
    const picker = within(dialog).getByRole("combobox", { name: /Allowed apps/u });
    await userEvent.click(picker);
    await userEvent.type(picker, "shift");
    await userEvent.click(await within(dialog).findByRole("option", { name: /Shift checklist/u }));
    const chosen = within(dialog).getByRole("list", { name: "Selected apps" });
    expect(within(chosen).getByText("Shift checklist")).toBeInTheDocument();
    expect(within(chosen).queryByText("11111111-1111-1111-1111-111111111111")).toBeNull();
    // An unreleased app is marked as such in the options.
    await userEvent.click(picker);
    expect(await within(dialog).findByRole("option", { name: /hall-board – not released yet/u })).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("textbox", { name: /^Location/u }));
    const idle = within(dialog).getByRole("spinbutton", { name: /inactivity/u });
    await userEvent.tripleClick(idle);
    await userEvent.keyboard("900");
    await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));
    expect(await within(dialog).findByText("Please enter a value between 30 and 600 seconds.")).toBeInTheDocument();
    expect(calls.some((c) => c.method === "POST" && c.url.endsWith("/admin/kiosk-devices"))).toBe(false);
    await userEvent.tripleClick(idle);
    await userEvent.keyboard("120");
    await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));
    await waitFor(() => {
      expect(calls.find((c) => c.method === "POST" && c.url.endsWith("/admin/kiosk-devices"))?.body).toMatchObject({ name: "Hall 4", allowed_app_ids: ["11111111-1111-1111-1111-111111111111"], idle_seconds: 120 });
    });
  });

  it("removes a chosen app and keeps unknown ids removable", async () => {
    const onChange = vi.fn();
    renderWithProviders(<KioskAppPicker choices={[]} value={["gone-app"]} onChange={onChange} />);
    expect(await screen.findByText("Unknown or archived app")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Remove Unknown or archived app" }));
    expect(onChange).toHaveBeenCalledWith([]);
  });

  it("lists devices and shows a one-time enrolment code", async () => {
    const device = { id: "k-1", name: "Hall 3", location: "Building B", allowed_app_ids: ["app-1"], idle_seconds: 120, max_session_minutes: 60, allow_export: false, created_at: "2026-11-15T08:00:00Z", revoked_at: null, enrolled: false };
    const { container } = renderApp("/admin/kiosk-devices", {
      session: ADMIN,
      routes: { "GET /api/v1/admin/kiosk-devices": [device], "POST /api/v1/admin/kiosk-devices/k-1:enrolment-code": { code: "ABCD-1234", expires_at: "2026-11-15T08:10:00Z" } },
    });
    expect(await screen.findByText("Not enrolled yet")).toBeInTheDocument();
    expect(await axe(container)).toHaveNoViolations();
    await userEvent.click(screen.getByRole("button", { name: "Enrolment code" }));
    const dialog = await screen.findByRole("dialog", { name: "Enrolment code for Hall 3" });
    await userEvent.click(within(dialog).getByRole("button", { name: "Create code" }));
    expect(await within(dialog).findByText("ABCD-1234")).toBeInTheDocument();
  });
});

describe("four eyes for new entries", () => {
  it("finds the addresses and secrets a creation introduces", () => {
    const creation = "--- connectors/erp (in force)\n+++ connectors/erp (proposed)\n@@ -0,0 +1,4 @@\n+name: erp\n+base_url: https://erp.example\n+token_endpoint: https://idp.example/token\n+secret_ref: PAPAIA_STUDIO_SECRET_ERP";
    expect(newEndpoints(creation)).toEqual([
      { field: "base_url", value: "https://erp.example" },
      { field: "token_endpoint", value: "https://idp.example/token" },
      { field: "secret_ref", value: "PAPAIA_STUDIO_SECRET_ERP" },
    ]);
    expect(newEndpoints("@@ -1,2 +1,2 @@\n-base_url: a\n+base_url: b")).toBeNull();
  });

  it("marks entries that wait for confirmation", async () => {
    renderWithProviders(
      <>
        <PendingCreationBadge entry={{ state: "pending_creation" }} />
        <PendingCreationBadge entry={{ state: "active" }} />
      </>,
    );
    expect(await screen.findAllByText("Awaiting confirmation")).toHaveLength(1);
  });
});

describe("department", () => {
  it("reads empty and missing departments as a dash", () => {
    expect(departmentLabel("")).toBe("–");
    expect(departmentLabel("  ")).toBe("–");
    expect(departmentLabel(null)).toBe("–");
    expect(departmentLabel("HR")).toBe("HR");
  });
});
