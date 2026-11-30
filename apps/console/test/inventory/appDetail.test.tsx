/**
 * App detail in the inventory: links from the security center and the data
 * flow view land here, and containment is offered only to the roles that may
 * use it.
 */
import { screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { PLATFORM_ROLES } from "../../src/features/admin/permissions";
import { axe, renderApp, sessionWith } from "../utils";

const APP = {
  created_at: "2026-10-01T00:00:00Z",
  criticality: "high",
  current_release_id: "r-2",
  data_class: "personal",
  description: "Holiday planning",
  emergency_contact: "it-oncall@example.org",
  forked_from_app_id: null,
  id: "app-1",
  last_used_at: "2026-11-13T09:00:00Z",
  name: "Holiday planner",
  next_recert_due_at: null,
  reach: "org",
  seasonal: false,
  slug: "holiday",
  state: "active",
  team: "People",
  tier: "H",
};

const RELEASE = { app_id: "app-1", approved_scopes: ["view:staff"], commit_sha: "c", created_at: "2026-11-01T00:00:00Z", data_class: "personal", diff: null, digest: "d", id: "r-2", number: 2, promoted_at: "2026-11-02T00:00:00Z", reviewed: true, risk: null, sampled: false, status: "promoted", tier: "H" };

const ROUTES = {
  "GET /api/v1/apps/app-1": APP,
  "GET /api/v1/apps/app-1/releases": { items: [RELEASE], next_page_token: null },
  "GET /api/v1/apps/app-1/data-flows": { app_id: "app-1", label_ceiling: "personal", name: "Holiday planner", release_id: "r-2", slug: "holiday", sources: [], warnings: [], sinks: [] },
  "GET /api/v1/admin/security-events": { items: [], next_page_token: null },
};

describe("inventory app detail", () => {
  it("shows facts, the current release with its approved scopes and has no axe violations", async () => {
    const { container } = renderApp("/inventory/app-1", { routes: ROUTES, session: sessionWith([PLATFORM_ROLES.inventoryAdmin], 2) });
    expect(await screen.findByRole("heading", { level: 1, name: "Holiday planner" })).toBeInTheDocument();
    expect(await screen.findByText("view:staff")).toBeInTheDocument();
    expect(screen.getByText("Current")).toBeInTheDocument();
    expect(screen.getByText("it-oncall@example.org")).toBeInTheDocument();
    // Inventory administrators may simulate access but not switch apps off.
    expect(screen.getByRole("link", { name: "Simulate access" })).toHaveAttribute("href", "/admin/access?app=app-1");
    expect(screen.queryByRole("link", { name: "Switch app off" })).not.toBeInTheDocument();
    expect(await axe(container)).toHaveNoViolations();
  });

  it("offers the kill switch to the kill-switch role", async () => {
    renderApp("/inventory/app-1", { routes: ROUTES, session: sessionWith([PLATFORM_ROLES.killswitch, PLATFORM_ROLES.platformAdmin], 2) });
    expect(await screen.findByRole("link", { name: "Switch app off" })).toHaveAttribute("href", "/admin/emergency-stop?level=app&target=app-1");
  });
});
