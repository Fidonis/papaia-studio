/**
 * Number formats in the simple builder (ADR-0098): the proposal from type and
 * name, taken over only by a click, the settings on the Data tab and next to a
 * field, and what happens to formats when a source goes.
 */
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { validateScreens } from "@papaia-studio/blocks";
import { describe, expect, it, vi } from "vitest";

import type { Draft, ManifestOptions } from "../../src/api/types";
import { formatExample, formatFields, proposeFormat, withKind, withMoneyFormats } from "../../src/features/builder/simple/formats";
import { catalogFields, type ColumnType, type FieldFormat, findBlock, removeSource, removeTable, type Screens, SCREENS_PATH, serialiseScreens, setFormat, tidyFormats, toRuntime } from "../../src/features/builder/simple/model";
import { AUTOSAVE_DELAY_MS } from "../../src/features/builder/simple/useBlockDraft";
import { axe, json, present, type Recorded, renderApp } from "../utils";

vi.setConfig({ testTimeout: 30_000 });

const FIELDS = [{ name: "customer_no", type: "number" }, { name: "postcode", type: null }, { name: "grand_total", type: "number" }, { name: "discount", type: "number" }, { name: "status", type: "text" }, { name: "remark", type: null }];
const OPTIONS = {
  author: { level: "Q2", state: "active", attribute_names: [] }, teams: [{ name: "purchasing", display_name: "Purchasing" }], views: [], llm_models: [], export_formats: [], egress_targets: [],
  connectors: [{ name: "erp", auth_mode: "gateway_sts", tools: ["list_invoices", "silent"].map((name) => ({ name, description: "", data_class: "internal", max_access: "read", arguments: [], input_schema: { properties: {}, required: [] }, output_lists: name === "silent" ? [] : [{ path: "items", fields: FIELDS }], access: [] })) }],
  preset: { name: "default", testgroup_max: 5, reach_review_threshold: 50, offline_max_class: "internal", egress_max_class: "internal", works_council_enabled: true, purpose_categories: { allowed: [], case_by_case: [], forbidden: [] }, export_rules: {}, review: [] },
} as unknown as ManifestOptions;

const APP: Screens = {
  version: 1,
  sources: { invoices: { kind: "tool", connector: "erp", tool: "list_invoices", rows: "items" } },
  screens: [{
    id: "main",
    title: "Invoices",
    blocks: [
      { id: "sum", type: "kpi", source: "invoices", label: "Open", aggregate: "sum", field: "grand_total" },
      { id: "chart", type: "chart", source: "invoices", title: "By state", x: "status", y: "grand_total", aggregate: "sum" },
      { id: "list", type: "table", source: "invoices", title: "All" },
      { id: "states", type: "status", source: "invoices", title: "States", labelField: "status", valueField: "discount", rules: [{ op: "gte", value: 1, tone: "warn", text: "High" }] },
    ],
  }],
};

const DRAFT: Draft = {
  id: "d-1", app_id: "app-1", app_name: "Invoices", app_slug: "invoices", commit_id: "c2", head_commit_id: "c2", console_url: null, updated_at: "2026-11-02T10:00:00Z",
  files: [{ path: "papaia-studio.yaml", size: 300, sha256: "a".repeat(64) }, { path: SCREENS_PATH, size: 900, sha256: "c".repeat(64) }],
};
const MANIFEST = "apiVersion: papaia-studio/v1\nkind: App\nmetadata:\n  slug: invoices\n  name: Invoices\n  team: purchasing\nspec:\n  sdk: \"^0.2\"\n  visibility:\n    reach: private\n  permissions: []\n";
const PREVIEW = {
  approvers: [], owners: { required: true, accountable_missing: false, deputy_missing: false, deputy: "Erika Muster", emergency_contact_missing: false, may_choose_deputy: true },
  team_change: null, authorization: { allowed: true, message_key: "policy.granted" }, check_report: { blocked: false, findings: [] }, outcome: "auto_promote", review_required: false,
  sla_working_days: 0, tier: "G", triggers: [], forbidden_purpose: null, works_council: false, capability_diff: [],
};

const routes = (screens: Screens): Record<string, unknown> => ({
  "GET /api/v1/apps/app-1/drafts/current": DRAFT,
  "GET /api/v1/apps/app-1/drafts/d-1/files": (req: Recorded) => {
    const path = new URL(req.url, "http://x").searchParams.get("path");
    return json({ path, content: path === SCREENS_PATH ? serialiseScreens(screens) : MANIFEST, head_commit_id: "c2" });
  },
  "GET /api/v1/apps/app-1/drafts/d-1/publish-preview": PREVIEW,
  "GET /api/v1/apps/app-1/commits": { items: [], next_page_token: null },
  "GET /api/v1/builder/manifest-options": json(OPTIONS),
  "POST /api/v1/apps/app-1/drafts/d-1/commits": (req: Recorded) => json({ sha: `c-${(req.body as { parent: string }).parent}`, created_at: "2026-11-17T10:00:00Z", message: "m", via: "ui", draft: "main", parent_sha: "c2" }, 201),
});

function saved(calls: readonly Recorded[]): Screens | undefined {
  const bodies = calls.filter((c) => c.method === "POST" && c.url.endsWith("/drafts/d-1/commits")).map((c) => c.body as { changes: { path: string; content_b64: string }[] });
  const file = bodies[bodies.length - 1]?.changes.find((c) => c.path === SCREENS_PATH);
  return file === undefined ? undefined : (JSON.parse(new TextDecoder().decode(Uint8Array.from(atob(file.content_b64), (c) => c.charCodeAt(0)))) as Screens);
}

const plain = (text: string): string => text.replaceAll(String.fromCodePoint(0xa0), " ");
const field = (name: string, type?: ColumnType): { name: string; label: string; type?: ColumnType } => ({ name, label: name, ...(type === undefined ? {} : { type }) });

describe("the proposal", () => {
  it.each([
    ["grand_total", "decimal", "currency"], ["Gesamtbetrag", "decimal", "currency"], ["stueckpreis", undefined, "currency"], ["net_amount", "text", "currency"], ["Umsatz netto", "decimal", "currency"], ["total", "decimal", "currency"], ["cost_per_km", "decimal", "currency"], ["Preis pro Tonnen", "decimal", "currency"],
    ["anteil", "decimal", "percent"], ["Rabatt (%)", "decimal", "percent"], ["Ausschussquote", undefined, "percent"],
    ["Anzahl", "integer", "integer"], ["quantity", "decimal", "integer"], ["number_of_orders", "integer", "integer"], ["total_count", "integer", "integer"],
  ] as const)("%s (%s) looks like %s", (name, type, kind) => {
    expect(proposeFormat(field(name, type))?.kind).toBe(kind);
  });

  it.each([
    ["postcode", "integer"], ["customer_no", "decimal"], ["id", "integer"], ["Kundennummer", "integer"], ["PLZ", undefined], ["account", "integer"],
    ["total_hours", "decimal"], ["net_weight", "decimal"], ["Gesamtgewicht netto", "decimal"], ["Summe Stunden", "decimal"], ["Stundensumme", "decimal"], ["tax_rate", "decimal"], ["Steuersatz", "decimal"], ["year", "integer"], ["Geschäftsjahr", "integer"], ["cost_center", "integer"], ["price_list", "text"],
    ["weight", "decimal"], ["total", "date"], ["paid_amount", "boolean"], ["total", "choice"],
  ] as const)("%s (%s) gets none", (name, type) => {
    expect(proposeFormat(field(name, type))).toBeUndefined();
  });

  it("counts what follows \"Anzahl\" and takes order intake for an amount (N5)", () => {
    expect(proposeFormat(field("Anzahl Tage", "integer"))).toEqual({ kind: "integer" });
    expect(proposeFormat(field("Auftragseingang", "decimal"))).toEqual({ kind: "currency", unit: "EUR" });
  });

  it("writes the app's own amounts as money from the start, and leaves set formats alone (N5)", () => {
    const own: Screens = {
      ...APP,
      formats: { Kosten: { kind: "number" } },
      tables: [{ name: "own", columns: [{ name: "umsatz", label: "Umsatz", type: "decimal" }, { name: "Kosten", type: "decimal" }, { name: "tage", label: "Anzahl Tage", type: "integer" }, { name: "notiz", label: "Preis", type: "text" }] }],
    };
    expect(withMoneyFormats(own).formats).toEqual({ Kosten: { kind: "number" }, umsatz: { kind: "currency", unit: "EUR" } });
  });

  it("proposes a number with the unit % where 25 is stored for 25 percent", () => {
    const percent = { kind: "number", unit: "%" };
    expect(proposeFormat(field("Auslastung in Prozent", "integer"))).toEqual(percent);
    expect(plain(formatExample(percent as FieldFormat, "de"))).toBe("25 %");
    // A form does not ask for 0.25; a source may hold it.
    const own: Screens = { ...APP, tables: [{ name: "own", columns: [{ name: "Rabatt (%)", type: "decimal" }] }] };
    expect(proposeFormat(present(formatFields(own, catalogFields(OPTIONS)).find((f) => f.name === "Rabatt (%)")))).toEqual(percent);
    expect(proposeFormat(field("Rabatt (%)", "decimal"))).toEqual({ kind: "percent" });
  });

  it("reads the currency from the name, and the example is written in the language", () => {
    expect(proposeFormat(field("amount_usd", "decimal"))).toEqual({ kind: "currency", unit: "USD" });
    const total = present(proposeFormat(field("grand_total", "decimal")));
    expect(plain(formatExample(total, "de"))).toBe("26.455,43 €");
    expect(formatExample(total, "en")).toBe("€26,455.43");
    expect(plain(formatExample({ kind: "percent" }, "de"))).toBe("25 %");
    expect(plain(formatExample({ kind: "number", unit: "kg", decimals: 1 }, "de"))).toBe("26.455,4 kg");
    expect(formatExample({ kind: "integer" }, "de")).toBe("26.455");
  });
});

describe("the format of a field", () => {
  it("keeps only settings its kind has", () => {
    const amount: FieldFormat = { kind: "currency", unit: "CHF", decimals: 0 };
    expect(withKind(amount, "number")).toEqual({ kind: "number", decimals: 0 });
    expect(withKind(amount, "percent")).toEqual({ kind: "percent", decimals: 0 });
    expect(withKind(amount, "text")).toEqual({ kind: "text" });
    expect(withKind({ kind: "number", unit: "kg", decimals: 1 }, "integer")).toEqual({ kind: "integer", unit: "kg" });
    expect(withKind({ kind: "number", unit: "kg" }, "currency")).toEqual({ kind: "currency", unit: "EUR" });
  });

  it("is saved in a valid file, and an app without formats stays as it was", () => {
    let next = APP;
    for (const [name, format] of [["grand_total", { kind: "currency", unit: "EUR", decimals: 2 }], ["discount", { kind: "percent" }], ["customer_no", { kind: "text" }], ["remark", { kind: "integer", unit: "Stück" }]] as const) next = setFormat(next, name, format);
    expect(validateScreens(toRuntime(next))).toMatchObject({ ok: true });
    for (const name of Object.keys(present(next.formats))) next = setFormat(next, name, undefined);
    expect(serialiseScreens(next)).toBe(serialiseScreens(APP));
  });

  it("goes with the last source that has the field", () => {
    const table = { name: "own", columns: [{ name: "grand_total", type: "decimal" as const }] };
    const both = setFormat(setFormat({ ...APP, tables: [table] }, "grand_total", { kind: "currency" }), "discount", { kind: "percent" });
    const known = catalogFields(OPTIONS);
    const less = removeSource(both, "invoices", known);
    expect(less.formats).toEqual({ grand_total: { kind: "currency" } });
    expect(removeTable(less, "own", known)).not.toHaveProperty("formats");
    // A source nobody describes may have the field: nothing is thrown away.
    const vague: Screens = { ...both, sources: { ...both.sources, other: { kind: "tool", connector: "erp", tool: "silent" } } };
    expect(removeSource(vague, "invoices", known).formats).toEqual(both.formats);
    expect(tidyFormats(APP, known)).toBe(APP);
  });

  it("is offered for numbers first; codes and text wait to be asked for", () => {
    const fields = formatFields(APP, catalogFields(OPTIONS));
    expect(fields.filter((f) => !f.quiet).map((f) => f.name)).toEqual(["grand_total", "discount"]);
    expect(fields.filter((f) => f.quiet).map((f) => f.name)).toEqual(["customer_no", "postcode", "status", "remark"]);
  });
});

describe("workspace", () => {
  it("shows the proposal with an example, applies it only after the click, and undo takes it back", async () => {
    // The console takes its language from the frame around it (ADR-0084).
    const frame = document.createElement("div");
    frame.className = "pk-shell";
    document.body.append(frame);
    document.documentElement.lang = "de";
    try {
      const { calls, container } = renderApp("/build/app-1", { routes: routes(APP) });
      await userEvent.click(await screen.findByRole("tab", { name: "Daten" }, { timeout: 5000 }));
      const section = present((await screen.findByRole("heading", { name: "Zahlenformate" })).closest("section"));
      const entry = within(section).getByRole("listitem", { name: "Zahlenformat von „grand_total“" });
      expect(plain(entry.textContent)).toContain("Vorschlag: Betrag mit Währung, zum Beispiel 26.455,43 €");
      expect(within(entry).getByRole("combobox", { name: "Format" })).toHaveValue("");
      expect(within(section).queryByRole("listitem", { name: /customer_no|postcode/u })).toBeNull();
      expect(await axe(container)).toHaveNoViolations();
      expect(calls.some((c) => c.method === "POST" && c.url.endsWith("/commits"))).toBe(false);
      within(entry).getByRole("button", { name: "Vorschlag übernehmen für „grand_total“" }).focus();
      await userEvent.keyboard("{Enter}");
      // The button is gone; the keyboard goes on at the format, which says what was set.
      const format = within(entry).getByRole("combobox", { name: "Format" });
      expect(format).toHaveFocus();
      expect(plain(format.getAttribute("aria-describedby") === null ? "" : present(document.getElementById(present(format.getAttribute("aria-describedby")))).textContent)).toBe("Beispiel: 26.455,43 €");
      expect(within(entry).getByRole("combobox", { name: "Format" })).toHaveValue("currency");
      expect(within(entry).getByRole("combobox", { name: "Währung" })).toHaveValue("EUR");
      await userEvent.selectOptions(within(entry).getByRole("combobox", { name: "Nachkommastellen" }), "0");
      expect(plain(entry.textContent)).toContain("Beispiel: 26.455 €");
      expect(await axe(container)).toHaveNoViolations();
      await waitFor(() => {
        expect(saved(calls)?.formats).toEqual({ grand_total: { kind: "currency", unit: "EUR", decimals: 0 } });
      }, { timeout: AUTOSAVE_DELAY_MS + 4000 });
      const undo = within(screen.getByRole("region", { name: "Stand, Rückgängig und Einreichen" })).getByRole("button", { name: "Rückgängig" });
      for (let i = 0; i < 2 && !undo.hasAttribute("disabled"); i += 1) await userEvent.click(undo);
      expect(within(entry).getByRole("combobox", { name: "Format" })).toHaveValue("");
    } finally {
      frame.remove();
      document.documentElement.lang = "";
    }
  });

  it("offers the short choice next to the field in all four building blocks", async () => {
    const { container } = renderApp("/build/app-1", { routes: routes(setFormat(APP, "discount", { kind: "percent" })) });
    const outline = await screen.findByRole("list", { name: "Building blocks on “Invoices”" }, { timeout: 5000 });
    await userEvent.click(within(outline).getByRole("button", { name: "Key figure: Open" }));
    // The key figure's own display comes first; without one the field decides.
    expect(await screen.findByRole("combobox", { name: "Display" })).toHaveValue("");
    await userEvent.selectOptions(screen.getByRole("combobox", { name: "Number format of “grand_total”" }), "currency");
    expect(screen.getByText("Example: €26,455.43")).toBeInTheDocument();
    // A unit of its own decides: the choice for the field would have no effect here.
    await userEvent.type(screen.getByRole("textbox", { name: "Unit" }), "t");
    expect(screen.queryByRole("combobox", { name: /^Number format of/u })).toBeNull();
    expect(screen.getByRole("combobox", { name: "Display" })).toHaveValue("number");
    expect(screen.getByRole("textbox", { name: "Unit" })).toHaveAccessibleDescription("This unit takes precedence over the number format of the field.");
    await userEvent.clear(screen.getByRole("textbox", { name: "Unit" }));
    expect(screen.getByRole("combobox", { name: "Display" })).toHaveValue("");
    expect(screen.getByRole("combobox", { name: "Number format of “grand_total”" })).toHaveValue("currency");
    await userEvent.selectOptions(screen.getByRole("combobox", { name: "Display" }), "number");
    expect(screen.queryByRole("combobox", { name: /^Number format of/u })).toBeNull();
    await userEvent.click(within(outline).getByRole("button", { name: "Chart: By state" }));
    expect(await screen.findByRole("combobox", { name: "Number format of “grand_total”" })).toHaveValue("currency");
    await userEvent.click(within(outline).getByRole("button", { name: "Table: All" }));
    const group = await screen.findByRole("group", { name: "Number formats" });
    expect(within(group).getAllByRole("combobox").map((x) => (x as HTMLSelectElement).value)).toEqual(["currency", "percent"]);
    expect(await axe(container)).toHaveNoViolations();
    await userEvent.click(within(outline).getByRole("button", { name: "States: States" }));
    expect(await screen.findByRole("combobox", { name: "Number format of “discount”" })).toHaveAccessibleDescription("Example: 25% (0.25 becomes 25%)");
  });

  it("reaches the other fields, and asks for the name where nobody describes them", async () => {
    const vague: Screens = { ...APP, sources: { invoices: { kind: "tool", connector: "erp", tool: "silent" } } };
    renderApp("/build/app-1", { routes: routes(vague) });
    await userEvent.click(await screen.findByRole("tab", { name: "Data" }, { timeout: 5000 }));
    await userEvent.type(await screen.findByRole("textbox", { name: "Another field" }), "net_price");
    await userEvent.click(screen.getByRole("button", { name: "Add field" }));
    const entry = await screen.findByRole("listitem", { name: "Number format of “net_price”" });
    await userEvent.selectOptions(within(entry).getByRole("combobox", { name: "Format" }), "number");
    await userEvent.type(await within(entry).findByRole("textbox", { name: "Unit" }), "kg");
    expect(plain(entry.textContent)).toContain("Example: 26,455.43 kg");
  });

  it("a format set in the workspace leaves the blocks as they are", () => {
    const next = setFormat(APP, "grand_total", { kind: "currency", unit: "EUR" });
    expect(findBlock(next, "sum")).toEqual(findBlock(APP, "sum"));
  });
});
