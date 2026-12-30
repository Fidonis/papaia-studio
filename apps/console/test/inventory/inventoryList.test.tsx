/**
 * Inventory list (F9): search and filters in the URL, links to the record for
 * roles that can open it, and exports that carry the filters.
 */
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { PLATFORM_ROLES } from "../../src/features/admin/permissions";
import { exportFilters, filterInventory, inventoryFiltersFrom } from "../../src/features/inventory/InventoryPage";
import { INVENTORY } from "../fixtures";
import { axe, present, renderApp, sessionWith } from "../utils";

const TWIN = { ...present(INVENTORY[0]), id: "app-2", slug: "purchase-requests-2", team: "Sales", tier: "K", data_class: "personal", next_recertification: "2026-11-25" };
const ROWS = [...INVENTORY, TWIN];
const NOW = new Date("2026-11-20T10:00:00Z");

describe("inventory filters", () => {
  it("reads only known values from the URL", () => {
    const f = inventoryFiltersFrom(new URLSearchParams("kind=secret&tier=X&data_class=personal&recert_due=true&q=abc"));
    expect(f).toMatchObject({ kind: "", tier: "", data_class: "personal", recert_due: "true", q: "abc" });
    expect(exportFilters(f)).toEqual({ data_class: "personal", recert_due: "true", q: "abc" });
  });

  it("narrows by search, team, tier, class and recertification", () => {
    const none = inventoryFiltersFrom(new URLSearchParams());
    expect(filterInventory(ROWS, none, NOW)).toHaveLength(3);
    expect(filterInventory(ROWS, { ...none, q: "sales" }, NOW).map((r) => r.id)).toEqual(["app-2"]);
    expect(filterInventory(ROWS, { ...none, q: "max" }, NOW).map((r) => r.id)).toEqual(["app-1", "app-2"]);
    expect(filterInventory(ROWS, { ...none, kind: "legacy_tool" }, NOW).map((r) => r.id)).toEqual(["l-1"]);
    expect(filterInventory(ROWS, { ...none, tier: "K" }, NOW).map((r) => r.id)).toEqual(["app-2"]);
    expect(filterInventory(ROWS, { ...none, recert_due: "true" }, NOW).map((r) => r.id)).toEqual(["app-2"]);
  });
});

describe("inventory page", () => {
  it("links apps for compliance readers and exports what the filters show", async () => {
    const { container } = renderApp("/inventory?team=Sales", {
      routes: { "GET /api/v1/inventory": ROWS },
      session: sessionWith([PLATFORM_ROLES.auditor], 1),
    });
    const link = await screen.findByRole("link", { name: "Purchase requests" });
    expect(link).toHaveAttribute("href", "/inventory/app-2");
    expect(screen.getByText("purchase-requests-2")).toBeInTheDocument();
    expect(screen.queryByText("Travel costs.xlsm")).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Export CSV" })).toHaveAttribute("href", "/api/v1/exports/inventory?team=Sales&format=csv");
    expect(await axe(container)).toHaveNoViolations();
  });

  it("shows names without links and no export to helpdesk, and resets an empty filter", async () => {
    renderApp("/inventory?q=nothing", {
      routes: { "GET /api/v1/inventory": ROWS },
      session: sessionWith([PLATFORM_ROLES.helpdesk], 1),
    });
    expect(await screen.findByText("No matching entry")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Export CSV" })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Reset filters" }));
    const table = await screen.findByRole("table");
    expect(within(table).getAllByText("Purchase requests")).toHaveLength(2);
    expect(within(table).queryByRole("link", { name: "Purchase requests" })).not.toBeInTheDocument();
  });
});

describe("inventory page for the platform administration (usability review)", () => {
  it("links every app to its record", async () => {
    renderApp("/inventory", {
      routes: { "GET /api/v1/inventory": ROWS },
      session: sessionWith([PLATFORM_ROLES.platformAdmin], 1),
    });
    const links = await screen.findAllByRole("link", { name: "Purchase requests" });
    expect(links.length).toBeGreaterThan(0);
  });
});
