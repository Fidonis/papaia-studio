/** Clearances: listed, proposed, removed and decided with four eyes, like every power-granting document. */
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { clearanceSpec, ClearancesPage } from "../../src/features/admin/clearances/ClearancesPage";
import { NAVIGATION } from "../../src/layout/navigation";
import { axe, json, type Recorded, renderWithProviders, type Rendered, sessionWith } from "../utils";

const doc = (name: string, groups: string[], maxClass: string): Record<string, unknown> => ({ collection: "clearances", name, spec: { groups, max_class: maxClass }, version: 1, content_hash: "h", updated_at: "2026-12-20T08:00:00Z" });
const DOCS = [doc("hr", ["hr-team", "payroll"], "employee"), doc("lab", ["lab"], "personal")];
const change = (id: string, name: string, extra: Record<string, unknown> = {}): Record<string, unknown> => ({
  id,
  collection: "clearances",
  name,
  diff: `--- clearances/${name} (in force)\n+++ clearances/${name} (document)\n+max_class: confidential\n`,
  status: "pending",
  is_own: false,
  removal: false,
  proposed_at: "2026-12-21T09:00:00Z",
  decided_at: null,
  waiting_for: [],
  ...extra,
});

function open(routes: Record<string, unknown> = {}, roles: readonly string[] = ["platform_admin"]): Rendered {
  return renderWithProviders(<ClearancesPage />, {
    session: sessionWith(roles),
    path: "/admin/clearances",
    pattern: "/admin/clearances",
    routes: {
      "GET /api/v1/me": { four_eyes: "on" },
      "GET /api/v1/config/clearances": DOCS,
      "GET /api/v1/config-changes": { items: [], next_page_token: null },
      ...routes,
    },
  });
}

describe("the form of a clearance", () => {
  it("needs a valid name and at least one group", () => {
    expect(clearanceSpec("hr", " hr-team, payroll ,, ", "employee")).toEqual({ groups: ["hr-team", "payroll"], max_class: "employee" });
    expect(clearanceSpec("HR", "hr", "employee")).toBeNull();
    expect(clearanceSpec("hr", " , ", "employee")).toBeNull();
  });

  it("is a page of the administration for platform administrators", () => {
    const item = NAVIGATION.flatMap((s) => s.items).find((i) => i.id === "clearances");
    expect(item?.to).toBe("/admin/clearances");
    expect(item?.roles).toEqual(["platform_admin"]);
  });
});

describe("clearances", () => {
  it("lists the clearances in force with their groups and class, and what waits", async () => {
    const { container, calls } = open({
      "GET /api/v1/config-changes": { items: [change("c-1", "lab", { removal: true, diff: "-groups:\n- lab\n-max_class: personal\n" }), change("c-2", "quality")], next_page_token: null },
    });
    const table = await screen.findByRole("table", { name: "Clearances" });
    const hr = await within(table).findByRole("row", { name: /hr/u });
    expect(within(hr).getByText("hr-team, payroll")).toBeInTheDocument();
    expect(within(hr).getByText("In force")).toBeInTheDocument();
    const lab = within(table).getByRole("row", { name: /lab/u });
    expect(within(lab).getByText("Removal waiting")).toBeInTheDocument();
    // A new clearance waiting for its approval is listed before it is in force.
    const quality = within(table).getByRole("row", { name: /quality/u });
    expect(within(quality).getByText("Change waiting")).toBeInTheDocument();
    expect(within(quality).queryByRole("button")).toBeNull();
    const waiting = screen.getByRole("table", { name: "Proposed changes to clearances" });
    expect(within(waiting).getByRole("row", { name: /lab/u })).toHaveTextContent("Removal");
    // Only the changes of this collection are asked for, not a page of all of them.
    expect(calls.some((c) => c.url.includes("/config-changes") && c.url.includes("collection=clearances"))).toBe(true);
    // The explanation is there on demand only.
    const help = screen.getByText("How do clearances work?").closest("details");
    expect(help).not.toHaveAttribute("open");
    expect(await axe(container)).toHaveNoViolations();
  });

  it("says what applies without any clearance", async () => {
    open({ "GET /api/v1/config/clearances": [] });
    expect(await screen.findByText("Without a clearance the platform derives it from the catalog.")).toBeInTheDocument();
  });

  it("proposes a new clearance after a dry run; it waits for a second administrator", async () => {
    const sent: Recorded[] = [];
    open({
      "PUT /api/v1/config/clearances/quality": (req: Recorded) => {
        sent.push(req);
        const dry = req.url.includes("dry_run=true");
        return json({ collection: "clearances", name: "quality", changed: true, diff: "+max_class: confidential", status: dry ? "dry_run" : "pending_confirmation", change_id: dry ? null : "c-9" }, dry ? 200 : 202);
      },
    });
    await userEvent.click(await screen.findByRole("button", { name: "New clearance" }));
    const dialog = await screen.findByRole("dialog", { name: "New clearance" });
    await userEvent.type(within(dialog).getByRole("textbox", { name: /^Name/u }), "quality");
    await userEvent.type(within(dialog).getByRole("textbox", { name: /^Groups/u }), "qa, audit");
    await userEvent.selectOptions(within(dialog).getByRole("combobox", { name: /Highest data class/u }), "confidential");
    await userEvent.click(within(dialog).getByRole("button", { name: "Check change" }));
    await waitFor(() => { expect(within(dialog).getByRole("button", { name: "Apply" })).toBeEnabled(); });
    await userEvent.click(within(dialog).getByRole("button", { name: "Apply" }));
    await waitFor(() => { expect(sent).toHaveLength(2); });
    expect(sent[1]?.body).toEqual({ spec: { groups: ["qa", "audit"], max_class: "confidential" } });
  });

  it("changes a clearance with its values filled in", async () => {
    open();
    await userEvent.click(await screen.findByRole("button", { name: "Change “hr”" }));
    const dialog = await screen.findByRole("dialog", { name: "Change clearance “hr”" });
    expect(within(dialog).queryByRole("textbox", { name: /^Name/u })).toBeNull();
    expect(within(dialog).getByRole("textbox", { name: /^Groups/u })).toHaveValue("hr-team, payroll");
    expect(within(dialog).getByRole("combobox", { name: /Highest data class/u })).toHaveValue("employee");
  });

  it("proposes a removal, which stays in force until it is approved", async () => {
    const { calls } = open({
      "DELETE /api/v1/config/clearances/hr": json({ collection: "clearances", name: "hr", changed: true, diff: "-max_class: employee", status: "pending_confirmation", change_id: "c-3" }, 202),
    });
    await userEvent.click(await screen.findByRole("button", { name: "Remove “hr”" }));
    const dialog = await screen.findByRole("dialog", { name: "Remove clearance “hr”?" });
    expect(dialog).toHaveTextContent("It stays in force until the removal is approved.");
    await userEvent.click(within(dialog).getByRole("button", { name: "Remove" }));
    await waitFor(() => { expect(calls.some((c) => c.method === "DELETE" && c.url.endsWith("/api/v1/config/clearances/hr"))).toBe(true); });
    expect(await screen.findByText("The removal waits for an approval.")).toBeInTheDocument();
  });

  it("lets another administrator approve; the proposer cannot while four eyes are on", async () => {
    const { calls } = open({
      "GET /api/v1/config-changes": { items: [change("c-1", "lab", { removal: true }), change("c-2", "quality", { is_own: true })], next_page_token: null },
      "POST /api/v1/config-changes/c-1:approve": { ...change("c-1", "lab", { removal: true }), status: "approved" },
    });
    const own = await screen.findByRole("button", { name: "Approve “quality”" });
    expect(own).toBeDisabled();
    await userEvent.click(screen.getByRole("button", { name: "Approve “lab”" }));
    const dialog = await screen.findByRole("dialog");
    await userEvent.click(within(dialog).getByRole("button", { name: "Approve" }));
    await waitFor(() => { expect(calls.some((c) => c.method === "POST" && c.url.endsWith("/config-changes/c-1:approve"))).toBe(true); });
  });

  it("is not open to other roles", async () => {
    const { calls } = open({}, ["auditor"]);
    await waitFor(() => { expect(document.querySelector("[data-pk-state]")).not.toBeNull(); });
    expect(screen.queryByRole("table", { name: "Clearances" })).toBeNull();
    expect(calls.some((c) => c.url.includes("/config/clearances"))).toBe(false);
  });
});
