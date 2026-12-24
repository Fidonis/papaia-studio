/** Figures that would be wrong without anybody noticing: each case here was shown as a plain number once. */
import type { Row, StudioClient } from "@papaia-studio/sdk";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { applyFilters, startValue } from "../src/render/filter.js";
import { formatCell, parseNumber, type DataRow } from "../src/render/format.js";
import { DataHub, readTool, toolRows } from "../src/render/hub.js";
import { translator, type Locale } from "../src/render/i18n.js";
import { parseDraft, toDraft } from "../src/render/inputs.js";
import { renderApp, sampleClient, type AppHandle, type Block, type ScreensV1, type Source } from "../src/index.js";
import { flush } from "./helpers.js";

let root: HTMLElement;
let handle: AppHandle | undefined;

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"], now: new Date(2026, 4, 20, 9, 0) });
  root = document.createElement("div");
  document.body.replaceChildren(root);
});
afterEach(() => {
  handle?.destroy();
  handle = undefined;
  vi.useRealTimers();
});

const VIEW: Record<string, Source> = { v: { kind: "view", view: "v" } };
const TOOL: Record<string, Source> = { t: { kind: "tool", connector: "c", tool: "list" } };
const app = (blocks: Block[], sources: Record<string, Source> = VIEW, more: Partial<ScreensV1> = {}): ScreensV1 => ({ version: 1, sources, screens: [{ id: "main", title: "Main", blocks }], ...more });
type Kpi = Extract<Block, { type: "kpi" }>;
const kpi = (extra: Partial<Kpi> = {}): Kpi => ({ id: "k", type: "kpi", source: "v", label: "Value", aggregate: "sum", field: "n", ...extra });

async function mount(screens: ScreensV1, rows: Record<string, readonly DataRow[]> = {}, client: StudioClient = sampleClient(screens, { viewSamples: rows as Record<string, object[]> }), locale: Locale = "en"): Promise<StudioClient> {
  handle?.destroy();
  handle = renderApp(root, screens, { client, locale });
  await flush();
  return client;
}
function block(id: string): HTMLElement {
  const element = root.querySelector<HTMLElement>(`[data-block-id="${id}"]`);
  if (element === null) throw new Error(`block ${id} not rendered`);
  return element;
}
const figure = (id = "k"): string | undefined => block(id).querySelector(".pb-kpi-value")?.textContent;
const texts = (scope: ParentNode, selector: string): string[] => [...scope.querySelectorAll(selector)].map((e) => e.textContent.trim());
function press(scope: ParentNode, text: string): void {
  const found = [...scope.querySelectorAll("button")].find((b) => b.textContent.trim() === text);
  if (found === undefined) throw new Error(`no button "${text}"`);
  found.click();
}

describe("comparison", () => {
  it("days without a time are not compared up to the hour", async () => {
    await mount(app([kpi({ compare: { field: "d", period: "day" } })]), { v: [{ d: "2026-05-20", n: 40 }, { d: "2026-05-19", n: 100 }] });
    expect(texts(block("k"), ".pb-kpi-compare p")).toEqual(["No comparison up to this time: the data name only days.", "Today: 40. Yesterday (whole day): 100."]);
    expect(block("k").querySelector(".pb-kpi-bad, .pb-kpi-good")).toBeNull();
    await mount(app([kpi({ compare: { field: "d", period: "day" } })]), { v: [{ d: "2026-05-20T08:00:00", n: 40 }, { d: "2026-05-19T08:00:00", n: 100 }, { d: "2026-05-19T10:00:00", n: 7 }] });
    expect(texts(block("k"), ".pb-kpi-line")).toEqual(["Today: −60% lower, a change for the worse"]);
  });

  it("a share that changes by less than is shown is almost unchanged", async () => {
    await mount(app([kpi({ aggregate: "avg", format: "percent", compare: { field: "d", period: "month" } })]), { v: [{ d: "2026-05-02", n: 0.50001 }, { d: "2026-04-02", n: 0.5 }] });
    expect(texts(block("k"), ".pb-kpi-line")).toEqual(["This month: Almost unchanged"]);
  });

  it("an empty source is no fault of the data", async () => {
    const screens: ScreensV1 = {
      version: 1,
      sources: { o: { kind: "table", table: "orders" } },
      tables: [{ name: "orders", columns: [{ name: "n", type: "integer" }, { name: "d", type: "date" }] }],
      screens: [
        { id: "main", title: "Main", blocks: [kpi({ source: "o", aggregate: "count", compare: { field: "d", period: "month" }, spark: { field: "d", period: "month" } })] },
        { id: "new", title: "New entry", blocks: [{ id: "f", type: "form", table: "orders", fields: [{ column: "n" }] }] },
      ],
    };
    const client = sampleClient(screens);
    await client.store.delete("orders", { id: { is_null: false } });
    await mount(screens, {}, client);
    expect([figure(), ...texts(block("k"), ".pb-kpi-detail, .pb-kpi-line")]).toEqual(["0", "No entries yet."]);
    press(block("k"), "Add entries: New entry");
    await flush();
    expect(root.querySelector(".pb-title")?.textContent).toBe("New entry");
  });

  it("a part of the rows says nothing about periods", async () => {
    const screens = app([kpi({ compare: { field: "d", period: "month" }, spark: { field: "d", period: "month" } })]);
    const client = sampleClient(screens);
    vi.spyOn(client.data, "view").mockResolvedValue({ rows: [{ d: "2026-05-02", n: 1 }, { d: "2026-04-02", n: 3 }], truncated: true });
    await mount(screens, {}, client);
    expect(block("k").querySelector(".pb-kpi-compare, .pb-spark")).toBeNull();
    expect(texts(block("k"), ".pb-kpi-detail")).toEqual(["No comparison and no trend: not all rows were loaded."]);
  });

  it("29, 57 and 58 of 100 are not one point less", async () => {
    for (const n of [29, 57, 58]) {
      await mount(app([kpi({ target: 100 })]), { v: [{ n }] });
      expect(texts(block("k"), ".pb-kpi-target p")).toEqual([`${String(n)}% of the target 100, ${String(100 - n)} to go`]);
      expect(block("k").querySelector("progress")?.getAttribute("value")).toBe(String(n / 100));
    }
  });
});

describe("time of the figures", () => {
  it("is that of the oldest one, also after a single block was read again", async () => {
    const screens = app([kpi(), kpi({ id: "l", source: "w" })], { ...VIEW, w: { kind: "view", view: "w" } });
    const client = sampleClient(screens);
    let answer = 1;
    let down = true;
    vi.spyOn(client.data, "view").mockImplementation((name: string) => (name === "w" && down ? Promise.reject(new Error("down")) : Promise.resolve({ rows: [{ n: answer }] } as never)));
    await mount(screens, {}, client);
    vi.setSystemTime(new Date(2026, 4, 20, 11, 0));
    [answer, down] = [999, false];
    press(block("l"), "Try again");
    await flush();
    expect([figure("k"), figure("l")]).toEqual(["1", "999"]);
    expect(texts(root, ".pb-data-state")).toEqual(["As of: 20 May 2026, 09:00"]);
    press(root, "Refresh");
    await flush();
    expect(texts(root, ".pb-data-state")).toEqual(["As of: 20 May 2026, 11:00"]);
  });

  it("the refresh bar is there for an app that only custom blocks read data in", async () => {
    const custom: Block = { id: "x", type: "custom", module: "custom/x.js", sources: ["v"] };
    await mount(app([custom]), { v: [{ n: 1 }] });
    expect(root.querySelector(".pb-data-bar")).not.toBeNull();
    await mount(app([{ ...custom, sources: [] }]));
    expect(root.querySelector(".pb-data-bar")).toBeNull();
  });
});

describe("answers of functions", () => {
  it("the mark for more rows is found next to the list and above it", () => {
    for (const answer of [{ data: { items: [{ n: 1 }], has_more: true } }, { data: { items: [{ n: 1 }] }, has_more: true }]) {
      expect(readTool(answer, "data.items")).toEqual({ rows: [{ n: 1 }], cut: true, unclear: false });
      expect(readTool(answer)).toEqual({ rows: [{ n: 1 }], cut: true, unclear: false });
    }
    expect(readTool({ data: { items: [{ n: 1 }] } }, "data.items").cut).toBe(false);
  });

  it("the one list of an answer is found without naming it; a single object stays one", () => {
    const items = [{ n: 1 }, { n: 2 }];
    expect(toolRows({ items, next_page_token: null, total: 2 })).toEqual(items);
    expect(toolRows({ items: [], next_page_token: null })).toEqual([]);
    expect(toolRows({ meta: { page: 1 }, result: { records: items } })).toEqual(items);
    expect(toolRows({ rows: items, items: [] })).toEqual(items);
    for (const single of [{ title: "x", tags: [] }, { answer: "Yes", sources: [{ title: "a" }] }, { a: 1 }]) expect(toolRows(single)).toEqual([single]);
    expect(readTool({ open: items, closed: items }).unclear).toBe(true);
  });

  it("an answer with several lists is not counted as one entry", async () => {
    const screens = app([{ id: "k", type: "kpi", source: "t", label: "Count" }], TOOL);
    const client = sampleClient(screens);
    vi.spyOn(client.data, "call").mockResolvedValue({ open: [{ n: 1 }], closed: [{ n: 2 }] });
    await mount(screens, {}, client);
    expect(figure()).toBe("–");
    expect(block("k").textContent).toContain("Nothing can be counted");
  });

  it("after a row action every block on the connection reads again", async () => {
    const args = { n: { field: "n" } } as const;
    const screens = app(
      [kpi({ source: "t" }), kpi({ id: "l", source: "u" }), { id: "tbl", type: "table", source: "t", action: { label: "Go", connector: "c", tool: "set", args } }],
      { ...TOOL, u: { kind: "tool", connector: "c", tool: "list", args: { open: true } } },
    );
    const client = sampleClient(screens);
    let n = 100;
    vi.spyOn(client.data, "call").mockImplementation(<T>(_c: string, tool: string) => {
      if (tool === "set") n = 0;
      return Promise.resolve([{ n }] as T);
    });
    await mount(screens, {}, client);
    expect([figure("k"), figure("l")]).toEqual(["100", "100"]);
    press(block("tbl"), "Go");
    await flush();
    expect([figure("k"), figure("l")]).toEqual(["0", "0"]);
  });

  it("a load that ends late does not replace the hits of a search", async () => {
    const screens = app([{ id: "d", type: "documents", source: "t", titleField: "title", searchArg: "query" }], TOOL);
    const client = sampleClient(screens);
    const lists: ((rows: unknown) => void)[] = [];
    vi.spyOn(client.data, "call").mockImplementation(<T>(_c: string, _t: string, input: unknown) =>
      (input as { query?: string }).query === undefined ? new Promise<T>((resolve) => lists.push(resolve as (rows: unknown) => void)) : Promise.resolve([{ title: "HIT" }] as T),
    );
    await mount(screens, {}, client);
    const field = block("d").querySelector("input");
    if (field === null) throw new Error("no search field");
    field.value = "foo";
    field.dispatchEvent(new Event("input", { bubbles: true }));
    await flush(1);
    field.closest("form")?.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true }));
    await flush();
    lists[0]?.([{ title: "ALL" }]);
    await flush();
    expect(texts(block("d"), ".pb-doc-title")).toEqual(["HIT"]);
  });

  it("a source that leaves out small groups says so", async () => {
    const screens = app([kpi()]);
    const client = sampleClient(screens);
    vi.spyOn(client.data, "view").mockResolvedValue({ rows: [{ n: 1 }], truncated: false, meta: { small_groups_hidden: true } });
    await mount(screens, {}, client);
    expect(block("k").textContent).toContain("leaves out groups that are too small");
  });
});

describe("filters", () => {
  it("a range inside a month counts the month and says so", async () => {
    const filter: Block = { id: "f", type: "filter", fields: [{ field: "d", control: "daterange", default: "today" }] };
    const rows = [{ d: "2026-05", n: 3100 }, { d: "2026-04", n: 5 }];
    await mount(app([filter, kpi()]), { v: rows });
    expect([figure(), ...texts(block("k"), ".pb-notes li")]).toEqual(["3,100", "The data name only months, so whole months are counted."]);
    expect(applyFilters(rows, { d: { kind: "range", from: "2026-05-01", to: "2026-05-31" } })).toEqual({ rows: rows.slice(0, 1), ignored: [] });
  });

  it("a number finds decimals that arrive as text; two texts stay two values", () => {
    const wanted = startValue({ field: "r", control: "select", default: 19 });
    if (wanted === undefined) throw new Error("no start value");
    const rows = [{ r: "19.00" }, { r: 19 }, { r: "19" }, { r: "19.5" }];
    expect(applyFilters(rows, { r: wanted }).rows).toHaveLength(3);
    expect(applyFilters([{ r: "1.10" }, { r: "1.1" }], { r: { kind: "one", value: "1.1" } }).rows).toHaveLength(1);
  });
});

describe("numbers people type", () => {
  it("are read in the notation of the language, and what is not certain is refused", () => {
    const de: [string, number | undefined][] = [["2.400", 2400], ["2.400,00", 2400], ["1.234.567", 1_234_567], ["1250,50", 1250.5], ["2.4", 2.4], ["0.125", 0.125], ["-1.000,5", -1000.5], ["1,2,3", undefined], ["1.23.456", undefined], ["12a", undefined], ["", undefined]];
    for (const [text, value] of de) expect([text, parseNumber(text, "de")]).toEqual([text, value]);
    const en: [string, number | undefined][] = [["2,400", 2400], ["2,400.00", 2400], ["1,250", 1250], ["1250,50", 1250.5], ["2.4", 2.4], ["2.400", 2.4]];
    for (const [text, value] of en) expect([text, parseNumber(text, "en")]).toEqual([text, value]);
  });

  it("a stored number survives being opened and saved", () => {
    for (const locale of ["de", "en"] as const) {
      for (const value of [2.125, 2400, 1234.5, -0.5, 1e-7]) expect(parseDraft({ name: "n", type: "decimal" }, toDraft({ name: "n", type: "decimal" }, value, locale), locale)).toEqual({ ok: true, value });
      expect(parseDraft({ name: "n", type: "integer" }, toDraft({ name: "n", type: "integer" }, 24000, locale), locale)).toEqual({ ok: true, value: 24000 });
    }
    expect(parseDraft({ name: "n", type: "integer" }, "2.400", "de")).toEqual({ ok: true, value: 2400 });
  });
});

describe("what people read instead of a stored value", () => {
  it("applies in tables, filters, status lists and charts; decimals follow the language", async () => {
    const screens = app(
      [
        { id: "f", type: "filter", fields: [{ field: "status", control: "select" }] },
        { id: "t", type: "table", source: "v" },
        { id: "c", type: "chart", source: "v", x: "status" },
        { id: "s", type: "status", source: "v", labelField: "status", valueField: "net", rules: [{ op: "gt", value: 1, tone: "good", text: "Gut" }] },
      ],
      VIEW,
      { labels: { status: { paid: "Bezahlt" } } },
    );
    await mount(screens, { v: [{ status: "paid", net: "26455.43" }, { status: "constructor", net: "5.00" }] }, undefined, "de");
    expect(texts(block("t"), "tbody tr:first-child > *")).toEqual(["Bezahlt", "26.455,43"]);
    expect(block("t").querySelectorAll("tbody .pb-num, thead .pb-num")).toHaveLength(3);
    expect(texts(block("f"), "option")).toEqual(["Alle", "Bezahlt", "constructor"]);
    expect(texts(block("c"), "tbody th")).toEqual(["Bezahlt", "constructor"]);
    expect(texts(block("s"), ".pb-states-item")).toEqual(["Bezahlt26.455,43Gut", "constructor5,00Gut"]);
    expect(formatCell("0815", undefined, "de", translator("de"))).toBe("0815");
  });

  it("the hub knows nothing about them: the data stay as they are", async () => {
    const screens = app([], VIEW, { labels: { a: { x: "Y" } } });
    const rows: Row[] = [{ a: "x" }];
    expect(await new DataHub(sampleClient(screens, { viewSamples: { v: rows } }), screens).rows("v")).toEqual(rows);
  });
});
