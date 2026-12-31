/**
 * The access simulator in group mode (usability review 0.4.0): "Simulate"
 * always answers, either with a reason why it cannot run or with one row per
 * declared permission, models, storage and exports included.
 */
import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { PLATFORM_ROLES } from "../../src/features/admin/permissions";
import { axe, json, present, renderApp, sessionWith } from "../utils";

const ADMIN = sessionWith([PLATFORM_ROLES.platformAdmin], 4);
/** Reads the gateway but may not simulate people: the earlier, gateway-based group mode. */
const ISO = sessionWith([PLATFORM_ROLES.iso], 4);

const APP = {
  app_id: "app-1",
  author_level: "Q3",
  data_class: "personal",
  groups: ["hr"],
  label_ceiling: "personal",
  name: "HR helper",
  reach: "groups",
  required_groups: { "view:staff": ["hr"] },
  scopes: ["llm:default", "store:notes", "view:staff"],
  slug: "hr",
  team: "people",
  testgroup_size: 0,
  tier: "H",
};
const RBAC = { k_min: 5, mappings: [], qualification_by_level: {}, roles: [], apps: [APP] };
const RELEASE = { id: "r-1", app_id: "app-1", number: 3, status: "promoted", promoted_at: "2026-12-01T10:00:00Z", created_at: "2026-12-01T09:00:00Z", approved_scopes: [], data_class: "personal", tier: "H" };
const ALLOW = { allow: true, reason_codes: ["ok"], obligations: [], clearance: "personal", source_class: "personal" };

async function simulateGroup(): Promise<void> {
  await screen.findByRole("button", { name: "Simulate" });
  const radio = screen.queryByRole("radio", { name: "Groups" });
  if (radio !== null) await userEvent.click(radio);
  await userEvent.type(screen.getByRole("textbox", { name: /^Groups/u }), "hr");
  await userEvent.click(screen.getByRole("button", { name: "Simulate" }));
}

describe("access simulator, group mode", () => {
  it("says why it cannot run when the app has no version", async () => {
    const { container, calls } = renderApp("/admin/access?app=app-1", {
      routes: { "GET /api/v1/admin/rbac": RBAC, "GET /api/v1/apps/app-1/releases": { items: [], next_page_token: null } },
      session: ISO,
    });
    await simulateGroup();
    expect(await screen.findByRole("alert")).toHaveTextContent("This app has no version yet.");
    expect(calls.some((c) => c.url.endsWith("/gw/v1/admin/simulate"))).toBe(false);
    expect(await axe(container)).toHaveNoViolations();
  });

  it("counts and checks every declared permission", async () => {
    const { calls } = renderApp("/admin/access?app=app-1", {
      routes: {
        "GET /api/v1/admin/rbac": RBAC,
        "GET /api/v1/apps/app-1/releases": { items: [RELEASE], next_page_token: null },
        "POST /gw/v1/admin/simulate": ALLOW,
      },
      session: ISO,
    });
    expect(await screen.findByText("The app declares 3 permissions.")).toBeInTheDocument();
    await waitFor(() => { expect(screen.getByRole("combobox", { name: /^Version/u })).toHaveValue("r-1"); });
    await simulateGroup();
    expect(await screen.findByText("llm:default")).toBeInTheDocument();
    const asked = calls.filter((c) => c.url.endsWith("/gw/v1/admin/simulate")).map((c) => (c.body as { scope: string }).scope);
    expect(asked).toEqual(["llm:default", "store:notes", "view:staff"]);
  });
});

describe("access simulator, group mode across apps (usability review)", () => {
  const RESULT = {
    groups: ["hr"],
    roles: [],
    notes: ["group_member_without_qualification"],
    apps: [
      {
        app_id: "app-1", slug: "hr", name: "HR helper", release_id: "r-1", visible: true, visibility_reason: "group_member", granted: 1, denied: 1, session_label_ceiling: "personal",
        decisions: [
          { scope: "view:staff", kind: "view", data_class: "personal", outcome: "granted", allow: true, reason_code: "ok", obligations: [], trace: [] },
          { scope: "llm:default", kind: "llm", data_class: "personal", outcome: "denied", allow: false, reason_code: "qualification_insufficient", obligations: [], trace: [] },
        ],
      },
      { app_id: "app-2", slug: "sales", name: "Sales board", release_id: "r-2", visible: false, visibility_reason: "not_in_groups", granted: 0, denied: 2, session_label_ceiling: "public", decisions: [] },
    ],
  };

  it("lists per app whether members open it, what they may do and why", async () => {
    const { container, calls } = renderApp("/admin/access", {
      routes: { "GET /api/v1/admin/rbac": RBAC, "POST /api/v1/admin/group-simulations": RESULT },
      session: ADMIN,
    });
    await simulateGroup();
    const table = await screen.findByRole("table", { name: "What the group may do per app" });
    expect(table).toHaveTextContent("HR helper");
    expect(table).toHaveTextContent("Not visible: in none of the approved groups");
    expect(screen.getByText("Members open 1 of 2 apps.")).toBeInTheDocument();
    const posted = calls.find((c) => c.url.endsWith("/api/v1/admin/group-simulations"));
    expect(posted?.body).toEqual({ groups: ["hr"], roles: [] });
    expect(calls.some((c) => c.url.endsWith("/gw/v1/admin/simulate"))).toBe(false);
    await userEvent.click(present(screen.getAllByRole("button", { name: "Permissions" })[0]));
    expect(await screen.findByText("llm:default")).toBeInTheDocument();
    expect(await axe(container)).toHaveNoViolations();
  });
});

describe("access simulator, group mode, failed calls (N3)", () => {
  it("says per permission why it could not be checked, and offers the person check", async () => {
    const { container } = renderApp("/admin/access?app=app-1", {
      routes: {
        "GET /api/v1/admin/rbac": { ...RBAC, apps: [{ ...APP, scopes: ["store:notes"] }] },
        "GET /api/v1/apps/app-1/releases": { items: [RELEASE], next_page_token: null },
        "POST /gw/v1/admin/simulate": json({ type: "about:blank", title: "not_found", status: 404 }, 404),
      },
      session: ISO,
    });
    // One permission is one permission.
    expect(await screen.findByText("The app declares 1 permission.")).toBeInTheDocument();
    await waitFor(() => { expect(screen.getByRole("combobox", { name: /^Version/u })).toHaveValue("r-1"); });
    await simulateGroup();
    const row = (await screen.findByText("store:notes")).closest("tr");
    expect(row).toHaveTextContent("Not checkable");
    expect(row).toHaveTextContent(/Only checkable for single people/u);
    expect(screen.getByText(/this app is not shared with you\. Check single people instead\./u)).toBeInTheDocument();
    expect(await axe(container)).toHaveNoViolations();
  });

  it("names a gateway that does not answer and other failures apart", async () => {
    const { groupFailure } = await import("../../src/features/admin/access/AccessSimulatorPage");
    const { ApiError } = await import("../../src/api/http");
    expect(groupFailure(new ApiError(404, {}))).toEqual({ failure: "hidden" });
    expect(groupFailure(new ApiError(400, {}))).toEqual({ failure: "invalid" });
    expect(groupFailure(new ApiError(503, {}))).toEqual({ failure: "unavailable" });
    expect(groupFailure(new ApiError(500, {}))).toEqual({ failure: "other", status: 500 });
    expect(groupFailure(new Error("x"))).toEqual({ failure: "other" });
  });
});
