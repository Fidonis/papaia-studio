/** Figures over a whole table (ADR-0096): the same rules as for loaded rows, and an honest answer where the platform has none. */
import type { Row, StoreAggregateQuery, StoreAggregateResult, StudioClient } from "@papaia-studio/sdk";
import axe from "axe-core";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { aggregateRows, type MockColumnType } from "../../sdk/src/mock/aggregate.js";
import { renderApp, type AppHandle } from "../src/render/app.js";
import { compareValuesOf, figureOf, kpiQuestions, sparkPoints, wholeComparison, wholeFigure, wholeTrend } from "../src/render/blocks-simple.js";
import { chartData, chartQuestions, wholeChart } from "../src/render/chart.js";
import { ColorSlots } from "../src/render/colors.js";
import type { FilterValues } from "../src/render/env.js";
import { applyFilters } from "../src/render/filter.js";
import { translator } from "../src/render/i18n.js";
import { chosen, without, type Questions, type Whole } from "../src/render/whole.js";
import { sampleClient } from "../src/sample.js";
import type { Block, ChartBlock, KpiBlock, ScreensV1, Table } from "../src/types.js";
import { flush } from "./helpers.js";

const NOW = new Date(2026, 4, 20, 12, 0);
const t = translator("en");

const TABLE: Table = {
  name: "orders",
  columns: [
    { name: "region", type: "text" },
    { name: "kind", type: "choice", options: ["new", "repeat"] },
    { name: "amount", type: "decimal" },
    { name: "pieces", type: "integer" },
    { name: "done", type: "boolean" },
    { name: "day", type: "date" },
    { name: "seen", type: "datetime" },
    { name: "photo", type: "photo" },
  ],
};
const TYPES: Readonly<Record<string, MockColumnType>> = { region: "text", kind: "text", amount: "decimal", pieces: "integer", done: "boolean", day: "date", seen: "datetime", photo: "attachment" };

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"], now: NOW });
});

afterEach(() => {
  vi.useRealTimers();
});

/** Entries over about 14 months, the newest first, with gaps and empty cells; always the same ones. */
function entries(count: number): Row[] {
  let seed = 7;
  const next = (n: number): number => {
    seed = (seed * 48271) % 2147483647;
    return seed % n;
  };
  return Array.from({ length: count }, (_, i) => {
    const seen = new Date(NOW.getTime() - i * 5.5 * 3_600_000);
    const day = new Date(2026, 4, 21 - Math.floor(i / 5));
    const iso = `${String(day.getFullYear())}-${String(day.getMonth() + 1).padStart(2, "0")}-${String(day.getDate()).padStart(2, "0")}`;
    return {
      id: `e${String(i)}`,
      region: next(20) === 0 ? null : `r${String(next(9) * next(3))}`,
      kind: next(3) === 0 ? "new" : "repeat",
      amount: next(15) === 0 ? null : (next(2_000_000) / 100 - 2000).toFixed(2),
      pieces: next(12) === 0 ? null : next(50),
      done: next(4) === 0,
      day: next(25) === 0 ? null : iso,
      seen: seen.toISOString(),
      photo: null,
    };
  });
}

function ask(rows: readonly Row[], questions: Questions | undefined, where: Whole["where"]): Whole {
  if (questions === undefined) throw new Error("the platform cannot answer this");
  const names = Object.keys(questions);
  const queries = Object.values(questions).map(({ groupBy, ...query }) => ({ ...query, ...(groupBy === undefined ? {} : { group_by: groupBy }) }));
  const answers = aggregateRows(rows, { time_zone: new Intl.DateTimeFormat().resolvedOptions().timeZone, queries }, TYPES) as StoreAggregateResult[];
  return { where, now: NOW, results: Object.fromEntries(names.map((name, i) => [name, answers[i]])) };
}

const FILTERS: [string, FilterValues][] = [
  ["no filter", {}],
  ["text, number and truth", { region: { kind: "many", values: ["r0", "r2", "r4"] }, done: { kind: "one", value: false } }],
  ["search", { region: { kind: "search", text: " R1" } }],
  ["days of a date", { day: { kind: "range", from: "2025-12-05", to: "2026-05-02" } }],
  ["days of a moment", { seen: { kind: "named", range: "last_30_days" } }],
];

describe("figures from rows and from groups are the same", () => {
  const rows = entries(1900);

  describe.each(FILTERS)("%s", (_, values) => {
    const choice = chosen(values, TABLE, NOW);
    if (choice === undefined) throw new Error("this choice can be expressed");
    const kept = applyFilters(rows, values, NOW).rows;

    it("the test data have something to compare", () => {
      expect(kept.length).toBeGreaterThan(50);
    });

    it.each(["count", "sum", "avg", "min", "max"] as const)("key figure, comparison and trend: %s", (aggregate) => {
      for (const field of ["amount", "pieces"]) {
        for (const [date, period] of [["day", "month"], ["seen", "week"], ["seen", "day"], ["day", "day"], ["day", "quarter"], ["seen", "year"]] as const) {
          const block: KpiBlock = { id: "k", type: "kpi", source: "s", label: "K", aggregate, field, compare: { field: date, period }, spark: { field: date, period } };
          const others = applyFilters(rows, without(values, date), NOW).rows;
          const whole = ask(rows, kpiQuestions(block, TABLE, values, choice, NOW), choice.where);
          expect(wholeFigure(whole, aggregate)).toEqual(figureOf(kept, aggregate, field));
          expect(wholeComparison(whole, aggregate, { field: date, period }, TABLE)).toEqual(compareValuesOf(others, aggregate, field, { field: date, period }, NOW));
          expect(wholeTrend(whole, aggregate, { field: date, period }, { locale: "en", t })).toEqual(sparkPoints(others, aggregate, field, { field: date, period }, NOW, { locale: "en", t }));
        }
      }
    });

    it.each(["count", "sum", "avg"] as const)("chart with categories, other, order and colours: %s", (aggregate) => {
      const parts: Partial<ChartBlock>[] = [
        { x: "region" },
        { x: "region", limit: 4 },
        { x: "region", series: "kind" },
        { x: "kind", series: "region", limit: 3 },
        { x: "region", chart: "donut", limit: 5 },
        { x: "pieces", chart: "line", limit: 8 },
        { x: "done" },
        { x: "day", dateGroup: "month" },
        { x: "day", dateGroup: "week", series: "region" },
        { x: "seen", dateGroup: "day", limit: 20 },
        { x: "seen", dateGroup: "quarter", chart: "pie" },
        { x: "seen", dateGroup: "month", series: "kind", chart: "area" },
      ];
      for (const part of parts) {
        const block: ChartBlock = { id: "c", type: "chart", source: "s", x: "region", y: "amount", aggregate, ...part };
        const whole = wholeChart(block, ask(rows, chartQuestions(block, TABLE, choice), choice.where), "en", t, new ColorSlots());
        const until = values[block.x] === undefined ? NOW : undefined;
        expect(whole?.incomplete, JSON.stringify(part)).toBe(false);
        expect(whole?.data, JSON.stringify(part)).toEqual(chartData(block, kept, "en", t, rows, new ColorSlots(), undefined, until, aggregate, true));
      }
    });
  });

  it("more groups than one answer holds: complete periods stay without a warning, the rest gets one", () => {
    const block: ChartBlock = { id: "c", type: "chart", source: "s", x: "day", dateGroup: "day", series: "region" };
    const choice = { where: {}, ignored: [] };
    const answer = ask(rows, chartQuestions(block, TABLE, choice), {});
    const days = wholeChart(block, answer, "en", t);
    expect(answer.results["points"]?.truncated).toBe(true);
    expect([days?.incomplete, days?.open]).toEqual([false, true]);
    expect(days?.data.undated).toBe(rows.filter((r) => r["day"] === null).length);
    expect(days?.data.sets).toEqual(chartData(block, rows, "en", t, rows, undefined, undefined, NOW, "count", true).sets);
    const moments: ChartBlock = { id: "c", type: "chart", source: "s", x: "seen" };
    expect(wholeChart(moments, ask(rows, chartQuestions(moments, TABLE, choice), {}), "en", t)?.incomplete).toBe(true);
  });
});

describe("what a choice means for the platform", () => {
  const where = (values: FilterValues): unknown => chosen(values, TABLE, NOW)?.where;

  it("values take the type of the column", () => {
    expect(where({ region: { kind: "one", value: "01067" } })).toEqual({ region: { eq: "01067" } });
    expect(where({ amount: { kind: "one", value: "19.00" } })).toEqual({ amount: { eq: 19 } });
    expect(where({ amount: { kind: "one", value: "12345678901234567.89" } })).toEqual({ amount: { eq: "12345678901234567.89" } });
    expect(where({ pieces: { kind: "many", values: [1, "2"] } })).toEqual({ pieces: { in: [1, 2] } });
    expect(where({ done: { kind: "one", value: "true" } })).toEqual({ done: { eq: true } });
    expect(where({ kind: { kind: "search", text: " new " } })).toEqual({ kind: { contains: "new" } });
  });

  it("days of a date are included at both ends, a moment belongs to the day it has here", () => {
    expect(where({ day: { kind: "range", from: "2026-05-01", to: "2026-05-31" } })).toEqual({ day: { gte: "2026-05-01", lte: "2026-05-31" } });
    expect(where({ day: { kind: "named", range: "today" } })).toEqual({ day: { gte: "2026-05-20", lte: "2026-05-20" } });
    expect(where({ day: { kind: "range", to: "2026-05-31" } })).toEqual({ day: { lte: "2026-05-31" } });
    expect(where({ seen: { kind: "range", from: "2026-05-01", to: "2026-05-31" } })).toEqual({ seen: { gte: new Date(2026, 4, 1).toISOString(), lt: new Date(2026, 5, 1).toISOString() } });
    // The clocks change on 29 March 2026: the day still ends at the start of the next one.
    expect(where({ seen: { kind: "range", from: "2026-03-29", to: "2026-03-29" } })).toEqual({ seen: { gte: new Date(2026, 2, 29).toISOString(), lt: new Date(2026, 2, 30).toISOString() } });
    expect(where({ seen: { kind: "range", from: "2026-05-01" } })).toEqual({ seen: { gte: new Date(2026, 4, 1).toISOString() } });
  });

  it("nothing chosen restricts nothing, and a field the table does not have is named", () => {
    expect(chosen({ region: { kind: "many", values: [] }, kind: { kind: "search", text: " " }, colour: { kind: "one", value: "red" } }, TABLE, NOW)).toEqual({ where: {}, ignored: ["colour"] });
  });

  it.each([
    ["a text in a number", { pieces: { kind: "one", value: "many" } }],
    ["a number in a text", { region: { kind: "one", value: 7 } }],
    ["searching in a number", { amount: { kind: "search", text: "19" } }],
    ["days of a text", { region: { kind: "range", from: "2026-01-01" } }],
    ["a day that does not exist", { day: { kind: "range", from: "2026-02-31" } }],
    ["one value among several", { pieces: { kind: "many", values: [1, "x"] } }],
    ["a photo", { photo: { kind: "one", value: "x" } }],
    ["the platform's own id", { id: { kind: "one", value: "x" } }],
  ] as [string, FilterValues][])("%s cannot be expressed", (_, values) => {
    expect(chosen(values, TABLE, NOW)).toBeUndefined();
  });
});

// ---------------------------------------------------------------------------
// In the page
// ---------------------------------------------------------------------------

describe("blocks over a long table", () => {
  let root: HTMLElement;
  let handle: AppHandle | undefined;

  beforeEach(() => {
    vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue(null);
    root = document.createElement("div");
    document.body.replaceChildren(root);
  });

  afterEach(() => {
    handle?.destroy();
    handle = undefined;
  });

  const app = (blocks: Block[], more: Partial<ScreensV1> = {}): ScreensV1 => ({
    version: 1,
    sources: { o: { kind: "table", table: "orders" } },
    tables: [
      {
        name: "orders",
        label: "Orders",
        columns: [
          { name: "name", type: "text" },
          { name: "amount", type: "decimal" },
          { name: "day", type: "date" },
        ],
      },
    ],
    screens: [{ id: "main", title: "Main", blocks }],
    ...more,
  });

  /** `count` entries of 1 each, in order of entry: `old` ones first, the newest is an outlier. */
  async function filled(screens: ScreensV1, count: number, old = 10): Promise<StudioClient> {
    const client = sampleClient(screens);
    await client.store.delete("orders", { id: { is_null: false } });
    const rows = Array.from({ length: count }, (_, i): Row => ({ name: i < old ? "old" : i === count - 1 ? "newest" : "usual", amount: i === count - 1 ? 1000 : 1, day: i < old ? "2026-04-10" : "2026-05-10" }));
    await client.store.insert("orders", rows);
    return client;
  }

  async function mount(screens: ScreensV1, client: StudioClient): Promise<void> {
    handle = renderApp(root, screens, { client, locale: "en" });
    await flush();
  }

  const block = (id: string): HTMLElement => {
    const element = root.querySelector<HTMLElement>(`[data-block-id="${id}"]`);
    if (element === null) throw new Error(`block ${id} not rendered`);
    return element;
  };
  const texts = (scope: ParentNode, selector: string): string[] => [...scope.querySelectorAll(selector)].map((e) => e.textContent.trim());

  async function choose(value: string, event = "change", selector = "select"): Promise<void> {
    const control = block("f").querySelector<HTMLInputElement | HTMLSelectElement>(selector);
    if (control === null) throw new Error("no control");
    control.value = value;
    control.dispatchEvent(new Event(event, { bubbles: true }));
    await flush();
  }

  const BOARD: Block[] = [
    { id: "f", type: "filter", fields: [{ field: "name", control: "select" }] },
    { id: "k", type: "kpi", source: "o", label: "Total", aggregate: "sum", field: "amount", target: 4000, compare: { field: "day", period: "month" }, spark: { field: "day", period: "month" } },
    { id: "c", type: "chart", source: "o", x: "name", y: "amount", aggregate: "sum", drill: true },
    { id: "s", type: "status", source: "o", title: "States", labelField: "name", valueField: "name", limit: 3, rules: [{ op: "eq", value: "old", tone: "bad", text: "Old" }, { op: "eq", value: "newest", tone: "good", text: "New" }] },
    { id: "t", type: "table", source: "o", pageSize: 5 },
  ];

  it("count every entry, start with the latest one and say nothing about missing ones", async () => {
    const screens = app(BOARD);
    await mount(screens, await filled(screens, 2500));
    expect(block("k").querySelector(".pb-kpi-value")?.textContent).toBe("3,499");
    expect(block("k").textContent).toContain("This month: 3,489. Last month up to this point: 10.");
    expect(block("k").querySelector(".pb-spark")?.getAttribute("aria-label")).toContain("Apr 2026: 10; May 2026: 3,489");
    expect(texts(block("c"), "tbody tr")).toEqual(["usual2,489", "newest1,000", "old10"]);
    expect(texts(block("s"), ".pb-state-counts li")).toEqual(["Old: 10", "No state: 2489", "New: 1"]);
    expect(texts(block("s"), ".pb-notes li")).toEqual(["The numbers cover all 2,500 entries. The list shows 3 of the latest 2,000, ordered by state. Within a state the order of the data source applies."]);
    expect(texts(block("t"), "tbody tr:first-child > *")).toEqual(["newest", "1,000", "10 May 2026"]);
    expect(texts(block("t"), ".pb-count")).toEqual(["Latest 2,000 of 2,500"]);
    const search = block("t").querySelector("input[type=search]");
    expect(document.getElementById(search?.getAttribute("aria-describedby") ?? "")?.textContent).toBe("Searches the latest 2,000 entries only.");
    expect(root.querySelector(".pb-note-cut")).toBeNull();
    expect(root.textContent).not.toContain("not all rows were loaded");
    expect((await axe.run(root, { rules: { "color-contrast": { enabled: false }, region: { enabled: false } } })).violations.map((v) => v.id)).toEqual([]);
  });

  it("a value that only old entries carry can be chosen and shows these entries", async () => {
    const screens = app(BOARD);
    await mount(screens, await filled(screens, 2500));
    expect(texts(block("f"), "option")).toEqual(["All", "newest", "old", "usual"]);
    await choose("old");
    expect(block("k").querySelector(".pb-kpi-value")?.textContent).toBe("10");
    expect(texts(block("c"), "tbody tr")).toEqual(["old10"]);
    expect(texts(block("s"), ".pb-state-counts li")).toEqual(["Old: 10"]);
    expect(texts(block("s"), ".pb-states-label")).toEqual(["old", "old", "old"]);
    expect(texts(block("t"), ".pb-count")).toEqual(["10 entries"]);
    expect(texts(block("t"), "tbody tr")).toHaveLength(5);
    expect(root.querySelector(".pb-note-cut")).toBeNull();
    await choose("usual");
    expect(texts(block("t"), ".pb-count")).toEqual(["Latest 2,000 of 2,489"]);
    await choose("");
    expect(texts(block("t"), ".pb-count")).toEqual(["Latest 2,000 of 2,500"]);
  });

  it("text for searching waits a moment; until the answer is there the figures before stay, with a sign", async () => {
    const screens = app([{ id: "f", type: "filter", fields: [{ field: "name", control: "search" }] }, ...BOARD.slice(1, 2)]);
    const client = await filled(screens, 2500);
    const aggregate = vi.spyOn(client.store, "aggregate");
    await mount(screens, client);
    expect(aggregate).toHaveBeenCalledTimes(1);
    for (const text of ["o", "ol", "old"]) await choose(text, "input", "input");
    expect(aggregate).toHaveBeenCalledTimes(1);
    expect(block("k").querySelector(".pb-kpi-value")?.textContent).toBe("3,499");
    expect(block("k").querySelector(".pb-state-loading")).not.toBeNull();
    await new Promise((resolve) => setTimeout(resolve, 320));
    await flush();
    expect(aggregate).toHaveBeenCalledTimes(2);
    expect(block("k").querySelector(".pb-kpi-value")?.textContent).toBe("10");
    expect(block("k").querySelector(".pb-state-loading")).toBeNull();
  });

  const NOTE = "Incomplete: only 2,000 rows were loaded, and there are more. What is shown here leaves out the rest.";
  /** Every block works with the 2000 newest entries and says so. */
  function expectLoadedPart(): void {
    expect(block("k").querySelector(".pb-kpi-value")?.textContent).toBe("2,999");
    expect(block("k").textContent).toContain("No comparison and no trend: not all rows were loaded.");
    for (const id of ["k", "c", "s", "t"]) expect(texts(block(id), ".pb-note-cut"), id).toEqual([NOTE]);
    expect(texts(block("t"), ".pb-count")).toEqual(["2,000 entries"]);
  }

  it.each(["method_not_allowed", "invalid_params", "unavailable", "transport_error"])("without an answer (%s) the loaded part is shown with its note", async (code) => {
    const screens = app(BOARD);
    const client = await filled(screens, 2500);
    const aggregate = vi.spyOn(client.store, "aggregate").mockRejectedValue(Object.assign(new Error(code), { code }));
    await mount(screens, client);
    expectLoadedPart();
    expect(texts(block("f"), "option")).toEqual(["All", "newest", "usual"]);
    expect(texts(block("f"), ".pb-help")).toEqual(["Only values of the latest entries are listed."]);
    // A refresh asks again; old figures do not come back when it fails.
    aggregate.mockRestore();
    [...root.querySelectorAll("button")].find((b) => b.textContent === "Refresh")?.click();
    await flush();
    expect(block("k").querySelector(".pb-kpi-value")?.textContent).toBe("3,499");
    vi.spyOn(client.store, "aggregate").mockRejectedValue(Object.assign(new Error(code), { code }));
    [...root.querySelectorAll("button")].find((b) => b.textContent === "Refresh")?.click();
    await flush();
    expectLoadedPart();
  });

  it("a client without the method is no reason for an empty page", async () => {
    const screens = app(BOARD);
    const client = await filled(screens, 2500);
    await mount(screens, { ...client, store: { ...client.store, aggregate: undefined } } as unknown as StudioClient);
    expectLoadedPart();
  });

  it("a choice that cannot be expressed leaves the loaded part with its note", async () => {
    const screens = app([{ id: "f", type: "filter", fields: [{ field: "amount", control: "search" }] }, ...BOARD.slice(1)]);
    await mount(screens, await filled(screens, 2500));
    await choose("1000", "input", "input");
    expect(block("k").querySelector(".pb-kpi-value")?.textContent).toBe("1,000");
    for (const id of ["k", "c", "s", "t"]) expect(texts(block(id), ".pb-note-cut"), id).toEqual([NOTE]);
    await choose("", "input", "input");
    await new Promise((resolve) => setTimeout(resolve, 320));
    await flush();
    expect(block("k").querySelector(".pb-kpi-value")?.textContent).toBe("3,499");
    expect(root.querySelector(".pb-note-cut")).toBeNull();
  });

  it("a table of up to 2000 entries is counted here", async () => {
    const screens = app(BOARD);
    const client = await filled(screens, 2000);
    const aggregate = vi.spyOn(client.store, "aggregate");
    await mount(screens, client);
    expect(block("k").querySelector(".pb-kpi-value")?.textContent).toBe("2,999");
    await choose("old");
    expect(texts(block("t"), ".pb-count")).toEqual(["10 entries"]);
    expect(aggregate).not.toHaveBeenCalled();
  });

  it("eight key figures with everything stay within one burst of calls, also when they are read again", async () => {
    const periods = ["day", "week", "month", "year"] as const;
    const kpis = Array.from({ length: 8 }, (_, i): Block => ({ id: `k${String(i)}`, type: "kpi", source: "o", label: `K${String(i)}`, aggregate: i < 4 ? "sum" : "avg", field: "amount", compare: { field: "day", period: periods[i % 4] ?? "day" }, spark: { field: "day", period: periods[i % 4] ?? "day" } }));
    const screens = app([...BOARD.slice(0, 1), ...kpis, ...BOARD.slice(2)]);
    const client = await filled(screens, 2500);
    const query = vi.spyOn(client.store, "query");
    const aggregate = vi.spyOn(client.store, "aggregate");
    await mount(screens, client);
    const calls = (): number => query.mock.calls.length + aggregate.mock.calls.length;
    // Four pages of entries; one question set per block, shared where two blocks ask the same.
    expect(query).toHaveBeenCalledTimes(4);
    expect(aggregate.mock.calls.length).toBeLessThanOrEqual(12);
    expect(calls()).toBeLessThanOrEqual(40);
    expect(aggregate.mock.calls.every(([, queries]: readonly [string, readonly StoreAggregateQuery[], ...unknown[]]) => queries.length <= 8)).toBe(true);
    const first = calls();
    [...root.querySelectorAll("button")].find((b) => b.textContent === "Refresh")?.click();
    await flush();
    expect(calls()).toBeLessThanOrEqual(2 * first);
    // 2500 rows and ten blocks: a second on a desktop, over five on a busy CI runner. The number of calls is the point.
  }, 20_000);

  it("an entry added here counts at once", async () => {
    const screens = app([...BOARD, { id: "form", type: "form", table: "orders", fields: [{ column: "name" }, { column: "amount" }] }]);
    const client = await filled(screens, 2500);
    await mount(screens, client);
    const amount = block("form").querySelectorAll("input")[1];
    if (amount === undefined) throw new Error("no field");
    amount.value = "500";
    amount.dispatchEvent(new Event("input", { bubbles: true }));
    await flush();
    block("form").querySelector("form")?.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true }));
    await flush(12);
    expect(block("k").querySelector(".pb-kpi-value")?.textContent).toBe("3,999");
    expect(texts(block("t"), ".pb-count")).toEqual(["Latest 2,000 of 2,501"]);
  });

  it("reading aloud uses the same figures", async () => {
    const screens = app(BOARD, { voice: { commands: [{ id: "a", phrases: ["total"], action: { kind: "read", block: "k" } }, { id: "b", phrases: ["states"], action: { kind: "read", block: "s" } }, { id: "c", phrases: ["name"], action: { kind: "filter", filter: "f", field: "name" } }] } });
    await mount(screens, await filled(screens, 2500));
    const say = async (words: string): Promise<string> => {
      const field = root.querySelector<HTMLInputElement>(".pb-voice input");
      if (field === null) throw new Error("no voice bar");
      field.value = words;
      field.dispatchEvent(new Event("input", { bubbles: true }));
      await flush();
      field.closest("form")?.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true }));
      await flush();
      return root.querySelector(".pb-voice-result")?.textContent ?? "";
    };
    const total = await say("total");
    expect(total).toContain("Total: 3,499.");
    expect(total).toContain("This month: 3,489.");
    expect(total).not.toContain("Incomplete");
    expect(await say("states")).toContain("Old: 10, No state: 2489, New: 1.");
    // A value of old entries is understood as well.
    expect(await say("name old")).toContain("old");
    expect(block("k").querySelector(".pb-kpi-value")?.textContent).toBe("10");
  });

  it("counts an entry once that comes a second time because others were deleted while the pages were read", async () => {
    const screens = app(BOARD.slice(4));
    const client = await filled(screens, 10);
    const { rows } = await client.store.query("orders", { newestFirst: true });
    vi.spyOn(client.store, "query").mockImplementation((_, options) => Promise.resolve((options?.pageToken === undefined ? { rows: rows.slice(0, 6), nextPageToken: "n" } : { rows: [...rows.slice(0, 1), ...rows.slice(6)], nextPageToken: null }) as never));
    await mount(screens, client);
    expect(texts(block("t"), ".pb-count")).toEqual(["10 entries"]);
  });

  it("an older platform without the order by entry still gives the entries", async () => {
    const screens = app(BOARD.slice(4));
    const client = await filled(screens, 10);
    const real = client.store.query.bind(client.store);
    vi.spyOn(client.store, "query").mockImplementation((table, options) => (options?.newestFirst === true ? Promise.reject(Object.assign(new Error("no"), { code: "invalid_params" })) : real(table, options)));
    await mount(screens, client);
    expect(texts(block("t"), ".pb-count")).toEqual(["10 entries"]);
  });
});

