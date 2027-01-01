/**
 * "Prozesse": the links between apps and papaia Flow, derived from the release.
 * The overview filters by direction and workflow, links into Flow's console only
 * over https, and "Ablauf anfragen" uses the enabling request of ADR-0092.
 */
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { fieldLine, filterRows, libraryUrl, runUrl, titlesOf, usesAsked, usesFor, wishText, workflowsOf, workflowUrl, type AppFlowLinks, type FlowLink } from "../../src/features/processes/links";
import { axe, json, renderApp, sessionWith } from "../utils";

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

describe("names of workflows", () => {
  it("reads titles by workflow and by start target, in the locale, else in German", () => {
    const items = [
      { workflow: "leave-request", title: { de: "Urlaub", en: "Leave" }, description: null, target: "leave", requested: false, fields: [], unsupported: [] },
      { workflow: "travel", title: { de: "Reise", en: " " }, description: null, target: null, requested: false, fields: [], unsupported: [] },
      { workflow: "blank", title: { de: "", en: "" }, description: null, target: null, requested: false, fields: [], unsupported: [] },
    ];
    const titles = titlesOf(items, "en");
    expect(titles.get("leave-request")).toBe("Leave");
    expect(titles.get("leave")).toBe("Leave");
    expect(titles.get("travel")).toBe("Reise");
    expect(titles.has("blank")).toBe(false);
    expect(titlesOf(undefined, "de").size).toBe(0);
  });
});

describe("the text of a request", () => {
  const words = { app: "App", inputs: "In", outputs: "Out", note: "Note" };
  it("names the app only when there is one", () => {
    expect(wishText({ app: "Orders", inputs: "a", outputs: "", note: "" }, words)).toBe("App: Orders\nIn: a\nOut: –\nNote: –");
    expect(wishText({ app: " ", inputs: "", outputs: "", note: "" }, words)).toBe("In: –\nOut: –\nNote: –");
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
    // The title from Flow, not the technical name; that one stays as a tooltip.
    const flowLink = await within(table).findByRole("link", { name: /Open workflow Leave in papaia Flow/u });
    expect(within(flowLink).getByText("Leave")).toHaveAttribute("title", "leave-request");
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
    // Who decides: the platform administration for an existing workflow, papaia Flow for a new one.
    expect(within(dialog).getByRole("heading", { name: "The workflow exists" })).toBeInTheDocument();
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

const USES = {
  state: "ready",
  console: "https://flow.example",
  apps: {
    [ORDERS.app_id]: {
      uses: [
        { workflow: "dispatch", title: "Fahraufträge verteilen", status: "active", has_active: true, serves_step: false, assigns: "fixed" },
        { workflow: "any-order", title: "any-order", status: "draft", has_active: false, serves_step: false, assigns: "run" },
        { workflow: "check", title: "Prüfen", status: "active", has_active: true, serves_step: true, assigns: null },
      ],
      truncated: true,
    },
  },
};

describe("workflows that use an app, from Flow (ADR-0123)", () => {
  it("asks Flow only about links it decides, and picks the workflows per link", () => {
    expect(usesAsked(LEAVE)).toBeNull();
    expect(usesAsked(ORDERS)).toEqual({ id: ORDERS.app_id, slug: "orders", serves: false, assigns: true });
    const [handover, assign] = ORDERS.links;
    if (handover === undefined || assign === undefined) throw new Error("no link");
    const answer = USES as Parameters<typeof usesFor>[2];
    expect(usesFor(assign, ORDERS.app_id, answer)).toMatchObject({ state: "ready", truncated: true, uses: [{ workflow: "dispatch" }, { workflow: "any-order" }] });
    expect(usesFor({ ...assign, kind: "task" }, ORDERS.app_id, answer)).toMatchObject({ uses: [{ workflow: "check" }] });
    // A link the app decides, an older Flow and no answer keep the earlier words.
    expect(usesFor(handover, ORDERS.app_id, answer)).toEqual({ state: "earlier" });
    expect(usesFor(assign, ORDERS.app_id, { state: "unsupported", apps: {}, console: null })).toEqual({ state: "earlier" });
    expect(usesFor(assign, ORDERS.app_id, undefined)).toEqual({ state: "earlier" });
  });

  it("names them in the overview with one call, linked into Flow's console", async () => {
    const { calls, container } = renderApp("/processes", {
      routes: { "GET /api/v1/flow-links": [LEAVE, ORDERS], "GET /gw/v1/flow/processes": PROCESSES, "POST /gw/v1/flow/app-uses": USES },
      session: sessionWith(["platform_admin"]),
    });
    const table = await screen.findByRole("table");
    const dispatch = await within(table).findByRole("link", { name: /Open workflow Fahraufträge verteilen in papaia Flow/u });
    expect(dispatch).toHaveAttribute("title", "dispatch");
    expect(within(table).queryByText(/\(dispatch\)/u)).toBeNull();
    expect(dispatch).toHaveAttribute("href", "https://flow.example/workflows/dispatch/versions");
    expect(within(table).getByText("the app is known only while it runs")).toBeInTheDocument();
    expect(within(table).getByText("not active")).toBeInTheDocument();
    expect(within(table).getByText("There are more workflows; papaia Flow shows at most 200.")).toBeInTheDocument();
    // The step served by the app belongs to another kind of link.
    expect(within(table).queryByText(/Prüfen/u)).toBeNull();
    expect(within(table).queryByText("set in papaia Flow")).toBeNull();
    const asked = calls.filter((c) => c.method === "POST" && c.url.includes("/gw/v1/flow/app-uses"));
    expect(asked.map((c) => c.body)).toEqual([{ apps: [{ id: ORDERS.app_id, slug: "orders", serves: false, assigns: true }] }]);
    expect(await axe(container)).toHaveNoViolations();
  });

  it.each([
    ["an older Flow", { state: "unsupported", apps: {}, console: null }],
    ["Flow not there", { state: "absent", apps: {}, console: null }],
    ["an older gateway", json({ detail: "Not Found" }, 404)],
  ])("%s: the earlier words, no error", async (_, answer) => {
    renderApp("/processes", {
      routes: { "GET /api/v1/flow-links": [ORDERS], "GET /gw/v1/flow/processes": PROCESSES, "POST /gw/v1/flow/app-uses": answer },
      session: sessionWith(["platform_admin"]),
    });
    const table = await screen.findByRole("table");
    expect(await within(table).findByText("set in papaia Flow")).toBeInTheDocument();
    expect(document.querySelector("[role=alert]")).toBeNull();
  });
});

const MINE = {
  state: "ready",
  open_max: 20,
  console: "https://flow.example",
  items: [
    { id: "9", title: "Reisekosten", description: "", app_id: LEAVE.app_id, state: "declined", reason: "Gibt es schon: travel", workflow: null, created_at: "2027-01-01T09:00:00+00:00", decided_at: "2027-01-01T10:00:00+00:00" },
    { id: "8", title: "Urlaub", description: "", app_id: null, state: "done", reason: null, workflow: { name: "leave-request", title: "Urlaub beantragen" }, created_at: "2026-12-30T09:00:00+00:00", decided_at: null },
    { id: "7", title: "Geheim", description: "", app_id: null, state: "done", reason: null, workflow: null, created_at: null, decided_at: null },
  ],
};

describe("requests for a workflow (ADR-0123)", () => {
  it("sends a missing workflow to Flow and shows what became of the requests", async () => {
    const { calls, container } = renderApp("/processes", {
      routes: {
        "GET /api/v1/flow-links": [],
        "GET /gw/v1/flow/processes": PROCESSES,
        "GET /gw/v1/flow/workflow-requests": MINE,
        "POST /gw/v1/flow/workflow-requests": json({ id: "10", state: "open" }, 201),
        "GET /api/v1/apps": { items: [{ id: LEAVE.app_id, name: "Leave requests" }], next_page_token: null },
      },
      session: sessionWith(["platform_admin"]),
    });
    // The page lists the person's requests with state and reason.
    const mine = await screen.findByRole("region", { name: "My requests" });
    expect(within(mine).getByText("Reason: Gibt es schon: travel")).toBeInTheDocument();
    expect(within(mine).getByRole("link", { name: "Urlaub beantragen" })).toHaveAttribute("href", "https://flow.example/workflows/leave-request/versions");
    expect(within(mine).getByText("Done. You cannot open the workflow itself in papaia Flow.")).toBeInTheDocument();
    // The app a request came from, by name.
    expect(within(mine).getByText("For the app Leave requests")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Request a workflow" }));
    const dialog = await screen.findByRole("dialog", { name: "Request a workflow" });
    const send = await within(dialog).findByRole("button", { name: "Send request" });
    expect(send).toBeDisabled();
    expect(within(dialog).queryByRole("button", { name: "Copy text" })).toBeNull();
    await userEvent.type(within(dialog).getByRole("textbox", { name: /^Title/u }), "Reisekosten abrechnen");
    await userEvent.type(within(dialog).getByRole("textbox", { name: /What the workflow gets/u }), "Beleg");
    await userEvent.click(send);
    expect(await screen.findByText("Request sent. The administration of papaia Flow decides on it.")).toBeInTheDocument();
    const posted = calls.filter((c) => c.method === "POST" && c.url.includes("/gw/v1/flow/workflow-requests"));
    expect(posted).toHaveLength(1);
    const body = posted[0]?.body as { title: string; description: string; key: string; app?: unknown };
    expect(body.title).toBe("Reisekosten abrechnen");
    expect(body.description).toContain("What the workflow gets: Beleg");
    expect(body.key).toMatch(/^[0-9a-f-]{36}$/u);
    expect(body.app).toBeUndefined();
    expect(within(dialog).getByRole("textbox", { name: /^Title/u })).toHaveValue("");
    expect(await axe(container)).toHaveNoViolations();
  });

  it.each([
    ["an older Flow", { state: "unsupported", items: [], open_max: 0, console: null }],
    ["an older gateway", json({ detail: "Not Found" }, 404)],
  ])("%s: the text to copy, as before", async (_, answer) => {
    renderApp("/processes", {
      routes: { "GET /api/v1/flow-links": [], "GET /gw/v1/flow/processes": PROCESSES, "GET /gw/v1/flow/workflow-requests": answer },
      session: sessionWith(["platform_admin"]),
    });
    await screen.findByText("No app uses a workflow that matches the selection.");
    expect(screen.queryByRole("region", { name: "My requests" })).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Request a workflow" }));
    const dialog = await screen.findByRole("dialog", { name: "Request a workflow" });
    expect(await within(dialog).findByRole("button", { name: "Copy text" })).toBeInTheDocument();
    expect(within(dialog).queryByRole("button", { name: "Send request" })).toBeNull();
  });

  it("falls back to the text to copy when Flow turns out not to take requests", async () => {
    renderApp("/processes", {
      routes: {
        "GET /api/v1/flow-links": [],
        "GET /gw/v1/flow/processes": PROCESSES,
        "GET /gw/v1/flow/workflow-requests": { ...MINE, items: [] },
        "POST /gw/v1/flow/workflow-requests": json({ ok: false, error: { code: "not_found", message_key: "gateway.flow_requests_unsupported", reason_codes: ["flow_requests_unsupported"] } }, 404),
      },
      session: sessionWith(["platform_admin"]),
    });
    await userEvent.click(await screen.findByRole("button", { name: "Request a workflow" }));
    const dialog = await screen.findByRole("dialog", { name: "Request a workflow" });
    await userEvent.type(await within(dialog).findByRole("textbox", { name: /^Title/u }), "Urlaub");
    await userEvent.click(within(dialog).getByRole("button", { name: "Send request" }));
    expect(await within(dialog).findByText("This papaia Flow does not take requests yet. Copy the text and pass it on.")).toBeInTheDocument();
    expect(within(dialog).getByRole("button", { name: "Copy text" })).toBeInTheDocument();
    expect(within(dialog).queryByRole("alert")).toBeNull();
  });
});
