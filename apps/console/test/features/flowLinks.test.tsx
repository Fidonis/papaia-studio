/**
 * "Prozesse": the links between apps and papaia Flow, derived from the release.
 * The overview filters by direction and workflow, links into Flow's console only
 * over https, and "Ablauf anfragen" uses the enabling request of ADR-0092.
 */
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { fieldLine, filterRows, libraryUrl, runUrl, workflowsOf, workflowUrl, type AppFlowLinks, type FlowLink } from "../../src/features/processes/links";
import { axe, renderApp, sessionWith } from "../utils";

function link(overrides: Partial<FlowLink>): FlowLink {
  return {
    kind: "start",
    direction: "app_starts",
    target: "leave",
    workflow: "leave-request",
    enabled: true,
    mode: "start",
    runs_as: "person",
    table: null,
    step: null,
    table_class: null,
    max_class: "internal",
    reads_runs: true,
    fields: [],
    ...overrides,
  };
}

const LEAVE: AppFlowLinks = {
  app_id: "11111111-1111-4111-8111-111111111111",
  slug: "leave",
  name: "Leave requests",
  release_id: "22222222-2222-4222-8222-222222222222",
  release_number: 3,
  manifest_only: false,
  links: [link({ fields: [{ name: "days", source: "typed", column: null, label: "Days" }] })],
};

const ORDERS: AppFlowLinks = {
  app_id: "33333333-3333-4333-8333-333333333333",
  slug: "orders",
  name: "Driver orders",
  release_id: "44444444-4444-4444-8444-444444444444",
  release_number: 1,
  manifest_only: false,
  links: [
    link({ kind: "handover", target: "order-approval", workflow: null, enabled: false, table: "orders", table_class: "personal", reads_runs: false, fields: [{ name: "customer", source: "column", column: "customer", label: null }, { name: "order_link", source: "link", column: null, label: null }] }),
    link({ kind: "assign", direction: "flow_uses", target: null, workflow: null, enabled: false, runs_as: "run_person", table: "orders", table_class: "personal", reads_runs: false, fields: [{ name: "person", source: "person", column: null, label: null }] }),
  ],
};

const PROCESSES = {
  state: "ready",
  console: "https://flow.example",
  items: [
    { workflow: "leave-request", title: { de: "Urlaub", en: "Leave" }, description: null, target: "leave", requested: false, declined: null, fields: [], unsupported: [] },
    { workflow: "purchase", title: { de: "Einkauf", en: "Purchase" }, description: null, target: null, requested: false, declined: null, fields: [], unsupported: [] },
  ],
};

describe("addresses of Flow's console", () => {
  it("links a workflow and a run only below an https console", () => {
    expect(workflowUrl("https://flow.example/", "leave-request")).toBe("https://flow.example/workflows/leave-request/versions");
    expect(workflowUrl("http://flow.example", "leave-request")).toBeNull();
    expect(workflowUrl("https://flow.example", "../admin")).toBeNull();
    expect(workflowUrl("https://flow.example?x=1", "leave")).toBeNull();
    expect(workflowUrl(null, "leave")).toBeNull();
    expect(runUrl("https://flow.example", 42)).toBe("https://flow.example/runs/42");
    expect(runUrl("https://flow.example", "42/../x")).toBeNull();
    expect(libraryUrl("https://flow.example")).toBe("https://flow.example/workflows");
  });

  it("words the data that goes over and filters the overview", () => {
    const words = { typed: "typed", link: "link", person: "person" };
    const [handover] = ORDERS.links;
    const [start] = LEAVE.links;
    if (handover === undefined || start === undefined) throw new Error("no link");
    expect(fieldLine(handover, words)).toBe("customer ← orders.customer, order_link ← link");
    expect(fieldLine(start, words)).toBe("days (Days)");
    expect(filterRows([LEAVE, ORDERS], { query: "", direction: "flow_uses", workflow: "" })).toHaveLength(1);
    expect(filterRows([LEAVE, ORDERS], { query: "driver", direction: "", workflow: "" })).toHaveLength(2);
    expect(filterRows([LEAVE, ORDERS], { query: "", direction: "", workflow: "leave-request" })).toHaveLength(1);
    expect(workflowsOf([LEAVE, ORDERS])).toEqual(["leave-request", "order-approval"]);
  });
});

describe("processes overview", () => {
  it("lists which apps use which workflows, in which direction, and filters them", async () => {
    const { container } = renderApp("/processes", {
      routes: { "GET /api/v1/flow-links": [LEAVE, ORDERS], "GET /gw/v1/flow/processes": PROCESSES },
      session: sessionWith(["platform_admin"]),
    });
    const table = await screen.findByRole("table");
    expect(within(table).getAllByRole("row")).toHaveLength(4);
    const flowLink = await within(table).findByRole("link", { name: /Open workflow leave-request in papaia Flow/u });
    expect(flowLink).toHaveAttribute("href", "https://flow.example/workflows/leave-request/versions");
    expect(flowLink).toHaveAttribute("target", "_blank");
    expect(within(table).getByText("not enabled yet")).toBeInTheDocument();
    expect(within(table).getByText("set in papaia Flow")).toBeInTheDocument();
    expect(within(table).getAllByText("App starts workflow")).toHaveLength(2);
    expect(await axe(container)).toHaveNoViolations();
    await userEvent.selectOptions(screen.getByLabelText("Direction"), "flow_uses");
    expect(within(screen.getByRole("table")).getAllByRole("row")).toHaveLength(2);
    expect(within(screen.getByRole("table")).getByText("Workflow uses app")).toBeInTheDocument();
  });

  it("asks for an existing workflow with the enabling request and describes a missing one", async () => {
    const { calls, container } = renderApp("/processes", {
      routes: {
        "GET /api/v1/flow-links": [],
        "GET /gw/v1/flow/processes": PROCESSES,
        "POST /gw/v1/flow/enable-requests": { state: "requested" },
      },
      session: sessionWith(["platform_admin"]),
    });
    expect(await screen.findByText("No app uses a workflow that matches the selection.")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Request a workflow" }));
    const dialog = await screen.findByRole("dialog", { name: "Request a workflow" });
    // Only the workflow without a target is offered.
    const select = within(dialog).getByLabelText("Existing workflow");
    expect(within(select).getAllByRole("option").map((o) => o.textContent)).toEqual(["Choose a workflow", "Purchase"]);
    await userEvent.selectOptions(select, "purchase");
    await userEvent.click(within(dialog).getByRole("button", { name: "Request enabling" }));
    expect(await screen.findByText("Requested. The platform administration gets a task.")).toBeInTheDocument();
    const posted = calls.find((c) => c.method === "POST" && c.url.includes("/gw/v1/flow/enable-requests"));
    expect(posted?.body).toEqual({ workflow: "purchase" });
    expect(within(dialog).getByRole("link", { name: "Workflows in papaia Flow" })).toHaveAttribute("href", "https://flow.example/workflows");
    expect(await axe(container)).toHaveNoViolations();
  });
});
