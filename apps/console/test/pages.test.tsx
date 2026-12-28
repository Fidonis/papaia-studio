/**
 * Route-level tests: every screen renders with realistic data, has a single
 * page heading and no axe violations; key governance interactions work.
 */
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { ROLES } from "../src/api/types";
import { PLATFORM_ROLES } from "../src/features/admin/permissions";
import {
  APP,
  CATALOG_APP,
  COMMITS,
  CONNECTORS,
  DRAFT,
  IMPACT,
  INVENTORY,
  KILLS,
  METRICS,
  page,
  POLICIES,
  PRESETS,
  QUALIFICATION,
  QUIZ,
  REVIEWS,
  SUBJECT_REQUESTS,
  TOOLS,
  TRAIL,
  WORKS_COUNCIL,
} from "./fixtures";
import { axe, json, LAUNCH, present, renderApp, SESSION, sessionWith } from "./utils";

const ALL_ROLES = sessionWith(Object.values(ROLES), 4);

const ROUTES: Record<string, unknown> = {
  "GET /api/v1/apps/facets": { departments: ["Finance"], data_sources: ["ERP"], purposes: ["Approvals"], teams: ["Purchasing"], tiers: ["T"], data_classes: ["internal"] },
  "GET /api/v1/apps/catalog": page([CATALOG_APP]),
  "GET /api/v1/apps": page([APP]),
  "GET /api/v1/apps/app-1": APP,
  "GET /api/v1/apps/similar": { items: [{ id: "app-1", slug: "purchase-requests", name: "Purchase requests", description: "Collect and approve purchase requests", purpose: null, team: "Purchasing", tier: "T", score: 0.8, matched_terms: ["approvals"] }], legacy_tools: 0 },
  "GET /api/v1/apps/app-1/commits": page(COMMITS),
  "GET /api/v1/apps/app-1/releases": page([]),
  "GET /api/v1/apps/app-1/drafts/current": DRAFT,
  "GET /api/v1/apps/app-1/drafts/d-1/files": { path: "index.html", content: "<h1>Hello</h1>", content_b64: "", sha256: "b".repeat(64), size: 14, commit_id: "c2", head_commit_id: "c2" },
  "GET /api/v1/apps/purchase-requests/launch": LAUNCH,
  "GET /api/v1/me": { sub: "u-erika", tenant: "default", roles: [], groups: ["Purchasing"], qualification: { level: "Q2", maintenance_level: "Q2", state: "valid" } },
  "GET /api/v1/reviews": page(REVIEWS),
  "GET /api/v1/inventory": INVENTORY,
  "GET /api/v1/qualifications/self": QUALIFICATION,
  "GET /api/v1/quiz/m-q2": QUIZ,
  "GET /api/v1/connectors": CONNECTORS,
  "GET /api/v1/connectors/erp/tools": TOOLS,
  "GET /api/v1/views": [{ id: "v1", name: "Open orders", data_class: "internal", k_min: 5, aggregating: true, enabled: true, owner_sub: "u-1", params: { region: "string" }, purpose: "Order overview", definition: {}, required_groups: [], created_at: "2026-10-01T00:00:00Z" }],
  "GET /api/v1/policies": page(POLICIES),
  "GET /api/v1/presets": PRESETS,
  "GET /api/v1/killswitches": page(KILLS),
  "GET /api/v1/llm-models": [{ id: "m1", alias: "default", backends: [{ name: "local-vllm" }], location: "local", max_class: "special", enabled: true, required_groups: [], created_at: "2026-10-01T00:00:00Z" }],
  "GET /api/v1/quotas": [{ id: "q1", scope: "team", target: "Purchasing", kind: "llm_tokens", limit: 1000, used: 250, period: "month", enforced_by: "gateway" }],
  "GET /api/v1/compliance/works-council": WORKS_COUNCIL,
  "GET /api/v1/subjects/requests": SUBJECT_REQUESTS,
  "GET /api/v1/subjects/requests/s-1": { ...SUBJECT_REQUESTS[0], results: [], own_lists: [] },
  "GET /api/v1/subjects/requests/s-2": { ...SUBJECT_REQUESTS[1], results: [], own_lists: [] },
  "GET /api/v1/trail": { items: TRAIL, next_after_seq: null },
  "GET /api/v1/trail/verify": { ok: true, checked: 2, first_invalid_seq: null, anchor_day: "2026-11-14", last_seq: 2, last_hash: "b".repeat(64) },
  "GET /api/v1/reports/metrics": METRICS,
  "GET /api/v1/platform-sources": [],
};

describe.each([
  ["/catalog", "App catalog"],
  ["/apps", "My apps"],
  ["/apps/new", "New app"],
  ["/apps/app-1/versions", "Versions"],
  ["/build/app-1", "Edit Purchase requests"],
  ["/reviews", "Reviews"],
  ["/inventory", "App inventory"],
  ["/qualification", "My qualification"],
  ["/qualification/quiz/m-q2", "Quiz"],
  ["/admin", "Overview"],
  ["/admin/emergency-stop", "Emergency stop"],
  ["/admin/integrations/catalog", "Data directory"],
  ["/admin/integrations", "Integrations"],
  ["/admin/policies", "Policies and presets"],
  ["/compliance/works-council", "Works council"],
  ["/compliance/privacy", "Data protection"],
  ["/compliance/audit", "Audit log"],
  ["/compliance/metrics", "Metrics"],
  ["/about/manager-visibility", "What can my manager see?"],
  ["/does-not-exist", "Not found or not permitted"],
])("%s", (path, heading) => {
  it("renders its heading, sets the document title and has no axe violations", async () => {
    const { container } = renderApp(path, { routes: ROUTES, session: ALL_ROLES });
    expect(await screen.findByRole("heading", { level: 1, name: heading })).toBeInTheDocument();
    await waitFor(() => {
      expect(screen.queryByRole("status", { name: "" })?.textContent ?? "").not.toBe("Loading …");
    });
    expect(document.title).toBe(`${heading} – papaia Studio`);
    expect(screen.getAllByRole("heading", { level: 1 })).toHaveLength(1);
    expect(await axe(container)).toHaveNoViolations();
  });
});

describe("shell", () => {
  it("shows the sign-in link when no session exists", async () => {
    renderApp("/catalog?x=1", { routes: { "GET /gw/v1/session": json({}, 401) } });
    const link = await screen.findByRole("link", { name: "Sign in" });
    expect(link).toHaveAttribute("href", "/gw/v1/auth/login?return_to=%2F");
  });

  it("offers a retry when the gateway is down", { timeout: 10_000 }, async () => {
    renderApp("/catalog", { routes: { "GET /gw/v1/session": json({}, 503) } });
    // The session check retries twice with back-off before giving up.
    expect(await screen.findByText("Platform unreachable", {}, { timeout: 6000 })).toBeInTheDocument();
  });

  it("takes the language of the kit frame and keeps <html lang>", async () => {
    // The gateway rendered the frame in German (ADR-0084).
    const frame = document.createElement("div");
    frame.className = "pk-shell";
    frame.innerHTML = '<header class="pk-page-header"><div class="pk-page-heading"><h1>Studio</h1></div><div class="pk-actions"></div></header>';
    document.body.append(frame);
    document.documentElement.lang = "de";
    try {
      renderApp("/catalog", { routes: ROUTES });
      // The frame owns the heading; the console hands it the page's title (UXB-P11).
      expect(await screen.findByRole("heading", { level: 1, name: "App-Katalog" })).toBeInTheDocument();
      expect(screen.getAllByRole("heading", { level: 1 })).toHaveLength(1);
      expect(document.documentElement.lang).toBe("de");
    } finally {
      frame.remove();
    }
  });

  it("offers no governance page to users without roles", async () => {
    renderApp("/catalog", { routes: ROUTES, session: sessionWith([], 0) });
    await screen.findByRole("heading", { level: 1, name: "App catalog" });
    await userEvent.keyboard("{Control>}k{/Control}");
    const input = await screen.findByRole("combobox", { name: "Command palette" });
    await userEvent.type(input, "Reviews");
    expect(screen.getByText("Nothing found.")).toBeInTheDocument();
    await userEvent.clear(input);
    await userEvent.type(input, "manager see");
    expect(within(screen.getByRole("listbox", { name: "Results" })).getAllByRole("option")[0]).toHaveTextContent("What can my manager see?");
  });

  it("renders into the kit frame's main region", async () => {
    renderApp("/catalog", { routes: ROUTES });
    await screen.findByRole("heading", { level: 1, name: "App catalog" });
    expect(screen.getByRole("main")).toHaveAttribute("id", "pk-main");
  });

  it("runs an app from a deep link through the runner route", async () => {
    renderApp("/a/purchase-requests/orders/7", { routes: ROUTES });
    const frame = await screen.findByTitle("App: Purchase requests");
    expect(frame.getAttribute("src")).toMatch(/#\/orders\/7$/u);
  });

  it("shows a plain error when the app cannot be launched", async () => {
    renderApp("/a/unknown", { routes: ROUTES });
    expect(await screen.findByRole("heading", { level: 1, name: "This app cannot be opened right now" })).toBeInTheDocument();
  });
});

/** UTF-8 text of a base64 file body. */
function decodeBase64(value: string): string {
  return new TextDecoder().decode(Uint8Array.from(atob(value), (c) => c.charCodeAt(0)));
}

describe("catalog", () => {
  it("searches with URL filters and shows the duplicate hint", async () => {
    const { calls } = renderApp("/catalog", { routes: ROUTES });
    await screen.findByText("1 app found");
    expect(screen.queryByText("Does this exist already?")).toBeNull();
    await userEvent.type(screen.getByRole("searchbox", { name: "Search term" }), "purchase");
    await userEvent.click(screen.getByRole("button", { name: "Search" }));
    // Narrow screens (jsdom has no media queries) show the facets in a drawer; a choice applies at once.
    await userEvent.click(screen.getByRole("button", { name: "Filters" }));
    await userEvent.selectOptions(await screen.findByRole("combobox", { name: "Department" }), "Finance");
    await userEvent.click(screen.getByRole("button", { name: "Show results" }));
    expect(await screen.findByText("Does this exist already?")).toBeInTheDocument();
    expect(calls.some((c) => c.url.startsWith("/api/v1/apps/catalog?") && c.url.includes("q=purchase") && c.url.includes("department=Finance"))).toBe(true);
    // One way in: the builder start page, with the search words as a first description.
    expect(within(screen.getByRole("main")).getByRole("link", { name: "Build an app" })).toHaveAttribute("href", "/build/new?describe=purchase");
  });

  it("checks for similar apps before creating one", async () => {
    const { calls } = renderApp("/apps/new?purpose=approvals", {
      routes: { ...ROUTES, "POST /api/v1/apps": APP },
    });
    await userEvent.type(await screen.findByRole("textbox", { name: /App name/u }), "Approvals");
    await userEvent.click(screen.getByRole("button", { name: "Check for similar apps" }));
    expect(await screen.findByText("Similar apps found")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Create app" }));
    expect(await screen.findByRole("heading", { level: 1, name: "Edit Purchase requests" })).toBeInTheDocument();
    // Slug from the name, team from the author's directory groups.
    expect(calls.find((c) => c.method === "POST" && c.url === "/api/v1/apps")?.body).toEqual({
      name: "Approvals",
      slug: "approvals",
      team: "Purchasing",
      description: "approvals",
      via: "ui",
    });
  });

  it("puts an app from a template into the author's department with the typed name and purpose", async () => {
    const { calls } = renderApp("/apps/new?template=checklist", {
      session: { ...SESSION, user: { ...SESSION.user, department: "purchasing" } },
      routes: {
        ...ROUTES,
        "GET /api/v1/me": { sub: "u-thea", tenant: "default", roles: [], groups: ["papaia-studio-q3", "purchasing"], qualification: { level: "Q3", maintenance_level: "Q3", state: "valid" } },
        "GET /api/v1/builder/manifest-options": { teams: [{ name: "purchasing", display_name: "Purchasing" }] },
        "POST /api/v1/apps": APP,
      },
    });
    await userEvent.type(await screen.findByRole("textbox", { name: /App name/u }), "Weihnachtsbingo");
    await userEvent.type(screen.getByRole("textbox", { name: /Purpose/u }), "Gemeinsam Bingo spielen");
    await userEvent.click(screen.getByRole("button", { name: "Check for similar apps" }));
    await userEvent.click(await screen.findByRole("button", { name: "Create app" }));
    await waitFor(() => {
      expect(calls.some((c) => c.method === "POST" && c.url === "/api/v1/apps")).toBe(true);
    });
    const body = calls.find((c) => c.method === "POST" && c.url === "/api/v1/apps")?.body as { team: string; files: { path: string; content_base64: string }[] };
    expect(body.team).toBe("purchasing");
    const manifest = decodeBase64(present(body.files.find((f) => f.path === "papaia-studio.yaml")).content_base64);
    expect(manifest).toContain('team: "purchasing"');
    expect(manifest).not.toContain("papaia-studio-q3");
    // Name and purpose as typed, not the template's English example.
    expect(manifest).toContain('name: "Weihnachtsbingo"');
    expect(manifest).toContain('purpose: "Gemeinsam Bingo spielen"');
    expect(manifest).not.toContain("Track the steps of recurring team procedures");
  });
});

describe("versions", () => {
  it("compares and restores with a new commit", async () => {
    const { calls } = renderApp("/apps/app-1/versions", {
      routes: {
        ...ROUTES,
        "GET /api/v1/apps/app-1/commits/c2/diff": { commit_id: "c2", base_commit_id: "c1", files: [] },
        "POST /api/v1/apps/app-1/commits/c1:restore": COMMITS[0],
        // Restore is an owner action; the signed-in user owns the app.
        "GET /api/v1/apps/app-1/owners": { accountable: "u-erika", deputy: null },
      },
    });
    const rows = await screen.findAllByRole("row");
    expect(rows).toHaveLength(3);
    expect(screen.getByText("Current")).toBeInTheDocument();
    await userEvent.click(present(screen.getAllByRole("button", { name: /Before\/after for the version/u })[0]));
    expect(await screen.findByText("No file changes.")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Close" }));
    await userEvent.click(screen.getByRole("button", { name: /Restore the version/u }));
    const dialog = await screen.findByRole("dialog", { name: "Restore version" });
    await userEvent.click(within(dialog).getByRole("button", { name: "Restore" }));
    expect(await screen.findByText("Version restored.")).toBeInTheDocument();
    expect(calls.some((c) => c.url.endsWith("c1:restore"))).toBe(true);
  });
});

describe("builder", () => {
  it("loads a file into the editor, saves a commit and talks to the assistant", async () => {
    const { calls } = renderApp("/build/app-1", {
      routes: {
        ...ROUTES,
        "POST /gw/v1/builder/chat": { message: { role: "assistant", content: "Use studio.store.insert." }, model: "local" },
      },
    });
    expect(await screen.findByRole("textbox", { name: "Code of index.html" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "index.html" })).toHaveAttribute("aria-current", "true");
    expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();
    await userEvent.type(screen.getByRole("textbox", { name: "Your question" }), "How do I save a row?");
    await userEvent.click(screen.getByRole("button", { name: "Send" }));
    expect(await screen.findByText("Use studio.store.insert.")).toBeInTheDocument();
    const chat = calls.find((c) => c.url === "/gw/v1/builder/chat")?.body as { messages: { role: string; content: string }[] };
    // Only the path of the open file travels as a hint; the gateway builds the prompt and reads the draft itself.
    expect(chat.messages[0]).toEqual({ role: "system", content: "Open file: index.html\n" });
    expect(JSON.stringify(chat.messages)).not.toContain("<h1>");
    expect(chat.messages.at(-1)).toEqual({ role: "user", content: "How do I save a row?" });
  });
});

describe("reviews", () => {
  it("lists reviews with SLA and ampel", async () => {
    renderApp("/reviews", { routes: ROUTES, session: ALL_ROLES });
    expect(await screen.findByText("Overdue since Nov 12, 2026")).toBeInTheDocument();
    expect(screen.getByText("0 of 2 approvals")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Purchase requests" })).toHaveAttribute("href", "/reviews/rv-1");
  });
});

describe("inventory", () => {
  it("lists apps and legacy tools, offers exports and registers legacy tools", async () => {
    const { calls } = renderApp("/inventory", {
      routes: { ...ROUTES, "POST /api/v1/legacy-tools": { id: "l-2", name: "Travel costs.xlsm" } },
      session: ALL_ROLES,
    });
    expect(await screen.findByText("Travel costs.xlsm")).toBeInTheDocument();
    expect(await screen.findByRole("link", { name: "Export CSV" })).toHaveAttribute("href", "/api/v1/exports/inventory?format=csv");
    await userEvent.click(screen.getByRole("button", { name: "Register legacy system" }));
    const dialog = await screen.findByRole("dialog", { name: "Register legacy system" });
    await userEvent.click(within(dialog).getByRole("button", { name: "Register" }));
    expect(within(dialog).getAllByText("Required.").length).toBeGreaterThan(0);
    // The error summary names each field and takes focus (ADR-0064).
    const summary = within(dialog).getByRole("alert", { name: "Please correct 6 entries" });
    await waitFor(() => {
      expect(summary).toHaveFocus();
    });
    await userEvent.click(within(summary).getByRole("link", { name: "Kinds of data contained: Please choose at least one kind of data." }));
    expect(within(dialog).getByRole("checkbox", { name: "Public" })).toHaveFocus();
    await userEvent.type(within(dialog).getByRole("textbox", { name: /^Name/u }), "Travel costs.xlsm");
    await userEvent.selectOptions(within(dialog).getByRole("combobox", { name: /Kind of system/u }), "spreadsheet");
    await userEvent.type(within(dialog).getByRole("textbox", { name: /Accountable team/u }), "HR");
    await userEvent.type(within(dialog).getByRole("textbox", { name: /Location/u }), "\\\\share\\hr\\travel.xlsm");
    await userEvent.type(within(dialog).getByRole("textbox", { name: /^Purpose/u }), "Travel expenses");
    await userEvent.click(within(dialog).getByRole("checkbox", { name: "Employee data" }));
    await userEvent.click(within(dialog).getByRole("checkbox", { name: "Internal" }));
    await userEvent.click(within(dialog).getByRole("button", { name: "Register" }));
    expect(await screen.findByText("Legacy system registered.")).toBeInTheDocument();
    // The most sensitive selected class is recorded; the registering person is accountable.
    expect(calls.find((c) => c.url === "/api/v1/legacy-tools")?.body).toMatchObject({
      name: "Travel costs.xlsm",
      kind: "spreadsheet",
      team: "HR",
      accountable: "u-erika",
      data_class: "employee",
      purpose: "Travel expenses",
    });
  });
});

describe("qualification", () => {
  it("reminds the person and offers the quiz only up to Q2", async () => {
    renderApp("/qualification", { routes: ROUTES });
    expect(await screen.findByText("Your qualification expires soon")).toBeInTheDocument();
    // WCAG 2.5.3: the accessible name starts with the visible label.
    expect(screen.getAllByRole("link", { name: /^Start quiz: / })).toHaveLength(1);
    expect(screen.getByText("Evidence via learning platform or directory.")).toBeInTheDocument();
  });

  it("requires all answers and reports the result", async () => {
    const { calls } = renderApp("/qualification/quiz/m-q2", {
      routes: { ...ROUTES, "POST /api/v1/quiz/m-q2/answers": { passed: true, level: 2, level_name: "Q2", state: "valid" } },
    });
    await screen.findByText("Where may an app store data?");
    await userEvent.click(screen.getByRole("button", { name: "Submit answers" }));
    expect(await screen.findByText("Questions still open: 2")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("radio", { name: "In its own table via the platform" }));
    await userEvent.click(screen.getByRole("checkbox", { name: "Name" }));
    await userEvent.click(screen.getByRole("button", { name: "Submit answers" }));
    expect(await screen.findByText("Your level is now Q2.")).toBeInTheDocument();
    expect(calls.find((c) => c.method === "POST")?.body).toEqual({ answers: { q1: ["a"], q2: ["a"] }, version: "1" });
  });
});

describe("admin", () => {
  it("shows drift and re-pins a tool after confirmation", async () => {
    vi.spyOn(window, "confirm").mockReturnValue(true);
    const { calls } = renderApp("/admin/integrations/catalog?tab=connectors", {
      routes: { ...ROUTES, "POST /api/v1/connectors/erp/tools/get_order:pin": TOOLS[0] },
      session: ALL_ROLES,
    });
    expect(await screen.findByText("Pass-through (legacy)")).toBeInTheDocument();
    await userEvent.click(present(screen.getAllByRole("button", { name: "Show functions" })[0]));
    await userEvent.click(await screen.findByRole("button", { name: "Pin again" }));
    expect(await screen.findByText("Schema pinned again.")).toBeInTheDocument();
    expect(calls.some((c) => c.url.endsWith("get_order:pin"))).toBe(true);
  });

  it("previews kill-switch impact and switches off only after a reason and the typed name", async () => {
    const { calls } = renderApp("/admin/emergency-stop", {
      routes: {
        ...ROUTES,
        "POST /api/v1/killswitches:preview": IMPACT,
        "POST /api/v1/killswitches": { ...KILLS[0], id: "k-2", is_own: true },
        "GET /api/v1/killswitches:targets": { items: [{ id: "app-1", name: "Purchase requests", slug: "purchase-requests", release_number: null }], more: false },
      },
      session: sessionWith([ROLES.killswitch], 0),
    });
    expect(await screen.findByRole("heading", { level: 1, name: "Emergency stop" })).toBeInTheDocument();
    // Own switch: confirmation must come from someone else.
    expect(await screen.findByRole("button", { name: "Confirm" })).toBeDisabled();
    expect(screen.getByRole("radio", { name: /^App/u })).toBeChecked();
    await userEvent.type(await screen.findByRole("combobox", { name: /^Target/u }), "purch");
    await userEvent.click(await screen.findByRole("option", { name: /^Purchase requests/u }));
    await userEvent.click(screen.getByRole("button", { name: "Show impact" }));
    expect(await screen.findByText("Critical apps affected")).toBeInTheDocument();
    expect(screen.getByText("High")).toBeInTheDocument();
    expect(screen.getByText("fewer than 5")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Switch off now" })).toBeDisabled();
    await userEvent.type(screen.getByRole("textbox", { name: /^Reason/u }), "Suspected leak");
    await userEvent.click(screen.getByRole("button", { name: "Switch off now" }));
    const dialog = await screen.findByRole("dialog");
    const confirm = within(dialog).getByRole("button", { name: "Switch off now" });
    expect(confirm).toBeDisabled();
    await userEvent.type(within(dialog).getByRole("textbox", { name: "Type “Purchase requests” to confirm" }), "purchase requests");
    await userEvent.click(confirm);
    expect(await screen.findByText("The emergency stop is active.")).toBeInTheDocument();
    expect(calls.find((c) => c.url === "/api/v1/killswitches" && c.method === "POST")?.body).toEqual({
      level: "app",
      target: "app-1",
      reason: "Suspected leak",
    });
  });

  it("names the target, confirms only after a dialog that repeats it and marks a passed deadline", async () => {
    const other = { ...KILLS[0], id: "k-3", is_own: false, target_release_number: 4, level: "release", target: "rel-4" };
    const { calls } = renderApp("/admin/emergency-stop", {
      routes: { ...ROUTES, "GET /api/v1/killswitches": page([other]), "POST /api/v1/killswitches/k-3:confirm": { ...other, confirmed_at: "2026-11-15T08:00:00Z" } },
      session: sessionWith([ROLES.killswitch], 0),
    });
    expect(await screen.findByText("Expense tracker, version 4")).toBeInTheDocument();
    expect(screen.getByText("Deadline passed")).toBeInTheDocument();
    // a kill-switch holder without inventory rights gets the name, not a dead link
    expect(screen.queryByRole("link", { name: "Expense tracker, version 4" })).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Confirm" }));
    const dialog = await screen.findByRole("dialog", { name: "Confirm emergency stop" });
    expect(within(dialog).getByText("Data leak suspected")).toBeInTheDocument();
    expect(within(dialog).getByText("Expense tracker, version 4")).toBeInTheDocument();
    expect(calls.some((c) => c.url.endsWith(":confirm"))).toBe(false);
    await userEvent.click(within(dialog).getByRole("button", { name: "Confirm" }));
    await waitFor(() => {
      expect(calls.some((c) => c.url.endsWith("k-3:confirm") && c.method === "POST")).toBe(true);
    });
  });

  it("shows no confirm or lift to readers and links the app for inventory readers", async () => {
    renderApp("/admin/emergency-stop", {
      routes: { ...ROUTES, "GET /api/v1/killswitches": page([{ ...KILLS[0], is_own: false }]) },
      session: sessionWith([PLATFORM_ROLES.auditor], 0),
    });
    expect(await screen.findByRole("link", { name: "Expense tracker" })).toHaveAttribute("href", "/inventory/app-9");
    expect(screen.queryByRole("button", { name: "Confirm" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Lift" })).toBeNull();
  });

  it("targets the signed-in tenant for a tenant-wide switch", async () => {
    const { calls } = renderApp("/admin/emergency-stop?level=tenant", {
      routes: { ...ROUTES, "POST /api/v1/killswitches:preview": IMPACT },
      session: sessionWith([ROLES.killswitch], 0),
    });
    expect(await screen.findByText("Organisation: default")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Show impact" }));
    await screen.findByText("Critical apps affected");
    expect(calls.find((c) => c.url === "/api/v1/killswitches:preview")?.body).toEqual({ level: "tenant", target: "default" });
  });

  it("enforces four-eyes on policy changes in the interface", async () => {
    renderApp("/admin/policies", { routes: ROUTES, session: ALL_ROLES });
    const own = present((await screen.findByText("strict", { selector: "h4" })).closest("article"));
    expect(within(own).getByRole("button", { name: "Confirm" })).toBeDisabled();
    const other = present(screen.getByText("codetermined", { selector: "h4" }).closest("article"));
    expect(within(other).getByRole("button", { name: "Confirm" })).toBeEnabled();
  });

  it("lists open proposals asked for by state, not from the first page of all versions", async () => {
    // The first page of all versions (oldest first) holds no open proposal.
    const decided = { items: POLICIES.filter((p) => p.status !== "proposed"), next_page_token: "more" };
    const { calls } = renderApp("/admin/policies", {
      routes: {
        ...ROUTES,
        "GET /api/v1/policies": decided,
        "GET /api/v1/policies?status=proposed": page(POLICIES.filter((p) => p.status === "proposed")),
      },
      session: ALL_ROLES,
    });
    expect(await screen.findByText("codetermined", { selector: "h4" })).toBeInTheDocument();
    expect(calls.some((c) => c.url === "/api/v1/policies?status=proposed")).toBe(true);
  });

  it("supports keyboard navigation between tabs", async () => {
    renderApp("/admin/integrations/catalog", { routes: ROUTES, session: ALL_ROLES });
    const first = await screen.findByRole("tab", { name: "Integrations" });
    first.focus();
    await userEvent.keyboard("{ArrowRight}");
    expect(screen.getByRole("tab", { name: "Data views" })).toHaveFocus();
    expect(screen.getByRole("tab", { name: "Data views" })).toHaveAttribute("aria-selected", "true");
    await userEvent.keyboard("{End}");
    expect(screen.getByRole("tab", { name: "Language models" })).toHaveFocus();
    await userEvent.keyboard("{Home}");
    expect(screen.getByRole("tab", { name: "Integrations" })).toHaveFocus();
  });

  it("shows a model limited or blocked by the platform catalog", async () => {
    const model = { id: "m1", backends: [], location: "local", enabled: true, required_groups: [], created_at: "2026-10-01T00:00:00Z" };
    renderApp("/admin/integrations/catalog?tab=llm", {
      routes: {
        ...ROUTES,
        "GET /api/v1/llm-models": [
          { ...model, alias: "papaia-chat", max_class: "confidential", platform_bound: "bounded", platform_max_class: "internal" },
          { ...model, id: "m2", alias: "papaia-vision", max_class: "internal", platform_bound: "closed", platform_max_class: null },
          { ...model, id: "m3", alias: "papaia-structured", max_class: "internal", platform_bound: "within", platform_max_class: "personal" },
        ],
      },
      session: ALL_ROLES,
    });
    const bounded = present((await screen.findByText("papaia-chat")).closest("tr"));
    expect(within(bounded).getByText("Limited by the platform to")).toBeInTheDocument();
    const closed = present(screen.getByText("papaia-vision").closest("tr"));
    expect(within(closed).getByText("Blocked: the platform names no sensitivity for this model.")).toBeInTheDocument();
    const within_ = present(screen.getByText("papaia-structured").closest("tr"));
    expect(within(within_).queryByText("Limited by the platform to")).toBeNull();
  });
});

describe("compliance", () => {
  it("does not let the requester approve their own erasure", async () => {
    renderApp("/compliance/privacy", { routes: ROUTES, session: ALL_ROLES });
    const release = await screen.findByRole("button", { name: "Release disclosure" });
    await waitFor(() => {
      expect(release).toBeEnabled();
    });
    expect(screen.getByRole("button", { name: "Confirm erasure" })).toBeDisabled();
    expect(screen.getByRole("link", { name: "Export CSV" })).toHaveAttribute("href", "/api/v1/exports/vvt?format=csv");
  });

  it("shows each compliance part only to roles that may use it (F14)", async () => {
    const admin = renderApp("/compliance/privacy", { routes: ROUTES, session: sessionWith([PLATFORM_ROLES.platformAdmin], 4) });
    expect(await screen.findByRole("link", { name: "Export CSV" })).toBeInTheDocument();
    expect(screen.queryByRole("textbox", { name: /Identifier of the data subject/u })).toBeNull();
    expect(screen.queryByRole("heading", { level: 2, name: /data subject/iu })).toBeNull();
    admin.unmount();

    const reader = renderApp("/compliance/privacy", { routes: ROUTES, session: sessionWith([PLATFORM_ROLES.dpoReader], 1) });
    expect((await screen.findAllByRole("article")).length).toBeGreaterThan(0);
    expect(screen.queryByRole("button", { name: "Confirm erasure" })).toBeNull();
    expect(screen.queryByRole("textbox", { name: /Identifier of the data subject/u })).toBeNull();
    reader.unmount();

    const builder = renderApp("/compliance/privacy", { routes: ROUTES, session: sessionWith([], 4) });
    expect(await screen.findByText("No access")).toBeInTheDocument();
    expect(screen.queryByRole("textbox")).toBeNull();
    builder.unmount();

    renderApp("/compliance/works-council", { routes: ROUTES, session: sessionWith([PLATFORM_ROLES.platformAdmin], 4) });
    expect(await screen.findByText("No access")).toBeInTheDocument();
    expect(screen.queryByRole("tablist")).toBeNull();
  });

  it("shows chain verification status", async () => {
    renderApp("/compliance/audit", { routes: ROUTES, session: ALL_ROLES });
    expect(await screen.findByText("Chain intact")).toBeInTheDocument();
    expect(screen.getByText("p:3f2a")).toBeInTheDocument();
  });

  it("alerts on a broken chain", async () => {
    renderApp("/compliance/audit", {
      routes: { ...ROUTES, "GET /api/v1/trail/verify": { ok: false, checked: 2, first_invalid_seq: 2, anchor_at: null, verified_at: "2026-11-14T09:10:00Z" } },
      session: ALL_ROLES,
    });
    expect(await screen.findByText("Chain damaged")).toBeInTheDocument();
  });

  it("suppresses usage below k", async () => {
    renderApp("/compliance/metrics", { routes: ROUTES, session: ALL_ROLES });
    expect(await screen.findByText("fewer than 5")).toBeInTheDocument();
    expect(screen.getByText("40")).toBeInTheDocument();
  });
});
