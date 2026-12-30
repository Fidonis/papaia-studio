/**
 * The access simulator in group mode (usability review 0.4.0): "Simulate"
 * always answers, either with a reason why it cannot run or with one row per
 * declared permission, models, storage and exports included.
 */
import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { PLATFORM_ROLES } from "../../src/features/admin/permissions";
import { axe, json, renderApp, sessionWith } from "../utils";

const ADMIN = sessionWith([PLATFORM_ROLES.platformAdmin], 4);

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
  await userEvent.click(await screen.findByRole("radio", { name: "Groups" }));
  await userEvent.type(screen.getByRole("textbox", { name: /^Groups/u }), "hr");
  await userEvent.click(screen.getByRole("button", { name: "Simulate" }));
}

describe("access simulator, group mode", () => {
  it("says why it cannot run when the app has no version", async () => {
    const { container, calls } = renderApp("/admin/access?app=app-1", {
      routes: { "GET /api/v1/admin/rbac": RBAC, "GET /api/v1/apps/app-1/releases": { items: [], next_page_token: null } },
      session: ADMIN,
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
      session: ADMIN,
    });
    expect(await screen.findByText("The app declares 3 permissions.")).toBeInTheDocument();
    await waitFor(() => { expect(screen.getByRole("combobox", { name: /^Version/u })).toHaveValue("r-1"); });
    await simulateGroup();
    expect(await screen.findByText("llm:default")).toBeInTheDocument();
    const asked = calls.filter((c) => c.url.endsWith("/gw/v1/admin/simulate")).map((c) => (c.body as { scope: string }).scope);
    expect(asked).toEqual(["llm:default", "store:notes", "view:staff"]);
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
      session: ADMIN,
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
    await userEvent.click(screen.getByRole("button", { name: "Check a single person" }));
    expect(screen.getByRole("radio", { name: "One person" })).toBeChecked();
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
