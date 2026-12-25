/**
 * The start of a dashboard or display (ADR-0098): where the figures come from,
 * the first page built from the known fields, and the rule that no start path
 * leaves a display over a table nobody can fill.
 */
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { neutralScreens, starterScreens, unfilledTables, validateScreens } from "@papaia-studio/blocks";
import { describe, expect, it, vi } from "vitest";

import type { Draft, ManifestOptions } from "../../src/api/types";
import { REQUIRED_TEMPLATE_FILES } from "../../src/features/builder/simple/bundle";
import { STARTER_KINDS } from "../../src/features/builder/simple/infer";
import { type Block, catalogFields, fillable, fromRuntime, type KnownField, type Screens, SCREENS_PATH, serialiseScreens, toRuntime, unknownFields } from "../../src/features/builder/simple/model";
import { pageFields, readableName, requiredArgs, screensFromSource, toolRefusal } from "../../src/features/builder/simple/startFromSource";
import { APP, page } from "../fixtures";
import { axe, json, present, type Recorded, type Rendered, renderApp } from "../utils";

vi.setConfig({ testTimeout: 30_000 });

const TEMPLATE_KEY = "../../../../../../templates/block-app/";
vi.mock("../../src/features/builder/templateBundles/block-app", async (importOriginal) => {
  const real = (await importOriginal<{ default: Record<string, string> }>()).default;
  const vendored = Object.fromEntries(REQUIRED_TEMPLATE_FILES.filter((p) => p.startsWith("vendor/")).map((p) => [`${TEMPLATE_KEY}${p}`, `// ${p}\n`]));
  return { default: { ...vendored, ...real } };
});

const GRANTED = { allowed: true, reason_code: "ok", required_level: "Q1", tier: "G" };
const REFUSED = { allowed: false, reason_code: "qualification_required", required_level: "Q3", tier: "H" };
const INVOICES = [
  { name: "customer_no", type: "number" }, { name: "invoice_id", type: "text" }, { name: "issue_date", type: "date" }, { name: "grand_total", type: "number" },
  { name: "status", type: "text", options: ["open", "paid"] }, { name: "customer", type: "text" }, { name: "remark", type: null },
];

function tool(name: string, over: Record<string, unknown> = {}): Record<string, unknown> {
  return { name, description: "", data_class: "internal", max_access: "read", arguments: [], input_schema: { properties: {}, required: [] }, output_lists: [], access: [{ ...GRANTED, access: "read" }], ...over };
}

function view(name: string, over: Record<string, unknown> = {}): Record<string, unknown> {
  return { name, purpose: "", data_class: "internal", aggregating: false, identity_mode: "service", columns: [], params: [], works_council: false, decision: GRANTED, ...over };
}

const BASE = {
  author: { level: "Q2", state: "active", attribute_names: ["department"] }, teams: [{ name: "purchasing", display_name: "Purchasing" }], views: [], connectors: [], llm_models: [], export_formats: [], egress_targets: [],
  preset: { name: "default", testgroup_max: 5, reach_review_threshold: 50, offline_max_class: "internal", egress_max_class: "internal", works_council_enabled: true, purpose_categories: { allowed: [], case_by_case: [], forbidden: [] }, export_rules: {}, review: [] },
};

const CONNECTED = {
  ...BASE,
  connectors: [
    {
      name: "erp",
      auth_mode: "gateway_sts",
      tools: [
        tool("list_invoices", { output_lists: [{ path: "items", fields: INVOICES }] }),
        tool("two_lists", { output_lists: [{ path: "open", fields: [{ name: "a", type: "text" }] }, { path: "done", fields: [{ name: "b", type: "number" }] }] }),
        tool("by_year", {
          arguments: ["year", "closed", "note"],
          input_schema: { properties: { year: { type: "integer", description: "Four digits" }, closed: { type: "boolean" }, note: { type: "string" } }, required: ["year", "closed"] },
          output_lists: [{ path: "items", fields: INVOICES }],
        }),
        tool("silent"),
        tool("nested", { input_schema: { properties: { filter: { type: "object" } }, required: ["filter"] } }),
        tool("locked", { access: [{ ...REFUSED, access: "read" }] }),
        tool("post_invoice", { max_access: "write" }),
      ],
    },
  ],
  views: [
    view("orders_by_region", { purpose: "Orders", columns: [{ name: "region", type: "text" }, { name: "orders", type: "integer" }, { name: "total", type: "decimal" }], params: [{ name: "department", type: "string", required: true, enum: [] }, { name: "year", type: "integer", required: false, enum: [] }] }),
    view("payroll", { decision: REFUSED }),
  ],
} as unknown as ManifestOptions;

const MANIFEST = readFileSync(join(__dirname, "../../../../templates/block-app/papaia-studio.yaml"), "utf8");
const DRAFT: Draft = {
  id: "d-9", app_id: "app-9", app_name: "New", app_slug: "new", commit_id: "c2", head_commit_id: "c2", console_url: null, updated_at: "2026-11-02T10:00:00Z",
  files: [{ path: "papaia-studio.yaml", size: 300, sha256: "a".repeat(64) }, { path: SCREENS_PATH, size: 900, sha256: "c".repeat(64) }],
};
const PREVIEW = {
  approvers: [], owners: { required: true, accountable_missing: false, deputy_missing: false, deputy: "Erika Muster", emergency_contact_missing: false, may_choose_deputy: true },
  team_change: null, authorization: { allowed: true, message_key: "policy.granted" }, check_report: { blocked: false, findings: [] }, outcome: "auto_promote", review_required: false,
  sla_working_days: 0, tier: "G", triggers: [], forbidden_purpose: null, works_council: false, capability_diff: [],
};

const decode = (b64: string): string => new TextDecoder().decode(Uint8Array.from(atob(b64), (c) => c.charCodeAt(0)));

function created(calls: readonly Recorded[]): Screens | undefined {
  const call = calls.find((c) => c.method === "POST" && c.url === "/api/v1/apps");
  const files = (call?.body as { files: { path: string; content_base64: string }[] } | undefined)?.files;
  const file = files?.find((f) => f.path === SCREENS_PATH);
  return file === undefined ? undefined : (JSON.parse(decode(file.content_base64)) as Screens);
}

/** Opens the start page; the created app is served back, so that the workspace shows what was built. */
function start(options: unknown = CONNECTED, more: Readonly<Record<string, unknown>> = {}): Rendered {
  let screens = "";
  return renderApp("/build/new", {
    routes: {
      "GET /api/v1/apps": page([APP]),
      "GET /api/v1/builder/manifest-options": options instanceof Response ? options : json(options),
      "GET /api/v1/me": { sub: "u", tenant: "default", roles: [], groups: ["Purchasing"], qualification: { level: "Q2", maintenance_level: "Q2", state: "valid" } },
      "POST /api/v1/apps": (req: Recorded) => {
        screens = serialiseScreens(present(created([req])));
        return json({ ...APP, id: "app-9", state: "draft" }, 201);
      },
      "GET /api/v1/apps/app-9/drafts/current": DRAFT,
      "GET /api/v1/apps/app-9/drafts/d-9/files": (req: Recorded) => {
        const path = new URL(req.url, "http://x").searchParams.get("path");
        return json({ path, content: path === SCREENS_PATH ? screens : MANIFEST, head_commit_id: "c2" });
      },
      "GET /api/v1/apps/app-9/drafts/d-9/publish-preview": PREVIEW,
      "GET /api/v1/apps/app-9/commits": { items: [], next_page_token: null },
      ...more,
    },
  });
}

const tile = (name: "Dashboard" | "Display"): Promise<HTMLElement> => screen.findByRole("button", { name: new RegExp(`^${name}`, "u") });
const createApp = (): Promise<void> => userEvent.click(screen.getByRole("button", { name: "Create app" }));
const blocksOf = (screens: Screens): readonly Block[] => screens.screens.flatMap((s) => s.blocks);
const posted = (calls: readonly Recorded[]): boolean => calls.some((c) => c.method === "POST" && c.url === "/api/v1/apps");

async function result(calls: readonly Recorded[]): Promise<Screens> {
  await waitFor(() => {
    expect(posted(calls)).toBe(true);
  }, { timeout: 5000 });
  const screens = present(created(calls));
  expect(validateScreens(screens)).toMatchObject({ ok: true });
  return screens;
}

const TEXTS = { count: "Count", sum: "Total: {field}", by: "By {field}", trend: "Trend", list: "Entries" };
const build = (kind: "dashboard" | "display", name: string, rows?: string): ReturnType<typeof screensFromSource> =>
  screensFromSource(kind, { kind: "tool", connector: "erp", tool: name, rows }, { title: "Invoices", intro: "", texts: TEXTS, catalog: CONNECTED });

describe("the first page from the known fields", () => {
  it("counts, adds up, groups, shows the course and lists at most six fields", () => {
    const { screens, known } = build("dashboard", "list_invoices", "items");
    expect(known).toBe(true);
    expect(validateScreens(toRuntime(screens))).toMatchObject({ ok: true });
    expect(unknownFields(screens, catalogFields(CONNECTED))).toEqual([]);
    expect(blocksOf(screens).map((b) => b.type)).toEqual(["filter", "kpi", "kpi", "chart", "chart", "table"]);
    expect(blocksOf(screens)).toEqual(expect.arrayContaining([
      expect.objectContaining({ id: "kpi_sum", aggregate: "sum", field: "grand_total", label: "Total: Grand total" }),
      expect.objectContaining({ id: "chart", x: "status" }),
      expect.objectContaining({ id: "chart_trend", x: "issue_date", dateGroup: "month" }),
    ]));
    const list = blocksOf(screens).find((b) => b.type === "table");
    // The field of unknown type gives way to those with one.
    expect(list?.columns?.map((c) => c.field)).toEqual(["customer_no", "invoice_id", "issue_date", "grand_total", "status", "customer"]);
  });

  it("a display holds no filter, and its list has a page of its own", () => {
    const { screens } = build("display", "list_invoices", "items");
    expect(validateScreens(toRuntime(screens))).toMatchObject({ ok: true });
    expect(screens.display).toMatchObject({ refreshSeconds: 300, rotateSeconds: 30 });
    expect(blocksOf(screens).some((b) => b.type === "filter")).toBe(false);
    expect(screens.screens.map((s) => s.id)).toEqual(["main", "entries"]);
    expect(unfilledTables(toRuntime(screens))).toEqual([]);
  });

  it("without known fields: count and list, and no field is named", () => {
    for (const kind of ["dashboard", "display"] as const) {
      const { screens, known } = build(kind, "silent");
      expect(known).toBe(false);
      expect(validateScreens(toRuntime(screens))).toMatchObject({ ok: true });
      expect(blocksOf(screens).map((b) => b.type)).toEqual(["kpi", "table"]);
      expect(JSON.stringify(blocksOf(screens))).not.toMatch(/"(?:field|x|columns|fields)":/u);
    }
  });

  it("a type decides, a name alone never does", () => {
    const untyped: KnownField[] = [{ name: "amount", label: "amount" }, { name: "date", label: "date" }, { name: "status", label: "status" }];
    expect(pageFields(untyped)).toMatchObject({ sum: undefined, group: undefined, date: undefined, filter: [] });
    const numbers: KnownField[] = [{ name: "id", label: "id", type: "integer" }, { name: "year", label: "year", type: "integer" }, { name: "discount_percent", label: "discount_percent", type: "decimal" }, { name: "weight", label: "weight", type: "decimal" }];
    expect(pageFields(numbers).sum?.name).toBe("weight");
    expect([readableName("grand_total"), readableName("grandTotal"), readableName("name")]).toEqual(["Grand total", "Grand total", "Name"]);
  });

  it("does not group or filter by the currency of the amounts", () => {
    const text = (n: string): KnownField => ({ name: n, label: n, type: "text" });
    for (const name of ["currency", "invoice_currency", "Währung"]) {
      const { group, filter, list } = pageFields([text(name), text("status")]);
      expect([group?.name, filter.map((f) => f.name), list.map((f) => f.name)]).toEqual(["status", ["status"], [name, "status"]]);
    }
  });

  it.each(["tax_rate", "vat_rate", "Steuersatz", "MwSt-Satz", "hourly_rate", "discount_percent"])("does not add up %s", (name) => {
    const number = (n: string): KnownField => ({ name: n, label: n, type: "decimal" });
    expect(pageFields([number(name), number("Umsatz")]).sum?.name).toBe("Umsatz");
    expect(pageFields([number("total_hours")]).sum?.name).toBe("total_hours");
  });

  it("asks only for what a fixed value can fill", () => {
    const tools = present(CONNECTED.connectors[0]).tools;
    const named = (name: string): (typeof tools)[number] => present(tools.find((x) => x.name === name));
    expect(requiredArgs(named("by_year")).inputs.map((i) => [i.name, i.type])).toEqual([["year", "integer"], ["closed", "boolean"]]);
    expect(toolRefusal(named("nested"))).toEqual({ reason: "argument", names: ["filter"] });
    expect(toolRefusal(named("locked"))).toEqual({ reason: "level", level: "Q3" });
    expect(toolRefusal(named("silent"))).toBeUndefined();
  });
});

describe("a display over the app's own table", () => {
  const texts = { page: "New entry", form: "New entry" };

  it("becomes an app with a form per table, and anything else stays as it is", () => {
    for (const screens of [neutralScreens("display", { locale: "en" }), starterScreens("display", { locale: "de" })].map(fromRuntime)) {
      const { screens: next, changed } = fillable(screens, texts);
      expect(changed).toBe(true);
      expect(next).not.toHaveProperty("display");
      expect(blocksOf(next).filter((b) => b.type === "form")).toHaveLength(1);
      expect(validateScreens(toRuntime(next))).toMatchObject({ ok: true });
    }
    for (const kind of STARTER_KINDS.filter((k) => k !== "display")) {
      const screens = fromRuntime(neutralScreens(kind));
      expect(fillable(screens, texts).screens).toBe(screens);
    }
    const company = build("display", "list_invoices", "items").screens;
    expect(fillable(company, texts).screens).toBe(company);
  });

  it("puts the forms on the last page when twelve pages are in use", () => {
    const one = fromRuntime(neutralScreens("display"));
    const many: Screens = { ...one, screens: [...one.screens, ...Array.from({ length: 10 }, (_, i) => ({ id: `p${String(i)}`, title: "P", blocks: [] }))] };
    const { screens } = fillable(many, texts);
    expect(screens.screens).toHaveLength(12);
    expect(screens.screens[11]?.blocks.map((b) => b.type)).toEqual(["form"]);
    expect(validateScreens(toRuntime(screens))).toMatchObject({ ok: true });
  });
});

describe("where the figures come from", () => {
  it("creates nothing before the last click, goes back to the tile and has no axe violations", async () => {
    const { calls, container } = start();
    await userEvent.click(await tile("Dashboard"));
    expect(await screen.findByRole("heading", { level: 2, name: "Where do the figures come from?" })).toHaveFocus();
    expect(screen.queryByRole("textbox", { name: /Describe your app/u })).toBeNull();
    await screen.findByRole("group", { name: /^Source/u });
    expect(await axe(container)).toHaveNoViolations();
    // Without a choice the button says what is missing and leads there.
    await createApp();
    expect(await screen.findByText("Please choose where the figures come from.")).toBeInTheDocument();
    expect(screen.getByRole("radio", { name: "Function of a connected system" })).toHaveFocus();
    await userEvent.click(screen.getByRole("button", { name: "Back to the start points" }));
    expect(await tile("Dashboard")).toHaveFocus();
    expect(posted(calls)).toBe(false);
  });

  it("a function leads to a dashboard whose preview shows its fields", async () => {
    const { calls, container } = start();
    await userEvent.click(await tile("Dashboard"));
    await userEvent.click(await screen.findByRole("radio", { name: "Function of a connected system" }));
    const select = screen.getByRole("combobox", { name: /^Function/u });
    // What cannot be used says why; writing functions are not offered.
    expect(within(select).getByRole("option", { name: "erp/locked (needs qualification Q3)" })).toBeDisabled();
    expect(within(select).getByRole("option", { name: /erp\/nested \(not usable: “filter”/u })).toBeDisabled();
    expect(within(select).queryByRole("option", { name: /post_invoice/u })).toBeNull();
    await userEvent.selectOptions(select, "erp/list_invoices");
    expect(screen.getByText(/^Fields: Customer no, /u)).toBeInTheDocument();
    expect(await axe(container)).toHaveNoViolations();
    await createApp();
    const screens = await result(calls);
    expect(Object.values(present(screens.sources))).toEqual([{ kind: "tool", connector: "erp", tool: "list_invoices", rows: "items" }]);
    expect(screens).not.toHaveProperty("display");
    await screen.findByRole("heading", { level: 2, name: /^Preview: / }, { timeout: 5000 });
    const canvas = present(container.querySelector<HTMLElement>(".simple-canvas__app"));
    expect(await within(canvas).findByText("Total: Grand total")).toBeInTheDocument();
    expect((await within(canvas).findAllByText("Entries by Status")).length).toBeGreaterThan(0);
    expect((await within(canvas).findAllByRole("columnheader", { name: /Grand total/u })).length).toBeGreaterThan(0);
  });

  it("asks for the list when there are several, and for every required input", async () => {
    const { calls } = start();
    await userEvent.click(await tile("Display"));
    await userEvent.click(await screen.findByRole("radio", { name: "Function of a connected system" }));
    await userEvent.selectOptions(screen.getByRole("combobox", { name: /^Function/u }), "erp/two_lists");
    await createApp();
    expect(await screen.findByText("Please choose a list.")).toBeInTheDocument();
    expect(screen.getByRole("combobox", { name: /List with the entries/u })).toHaveFocus();
    await userEvent.selectOptions(screen.getByRole("combobox", { name: /^Function/u }), "erp/by_year");
    expect(screen.queryByRole("combobox", { name: /List with the entries/u })).toBeNull();
    const year = screen.getByRole("textbox", { name: /Input “year”/u });
    expect(year).toHaveAccessibleDescription("Four digits");
    await userEvent.type(year, "20x");
    expect(screen.getByText("Please enter a whole number.")).toBeInTheDocument();
    await createApp();
    expect(posted(calls)).toBe(false);
    await userEvent.clear(year);
    await userEvent.type(year, "2026");
    await createApp();
    expect(await screen.findByText("Please enter a value.")).toBeInTheDocument();
    expect(posted(calls)).toBe(false);
    await userEvent.selectOptions(screen.getByRole("combobox", { name: /Input “closed”/u }), "No");
    await createApp();
    const screens = await result(calls);
    expect(Object.values(present(screens.sources))).toEqual([{ kind: "tool", connector: "erp", tool: "by_year", rows: "items", args: { year: 2026, closed: false } }]);
    expect(screens.display).toBeDefined();
    expect(await screen.findByText(/Your app starts as a Display/u, {}, { timeout: 5000 })).toBeInTheDocument();
  });

  it("a view cannot be left without its required parameter", async () => {
    const { calls } = start();
    await userEvent.click(await tile("Display"));
    await userEvent.click(await screen.findByRole("radio", { name: "Company data source" }));
    const select = screen.getByRole("combobox", { name: /^Data source/u });
    expect(within(select).getByRole("option", { name: "payroll (needs qualification Q3)" })).toBeDisabled();
    await userEvent.selectOptions(select, "orders_by_region");
    expect(screen.queryByRole("combobox", { name: /Filter “year”/u })).toBeNull();
    await createApp();
    const param = screen.getByRole("combobox", { name: /Filter “department”/u });
    expect(param).toHaveFocus();
    await userEvent.selectOptions(param, "value");
    await createApp();
    expect(await screen.findByText("Please enter a value.")).toBeInTheDocument();
    expect(posted(calls)).toBe(false);
    await userEvent.selectOptions(param, "claim:department");
    await createApp();
    const screens = await result(calls);
    expect(Object.values(present(screens.sources))).toEqual([{ kind: "view", view: "orders_by_region", params: { department: { from_claim: "department" } } }]);
    expect(blocksOf(screens)).toEqual(expect.arrayContaining([expect.objectContaining({ aggregate: "sum", field: "orders" }), expect.objectContaining({ type: "chart", x: "region" })]));
  });

  it("a source nobody describes says so before and after", async () => {
    const { calls } = start();
    await userEvent.click(await tile("Dashboard"));
    await userEvent.click(await screen.findByRole("radio", { name: "Function of a connected system" }));
    await userEvent.selectOptions(screen.getByRole("combobox", { name: /^Function/u }), "erp/silent");
    expect(screen.getByText(/The source does not say which fields it returns/u)).toBeInTheDocument();
    await createApp();
    expect(blocksOf(await result(calls)).map((b) => b.type)).toEqual(["kpi", "table"]);
    expect(await screen.findByText(/The “Data” tab shows the source/u, {}, { timeout: 5000 })).toBeInTheDocument();
  });

  it("without any connection: says so, offers the request, and own tables work", async () => {
    const { calls, container } = start(BASE);
    await userEvent.click(await tile("Dashboard"));
    expect(await screen.findByText("No integration is enabled for apps yet.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Request enabling" })).toBeEnabled();
    expect(screen.getByRole("radio", { name: "Function of a connected system" })).toBeDisabled();
    expect(screen.getByRole("radio", { name: "Company data source" })).toBeDisabled();
    expect(screen.getByRole("radio", { name: "Own table with a form" })).toBeChecked();
    expect(await axe(container)).toHaveNoViolations();
    await userEvent.type(screen.getByRole("textbox", { name: /What is recorded/u }), "Machine, Downtime cost, Date");
    await createApp();
    const screens = await result(calls);
    expect(screens.tables?.[0]?.columns.map((c) => [c.name, c.type])).toEqual([["machine", "text"], ["downtime_cost", "decimal"], ["date", "date"]]);
    expect(blocksOf(screens).filter((b) => b.type === "form")).toHaveLength(1);
    expect(blocksOf(screens)).toEqual(expect.arrayContaining([expect.objectContaining({ aggregate: "sum", field: "downtime_cost" })]));
  });

  it("adds up figures of an own table and says when none was recognised", async () => {
    const { calls } = start(BASE);
    await userEvent.click(await tile("Dashboard"));
    const fields = await screen.findByRole("textbox", { name: /What is recorded/u });
    await userEvent.type(fields, "Kunde, Datum");
    expect(screen.getByText(/^None of these fields was recognised as a number\..*“Decimal number”/u)).toBeInTheDocument();
    await userEvent.clear(fields);
    await userEvent.type(fields, "Umsatz, Kunde, Datum");
    expect(screen.getByText(/^Recognised as a number: Umsatz\./u)).toBeInTheDocument();
    await createApp();
    expect(blocksOf(await result(calls))).toEqual(expect.arrayContaining([expect.objectContaining({ aggregate: "sum", field: "umsatz" })]));
  });

  it("own tables stay possible when the question for company data fails", async () => {
    const { calls } = start(json({ title: "down" }, 500));
    await userEvent.click(await tile("Dashboard"));
    const own = await screen.findByRole("radio", { name: "Own table with a form" }, { timeout: 5000 });
    // Nobody knows whether there are company data: nothing is said about it, and nothing chosen.
    expect(own).not.toBeChecked();
    expect(screen.getAllByText("Could not be loaded.")).toHaveLength(2);
    expect(screen.queryByText(/There is no (?:function|data source) you can use yet/u)).toBeNull();
    await userEvent.click(own);
    await createApp();
    await result(calls);
  });
});

describe("no start path leaves a display nobody can fill", () => {
  const fine = (screens: Screens): void => {
    expect(screens).not.toHaveProperty("display");
    expect(unfilledTables(toRuntime(screens))).toEqual([]);
    expect(blocksOf(screens).some((b) => b.type === "form")).toBe(true);
  };
  const hint = (): Promise<HTMLElement> => screen.findByText(/choose “Show on screen”/u, {}, { timeout: 5000 });

  it("tile with an own table", async () => {
    const { calls } = start();
    await userEvent.click(await tile("Display"));
    await userEvent.click(await screen.findByRole("radio", { name: "Own table with a form" }));
    await createApp();
    fine(await result(calls));
    await hint();
    expect(screen.queryByText(/Your app starts as a Display/u)).toBeNull();
  });

  it("template gallery", async () => {
    const { calls } = start();
    const gallery = present((await screen.findByRole("heading", { name: "Or take a ready-made template" })).closest("section"));
    await userEvent.click(within(gallery).getByRole("button", { name: /^Shipping at a glance/u }));
    fine(await result(calls));
    await hint();
  });

  it.each([
    ["without an answer of the assistant", {}],
    ["with a display from the assistant", { "POST /gw/v1/builder/screens": { screens: neutralScreens("display", { locale: "en" }), summary: "A board.", governance: null } }],
    ["in the guided form", { "GET /gw/v1/builder/status": { available: false } }],
  ])("description %s", async (_, more) => {
    const { calls } = start(CONNECTED, more);
    await userEvent.type(await screen.findByRole("textbox", { name: /Describe your app/u }), "Production figures on a screen in the hall");
    if ("GET /gw/v1/builder/status" in more) await userEvent.type(await screen.findByRole("textbox", { name: /What is recorded/u }), "Line, Pieces count");
    await createApp();
    fine(await result(calls));
    await hint();
  });

  it("the other tiles start right away as before", async () => {
    const { calls } = start();
    await userEvent.click(await screen.findByRole("button", { name: /^List \/ table/u }));
    expect(await result(calls)).toEqual(fromRuntime(neutralScreens("list", { title: "My list", locale: "en" })));
  });
});

describe("how many entries a function gives", () => {
  const LIMITED = {
    ...CONNECTED,
    connectors: [{ name: "erp", auth_mode: "gateway_sts", tools: [tool("list_invoices", { arguments: ["limit"], input_schema: { properties: { limit: { type: "integer", maximum: 100 } }, required: [] }, output_lists: [{ path: "items", fields: INVOICES }] })] }],
  } as unknown as ManifestOptions;
  const TEXTS = { count: "Count", sum: "Sum", by: "By", trend: "Trend", list: "List" };

  it("asks for the largest page instead of the small standard one", () => {
    const build = (catalog: ManifestOptions, args?: Record<string, number>) => screensFromSource("dashboard", { kind: "tool", connector: "erp", tool: "list_invoices", rows: "items", args }, { title: "T", intro: "", texts: TEXTS, catalog }).screens.sources;
    expect(Object.values(build(LIMITED) ?? {})[0]).toMatchObject({ args: { limit: 100 } });
    expect(Object.values(build(LIMITED, { limit: 5 }) ?? {})[0]).toMatchObject({ args: { limit: 5 } });
    // A function that does not say how much it gives is called as it is.
    expect(Object.values(build(CONNECTED) ?? {})[0]).not.toHaveProperty("args");
  });

  it("keeps the headings when a column is taken out, and lets the author name each one", async () => {
    const { calls } = start(LIMITED, { "POST /api/v1/apps/app-9/drafts/d-9/changes": { sha: "c3" } });
    await userEvent.click(await tile("Dashboard"));
    await userEvent.click(await screen.findByRole("radio", { name: /Function of a connected system/u }));
    await userEvent.selectOptions(screen.getByRole("combobox", { name: /Function/u }), "erp/list_invoices");
    await createApp();
    expect(posted(calls)).toBe(true);
    const outline = await screen.findByRole("list", { name: /^Building blocks on/u }, { timeout: 5000 });
    await userEvent.click(within(outline).getByRole("button", { name: /^Table:/u }));
    const heading = (name: string): HTMLElement => screen.getByRole("textbox", { name: `Heading of the column “${name}”` });
    expect(heading("issue_date")).toHaveValue("Issue date");
    await userEvent.click(screen.getByRole("checkbox", { name: "customer_no" }));
    expect(heading("issue_date")).toHaveValue("Issue date");
    await userEvent.click(screen.getByRole("checkbox", { name: "customer_no" }));
    // Back again: readable, not the technical name.
    expect(heading("customer_no")).toHaveValue("Customer no");
    await userEvent.clear(heading("issue_date"));
    await userEvent.type(heading("issue_date"), "Issued on");
    expect(heading("issue_date")).toHaveValue("Issued on");
    expect(await screen.findByRole("columnheader", { name: /Issued on/u })).toBeInTheDocument();
  });

  it("says before the app exists that figures may cover only a part", async () => {
    start(LIMITED);
    await userEvent.click(await screen.findByRole("button", { name: /^Dashboard/u }));
    await userEvent.click(await screen.findByRole("radio", { name: /Function of a connected system/u }));
    await userEvent.selectOptions(screen.getByRole("combobox", { name: /Function/u }), "erp/list_invoices");
    expect(screen.getByText(/The function gives at most 100 entries/u)).toBeInTheDocument();
  });
});

