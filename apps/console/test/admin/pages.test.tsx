/**
 * Administration pages rendered through the full route table: headings,
 * permission gates, the requests they send and accessibility.
 */
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { configureAxe } from "vitest-axe";

import type { AccessSimulation, AppFlows, Dashboard, RbacOverview, SecurityEvent } from "../../src/api/types";
import { PLATFORM_ROLES } from "../../src/features/admin/permissions";
import { groupEvents } from "../../src/features/admin/security/SecurityCenterPage";
import { axe, present, renderApp, sessionWith } from "../utils";

/** axe with the label-in-name rule (off by default in axe) switched on. */
const labelInName = configureAxe({ rules: { "color-contrast": { enabled: false }, "label-content-name-mismatch": { enabled: true } } });

const ADMIN = sessionWith([PLATFORM_ROLES.platformAdmin], 4);
const page = <T,>(items: readonly T[]): { items: readonly T[]; next_page_token: null } => ({ items, next_page_token: null });

const DASHBOARD: Dashboard = {
  active_kill_switches: 0,
  apps_by_state: { active: 3 },
  apps_by_tier: { G: 2, H: 1 },
  apps_total: 3,
  drifted_tools: 1,
  expiring_qualifications: 0,
  frozen_apps: 0,
  generated_at: "2026-11-14T10:00:00Z",
  inactive_apps: 0,
  killed_apps: 0,
  open_problem_reports: 0,
  open_security_events: 1,
  overdue_reviews: 0,
  pending_config_changes: 0,
  pending_policies: 0,
  pending_reviews: 0,
  top_data_classes: [],
  unacknowledged_high: 1,
  unconfirmed_kill_switches: 0,
};

const EVENT: SecurityEvent = {
  ack_note: null,
  acknowledged_at: null,
  actor_pseudonym: "p-1a2b",
  app_id: "app-1",
  count: 1,
  data_class: "personal",
  details: { rows_today: 5000, baseline: 200 },
  id: "e-1",
  kind: "volume_anomaly",
  occurred_at: new Date().toISOString(),
  reason_code: null,
  release_id: null,
  response: "notify",
  scope: "view:staff",
  severity: "high",
  sink: null,
  source: "gateway",
};

const FLOWS: AppFlows[] = [
  {
    app_id: "app-1",
    label_ceiling: "personal",
    name: "HR helper",
    release_id: "r-1",
    slug: "hr",
    sources: [{ data_class: "personal", kind: "view", scope: "view:staff" }],
    warnings: ["egress:mail:observed_above_policy"],
    sinks: [
      { allowed: true, max_class_in: "internal", note: null, obligations: [], observed: { allowed: 4, denied: 0, last_day: "2026-11-13", max_class: "special" }, reason_code: "ok", scope: null, sink: "egress", status: "violation", target: "mail" },
      { allowed: true, max_class_in: "internal", note: null, obligations: [], observed: { allowed: 0, denied: 0, last_day: null, max_class: null }, reason_code: "ok", scope: null, sink: "store", status: "ok", target: "" },
    ],
  },
];

const RBAC: RbacOverview = {
  k_min: 5,
  mappings: [{ name: "admins", idp_groups: ["it-admins"], roles: ["platform_admin"], qualification: null }],
  qualification_by_level: { Q1: 12, Q4: null },
  roles: [{ role: "platform_admin", holders: 2, via_mappings: ["admins"] }],
  apps: [{ app_id: "app-1", author_level: "Q3", data_class: "personal", groups: ["hr"], label_ceiling: "personal", name: "HR helper", reach: "groups", required_groups: { "view:staff": ["hr"] }, slug: "hr", team: "people", testgroup_size: 0, tier: "H" }],
};

const SIMULATION: AccessSimulation = {
  app_id: "app-1",
  decisions: [
    {
      allow: false,
      data_class: "personal",
      kind: "view",
      obligations: [],
      outcome: "denied",
      reason_code: "qualification_required",
      scope: "view:staff",
      trace: [
        { rule: "tenant", result: "pass" },
        { rule: "user_right", result: "fail" },
        { rule: "class_policy", result: "not_evaluated" },
      ],
    },
  ],
  display_name: "Erika Muster",
  groups: ["hr"],
  notes: ["qualification_from_signed_store_only"],
  qualification: "Q1",
  release_id: "r-1",
  roles: [],
  session_label_ceiling: "internal",
  sinks: [],
  sub: "u-erika",
  visibility_reason: "group_member",
  visible: true,
};

const ROUTES: Record<string, unknown> = {
  "GET /api/v1/me": { sub: "u-admin", tenant: "default", roles: ["platform_admin"], groups: [], qualification: { level: "Q4", maintenance_level: "Q4", state: "valid" } },
  "GET /api/v1/admin/dashboard": DASHBOARD,
  "GET /api/v1/admin/data-flows": FLOWS,
  "GET /api/v1/admin/security-events": page([EVENT]),
  "GET /api/v1/admin/anomalies": page([EVENT]),
  "GET /api/v1/admin/rbac": RBAC,
  "GET /api/v1/admin/users": page([{ sub: "u-erika", display_name: "Erika Muster", department: "HR", roles: [], groups: ["hr"], account_type: "personal", active: true, last_seen_at: null }]),
  "GET /api/v1/apps/app-1/releases": page([]),
  "GET /api/v1/admin/settings": { active_preset: "strict", active_preset_version: 2, builtin_presets: ["strict"], settings: { display_name: "Acme", link_allow_hosts: ["intranet.acme.example"] }, version: 4 },
  "GET /api/v1/config/clearances": [],
};

describe("admin overview", () => {
  it("lists what needs attention with links and has no axe violations", async () => {
    const { container } = renderApp("/admin/overview", { routes: ROUTES, session: ADMIN });
    expect(await screen.findByRole("heading", { level: 1, name: "Overview" })).toBeInTheDocument();
    const link = await screen.findByRole("link", { name: /1 high-severity security event is unhandled/u });
    expect(link).toHaveAttribute("href", "/admin/security-events?acknowledged=false&severity=high");
    expect(await screen.findByRole("link", { name: /1 data path exceeds the policy/u })).toHaveAttribute("href", "/admin/data-paths?issues=1");
    expect(await axe(container)).toHaveNoViolations();
  });

  it("ends the access of a person at once, and links to no page that is missing", async () => {
    const { calls } = renderApp("/admin/overview", { routes: { ...ROUTES, "POST /api/v1/admin/users/u-erika:revoke-access": { revocation_seq: 7 } }, session: ADMIN });
    // Stand-alone: the user page belongs to a manager that is not there.
    expect(await screen.findByText("Expiring qualifications")).toBeInTheDocument();
    expect(document.querySelector('a[href="/admin/users"]')).toBeNull();
    await userEvent.click(await screen.findByRole("button", { name: "End a person's access" }));
    await userEvent.type(screen.getByRole("searchbox"), "Erika");
    await userEvent.click(await screen.findByRole("radio", { name: /Erika Muster/u }));
    const end = screen.getByRole("button", { name: "End all sessions and sign-ins" });
    await userEvent.type(screen.getByRole("textbox", { name: /Reason/u }), "Leaver");
    await userEvent.click(end);
    expect(calls.some((c) => c.method === "POST")).toBe(false);
    await userEvent.type(screen.getByRole("textbox", { name: /Reason/u }), ", ticket 4711");
    await userEvent.click(end);
    expect(await screen.findByText("All sessions of u-erika have been ended.")).toBeInTheDocument();
    expect(calls.find((c) => c.method === "POST")?.body).toEqual({ reason: "Leaver, ticket 4711" });
  });

  it("shows a locked state to people without an administrative role", async () => {
    renderApp("/admin/overview", { routes: ROUTES, session: sessionWith([], 2) });
    expect(await screen.findByText("No access")).toBeInTheDocument();
  });
});

describe("data flows", () => {
  it("highlights a violation and opens its policy drill-down", async () => {
    const { container } = renderApp("/admin/data-paths", { routes: ROUTES, session: ADMIN });
    expect(await screen.findByText("Observed above the policy")).toBeInTheDocument();
    const list = screen.getByRole("table", { name: "All data paths" });
    expect(within(list).getAllByText("Violation").length).toBeGreaterThan(0);
    await userEvent.click(present(within(list).getAllByRole("button", { name: "HR helper" })[0]));
    const drawer = await screen.findByRole("dialog");
    expect(within(drawer).getByText("Policy violation")).toBeInTheDocument();
    expect(within(drawer).getByRole("link", { name: "Simulate access" })).toHaveAttribute("href", "/admin/access?app=app-1");
    expect(await axe(container)).toHaveNoViolations();
  });
});

describe("data flow matrix names (WCAG 2.5.3)", () => {
  it("starts every cell's name with its visible count and assessment", async () => {
    const { container } = renderApp("/admin/data-paths", { routes: ROUTES, session: ADMIN });
    const matrix = await screen.findByRole("table", { name: "Data paths by data class and destination" });
    const cells = within(matrix).getAllByRole("button");
    expect(cells.length).toBeGreaterThan(0);
    for (const cell of cells) {
      const visible = Array.from(cell.querySelectorAll(":scope > span:not(.pk-sr-only)")).map((n) => n.textContent.trim()).join(" ");
      expect(cell.textContent.replace(/\s+/gu, " ")).toContain(visible.replace(/\s+/gu, " "));
      expect(cell).not.toHaveAttribute("aria-label");
      expect(cell).toHaveTextContent(/flows from .+ to /u);
    }
    expect(await labelInName(container)).toHaveNoViolations();
  });
});

describe("security center", () => {
  it("acknowledges an anomaly with a note after showing it against the baseline", async () => {
    const { calls } = renderApp("/admin/security-events", {
      routes: { ...ROUTES, "POST /api/v1/admin/security-events/e-1:acknowledge": { ...EVENT, acknowledged_at: "2026-11-14T11:00:00Z" } },
      session: ADMIN,
    });
    await userEvent.click(await screen.findByRole("button", { name: "Unusual data volume" }));
    const drawer = await screen.findByRole("dialog");
    expect(within(drawer).getByText("Compared with the usual")).toBeInTheDocument();
    expect(within(drawer).getByRole("link", { name: "Data paths of the app" })).toHaveAttribute("href", "/admin/data-paths?app=app-1");
    await userEvent.type(within(drawer).getByRole("textbox", { name: /^Note/u }), "Checked with HR");
    await userEvent.click(within(drawer).getByRole("button", { name: "Mark as done" }));
    await waitFor(() => {
      expect(calls.find((c) => c.url.endsWith("e-1:acknowledge"))?.body).toEqual({ note: "Checked with HR" });
    });
  });
});

describe("security center bulk handling", () => {
  const KILLS: SecurityEvent[] = [1, 2, 3].map((n) => ({
    ...EVENT,
    id: `k-${String(n)}`,
    kind: "killswitch_applied",
    app_id: null,
    severity: "info",
    details: {},
    occurred_at: `2026-11-1${String(n)}T10:00:00Z`,
    acknowledged_at: n === 3 ? "2026-11-14T11:00:00Z" : null,
  }));

  it("groups by kind and app, most severe first", () => {
    const groups = groupEvents([...KILLS, EVENT]);
    expect(groups.map((g) => [g.kind, g.events.length, g.open.length])).toEqual([
      ["volume_anomaly", 1, 1],
      ["killswitch_applied", 3, 2],
    ]);
    expect(groups[1]?.latest).toBe("2026-11-13T10:00:00Z");
  });

  it("acknowledges the open events of a group with a required note", async () => {
    const { calls, container } = renderApp("/admin/security-events?view=grouped", {
      routes: {
        ...ROUTES,
        "GET /api/v1/admin/security-events": page([...KILLS, EVENT]),
        "POST /api/v1/admin/security-events:acknowledge": { acknowledged: ["k-1", "k-2"], skipped: 0 },
      },
      session: ADMIN,
    });
    const table = await screen.findByRole("table", { name: "Security events by kind and app" });
    const row = present((await within(table).findByRole("rowheader", { name: "Emergency stop applied" })).closest("tr"));
    expect(within(row).getByText("No app (platform)")).toBeInTheDocument();
    await userEvent.click(within(row).getByRole("button", { name: "Acknowledge 2 open" }));
    const dialog = await screen.findByRole("dialog", { name: "Acknowledge 2 events" });
    await userEvent.click(within(dialog).getByRole("button", { name: "Mark as done" }));
    expect(await within(dialog).findByText("Please say why these events need no further action.")).toBeInTheDocument();
    expect(calls.some((c) => c.url.endsWith("security-events:acknowledge"))).toBe(false);
    await userEvent.type(within(dialog).getByRole("textbox", { name: /^Note/u }), "Planned kill-switch drill");
    await userEvent.click(within(dialog).getByRole("button", { name: "Mark as done" }));
    await waitFor(() => {
      expect(calls.find((c) => c.url.endsWith("security-events:acknowledge"))?.body).toEqual({ ids: ["k-1", "k-2"], note: "Planned kill-switch drill" });
    });
    expect(await screen.findByText("2 acknowledged, 0 already handled.")).toBeInTheDocument();
    expect(await axe(container)).toHaveNoViolations();
  });

  it("acknowledges selected open events from the list", async () => {
    const { calls } = renderApp("/admin/security-events", {
      routes: {
        ...ROUTES,
        "GET /api/v1/admin/security-events": page(KILLS),
        "POST /api/v1/admin/security-events:acknowledge": { acknowledged: ["k-1"], skipped: 0 },
      },
      session: ADMIN,
    });
    const table = await screen.findByRole("table", { name: "Security events" });
    const boxes = await within(table).findAllByRole("checkbox", { name: /Emergency stop applied/u });
    for (const box of boxes) await userEvent.click(box);
    await userEvent.click(screen.getByRole("button", { name: "Acknowledge selected" }));
    const dialog = await screen.findByRole("dialog", { name: "Acknowledge 2 events" });
    await userEvent.type(within(dialog).getByRole("textbox", { name: /^Note/u }), "Drill");
    await userEvent.click(within(dialog).getByRole("button", { name: "Mark as done" }));
    await waitFor(() => {
      expect(calls.find((c) => c.url.endsWith("security-events:acknowledge"))?.body).toMatchObject({ note: "Drill" });
    });
    // the already handled event is not sent again
    expect((calls.find((c) => c.url.endsWith("security-events:acknowledge"))?.body as { ids: string[] }).ids.sort()).toEqual(["k-1", "k-2"]);
  });

  it("offers no bulk acknowledgement to readers", async () => {
    renderApp("/admin/security-events?view=grouped", {
      routes: { ...ROUTES, "GET /api/v1/admin/security-events": page(KILLS) },
      session: sessionWith([PLATFORM_ROLES.auditor], 1),
    });
    const table = await screen.findByRole("table", { name: "Security events by kind and app" });
    expect(await within(table).findByRole("rowheader", { name: "Emergency stop applied" })).toBeInTheDocument();
    expect(within(table).queryByRole("button", { name: /Acknowledge/u })).not.toBeInTheDocument();
  });
});

describe("access simulator", () => {
  it("simulates a person and shows the reason chain", async () => {
    const { calls } = renderApp("/admin/access?sub=u-erika&app=app-1", {
      routes: { ...ROUTES, "POST /api/v1/admin/access-simulations": SIMULATION },
      session: ADMIN,
    });
    await userEvent.click(await screen.findByRole("button", { name: "Simulate" }));
    expect(await screen.findByText("1 permission checked, 1 denied.")).toBeInTheDocument();
    expect(calls.find((c) => c.url === "/api/v1/admin/access-simulations")?.body).toEqual({ sub: "u-erika", app_id: "app-1" });
    await userEvent.click(screen.getByRole("button", { name: "Reasoning" }));
    expect(await screen.findByText("Person's right")).toBeInTheDocument();
    expect(screen.getByText("not met")).toBeInTheDocument();
    expect(screen.getByText("This simulation is recorded in the audit log because it reveals another person's rights.")).toBeInTheDocument();
  });
});

describe("settings", () => {
  it("rejects invalid link domains and sends only changed fields", async () => {
    const { calls } = renderApp("/admin/settings", {
      routes: { ...ROUTES, "PUT /api/v1/admin/settings": { active_preset: "strict", active_preset_version: 2, builtin_presets: [], settings: {}, version: 5 } },
      session: ADMIN,
    });
    const hosts = await screen.findByRole("textbox", { name: /^Allowed domains/u });
    await userEvent.type(hosts, "{Enter}https://evil.example");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect((await screen.findAllByText("Not valid domains: https://evil.example")).length).toBeGreaterThan(0);
    expect(calls.some((c) => c.method === "PUT")).toBe(false);
    await userEvent.clear(hosts);
    await userEvent.type(hosts, "intranet.acme.example{Enter}wiki.acme.example");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => {
      expect(calls.find((c) => c.method === "PUT")?.body).toEqual(expect.objectContaining({ link_allow_hosts: ["intranet.acme.example", "wiki.acme.example"] }));
    });
    expect(calls.find((c) => c.method === "PUT")?.body).not.toHaveProperty("display_name");
  });

  const effective = { name: "papaia Studio", tagline: "by Fidonis GmbH", accent: "gold", accent_color: "#94691c", accent_text: "#ffffff", logo_url: null };
  const adminBranding = {
    settings: { name: null, tagline: null, accent: "gold", accent_custom: null, logo_media_type: null, logo_size: null, version: 3, updated_at: null },
    effective,
    pending: null,
    default_name: "papaia Studio",
    default_tagline: "by Fidonis GmbH",
    max_name_length: 40,
    max_tagline_length: 60,
    max_logo_bytes: 524288,
  };
  const pending = (isOwn: boolean) => ({
    change_id: "6f1c2b9e-0000-4c4c-8888-0123456789ab",
    action: "update",
    name: "Muster Werke",
    tagline: "",
    accent: "custom",
    accent_custom: "#2f9e6e",
    logo_media_type: null,
    logo_size: null,
    logo_url: null,
    diff: "--- branding/console (in force)\n+++ branding/console (document)\n-name: null\n+name: Muster Werke\n",
    proposed_by: "Erika Muster",
    proposed_at: "2026-11-18T09:30:00Z",
    is_own: isOwn,
  });

  it("refuses a custom accent without AA text and proposes name, tagline and colour", async () => {
    const { calls, container } = renderApp("/admin/settings?tab=branding", {
      routes: { ...ROUTES, "GET /api/v1/branding": effective, "GET /api/v1/admin/branding": adminBranding, "PUT /api/v1/admin/branding": { ...adminBranding, pending: pending(true) } },
      session: ADMIN,
    });
    await userEvent.type(await screen.findByRole("textbox", { name: /^Name/u }), "Muster Werke");
    await userEvent.click(screen.getByRole("radio", { name: /^No tagline/u }));
    await userEvent.click(screen.getByRole("radio", { name: /^Own colour/u }));
    const hex = screen.getByRole("textbox", { name: /^Hex value/u });
    await userEvent.clear(hex);
    await userEvent.type(hex, "#777777");
    expect(await screen.findByText(/^Not enough contrast/u)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^Submit for approval/u })).toBeDisabled();
    await userEvent.clear(hex);
    await userEvent.type(hex, "#2f9e6e");
    expect(await screen.findByText(/^Readable: black text/u)).toBeInTheDocument();
    expect(await axe(container)).toHaveNoViolations();
    await userEvent.click(screen.getByRole("button", { name: /^Submit for approval/u }));
    await waitFor(() => {
      expect(calls.find((c) => c.method === "PUT")?.body).toEqual({ name: "Muster Werke", tagline: "", accent: "custom", accent_custom: "#2f9e6e", version: 3 });
    });
    expect(await screen.findByText("Proposed. The change is waiting for approval.")).toBeInTheDocument();
  });

  it("shows an own proposal as waiting and keeps its approval for someone else", async () => {
    renderApp("/admin/settings?tab=branding", {
      routes: { ...ROUTES, "GET /api/v1/branding": effective, "GET /api/v1/admin/branding": { ...adminBranding, pending: pending(true) } },
      session: ADMIN,
    });
    const card = await screen.findByTestId("branding-pending");
    expect(within(card).getByText("Waiting for approval")).toBeInTheDocument();
    expect(within(card).getByRole("heading", { name: "New name, tagline or accent colour" })).toBeInTheDocument();
    expect(within(card).getByText(/^Proposed by Erika Muster on/u)).toBeInTheDocument();
    expect(within(card).getByText(/^You proposed this change/u)).toBeInTheDocument();
    expect(within(card).getByRole("button", { name: /^Approve/u })).toBeDisabled();
    expect(within(card).getByRole("button", { name: /^Reject/u })).toBeDisabled();
  });

  it("lets the proposer decide her own change while four eyes are off", async () => {
    renderApp("/admin/settings?tab=branding", {
      routes: {
        ...ROUTES,
        "GET /api/v1/me": { ...(ROUTES["GET /api/v1/me"] as object), four_eyes: "off" },
        "GET /api/v1/branding": effective,
        "GET /api/v1/admin/branding": { ...adminBranding, pending: pending(true) },
      },
      session: ADMIN,
    });
    const card = await screen.findByTestId("branding-pending");
    await waitFor(() => {
      expect(within(card).getByRole("button", { name: /^Approve/u })).toBeEnabled();
    });
    expect(within(card).getByRole("button", { name: /^Reject/u })).toBeEnabled();
    expect(within(card).getByText(/^This is how the console looks/u)).toBeInTheDocument();
  });

  it("lets a second administrator approve or reject the waiting change", async () => {
    const id = pending(false).change_id;
    const { calls, container } = renderApp("/admin/settings?tab=branding", {
      routes: {
        ...ROUTES,
        "GET /api/v1/branding": effective,
        "GET /api/v1/admin/branding": { ...adminBranding, pending: pending(false) },
        [`POST /api/v1/config-changes/${id}:approve`]: { id, collection: "branding", name: "console", diff: "", status: "approved", proposed_at: "2026-11-18T09:30:00Z", decided_at: "2026-11-18T09:40:00Z", is_own: false },
        [`POST /api/v1/config-changes/${id}:reject`]: { id, collection: "branding", name: "console", diff: "", status: "rejected", proposed_at: "2026-11-18T09:30:00Z", decided_at: "2026-11-18T09:40:00Z", is_own: false },
      },
      session: ADMIN,
    });
    const card = await screen.findByTestId("branding-pending");
    expect(within(card).getByText(/^This is how the console looks/u)).toBeInTheDocument();
    expect(await axe(container)).toHaveNoViolations();
    await userEvent.click(within(card).getByRole("button", { name: /^Reject/u }));
    let dialog = await screen.findByRole("dialog", { name: "Reject the appearance change?" });
    await userEvent.click(within(dialog).getByRole("button", { name: "Reject" }));
    expect(calls.some((c) => c.url.endsWith(":reject"))).toBe(false);
    await userEvent.type(within(dialog).getByRole("textbox"), "Wrong colour");
    await userEvent.click(within(dialog).getByRole("button", { name: "Reject" }));
    await waitFor(() => {
      expect(calls.find((c) => c.url.endsWith(":reject"))?.body).toEqual({ reason: "Wrong colour" });
    });
    await userEvent.click(within(card).getByRole("button", { name: /^Approve/u }));
    dialog = await screen.findByRole("dialog", { name: "Approve the appearance change?" });
    await userEvent.click(within(dialog).getByRole("button", { name: "Approve" }));
    await waitFor(() => {
      expect(calls.some((c) => c.method === "POST" && c.url.endsWith(`${id}:approve`))).toBe(true);
    });
    expect(await screen.findByText("Approved. The new appearance is live.")).toBeInTheDocument();
  });
});
