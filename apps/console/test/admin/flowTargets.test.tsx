/** Outgoing targets (ADR-0095): enabling a process for apps is a proposal without address, and a second person approves it. */
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { DataCatalogPage } from "../../src/features/admin/catalog/DataCatalogPage";
import { proposes } from "../../src/features/admin/catalog/targets/proposes";
import { groupList, startTargetSpec } from "../../src/features/admin/catalog/targets/TargetsPanel";
import { axe, json, type Recorded, renderWithProviders, type Rendered, sessionWith } from "../utils";

const REQUEST = { id: "5a0d2f4e-1111-4222-8333-444455556666", workflow: "Expenses", title: "Expenses", requested_by: "Erika Example", created_at: "2026-12-20T08:00:00Z" };
const doc = (name: string, spec: Record<string, unknown>): Record<string, unknown> => ({ collection: "egress-targets", name, spec, version: null, content_hash: "h", updated_at: null });
const DOCS = [
  doc("leave-request", { channel: "flow", target: "leave-request", workflow: "leave", mode: "start", max_class: "personal", audience_groups: ["hr"] }),
  doc("office", { channel: "mail", target: "office", recipients: ["office@example.com"], max_class: "internal", audience_groups: [] }),
];
const change = (name: string, diff: string): Record<string, unknown> => ({ id: "c-1", collection: "egress-targets", name, diff, status: "pending", is_own: true, proposed_at: "2026-12-20T09:00:00Z", decided_at: null, waiting_for: ["admin"] });
const WAITING = change("expenses", '+  "channel": "flow",\n+  "workflow": "Expenses"');

function open(query: string, routes: Record<string, unknown> = {}, roles: readonly string[] = ["platform_admin"]): Rendered {
  return renderWithProviders(<DataCatalogPage />, {
    session: sessionWith(roles),
    path: `/admin/integrations/catalog${query}`,
    pattern: "/admin/integrations/catalog",
    routes: {
      "GET /gw/v1/flow/enable-requests": { items: [REQUEST] },
      "GET /gw/v1/flow/processes": { state: "ready", items: [] },
      "GET /api/v1/config/egress-targets": DOCS,
      "GET /api/v1/config-changes": { items: [], next_page_token: null },
      ...routes,
    },
  });
}

describe("proposal of a start target", () => {
  it("names neither address nor connector and needs valid names", () => {
    expect(startTargetSpec("leave", "leave.v1", "personal", "hr, hr; office ")).toEqual({ channel: "flow", target: "leave", workflow: "leave.v1", mode: "start", max_class: "personal", audience_groups: ["hr", "office"] });
    expect(startTargetSpec("Leave", "leave", "internal", "")).toBeNull();
    expect(startTargetSpec("leave", "", "internal", "")).toBeNull();
    expect(groupList(" , ")).toEqual([]);
  });

  it("belongs to exactly the workflow its diff names", () => {
    const yaml = { collection: "egress-targets", name: "t-1", diff: "--- a\n+++ b\n+channel: flow\n+workflow: leave-long\n" };
    expect(proposes(yaml, "leave-long")).toBe(true);
    // Contained in the other name, in the key word, or nowhere: not proposed.
    for (const other of ["leave", "flow", "long"]) expect(proposes(yaml, other)).toBe(false);
    for (const line of ['+  "workflow": "leave",', "+workflow: 'leave'", "+  workflow: leave"]) expect(proposes({ ...yaml, diff: line }, "leave")).toBe(true);
    expect(proposes({ ...yaml, name: "leave", diff: "+max_class: internal" }, "leave")).toBe(true);
    expect(proposes({ ...yaml, name: "leave" }, "leave")).toBe(false);
    expect(proposes({ ...yaml, collection: "connectors" }, "leave-long")).toBe(false);
  });
});

describe("outgoing targets", () => {
  it("lists targets with their state and the open requests", async () => {
    const { container } = open("?tab=targets");
    const processes = await screen.findByRole("table", { name: "Workflows in papaia Flow" });
    const row = await within(processes).findByRole("row", { name: /leave-request/u });
    expect(within(row).getByText("Enabled")).toBeInTheDocument();
    expect(within(row).getByText("Start")).toBeInTheDocument();
    const requests = screen.getByRole("table", { name: "Open requests" });
    expect(within(requests).getByText("Erika Example")).toBeInTheDocument();
    // Mail and webhook targets are listed only; addresses stay out of sight.
    const others = screen.getByRole("table", { name: "Mail and other targets" });
    expect(within(others).getByText("office")).toBeInTheDocument();
    expect(within(others).queryByRole("button", { name: /edit|enable/iu })).toBeNull();
    expect(container.textContent).not.toContain("office@example.com");
    expect(await axe(container)).toHaveNoViolations();
  });

  it("opens the request of the task prefilled and proposes it for a second administrator", async () => {
    const sent: Recorded[] = [];
    let changes: unknown[] = [];
    open(`?tab=targets&request=${REQUEST.id}`, {
      "GET /api/v1/config-changes": () => json({ items: changes, next_page_token: null }),
      "PUT /api/v1/config/egress-targets/expenses": (req: Recorded) => {
        sent.push(req);
        const dry = req.url.includes("dry_run=true");
        if (!dry) changes = [WAITING];
        return json({ collection: "egress-targets", name: "expenses", changed: true, diff: "+ x", status: dry ? "dry_run" : "pending_confirmation", policy_id: null }, dry ? 200 : 202);
      },
    });
    const dialog = await screen.findByRole("dialog", { name: "Enable “Expenses” for apps" });
    expect(within(dialog).getByRole("textbox", { name: /^Name/u })).toHaveValue("expenses");
    expect(within(dialog).getByRole("textbox", { name: /^Identifier of the workflow/u })).toHaveValue("Expenses");
    await userEvent.selectOptions(within(dialog).getByRole("combobox", { name: /Highest data class/u }), "personal");
    await userEvent.type(within(dialog).getByRole("textbox", { name: /Who reads it there/u }), "finance");
    await userEvent.click(within(dialog).getByRole("button", { name: "Check change" }));
    await waitFor(() => { expect(within(dialog).getByRole("button", { name: "Apply" })).toBeEnabled(); });
    await userEvent.click(within(dialog).getByRole("button", { name: "Apply" }));
    // Not in force: it waits, and the request says so.
    expect(await screen.findByText("The change is waiting for approval by a second person.")).toBeInTheDocument();
    expect((await screen.findAllByText("Waiting for a second person")).length).toBeGreaterThan(0);
    // Closing leaves the address of the request behind, which the router does in its own time.
    await waitFor(() => { expect(screen.queryByRole("dialog")).toBeNull(); });
    expect(sent).toHaveLength(2);
    for (const { body } of sent) expect(body).toEqual({ spec: { channel: "flow", target: "expenses", workflow: "Expenses", mode: "start", max_class: "personal", audience_groups: ["finance"] } });
    await waitFor(() => { expect(screen.queryByRole("button", { name: "Propose enabling “Expenses”" })).toBeNull(); });
  });

  it("declines a request with a reason for the person who asked", async () => {
    let items = [REQUEST];
    const { calls } = open("?tab=targets", {
      "GET /gw/v1/flow/enable-requests": () => json({ items }),
      [`POST /gw/v1/flow/enable-requests/${REQUEST.id}/decline`]: () => {
        items = [];
        return new Response(null, { status: 204 });
      },
    });
    await userEvent.click(await screen.findByRole("button", { name: "Decline the request for “Expenses”" }));
    const dialog = await screen.findByRole("dialog", { name: "Decline the request for “Expenses”?" });
    await userEvent.click(within(dialog).getByRole("button", { name: "Decline" }));
    expect(await within(dialog).findByText("Give a reason.")).toBeInTheDocument();
    expect(calls.some((c) => c.method === "POST")).toBe(false);
    await userEvent.type(within(dialog).getByRole("textbox", { name: /Reason/u }), "Use the leave app.");
    await userEvent.click(within(dialog).getByRole("button", { name: "Decline" }));
    expect(await screen.findByText("Nobody is waiting for a workflow to be enabled.")).toBeInTheDocument();
    expect(calls.filter((c) => c.method === "POST").map((c) => c.body)).toEqual([{ reason: "Use the leave app." }]);
  });

  it("says when a request is dealt with, and stays quiet without Flow", async () => {
    open("?tab=targets&request=00000000-0000-4000-8000-000000000000", { "GET /gw/v1/flow/processes": { state: "stopped", items: [] } });
    expect(await screen.findByText("This request has already been dealt with.")).toBeInTheDocument();
    expect(await screen.findByText(/papaia Flow is stopped right now/u)).toBeInTheDocument();
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("an older gateway without requests shows one sentence, no error", async () => {
    open("?tab=targets", { "GET /gw/v1/flow/enable-requests": json({ title: "not found" }, 404), "GET /gw/v1/flow/processes": json({ title: "not found" }, 404) });
    expect(await screen.findByText("The requests are not available right now.")).toBeInTheDocument();
    expect(await screen.findByRole("table", { name: "Workflows in papaia Flow" })).toBeInTheDocument();
  });

  it("people who only read the catalog do not get the tab, integration administrators see requests only", async () => {
    const reader = open("", {}, ["auditor"]);
    expect(await screen.findByRole("tab", { name: "Databases" })).toBeInTheDocument();
    expect(screen.queryByRole("tab", { name: "Outgoing targets" })).toBeNull();
    reader.unmount();
    const { calls } = open("?tab=targets", {}, ["connector_admin"]);
    expect(await screen.findByText("Erika Example")).toBeInTheDocument();
    // They could only decline what they cannot enable: deciding is not offered.
    expect(screen.queryByRole("button", { name: /^(?:Propose|Decline)/u })).toBeNull();
    expect(screen.getByText("Only platform administrators see and change the targets.")).toBeInTheDocument();
    expect(calls.some((c) => c.url.includes("/config"))).toBe(false);
  });
});
