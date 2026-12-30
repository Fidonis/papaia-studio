/** Import files for another system from the entries of an app table (ADR-0114). */
import type { ExportRequest, Row, StudioClient } from "@papaia-studio/sdk";
import axe from "axe-core";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { deriveManifestSpec } from "../src/derive.js";
import { renderApp, type AppHandle } from "../src/render/app.js";
import { importRows, MOST_ENTRIES, whereOf, withoutMissing } from "../src/render/import-file.js";
import { sampleClient } from "../src/sample.js";
import type { ExportFile, ScreensV1, Table, TableBlock } from "../src/types.js";
import { validateScreens } from "../src/validate.js";
import { flush } from "./helpers.js";

const NOTES: Table = {
  name: "delivery_notes",
  columns: [
    { name: "note_no", type: "text" },
    { name: "order_no", type: "text" },
    { name: "delivered_on", type: "date" },
    { name: "weight", type: "decimal" },
    { name: "dg_result", type: "choice", options: ["found", "possible", "none", "unreadable"] },
    { name: "confirmed", type: "boolean" },
    { name: "page", type: "photo" },
  ],
};

const FILE: ExportFile = {
  label: "Booking proposal",
  filename: "booking",
  only: [{ column: "confirmed", value: true }],
  columns: [
    { header: "Beleg", field: "note_no" },
    { header: "Datum", field: "delivered_on" },
    { header: "Menge", field: "weight" },
    { header: "Gefahrgut", field: "dg_result", map: { found: "J", possible: "J", none: "", unreadable: "?" } },
    { header: "Bestellung", lookup: "order_id" },
    { header: "Lieferant", lookup: "supplier_no" },
    { header: "Art", value: "WE" },
  ],
  delimiter: ";",
  decimal: ",",
  dateFormat: "dd.mm.yyyy",
  encoding: "cp1252",
  lookup: { source: "orders", field: "order_no", column: "order_no" },
};

const ENTRIES: Row[] = [
  { id: "1", note_no: "LS-1", order_no: "B-100", delivered_on: "2026-12-03", weight: 1200.4, dg_result: "found", confirmed: true },
  { id: "2", note_no: "LS-2", order_no: "B-999", delivered_on: "2026-12-04", weight: 5, dg_result: "none", confirmed: true },
  { id: "3", note_no: "LS-3", order_no: "B-100", delivered_on: "2026-12-05", weight: 1, dg_result: "none", confirmed: false },
];
const ORDERS: Row[] = [{ order_no: "B-100", order_id: 4500012, supplier_no: "007001" }];

describe("the rows of an import file", () => {
  it("takes only entries that meet the conditions, maps values and looks the order up", () => {
    const made = importRows(FILE, NOTES, ENTRIES, ORDERS);
    expect(made.columns).toEqual(["c1", "c2", "c3", "c4", "c5", "c6", "c7"]);
    expect(made.rows).toEqual([
      { c1: "LS-1", c2: "2026-12-03", c3: 1200.4, c4: "J", c5: 4500012, c6: "007001", c7: "WE" },
      { c1: "LS-2", c2: "2026-12-04", c3: 5, c4: "", c5: null, c6: null, c7: "WE" },
    ]);
    expect(made.unmatched).toBe(1);
    expect(made.missing.map((entry) => entry["note_no"])).toEqual(["LS-2"]);
    expect(made.missingAt).toEqual([1]);
    expect(withoutMissing(made).rows.map((row) => row["c1"])).toEqual(["LS-1"]);
    expect(made.layout).toEqual({
      delimiter: ";",
      decimal: ",",
      date_format: "dd.mm.yyyy",
      encoding: "cp1252",
      header: true,
      headers: ["Beleg", "Datum", "Menge", "Gefahrgut", "Bestellung", "Lieferant", "Art"],
      // A supplier number with leading zeros stays text; a mapped value is the other system's text.
      types: { c2: "date", c3: "number", c5: "number" },
    });
  });

  it("asks the store for the entries that meet the conditions", () => {
    expect(whereOf(FILE)).toEqual({ confirmed: true });
    expect(whereOf({ label: "x", columns: [{ header: "a", value: "b" }] })).toEqual({});
  });

  it("writes plain defaults", () => {
    const made = importRows({ label: "x", columns: [{ header: "Beleg", field: "note_no" }] }, NOTES, ENTRIES);
    expect(made.layout).toEqual({ delimiter: ";", decimal: ",", date_format: "dd.mm.yyyy", encoding: "utf-8", header: true, headers: ["Beleg"] });
    expect(made.rows).toHaveLength(3);
  });
});

const BLOCK: TableBlock = { id: "notes-table", type: "table", source: "notes", export: true, file: FILE };

function app(block: Partial<TableBlock> = {}): ScreensV1 {
  return {
    version: 1,
    sources: { notes: { kind: "table", table: "delivery_notes" }, orders: { kind: "view", view: "erp-orders" } },
    tables: [NOTES],
    screens: [{ id: "main", title: "Notes", blocks: [{ ...BLOCK, ...block }] }],
  };
}

function fakeClient(options: { orders?: Row[] | Error; cut?: boolean; replaced?: number; entries?: Row[] } = {}) {
  const base = sampleClient(app());
  const create = vi.fn<(request: ExportRequest) => Promise<{ filename: string; format: "csv"; size: number; replaced?: number }>>(() =>
    Promise.resolve({ filename: "booking-abc.csv", format: "csv", size: 10, ...(options.replaced === undefined ? {} : { replaced: options.replaced }) }),
  );
  const query = vi.fn((_table: string, opts?: { where?: Record<string, unknown> }) => {
    const meets = (value: unknown, condition: unknown): boolean =>
      typeof condition === "object" && condition !== null && "in" in condition ? (condition.in as unknown[]).includes(value) : value === condition;
    const rows = (options.entries ?? ENTRIES).filter((row) => Object.entries(opts?.where ?? {}).every(([k, v]) => meets(row[k], v)));
    return Promise.resolve({ rows, nextPageToken: null });
  });
  const view = vi.fn(() => {
    const orders = options.orders ?? ORDERS;
    return orders instanceof Error ? Promise.reject(orders) : Promise.resolve({ rows: orders, ...(options.cut === true ? { truncated: true } : {}) });
  });
  const client = { ...base, store: { ...base.store, query }, data: { ...base.data, view }, export: { create } } as unknown as StudioClient;
  return { client, create, query };
}

let root: HTMLElement;
let handle: AppHandle | undefined;

beforeEach(() => {
  root = document.createElement("div");
  document.body.replaceChildren(root);
});

afterEach(() => {
  handle?.destroy();
  handle = undefined;
});

async function press(fakes: ReturnType<typeof fakeClient>, screens: ScreensV1 = app()): Promise<void> {
  expect(validateScreens(screens)).toMatchObject({ ok: true });
  handle = renderApp(root, screens, { client: fakes.client, locale: "en" });
  await flush(10);
  const found = [...root.querySelectorAll("button")].find((b) => b.textContent.trim() === "Booking proposal");
  if (found === undefined) throw new Error(`no button in ${root.textContent}`);
  found.click();
  await flush(10);
}

const status = (): string => root.querySelector(".pb-status")?.textContent ?? "";
const pressed = async (text: string): Promise<void> => {
  const found = [...root.querySelectorAll("button")].find((b) => b.textContent.trim() === text);
  if (found === undefined) throw new Error(`no button ${text} in ${root.textContent}`);
  found.click();
  await flush(10);
};
async function violations(): Promise<string[]> {
  const result = await axe.run(root, { rules: { "color-contrast": { enabled: false }, region: { enabled: false } } });
  return result.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.html).join(" ")}`);
}
const alert = (): string => root.querySelector(".pb-state-error")?.textContent ?? "";

describe("the import file of a table block", () => {
  it("hands the rows and the layout to the platform's exporter", async () => {
    const fakes = fakeClient({ replaced: 2, orders: [...ORDERS, { order_no: "B-999", order_id: 4500099, supplier_no: "007002" }] });
    await press(fakes);
    expect(fakes.query).toHaveBeenCalledWith("delivery_notes", expect.objectContaining({ where: { confirmed: true } }));
    const request = fakes.create.mock.calls[0]?.[0];
    expect(request).toMatchObject({ format: "csv", filename: "booking", columns: ["c1", "c2", "c3", "c4", "c5", "c6", "c7"], csv: { delimiter: ";", encoding: "cp1252" } });
    expect(request && "rows" in request ? request.rows : []).toHaveLength(2);
    expect(status()).toContain("Export booking-abc.csv created.");
    expect(status()).toContain("2 characters cannot be written in this encoding");
  });

  it("names the entries without a match and asks before it makes a file", async () => {
    const fakes = fakeClient();
    await press(fakes);
    expect(fakes.create).not.toHaveBeenCalled();
    const question = root.querySelector(".pb-confirm");
    expect(question?.getAttribute("role")).toBe("group");
    expect(question?.textContent).toContain("The entry “LS-2” has no match in the list to look up. Its columns would stay empty in the file.");
    expect(document.activeElement?.textContent.trim()).toBe("Create without these entries");
    expect(await violations()).toEqual([]);
    await pressed("Create without these entries");
    const request = fakes.create.mock.calls[0]?.[0];
    expect(request && "rows" in request ? request.rows.map((row) => row["c1"]) : []).toEqual(["LS-1"]);
    expect(root.querySelector(".pb-confirm")).toBeNull();
    expect(status()).toContain("Export booking-abc.csv created.");
    expect(status()).toContain("The entry “LS-2” without a match was left out.");
  });

  it("makes no file when the person says so, and none of entries that all lack a match", async () => {
    const fakes = fakeClient();
    await press(fakes);
    await pressed("Create no file");
    expect(fakes.create).not.toHaveBeenCalled();
    expect(status()).toBe("No file was created.");
    handle?.destroy();
    const none = fakeClient({ orders: [] });
    await press(none);
    expect(root.querySelector(".pb-confirm")?.textContent).toContain("“LS-1”, “LS-2”");
    await pressed("Create without these entries");
    expect(none.create).not.toHaveBeenCalled();
    expect(status()).toContain("No entry has a match in the list to look up");
  });

  it("writes only the shown entries while the search hides some, when the person keeps that choice", async () => {
    const fakes = fakeClient({ orders: [...ORDERS, { order_no: "B-999", order_id: 4500099, supplier_no: "007002" }] });
    expect(validateScreens(app())).toMatchObject({ ok: true });
    handle = renderApp(root, app(), { client: fakes.client, locale: "en" });
    await flush(10);
    expect(root.querySelector(".pb-export-scope")).toBeNull();
    const search = root.querySelector<HTMLInputElement>('input[type="search"]');
    if (search === null) throw new Error("no search");
    search.value = "LS-2";
    search.dispatchEvent(new Event("input", { bubbles: true }));
    await flush(10);
    const choice = root.querySelector(".pb-export-scope");
    expect(choice?.querySelector("legend")?.textContent).toBe("Which entries go into the file?");
    expect(choice?.textContent).toContain("Only the one shown entry");
    expect(choice?.textContent).toContain("All entries, also those the search or filter hides");
    expect(await violations()).toEqual([]);
    await pressed("Booking proposal");
    expect(fakes.query).toHaveBeenLastCalledWith("delivery_notes", expect.objectContaining({ where: { confirmed: true, id: { in: ["2"] } } }));
    const request = fakes.create.mock.calls[0]?.[0];
    expect(request && "rows" in request ? request.rows.map((row) => row["c1"]) : []).toEqual(["LS-2"]);
    root.querySelector<HTMLInputElement>('.pb-export-scope input[value="all"]')?.click();
    await flush(10);
    await pressed("Booking proposal");
    const all = fakes.create.mock.calls[1]?.[0];
    expect(all && "rows" in all ? all.rows.map((row) => row["c1"]) : []).toEqual(["LS-1", "LS-2"]);
  });

  it("makes no file when the list to look up is incomplete or cannot be read", async () => {
    for (const options of [{ cut: true }, { orders: Object.assign(new Error("down"), { code: "unavailable" }) }]) {
      const fakes = fakeClient(options);
      await press(fakes);
      expect(fakes.create).not.toHaveBeenCalled();
      expect(alert()).toContain("could not be read in full");
      handle?.destroy();
      handle = undefined;
    }
  });

  it("makes no empty file", async () => {
    const fakes = fakeClient({ entries: [] });
    await press(fakes);
    expect(fakes.create).not.toHaveBeenCalled();
    expect(status()).toContain("No entry meets the conditions");
  });

  it("makes no file with more entries than fit into one request", async () => {
    const entries = Array.from({ length: MOST_ENTRIES + 1 }, (_, i) => ({ ...ENTRIES[0], id: String(i) }));
    const fakes = fakeClient({ entries });
    await press(fakes);
    expect(fakes.create).not.toHaveBeenCalled();
    expect(alert()).toContain("more entries than fit into one file");
  });

  it("derives the view it looks up in and the export", () => {
    const permissions = deriveManifestSpec(app()).permissions;
    expect(permissions).toContainEqual({ kind: "view", view: "erp-orders" });
    expect(permissions).toContainEqual({ kind: "export", formats: ["csv"] });
  });
});

describe("rules of an import file", () => {
  const paths = (screens: ScreensV1): string[] => {
    const result = validateScreens(screens);
    return result.ok ? [] : result.errors.map((e) => e.path);
  };

  it("needs the export, an app table and columns that exist", () => {
    const broken = app({
      export: false,
      file: {
        label: "x",
        only: [{ column: "missing", value: true }],
        columns: [{ header: "a" }, { header: "b", field: "page" }, { header: "c", field: "note_no", value: "x" }, { header: "d", lookup: "order_id" }],
      },
    });
    expect(paths(broken)).toEqual(
      expect.arrayContaining([
        "/screens/0/blocks/0/file",
        "/screens/0/blocks/0/file/only/0/column",
        "/screens/0/blocks/0/file/columns/0",
        "/screens/0/blocks/0/file/columns/1/field",
        "/screens/0/blocks/0/file/columns/2",
        "/screens/0/blocks/0/file/columns/3/lookup",
      ]),
    );
    expect(paths(app({ source: "orders" }))).toContain("/screens/0/blocks/0/file");
  });
});

describe("the question about entries without a match (N6)", () => {
  it("asks before the file exists, in the conditional, not the past", async () => {
    const { translator } = await import("../src/render/i18n.js");
    const de = translator("de");
    expect(de("file.unmatched_ask_one", { names: "„LS-30002“" })).toMatch(/würden in der Datei leer bleiben\.$/u);
    expect(de("file.unmatched_ask", { count: 2, names: "„A“, „B“" })).toMatch(/würden in der Datei leer bleiben\.$/u);
    expect(translator("en")("file.unmatched_ask_one", { names: "A" })).toMatch(/would stay empty in the file\.$/u);
  });
});
