/**
 * Tool changes for data owners (F2): current and proposed values side by
 * side, approval only for data owners and never for their own proposal.
 */
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { PLATFORM_ROLES } from "../../src/features/admin/permissions";
import { changedFields } from "../../src/features/admin/catalog/ToolChangesPage";
import { visibleNavigation } from "../../src/layout/navigation";
import { axe, renderApp, sessionWith } from "../utils";

const CHANGE = {
  connector: "hr",
  tool: "staff",
  current: { access: "read", data_class: "employee", required_groups: ["hr"] },
  proposed: { access: "read", data_class: "internal", required_groups: [] },
  proposed_by_name: "Cora Admin",
  proposed_at: "2026-11-19T10:00:00Z",
  mine: false,
};

describe("tool changes", () => {
  it("names what changes", () => {
    expect(changedFields(CHANGE)).toEqual(["data_class", "required_groups"]);
  });

  it("is in the menu for data owners", () => {
    const ids = visibleNavigation([PLATFORM_ROLES.dataOwner], 1, () => true).flatMap((s) => s.items.map((i) => i.id));
    expect(ids).toContain("tool-changes");
    expect(visibleNavigation([], 3, () => true).flatMap((s) => s.items.map((i) => i.id))).not.toContain("tool-changes");
  });

  it("lets a data owner approve after seeing both values", async () => {
    const { calls, container } = renderApp("/admin/tool-changes", {
      routes: {
        "GET /api/v1/tool-changes": [CHANGE, { ...CHANGE, tool: "salaries", mine: true }],
        "POST /api/v1/connectors/hr/tools/staff:approve-change": { name: "staff" },
      },
      session: sessionWith([PLATFORM_ROLES.dataOwner], 1),
    });
    const table = await screen.findByRole("table", { name: "Function changes waiting for a data owner" });
    expect((await within(table).findAllByText("Cora Admin")).length).toBe(2);
    expect(within(table).getByText("Your proposal")).toBeInTheDocument();
    expect(within(table).getAllByRole("button", { name: /^Approve/u })).toHaveLength(1);
    await userEvent.click(within(table).getByRole("button", { name: "Approve: hr/staff" }));
    const dialog = await screen.findByRole("dialog", { name: "Approve function change" });
    expect(within(dialog).getByText("everyone")).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("button", { name: "Approve" }));
    await waitFor(() => {
      expect(calls.some((c) => c.method === "POST" && c.url.endsWith("staff:approve-change"))).toBe(true);
    });
    expect(await screen.findByText("Change approved.")).toBeInTheDocument();
    expect(await axe(container)).toHaveNoViolations();
  });

  it("shows the list without approval to catalog readers", async () => {
    renderApp("/admin/tool-changes", {
      routes: { "GET /api/v1/tool-changes": [CHANGE] },
      session: sessionWith([PLATFORM_ROLES.connectorAdmin], 1),
    });
    const table = await screen.findByRole("table", { name: "Function changes waiting for a data owner" });
    expect(await within(table).findByText("hr/staff")).toBeInTheDocument();
    expect(within(table).queryByRole("button", { name: /Approve/u })).not.toBeInTheDocument();
    expect(screen.getByText("Only data owners can approve function changes.")).toBeInTheDocument();
  });
});
