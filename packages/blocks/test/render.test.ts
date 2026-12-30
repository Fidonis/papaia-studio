import type { StudioClient } from "@papaia-studio/sdk";
import axe from "axe-core";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ANNOUNCEMENT_HOLD_MS, renderApp, type AppHandle, type RenderOptions } from "../src/render/app.js";
import type { CustomBlockContext } from "../src/render/env.js";
import { periodKey } from "../src/render/format.js";
import { sampleClient } from "../src/sample.js";
import { starterScreens } from "../src/starters.js";
import type { ScreensV1 } from "../src/types.js";
import { everyBlock, flush } from "./helpers.js";

let root: HTMLElement;
let handle: AppHandle | undefined;

beforeEach(() => {
  // jsdom has no canvas; Chart.js is replaced by stubs in these tests.
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue(null);
  root = document.createElement("div");
  document.body.replaceChildren(root);
});

afterEach(() => {
  handle?.destroy();
  handle = undefined;
  delete (globalThis as { Chart?: unknown }).Chart;
});

async function mount(screens: ScreensV1, options: Partial<RenderOptions> = {}, client: StudioClient = sampleClient(screens)): Promise<StudioClient> {
  handle = renderApp(root, screens, { client, locale: "en", ...options });
  await flush();
  return client;
}

async function violations(): Promise<string[]> {
  const result = await axe.run(root, { rules: { "color-contrast": { enabled: false } } });
  return result.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(" ")).join(", ")}`);
}

function block(id: string): HTMLElement {
  const element = root.querySelector<HTMLElement>(`[data-block-id="${id}"]`);
  if (element === null) throw new Error(`block ${id} not rendered`);
  return element;
}

function button(scope: ParentNode, text: string): HTMLButtonElement {
  const found = [...scope.querySelectorAll("button")].find((b) => b.textContent.trim() === text);
  if (found === undefined) throw new Error(`no button "${text}"`);
  return found;
}

function type(input: Element | null, value: string): void {
  if (!(input instanceof HTMLInputElement || input instanceof HTMLTextAreaElement || input instanceof HTMLSelectElement)) throw new Error("not an input");
  input.value = value;
  input.dispatchEvent(new Event(input instanceof HTMLSelectElement ? "change" : "input", { bubbles: true }));
}

function labelled(scope: ParentNode, label: string): HTMLElement {
  const target = [...scope.querySelectorAll("label")].find((l) => l.textContent.replace(/\s*\(required\)/u, "").trim() === label);
  const id = target?.getAttribute("for");
  const element = id === null || id === undefined ? null : scope.querySelector<HTMLElement>(`#${id}`);
  if (element === null) throw new Error(`no field "${label}"`);
  return element;
}

describe("renderApp", () => {
  it("renders the screen title, navigation and every block", async () => {
    await mount(everyBlock());
    expect(root.querySelector("h1")?.textContent).toBe("Everything");
    expect([...root.querySelectorAll(".pb-tab")].map((b) => b.textContent)).toEqual(["Everything", "Second"]);
    for (const id of ["h", "t", "k-count", "k-sum", "k-view", "c", "tbl", "f", "cl", "x"]) {
      expect(block(id)).toBeTruthy();
    }
    expect(block("k-count").classList.contains("pb-w-quarter")).toBe(true);
    expect(block("tbl").classList.contains("pb-w-full")).toBe(true);
    expect(root.querySelector(".pb-state-loading")).toBeNull();
  });

  it("heading and text: paragraphs from blank lines, no HTML", async () => {
    const screens: ScreensV1 = { version: 1, screens: [{ id: "a", title: "A", blocks: [{ id: "h", type: "heading", text: "<b>Hi</b>", level: 1 }, { id: "t", type: "text", text: "One <i>x</i>\n\nTwo" }] }] };
    await mount(screens);
    expect(block("h").querySelector("h2.pb-heading-1")?.textContent).toBe("<b>Hi</b>");
    expect(block("h").querySelector("b")).toBeNull();
    expect([...block("t").querySelectorAll("p")].map((p) => p.textContent)).toEqual(["One <i>x</i>", "Two"]);
  });

  it("heading levels follow the screen title and headingOffset", async () => {
    const screens: ScreensV1 = {
      version: 1,
      tables: [{ name: "items", columns: [{ name: "title", type: "text" }] }],
      sources: { items: { kind: "table", table: "items" } },
      screens: [
        {
          id: "a",
          title: "A",
          blocks: [
            { id: "h1", type: "heading", text: "One", level: 1 },
            { id: "h2", type: "heading", text: "Two", level: 2 },
            { id: "k", type: "kpi", source: "items", label: "Count" },
          ],
        },
      ],
    };
    const tags = (): string[] => [".pb-title", '[data-block-id="h1"] .pb-heading', '[data-block-id="h2"] .pb-heading', ".pb-kpi-label"].map((s) => root.querySelector(s)?.tagName ?? "");
    await mount(screens);
    expect(tags()).toEqual(["H1", "H2", "H3", "H2"]);
    handle?.destroy();
    await mount(screens, { headingOffset: 2 });
    expect(tags()).toEqual(["H2", "H3", "H4", "H3"]);
  });

  it("kpi: count, currency and percent in the chosen language", async () => {
    const screens = everyBlock();
    await mount(screens, { locale: "de" }, sampleClient(screens, { viewSamples: { "sales-by-month": [{ rate: 0.25 }, { rate: 0.35 }] } }));
    expect(block("k-count").querySelector(".pb-kpi-value")?.textContent).toBe("8");
    expect(block("k-sum").querySelector(".pb-kpi-value")?.textContent).toMatch(/€$/u);
    expect(block("k-view").querySelector(".pb-kpi-value")?.textContent).toBe("30 %");
  });

  it("kpi: loading, then a plain error with retry", async () => {
    const screens = everyBlock();
    const client = sampleClient(screens);
    let fail = true;
    const view = client.data.view.bind(client.data);
    vi.spyOn(client.data, "view").mockImplementation((name: string) => (fail ? Promise.reject(Object.assign(new Error("x"), { code: "rate_limited" })) : view(name)));
    handle = renderApp(root, screens, { client, locale: "en" });
    expect(block("k-view").textContent).toContain("Loading");
    await flush();
    expect(block("k-view").querySelector("[role=alert]")?.textContent).toContain("Too many requests");
    fail = false;
    button(block("k-view"), "Try again").click();
    await flush();
    expect(block("k-view").querySelector(".pb-kpi-value")).not.toBeNull();
  });

  it("chart: Chart.js gets the aggregated series and the figures are also a table", async () => {
    const created: { type: string; data: { labels: string[]; datasets: { data: number[] }[] } }[] = [];
    const destroy = vi.fn();
    (globalThis as { Chart?: unknown }).Chart = class {
      constructor(canvas: HTMLCanvasElement, config: { type: string; data: { labels: string[]; datasets: { data: number[] }[] } }) {
        expect(canvas.tagName).toBe("CANVAS");
        created.push(config);
      }
      destroy = destroy;
    };
    const screens = everyBlock();
    const rows = [
      { month: "2026-02", revenue: 10 },
      { month: "2026-01", revenue: 5 },
      { month: "2026-02", revenue: 20 },
    ];
    await mount(screens, {}, sampleClient(screens, { viewSamples: { "sales-by-month": rows } }));
    const last = created.at(-1);
    expect(last?.type).toBe("line");
    expect(last?.data.labels).toEqual(["Jan 2026", "Feb 2026"]);
    expect(last?.data.datasets[0]?.data).toEqual([5, 30]);
    const canvas = block("c").querySelector("canvas");
    expect(canvas?.getAttribute("role")).toBe("img");
    expect(canvas?.getAttribute("aria-label")).toContain("Highest: Feb 2026 with 30");
    expect(block("c").querySelector("details summary")?.textContent).toBe("Show figures as a table");
    expect([...block("c").querySelectorAll("tbody tr")].map((r) => r.textContent)).toEqual(["Jan 20265", "Feb 202630"]);
    handle?.destroy();
    handle = undefined;
    expect(destroy).toHaveBeenCalled();
  });

  it("chart: without Chart.js the table stands alone; categories by value", async () => {
    const screens: ScreensV1 = {
      version: 1,
      sources: { v: { kind: "view", view: "v" } },
      screens: [{ id: "a", title: "A", blocks: [{ id: "c", type: "chart", source: "v", x: "team", chart: "bar" }] }],
    };
    await mount(screens, {}, sampleClient(screens, { viewSamples: { v: [{ team: "A" }, { team: "B" }, { team: "B" }, { team: null }] } }));
    expect(block("c").querySelector("canvas")).toBeNull();
    expect(block("c").querySelector("details")).toBeNull();
    expect([...block("c").querySelectorAll("tbody th")].map((th) => th.textContent)).toEqual(["B", "A", "(empty)"]);
  });

  it("data sources: a block bound to a Data metric version says where its figures come from", async () => {
    const screens: ScreensV1 = {
      version: 1,
      sources: { m1: { kind: "data", metric: { id: "auftragswert", version: 1 }, dimensions: ["region"] } },
      screens: [{ id: "main", title: "Auftragswert", blocks: [{ id: "k", type: "kpi", source: "m1", label: "auftragswert" }] }],
    };
    await mount(screens);
    expect(block("k").textContent).toContain("The figures come from Data");
    expect(block("k").querySelector("[role=alert]")).not.toBeNull();
    expect(block("k").querySelector("button")).toBeNull();
  });

  it("chart: empty source says so", async () => {
    const screens: ScreensV1 = { version: 1, sources: { v: { kind: "view", view: "v" } }, screens: [{ id: "a", title: "A", blocks: [{ id: "c", type: "chart", source: "v", x: "team" }] }] };
    await mount(screens, {}, sampleClient(screens, { viewSamples: { v: [] } }));
    expect(block("c").textContent).toContain("There is nothing to show yet.");
  });

  it("table: search, sort and paging", async () => {
    await mount(everyBlock());
    const table = block("tbl");
    expect(table.querySelector(".pb-count")?.textContent).toBe("8 entries");
    expect(table.querySelectorAll("tbody tr")).toHaveLength(5);
    expect(table.querySelector(".pb-pager span")?.textContent).toBe("Page 1 of 2");
    button(table, "Next page").click();
    await flush();
    expect(table.querySelectorAll("tbody tr")).toHaveLength(3);
    const sortButton = table.querySelector<HTMLButtonElement>('button[aria-label="Sort by Pieces"]');
    sortButton?.click();
    await flush();
    expect(sortButton?.closest("th")?.getAttribute("aria-sort")).toBe("ascending");
    sortButton?.click();
    await flush();
    expect(sortButton?.closest("th")?.getAttribute("aria-sort")).toBe("descending");
    type(table.querySelector('input[type="search"]'), "zzz-no-match");
    await flush();
    expect(table.textContent).toContain("No entries match your search.");
  });

  it("table: inline edit saves through store.update", async () => {
    const screens = everyBlock();
    const client = sampleClient(screens);
    const update = vi.spyOn(client.store, "update");
    await mount(screens, {}, client);
    const table = block("tbl");
    const edit = table.querySelector<HTMLButtonElement>('button[aria-label^="Edit entry"]');
    edit?.click();
    await flush();
    const input = table.querySelector<HTMLInputElement>('.pb-row-editing input[aria-label="Customer"]');
    expect(input).not.toBeNull();
    type(input, "Changed Ltd");
    await flush();
    button(table, "Save").click();
    await flush();
    expect(update).toHaveBeenCalledWith("orders", { id: "sample-orders-1" }, expect.objectContaining({ customer: "Changed Ltd" }));
    expect(table.querySelector("[role=status]")?.textContent).toBe("Changes saved.");
    expect(table.textContent).toContain("Changed Ltd");
  });

  it("table: inline edit refuses invalid numbers", async () => {
    const screens = everyBlock();
    const client = sampleClient(screens);
    const update = vi.spyOn(client.store, "update");
    await mount(screens, {}, client);
    const table = block("tbl");
    table.querySelector<HTMLButtonElement>('button[aria-label^="Edit entry"]')?.click();
    await flush();
    type(table.querySelector('.pb-row-editing input[aria-label="Pieces"]'), "2.5");
    await flush();
    button(table, "Save").click();
    await flush();
    expect(update).not.toHaveBeenCalled();
    expect(table.querySelector('input[aria-label="Pieces"]')?.getAttribute("aria-invalid")).toBe("true");
    button(table, "Cancel").click();
    await flush();
    expect(table.querySelector(".pb-row-editing")).toBeNull();
  });

  it("table: delete asks first, then deletes", async () => {
    const screens = everyBlock();
    const client = sampleClient(screens);
    const remove = vi.spyOn(client.store, "delete");
    await mount(screens, {}, client);
    const table = block("tbl");
    table.querySelector<HTMLButtonElement>('button[aria-label^="Delete entry"]')?.click();
    await flush();
    expect(table.textContent).toContain("Delete this entry?");
    button(table, "Keep").click();
    await flush();
    expect(remove).not.toHaveBeenCalled();
    table.querySelector<HTMLButtonElement>('button[aria-label^="Delete entry"]')?.click();
    await flush();
    button(table, "Yes, delete").click();
    await flush();
    expect(remove).toHaveBeenCalledWith("orders", { id: "sample-orders-1" });
    expect(table.querySelector(".pb-count")?.textContent).toBe("7 entries");
    expect(table.querySelector("[role=status]")?.textContent).toBe("Entry deleted.");
  });

  it("table: CSV export goes through export.create", async () => {
    const screens = everyBlock();
    const client = sampleClient(screens);
    const create = vi.spyOn(client.export, "create");
    await mount(screens, {}, client);
    button(block("tbl"), "Download as CSV").click();
    await flush();
    expect(create).toHaveBeenCalledWith(expect.objectContaining({ format: "csv", table: "orders", filename: "tbl.csv" }));
    const columns = (create.mock.calls[0]?.[0] as { columns?: readonly string[] } | undefined)?.columns;
    expect(columns).not.toContain("photo");
    expect(block("tbl").querySelector("[role=status]")?.textContent).toBe("Export tbl.csv created.");
  });

  it("table: the CSV is written as the table shows it, in the notation of the language", async () => {
    const screens: ScreensV1 = { ...everyBlock(), labels: { kind: { new: "Neukunde", repeat: "Stammkunde" } } };
    const client = sampleClient(screens);
    const create = vi.spyOn(client.export, "create");
    await mount(screens, { locale: "de" }, client);
    expect(block("tbl").querySelector(".pb-export-scope")).toBeNull();
    button(block("tbl"), "Als CSV herunterladen").click();
    await flush();
    const request = create.mock.calls[0]?.[0] as { csv?: Record<string, unknown>; where?: unknown } | undefined;
    expect(request?.where).toBeUndefined();
    expect(request?.csv).toEqual({
      delimiter: ";",
      decimal: ",",
      date_format: "dd.mm.yyyy",
      encoding: "utf-8-sig",
      header: true,
      headers: ["Customer", "Region", "Kind", "Amount", "Pieces", "Urgent", "Due", "Taken at", "Notes", "Contact person"],
      types: { amount: "number", pieces: "number", due: "date", taken_at: "datetime" },
      labels: { kind: { new: "Neukunde", repeat: "Stammkunde" }, urgent: { true: "Ja", false: "Nein" } },
    });
    handle?.destroy();
    const english = sampleClient(everyBlock());
    const englishCreate = vi.spyOn(english.export, "create");
    await mount(everyBlock(), {}, english);
    button(block("tbl"), "Download as CSV").click();
    await flush();
    expect(englishCreate.mock.calls[0]?.[0]).toMatchObject({ csv: { delimiter: ",", decimal: ".", date_format: "yyyy-mm-dd", encoding: "utf-8-sig" } });
  });

  it("table: with a search the CSV holds the shown entries, or all of them when the person chooses so", async () => {
    const screens = everyBlock();
    const client = sampleClient(screens);
    const create = vi.spyOn(client.export, "create");
    await mount(screens, {}, client);
    const table = block("tbl");
    const search = table.querySelector<HTMLInputElement>('input[type="search"]');
    if (search === null) throw new Error("no search");
    const first = table.querySelector("tbody th")?.textContent ?? "";
    search.value = first;
    search.dispatchEvent(new Event("input", { bubbles: true }));
    await flush();
    const shown = table.querySelectorAll("tbody tr").length;
    const choice = table.querySelector(".pb-export-scope");
    expect(choice?.textContent).toContain(shown === 1 ? "Only the one shown entry" : `Only the ${String(shown)} shown entries`);
    expect(button(table, "Download as CSV").getAttribute("aria-describedby")).toBe(choice?.id);
    expect(await violations()).toEqual([]);
    button(table, "Download as CSV").click();
    await flush();
    const narrowed = create.mock.calls[0]?.[0] as { where?: { id?: { in?: string[] } } } | undefined;
    expect(narrowed?.where?.id?.in).toHaveLength(shown);
    table.querySelector<HTMLInputElement>('.pb-export-scope input[value="all"]')?.click();
    await flush();
    button(table, "Download as CSV").click();
    await flush();
    expect((create.mock.calls[1]?.[0] as { where?: unknown } | undefined)?.where).toBeUndefined();
  });

  it("table: a view table exports its rows and cannot be edited", async () => {
    const screens: ScreensV1 = {
      version: 1,
      sources: { v: { kind: "view", view: "v" } },
      screens: [{ id: "a", title: "A", blocks: [{ id: "t", type: "table", source: "v", export: true, search: false }] }],
    };
    const client = sampleClient(screens, { viewSamples: { v: [{ name: "A", amount: 3, due: "2026-01-02", rate: "-12.50", code: "000123" }] } });
    const create = vi.spyOn(client.export, "create");
    await mount(screens, {}, client);
    expect(block("t").querySelector('input[type="search"]')).toBeNull();
    expect(block("t").querySelector('button[aria-label^="Edit"]')).toBeNull();
    expect(block("t").querySelector("tbody")?.textContent).toBe("A32 Jan 2026-12.50000123");
    button(block("t"), "Download as CSV").click();
    await flush();
    expect(create).toHaveBeenCalledWith(expect.objectContaining({ rows: [{ name: "A", amount: 3, due: "2026-01-02", rate: "-12.50", code: "000123" }], columns: ["name", "amount", "due", "rate", "code"] }));
    // The values of a view say which columns hold numbers and dates; "000123" stays text.
    const layout = (create.mock.calls[0]?.[0] as { csv?: { types?: Record<string, string> } } | undefined)?.csv;
    expect(layout?.types).toEqual({ amount: "number", due: "date", rate: "number" });
  });

  it("form: validates in plain language and focuses the first problem", async () => {
    const screens = everyBlock();
    const client = sampleClient(screens);
    const insert = vi.spyOn(client.store, "insert");
    await mount(screens, {}, client);
    const form = block("f");
    type(labelled(form, "Pieces"), "1.5");
    form.querySelector("form")?.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true }));
    await flush();
    expect(insert).not.toHaveBeenCalled();
    expect(form.querySelector('[role="alert"]')?.textContent).toBe("Please check the highlighted fields.");
    expect(form.textContent).toContain("Please fill in “Customer”.");
    expect(form.textContent).toContain("Please enter a whole number for “Pieces”.");
    const customer = labelled(form, "Customer");
    expect(customer.getAttribute("aria-invalid")).toBe("true");
    expect(customer.getAttribute("aria-describedby")).toContain("-error");
    expect(document.activeElement).toBe(customer);
  });

  it("form: inserts typed values, announces success, clears and refreshes the list", async () => {
    const screens = everyBlock();
    const client = sampleClient(screens);
    const insert = vi.spyOn(client.store, "insert");
    const capture = vi.spyOn(client.media, "capturePhoto");
    await mount(screens, {}, client);
    const form = block("f");
    type(labelled(form, "Customer"), "  Example GmbH ");
    type(labelled(form, "Region"), "Central");
    form.querySelector<HTMLInputElement>('input[type="radio"][value="repeat"]')?.dispatchEvent(new Event("change", { bubbles: true }));
    type(labelled(form, "Amount"), "12,5");
    labelled(form, "Urgent").click();
    type(labelled(form, "Due"), "2026-12-01");
    type(labelled(form, "Taken at"), "2026-12-01T08:30");
    button(form, "Take photo").click();
    await flush();
    expect(capture).toHaveBeenCalled();
    expect(form.textContent).toContain("Photo added.");
    form.querySelector("form")?.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true }));
    await flush();
    expect(insert).toHaveBeenCalledWith("orders", {
      customer: "Example GmbH",
      region: "Central",
      kind: "repeat",
      amount: 12.5,
      pieces: 1,
      urgent: true,
      due: "2026-12-01",
      taken_at: new Date("2026-12-01T08:30").toISOString(),
      photo: "00000000-0000-4000-8000-000000000001",
    });
    expect(form.querySelector('[role="status"]')?.textContent).toBe("Order saved.");
    expect((labelled(form, "Customer") as HTMLInputElement).value).toBe("");
    expect((labelled(form, "Pieces") as HTMLInputElement).value).toBe("1");
    expect(block("tbl").querySelector(".pb-count")?.textContent).toBe("9 entries");
    expect(block("k-count").querySelector(".pb-kpi-value")?.textContent).toBe("9");
  });

  it("form: \"Photo added.\" is said once and does not stay in the live region", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      const screens = everyBlock();
      await mount(screens, {}, sampleClient(screens));
      const region = root.querySelector(".pb-visually-hidden[role=status]");
      button(block("f"), "Take photo").click();
      await flush();
      await vi.advanceTimersByTimeAsync(100);
      expect(region?.textContent).toBe("Photo added.");
      await vi.advanceTimersByTimeAsync(ANNOUNCEMENT_HOLD_MS);
      expect(region?.textContent).toBe("");
      expect(region?.getAttribute("aria-live")).toBe("polite");
      // The field itself still says that the entry holds a photo.
      expect(block("f").querySelector(".pb-photo-status")?.textContent).toBe("Photo added.");
    } finally {
      vi.useRealTimers();
    }
  });

  it("form: a cancelled photo is no error; a failed insert is", async () => {
    const screens = everyBlock();
    const client = sampleClient(screens);
    vi.spyOn(client.media, "capturePhoto").mockRejectedValue(Object.assign(new Error("closed"), { code: "media_cancelled" }));
    vi.spyOn(client.store, "insert").mockRejectedValue(Object.assign(new Error("no"), { code: "undeclared" }));
    await mount(screens, {}, client);
    const form = block("f");
    button(form, "Take photo").click();
    await flush();
    expect(form.querySelector('[role="alert"]')?.textContent).toBe("");
    type(labelled(form, "Customer"), "A");
    form.querySelector("form")?.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true }));
    await flush();
    expect(form.querySelector('[role="alert"]')?.textContent).toBe("This app is not allowed to do this. Ask the app owner.");
  });

  it("form: an offline-queued insert says so", async () => {
    const screens = starterScreens("form", { locale: "en" });
    const client = sampleClient(screens);
    vi.spyOn(client.store, "insert").mockResolvedValue({ ids: [], queued: true });
    await mount(screens, {}, client);
    const form = block("report-form");
    type(labelled(form, "Subject"), "Door");
    form.querySelector<HTMLInputElement>('input[type="radio"][value="Hall 1"]')?.dispatchEvent(new Event("change", { bubbles: true }));
    form.querySelector("form")?.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true }));
    await flush();
    expect(form.querySelector('[role="status"]')?.textContent).toContain("Saved on this device");
    // Kept for a lost connection as well as for a platform update (ADR-0100): the reason is not guessed.
    expect(form.querySelector('[role="status"]')?.textContent).not.toMatch(/connection/iu);
  });

  it("checklist: ticks insert, untick updates, notes are saved, period is today's", async () => {
    const screens = everyBlock();
    const client = sampleClient(screens);
    const insert = vi.spyOn(client.store, "insert");
    const update = vi.spyOn(client.store, "update");
    await mount(screens, {}, client);
    const list = block("cl");
    expect(list.textContent).toContain("0 of 2 done");
    const lights = labelled(list, "Lights") as HTMLInputElement;
    lights.click();
    await flush();
    const period = periodKey("day", new Date());
    expect(insert).toHaveBeenCalledWith("checks", { item: "Lights", done: true, period });
    expect(list.textContent).toContain("1 of 2 done");
    expect(list.querySelector(".pb-done")).not.toBeNull();
    const note = list.querySelector<HTMLInputElement>('input[aria-label="Note on “Lights”"]');
    if (note === null) throw new Error("no note field");
    note.value = "bulb 3 replaced";
    note.dispatchEvent(new Event("input", { bubbles: true }));
    note.dispatchEvent(new Event("change", { bubbles: true }));
    await flush();
    expect(update).toHaveBeenCalledWith("checks", { id: "preview-1" }, { done: true, note: "bulb 3 replaced" });
    (labelled(list, "Lights") as HTMLInputElement).click();
    await flush();
    expect(update).toHaveBeenLastCalledWith("checks", { id: "preview-1" }, { done: false, note: "bulb 3 replaced" });
    expect(list.textContent).toContain("0 of 2 done");
  });

  it("checklist: reads the entries of the current period only and rolls back failed writes", async () => {
    const screens = everyBlock();
    const client = sampleClient(screens);
    const period = periodKey("day", new Date());
    await client.store.insert("checks", [
      { item: "Doors", done: true, period },
      { item: "Lights", done: true, period: "1999-01-01" },
    ]);
    await mount(screens, {}, client);
    const list = block("cl");
    expect((labelled(list, "Doors") as HTMLInputElement).checked).toBe(true);
    expect((labelled(list, "Lights") as HTMLInputElement).checked).toBe(false);
    vi.spyOn(client.store, "insert").mockRejectedValue(Object.assign(new Error("x"), { code: "timeout" }));
    (labelled(list, "Lights") as HTMLInputElement).click();
    await flush();
    expect((labelled(list, "Lights") as HTMLInputElement).checked).toBe(false);
    expect(list.querySelector('[role="alert"]')?.textContent).toBe("There is no connection to the platform right now.");
  });

  it("checklist: shift periods", () => {
    expect(periodKey("shift", new Date(2026, 10, 17, 7, 0))).toBe("2026-11-17/early");
    expect(periodKey("shift", new Date(2026, 10, 17, 15, 0))).toBe("2026-11-17/late");
    expect(periodKey("shift", new Date(2026, 10, 17, 23, 0))).toBe("2026-11-17/night");
    expect(periodKey("shift", new Date(2026, 10, 18, 3, 0))).toBe("2026-11-17/night");
    expect(periodKey("none", new Date())).toBe("all");
  });

  it("custom: gets an element and a context limited to its declarations", async () => {
    const seen: { ctx?: CustomBlockContext; element?: HTMLElement } = {};
    const cleanup = vi.fn();
    const hello = vi.fn((element: HTMLElement, ctx: CustomBlockContext) => {
      seen.ctx = ctx;
      seen.element = element;
      const p = document.createElement("p");
      p.textContent = `Hello ${ctx.blockId}`;
      element.append(p);
      return cleanup;
    });
    const screens = everyBlock();
    await mount(screens, { modules: { "custom/hello.js": { default: hello } } });
    expect(block("x").textContent).toContain("Hello x");
    const ctx = seen.ctx;
    if (ctx === undefined) throw new Error("not called");
    expect(ctx.locale).toBe("en");
    expect(ctx.editor).toBe(false);
    expect((await ctx.rows("sales")).length).toBeGreaterThan(0);
    await expect(ctx.rows("orders")).rejects.toThrow(/not declared/u);
    expect(() => ctx.table("orders")).toThrow(/not declared/u);
    await ctx.table("checks").insert({ item: "Doors", done: true, period: periodKey("day", new Date()) });
    await flush();
    expect((labelled(block("cl"), "Doors") as HTMLInputElement).checked).toBe(true);
    handle?.destroy();
    handle = undefined;
    expect(cleanup).toHaveBeenCalled();
  });

  it("custom: a missing or failing module shows a message, the rest of the app works", async () => {
    await mount(everyBlock());
    expect(block("x").querySelector('[role="alert"]')?.textContent).toBe("The code for this block (custom/hello.js) is not part of the app.");
    handle?.destroy();
    await mount(everyBlock(), {
      modules: {
        "custom/hello.js": () => {
          throw new Error("boom");
        },
      },
    });
    await flush();
    expect(block("x").querySelector('[role="alert"]')?.textContent).toBe("The code of this block stopped with an error.");
    expect(block("k-count").querySelector(".pb-kpi-value")?.textContent).toBe("8");
  });

  it("switches screens and reports it; floor mode is a class", async () => {
    const onScreenChange = vi.fn();
    await mount(everyBlock(), { onScreenChange });
    button(root, "Second").click();
    await flush();
    expect(onScreenChange).toHaveBeenCalledWith("second");
    expect(root.querySelector("h1")?.textContent).toBe("Second");
    expect(root.querySelector(".pb-app")?.classList.contains("pb-floor")).toBe(true);
    expect(root.querySelector('[aria-current="page"]')?.textContent).toBe("Second");
  });

  it("opens the screen given by screenId and follows later changes", async () => {
    const screens = everyBlock();
    await mount(screens, { screenId: "second" });
    expect(root.querySelector("h1")?.textContent).toBe("Second");
    handle?.update(screens, { screenId: "main" });
    await flush();
    expect(root.querySelector("h1")?.textContent).toBe("Everything");
  });

  it("shows invalid screens as a plain error instead of throwing", async () => {
    await mount({ version: 1, screens: [] } as unknown as ScreensV1);
    expect(root.querySelector('[role="alert"]')?.textContent).toContain("This app description contains errors");
    handle?.update({ version: 7 } as unknown as ScreensV1);
    await flush();
    expect(root.querySelector('[role="alert"]')?.textContent).toContain("newer version of the block runtime");
  });

  it("update keeps block state and data", async () => {
    const screens = everyBlock();
    const client = sampleClient(screens);
    const query = vi.spyOn(client.store, "query");
    await mount(screens, {}, client);
    type(block("tbl").querySelector('input[type="search"]'), "x");
    await flush();
    const calls = query.mock.calls.length;
    const next = everyBlock();
    const heading = next.screens[0]?.blocks[0];
    if (heading?.type === "heading") heading.text = "Changed";
    handle?.update(next);
    await flush();
    expect(block("h").textContent).toBe("Changed");
    expect(block("tbl").querySelector<HTMLInputElement>('input[type="search"]')?.value).toBe("x");
    expect(query.mock.calls.length).toBe(calls);
  });

  it("a kill switch locks writing", async () => {
    const screens = everyBlock();
    const client = sampleClient(screens);
    let fire: ((data: unknown) => void) | undefined;
    vi.spyOn(client, "on").mockImplementation((_event, handler) => {
      fire = handler;
      return () => undefined;
    });
    await mount(screens, {}, client);
    fire?.(undefined);
    await flush();
    expect(root.querySelector(".pb-banner")?.textContent).toBe("This app has been switched off by the administration.");
    expect(block("f").querySelector<HTMLButtonElement>('button[type="submit"]')?.disabled).toBe(true);
    expect(block("tbl").querySelector('button[aria-label^="Edit"]')).toBeNull();
  });

  it("German texts", async () => {
    await mount(starterScreens("list"), { locale: "de" });
    expect(root.textContent).toContain("Suchen");
    expect(root.textContent).toContain("Als CSV herunterladen");
    expect(root.querySelector(".pb-count")?.textContent).toBe("8 Einträge");
  });
});

describe("editor mode", () => {
  it("every block is selectable by click and keyboard, the selected one is marked", async () => {
    const onSelect = vi.fn();
    const screens = everyBlock();
    await mount(screens, { editor: { selected: "k-sum", onSelect } });
    expect(root.querySelector(".pb-app")?.classList.contains("pb-editor")).toBe(true);
    // The host page (the builder) owns the main landmark.
    expect(root.querySelector("main")).toBeNull();
    expect(root.querySelectorAll(".pb-editable")).toHaveLength(10);
    expect(block("k-sum").classList.contains("pb-selected")).toBe(true);
    expect(block("k-count").classList.contains("pb-selected")).toBe(false);
    block("t").querySelector("p")?.click();
    expect(onSelect).toHaveBeenLastCalledWith("t");
    block("cl").dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true }));
    expect(onSelect).toHaveBeenLastCalledWith("cl");
    handle?.update(screens, { editor: { selected: "cl", onSelect } });
    await flush();
    expect(block("cl").classList.contains("pb-selected")).toBe(true);
    expect(block("k-sum").classList.contains("pb-selected")).toBe(false);
  });

  it("names frames for people, marks the selected one and keeps sample controls out of the tab order", async () => {
    const screens = everyBlock();
    await mount(screens, { editor: { selected: "cl", onSelect: () => undefined, name: (id) => (id === "cl" ? "Checklist: Doors" : undefined) } });
    const frame = block("cl");
    expect(frame.getAttribute("aria-label")).toBe("Checklist: Doors. Press Enter to select it, arrow keys for the next block.");
    expect(frame).toHaveProperty("tabIndex", 0);
    expect(frame.getAttribute("aria-current")).toBe("true");
    expect(block("t").getAttribute("aria-current")).toBeNull();
    // Without a name the kind is used, never the internal id.
    expect(block("f").getAttribute("aria-label")).toMatch(/^Form\. /u);
    // One tab stop: every other frame is -1, every body inert.
    expect(Array.from(root.querySelectorAll<HTMLElement>(".pb-editable")).filter((f) => f.tabIndex === 0)).toHaveLength(1);
    for (const body of root.querySelectorAll(".pb-block-body")) expect(body.hasAttribute("inert")).toBe(true);
  });

  it("moves focus between frames with the arrow keys, Home and End", async () => {
    await mount(everyBlock(), { editor: { onSelect: () => undefined } });
    const frames = Array.from(root.querySelectorAll<HTMLElement>(".pb-editable"));
    const first = frames[0];
    const second = frames[1];
    const last = frames.at(-1);
    if (first === undefined || second === undefined || last === undefined) throw new Error("frames missing");
    expect(first.tabIndex).toBe(0);
    first.focus();
    first.dispatchEvent(new KeyboardEvent("keydown", { key: "ArrowDown", bubbles: true }));
    expect(document.activeElement).toBe(second);
    expect(second.tabIndex).toBe(0);
    expect(first.tabIndex).toBe(-1);
    second.dispatchEvent(new KeyboardEvent("keydown", { key: "End", bubbles: true }));
    expect(document.activeElement).toBe(last);
    last.dispatchEvent(new KeyboardEvent("keydown", { key: "Home", bubbles: true }));
    expect(document.activeElement).toBe(first);
  });

  it("writes still work against the sample client when the preview is tried out, and also select the block", async () => {
    const onSelect = vi.fn();
    const screens = everyBlock();
    await mount(screens, { editor: { onSelect, interactive: true } });
    for (const body of root.querySelectorAll(".pb-block-body")) expect(body.hasAttribute("inert")).toBe(false);
    (labelled(block("cl"), "Doors") as HTMLInputElement).click();
    await flush();
    expect(onSelect).toHaveBeenCalledWith("cl");
    expect(block("cl").textContent).toContain("1 of 2 done");
  });
});

describe("accessibility", () => {
  const rules = { "color-contrast": { enabled: false } };
  it.each([
    ["every block", everyBlock()],
    ["dashboard", starterScreens("dashboard", { locale: "en" })],
    ["form", starterScreens("form")],
    ["checklist", starterScreens("checklist")],
    ["list", starterScreens("list")],
  ] as const)("%s has no axe violations", async (_, screens) => {
    (globalThis as { Chart?: unknown }).Chart = class {
      destroy(): void {
        // nothing to clean up
      }
    };
    await mount(screens);
    const result = await axe.run(root, { rules });
    expect(result.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(" ")).join(", ")}`)).toEqual([]);
  });

  it("the editor view has no axe violations", async () => {
    await mount(everyBlock(), { editor: { selected: "f", onSelect: () => undefined } });
    const result = await axe.run(root, { rules });
    expect(result.violations.map((v) => v.id)).toEqual([]);
  });
});

describe("sample client language", () => {
  it("writes German sample words for German apps and English ones by default", async () => {
    const screens = starterScreens("list", { locale: "de" });
    const table = screens.tables?.[0]?.name ?? "";
    const text = (rows: readonly object[]): string => JSON.stringify(rows);
    const de = await sampleClient(screens, { locale: "de" }).store.query(table);
    const en = await sampleClient(screens).store.query(table);
    expect(text(de.rows)).toMatch(/Beispiel/u);
    expect(text(de.rows)).not.toMatch(/Sample|Example/u);
    expect(text(en.rows)).toMatch(/Sample|Example/u);
  });
});

describe("app language", () => {
  it("takes the language an app declares over the person's", async () => {
    const { appLocale } = await import("../src/boot.js");
    expect(appLocale("de")).toBe("de");
    expect(appLocale("de-AT")).toBe("de");
    expect(appLocale("EN")).toBe("en");
    expect(appLocale("")).toBeUndefined();
    expect(appLocale("fr")).toBeUndefined();
  });
});
