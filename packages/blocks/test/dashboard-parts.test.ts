/** The dashboard parts in the page: key figures, charts, filters, states and what they say about missing rows (ADR-0088). */
import type { Row, StudioClient } from "@papaia-studio/sdk";
import axe from "axe-core";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { renderApp, type AppHandle } from "../src/render/app.js";
import type { CustomBlockFunction } from "../src/render/env.js";
import type { DataRow } from "../src/render/format.js";
import { DataHub } from "../src/render/hub.js";
import { sampleClient } from "../src/sample.js";
import type { Block, ScreensV1, Source } from "../src/types.js";
import { flush } from "./helpers.js";

let root: HTMLElement;
let handle: AppHandle | undefined;

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"], now: new Date(2026, 4, 20, 12, 0) });
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue(null);
  root = document.createElement("div");
  document.body.replaceChildren(root);
});

afterEach(() => {
  handle?.destroy();
  handle = undefined;
  vi.useRealTimers();
  delete (globalThis as { Chart?: unknown }).Chart;
});

function app(blocks: Block[], sources: Record<string, Source> = { v: { kind: "view", view: "v" } }): ScreensV1 {
  return { version: 1, sources, screens: [{ id: "main", title: "Main", blocks }] };
}

async function mount(screens: ScreensV1, rows: Record<string, readonly DataRow[]>, client: StudioClient = sampleClient(screens, { viewSamples: rows as Record<string, object[]> }), locale: "de" | "en" = "en"): Promise<StudioClient> {
  handle = renderApp(root, screens, { client, locale });
  await flush();
  return client;
}

function block(id: string): HTMLElement {
  const element = root.querySelector<HTMLElement>(`[data-block-id="${id}"]`);
  if (element === null) throw new Error(`block ${id} not rendered`);
  return element;
}
const texts = (scope: ParentNode, selector: string): string[] => [...scope.querySelectorAll(selector)].map((e) => e.textContent.trim());
const announced = (): string => root.querySelector(".pb-app > p.pb-visually-hidden[role=status]")?.textContent ?? "";

function button(scope: ParentNode, text: string): HTMLButtonElement {
  const found = [...scope.querySelectorAll("button")].find((b) => b.textContent.trim() === text);
  if (found === undefined) throw new Error(`no button "${text}"`);
  return found;
}

async function set(element: Element | null, value: string, event = "change"): Promise<void> {
  if (!(element instanceof HTMLInputElement || element instanceof HTMLSelectElement)) throw new Error("no control");
  element.value = value;
  element.dispatchEvent(new Event(event, { bubbles: true }));
  await flush();
}

async function violations(): Promise<string[]> {
  vi.useRealTimers();
  const result = await axe.run(root, { rules: { "color-contrast": { enabled: false }, region: { enabled: false } } });
  return result.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.html).join(" ")}`);
}

describe("key figures", () => {
  const kpi = (extra: Partial<Extract<Block, { type: "kpi" }>>): ScreensV1 => app([{ id: "k", type: "kpi", source: "v", label: "Value", aggregate: "sum", field: "n", ...extra }]);
  const compare = { field: "d", period: "month" } as const;

  it("shows the change in words, without a sign that says it twice, and both values", async () => {
    await mount(kpi({ compare }), { v: [{ d: "2026-05-02", n: 108 }, { d: "2026-04-02", n: 100 }, { d: "2026-04-30", n: 500 }] });
    expect(block("k").querySelector(".pb-kpi-value")?.textContent).toBe("708");
    expect(texts(block("k"), ".pb-kpi-compare p")).toEqual(["This month: 8% higher, an improvement", "This month: 108. Last month up to this point: 100."]);
  });

  it("lower can be better; German wording; negative values before", async () => {
    await mount(kpi({ compare, better: "down" }), { v: [{ d: "2026-05-02", n: -150 }, { d: "2026-04-02", n: -100 }] }, undefined, "de");
    expect(texts(block("k"), ".pb-kpi-line")).toEqual(["Dieser Monat: 50\u00a0% niedriger, eine Verbesserung"]);
    handle?.destroy();
    await mount(kpi({ compare, better: "down" }), { v: [{ d: "2026-05-02", n: -50 }, { d: "2026-04-02", n: -100 }] });
    expect(texts(block("k"), ".pb-kpi-line")).toEqual(["This month: 50% higher, a change for the worse"]);
  });

  it("costs are neither better nor worse unless the app says so, in the words and the announcement", async () => {
    const costs = (extra: Partial<Extract<Block, { type: "kpi" }>>): ScreensV1 => app([{ id: "k", type: "kpi", source: "v", label: "Materialkosten", aggregate: "sum", field: "material_kosten", ...extra }]);
    const rows = { v: [{ d: "2026-05-02", material_kosten: 120 }, { d: "2026-04-02", material_kosten: 100 }] };
    await mount(costs({ compare }), rows, undefined, "de");
    const line = block("k").querySelector(".pb-kpi-compare .pb-kpi-line");
    expect(line?.textContent.trim()).toBe("Dieser Monat: 20\u00a0% höher");
    expect(line?.classList.contains("pb-kpi-good")).toBe(false);
    expect(line?.classList.contains("pb-kpi-bad")).toBe(false);
    handle?.destroy();
    await mount(costs({ compare, target: 100 }), rows);
    expect(texts(block("k"), ".pb-kpi-target p")).toEqual(["Target 100: 120 above it"]);
    expect(block("k").querySelector(".pb-kpi-target .pb-tone")).toBeNull();
    handle?.destroy();
    await mount(costs({ compare, better: "down" }), rows);
    expect(texts(block("k"), ".pb-kpi-compare .pb-kpi-line")).toEqual(["This month: 20% higher, a change for the worse"]);
    handle?.destroy();
    // Chosen on purpose, also for a figure that is no cost.
    await mount(kpi({ compare, better: "neutral" }), { v: [{ d: "2026-05-02", n: 80 }, { d: "2026-04-02", n: 100 }] });
    expect(texts(block("k"), ".pb-kpi-compare .pb-kpi-line")).toEqual(["This month: 20% lower"]);
    expect(await violations()).toEqual([]);
  });

  it("never shows 0 % or infinity where nothing can be compared", async () => {
    const line = async (rows: DataRow[], extra: Partial<Extract<Block, { type: "kpi" }>> = {}): Promise<string> => {
      handle?.destroy();
      await mount(kpi({ compare, ...extra }), { v: rows });
      const text = texts(block("k"), ".pb-kpi-line").join();
      expect(block("k").textContent).not.toMatch(/∞|NaN|Infinity/u);
      return text;
    };
    expect(await line([{ d: "2026-05-02", n: 1 }])).toBe("No comparison: there is no value for the period before.");
    expect(await line([{ d: "2026-05-02", n: 5 }, { d: "2026-04-02", n: 0 }])).toBe("This month: 5 higher, an improvement");
    expect(await line([{ d: "2026-05-02", n: 5 }, { d: "2026-04-02", n: 5 }])).toBe("This month: Unchanged");
    expect(await line([{ d: "2026-05-02", n: 100_001 }, { d: "2026-04-02", n: 100_000 }])).toBe("This month: Almost unchanged (+1)");
    expect(await line([{ d: "x", n: 5 }])).toBe("No comparison: “d” holds no matching dates.");
    expect(await line([{ d: "2026-05-02", n: 0.3 }, { d: "2026-04-02", n: 0.25 }], { aggregate: "avg", format: "percent" })).toBe("This month: 5 percentage points higher, an improvement");
  });

  it("the target tells what is missing and is not rounded up", async () => {
    const line = async (value: number, extra: Partial<Extract<Block, { type: "kpi" }>>): Promise<[string, string | null]> => {
      handle?.destroy();
      await mount(kpi(extra), { v: [{ n: value }] });
      return [texts(block("k"), ".pb-kpi-target p").join(), block("k").querySelector("progress")?.getAttribute("value") ?? null];
    };
    expect(await line(999, { target: 1000 })).toEqual(["99% of the target 1,000, 1 to go", "0.99"]);
    expect(await line(1000, { target: 1000 })).toEqual(["Target 1,000 reached", "1"]);
    expect(await line(-5, { target: 10 })).toEqual(["Target 10: 15 to go", null]);
    expect(await line(12, { target: 10, better: "down" })).toEqual(["Limit of 10 exceeded by 2", null]);
    expect(await line(10, { target: 10, better: "down" })).toEqual(["Within the limit of 10", null]);
  });

  it("the trend is a picture with all its values as text", async () => {
    await mount(kpi({ spark: compare }), { v: [{ d: "2026-03-02", n: 1 }, { d: "2026-05-02", n: 4 }] });
    expect(block("k").querySelector("svg.pb-spark")?.getAttribute("aria-label")).toBe("Trend, last 3 months: Mar 2026: 1; Apr 2026: 0; May 2026: 4");
    handle?.destroy();
    await mount(kpi({ spark: compare }), { v: [{ d: "2026-05-02", n: 4 }] });
    expect(block("k").textContent).toContain("Not enough values for a trend yet.");
  });

  it("says how many cells were no number", async () => {
    await mount(kpi({}), { v: [{ n: 1 }, { n: "n/a" }, { n: null }] });
    expect(block("k").querySelector(".pb-kpi-value")?.textContent).toBe("1");
    expect(texts(block("k"), ".pb-notes li")).toEqual(["Entries whose value is not a number are left out: 1."]);
  });
});

const ROWS: DataRow[] = [
  { region: "North", kind: "new", n: 1, d: "2026-05-20" },
  { region: "South", kind: "old", n: 2, d: "2026-05-01" },
  { region: "South", kind: "new", n: 4, d: "2026-01-15" },
  { region: null, kind: "old", n: 8, d: "2025-05-20" },
];
const BOARD: Block[] = [
  {
    id: "f",
    type: "filter",
    fields: [
      { field: "region", label: "Region", control: "select" },
      { field: "kind", control: "multi" },
      { field: "d", label: "Date", control: "daterange" },
      { field: "region2", label: "Text", control: "search" },
    ],
  },
  { id: "k", type: "kpi", source: "v", label: "Sum", aggregate: "sum", field: "n", compare: { field: "d", period: "year" } },
  { id: "c", type: "chart", source: "v", x: "region", y: "n", aggregate: "sum", series: "kind", chart: "stacked_bar", drill: true },
  { id: "t", type: "table", source: "v", title: "Rows" },
  { id: "s", type: "status", source: "v", labelField: "region", valueField: "n", rules: [{ op: "gte", value: 8, tone: "bad", text: "Check" }, { op: "gt", value: 1, tone: "warn", text: "Watch" }, { op: "eq", value: 1, tone: "good", text: "Fine" }] },
  { id: "o", type: "kpi", source: "w", label: "Other" },
];
const TWO: Record<string, Source> = { v: { kind: "view", view: "v" }, w: { kind: "view", view: "w" } };
const board = (): Promise<StudioClient> => mount(app(BOARD, TWO), { v: ROWS, w: [{ a: 1 }, { a: 2 }] });
const figures = (): (string | undefined)[] => ["k", "o"].map((id) => block(id).querySelector(".pb-kpi-value")?.textContent);

describe("filters", () => {
  it("offers the values of the rows; every block follows, others say that they do not", async () => {
    await board();
    const select = block("f").querySelector("select");
    expect(texts(select ?? root, "option")).toEqual(["All", "North", "South"]);
    await set(select, "South");
    expect(figures()).toEqual(["6", "2"]);
    expect(block("t").querySelectorAll("tbody tr")).toHaveLength(2);
    expect(texts(block("c"), "tbody th")).toEqual(["South"]);
    expect(texts(block("s"), ".pb-states-label")).toEqual(["South", "South"]);
    expect(texts(block("o"), ".pb-notes li")).toEqual(["Not filtered by: Region."]);
    expect(block("k").querySelector(".pb-notes")).toBeNull();
    await new Promise((resolve) => setTimeout(resolve, 60));
    await flush();
    expect(announced()).toBe("Region: South. Entries are filtered.");
    button(block("f"), "Reset filters").click();
    await flush();
    expect(figures()).toEqual(["15", "2"]);
    expect(block("f").querySelector("select")?.value).toBe("");
  });

  it("several values, and none again means all", async () => {
    await board();
    const boxes = (): HTMLInputElement[] => [...block("f").querySelectorAll<HTMLInputElement>("input[type=checkbox]")];
    expect(texts(block("f"), ".pb-choice span")).toEqual(["new", "old"]);
    boxes()[0]?.click();
    await flush();
    expect([figures()[0], texts(block("f"), "details summary")]).toEqual(["5", ["kind: 1 chosen"]]);
    boxes()[0]?.click();
    await flush();
    expect([figures()[0], texts(block("f"), "details summary")]).toEqual(["15", ["kind: all"]]);
  });

  it("named and own periods; dates in the wrong order change nothing", async () => {
    await board();
    const range = (): HTMLSelectElement | null => block("f").querySelectorAll("select")[1] ?? null;
    await set(range(), "this_month");
    expect(figures()[0]).toBe("3");
    // The comparison names its own period and still sees the year before.
    expect(texts(block("k"), ".pb-kpi-detail")).toEqual(["This year: 7. Last year up to this point: 8."]);
    await set(range(), "custom");
    const dates = (): HTMLInputElement[] => [...block("f").querySelectorAll<HTMLInputElement>("input[type=date]")];
    expect(dates().map((d) => d.value)).toEqual(["2026-05-01", "2026-05-31"]);
    await set(dates()[0] ?? null, "2026-01-15");
    expect(figures()[0]).toBe("7");
    await set(dates()[1] ?? null, "2025-12-31");
    expect(block("f").querySelector("[role=alert]")?.textContent).toBe("The start is after the end. The filter was not changed.");
    expect([figures()[0], dates()[1]?.getAttribute("aria-invalid")]).toEqual(["7", "true"]);
    await set(dates()[1] ?? null, "0002-05-20");
    expect(figures()[0]).toBe("7");
    await set(range(), "");
    expect([figures()[0], dates()]).toEqual(["15", []]);
  });

  it("an empty result is said to come from the filter", async () => {
    await board();
    await set(block("f").querySelectorAll("select")[1] ?? null, "today");
    await set(block("f").querySelector("select"), "South");
    for (const id of ["c", "t", "s"]) expect(block(id).textContent).toContain("No entries match the filter.");
    // A sum of nothing is no 0.
    expect(figures()[0]).toBe("–");
  });

  it("keeps a chosen value that the rows no longer have", async () => {
    await board();
    await set(block("f").querySelector("select"), "North");
    handle?.update(app([{ id: "f", type: "filter", fields: [{ field: "region", control: "select" }] }, { id: "o", type: "kpi", source: "w", label: "Other" }], TWO));
    await flush();
    expect(texts(block("f"), "option")).toEqual(["All", "North"]);
    expect(block("f").querySelector("select")?.value).toBe("North");
  });
});

describe("charts in the page", () => {
  interface Config {
    type: string;
    data: { labels: string[]; datasets: { label: string; data: (number | null)[]; backgroundColor: string | string[] }[] };
    options: { indexAxis?: string; onClick?: (event: unknown, elements: { index: number }[]) => void; plugins: { legend: { display: boolean } }; scales: { x?: { stacked?: boolean; ticks: { font: { size: number } } } } };
  }
  const created: Config[] = [];
  beforeEach(() => {
    created.length = 0;
    (globalThis as { Chart?: unknown }).Chart = class {
      constructor(_canvas: HTMLCanvasElement, config: Config) {
        created.push(config);
      }
      destroy(): void {
        // Nothing to release here.
      }
    };
  });

  it("every kind gets its Chart.js type; data sets have a legend and stand in the table", async () => {
    const kinds = ["bar", "line", "pie", "area", "donut", "stacked_bar", "horizontal_bar"] as const;
    await mount(app(kinds.map((chart) => ({ id: chart.replace("_", "-"), type: "chart", source: "v", x: "region", chart, ...(chart === "pie" || chart === "donut" ? {} : { series: "kind" }) }))), { v: ROWS });
    const found = Object.fromEntries(kinds.map((kind, i) => [kind, created.slice(-kinds.length)[i]]));
    expect(kinds.map((k) => found[k]?.type)).toEqual(["bar", "line", "pie", "line", "doughnut", "bar", "bar"]);
    expect([found["stacked_bar"]?.options.scales.x?.stacked, found["bar"]?.options.scales.x?.stacked, found["horizontal_bar"]?.options.indexAxis]).toEqual([true, undefined, "y"]);
    expect(kinds.every((k) => found[k]?.options.plugins.legend.display)).toBe(true);
    expect(found["bar"]?.data.datasets.map((d) => [d.label, d.data])).toEqual([["new", [1, 1, 0]], ["old", [1, 0, 1]]]);
    expect(texts(block("bar"), "thead th")).toEqual(["region", "new", "old"]);
    expect(texts(block("bar"), "tbody tr")).toEqual(["South11", "North10", "(empty)01"]);
    expect(block("bar").querySelector("canvas")?.getAttribute("aria-label")).toContain("3 values in 2 data sets (new, old)");
  });

  it("choosing a category filters the screen, by chart and by keyboard in the table, and can be undone", async () => {
    await board();
    created.at(-1)?.options.onClick?.({}, []);
    created.at(-1)?.options.onClick?.({}, [{ index: 1 }]);
    await flush();
    expect(texts(block("c"), "tbody th")).toEqual(["South"]);
    expect(block("f").querySelector("select")?.value).toBe("South");
    expect(button(block("c"), "South").getAttribute("aria-pressed")).toBe("true");
    button(block("c"), "Show all again").click();
    await flush();
    expect(figures()[0]).toBe("15");
    expect(button(block("c"), "Show all again").getAttribute("aria-disabled")).toBe("true");
    // The empty category cannot be chosen.
    expect(texts(block("c"), "tbody th button")).toEqual(["South", "North"]);
    const north = button(block("c"), "North");
    north.focus();
    north.click();
    await flush();
    expect([figures()[0], document.activeElement?.textContent]).toEqual(["1", "North"]);
    button(block("c"), "North").click();
    await flush();
    expect(figures()[0]).toBe("15");
  });

  it("a period sets a date range", async () => {
    await mount(app([{ id: "c", type: "chart", source: "v", x: "d", dateGroup: "month", limit: 5, drill: true }, { id: "k", type: "kpi", source: "v", label: "Count" }]), { v: ROWS });
    expect(texts(block("c"), ".pb-notes li")).toContain("Only the last 5 of 13 values are shown.");
    button(block("c"), "May 2026").click();
    await flush();
    expect(block("k").querySelector(".pb-kpi-value")?.textContent).toBe("2");
  });

  it("shares with values below zero are not drawn; the table says why", async () => {
    await mount(app([{ id: "c", type: "chart", source: "v", x: "region", y: "n", aggregate: "sum", chart: "donut" }]), { v: [{ region: "a", n: 5 }, { region: "b", n: -5 }] });
    expect(created).toHaveLength(0);
    expect(block("c").querySelector("canvas")).toBeNull();
    expect(texts(block("c"), "tbody tr")).toEqual(["a5", "b-5"]);
    expect(block("c").textContent).toContain("Shares of a whole need values above zero");
  });

  it("draws again only when something changed", async () => {
    const screens = app([{ id: "c", type: "chart", source: "v", x: "region" }]);
    await mount(screens, { v: ROWS });
    const before = created.length;
    handle?.update(structuredClone(screens));
    await flush();
    expect(created).toHaveLength(before);
  });

  it("draws again in the new colours when the colour scheme changes, with labels as large as the text asks for", async () => {
    let changed: (() => void) | undefined;
    const removed = vi.fn();
    vi.stubGlobal("matchMedia", () => ({
      addEventListener: (_name: string, listener: () => void) => {
        changed = listener;
      },
      removeEventListener: removed,
    }));
    try {
      root.setAttribute("style", "font-size: 32px");
      await mount(app([{ id: "c", type: "chart", source: "v", x: "region" }]), { v: ROWS });
      const before = created.length;
      expect(created.at(-1)?.options.scales.x?.ticks.font.size).toBe(24);
      root.style.setProperty("--pb-chart-1", "#123456");
      changed?.();
      expect(created).toHaveLength(before + 1);
      expect(created.at(-1)?.data.datasets[0]?.backgroundColor).toBe("#123456");
      handle?.destroy();
      handle = undefined;
      expect(removed).toHaveBeenCalledOnce();
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it("x without any date says so", async () => {
    await mount(app([{ id: "c", type: "chart", source: "v", x: "region", dateGroup: "month" }]), { v: ROWS });
    expect(block("c").textContent).toContain("“region” holds no dates that can be grouped by this period.");
  });
});

describe("status block", () => {
  it("the first rule decides, urgent entries first, always with text and shape", async () => {
    await board();
    expect(texts(block("s"), ".pb-states-item")).toEqual(["(empty)8Check", "South4Watch", "South2Watch", "NorthFine"]);
    expect([...block("s").querySelectorAll(".pb-states-item svg")].map((s) => s.getAttribute("class"))).toEqual(["pb-mark pb-tone-bad", "pb-mark pb-tone-warn", "pb-mark pb-tone-warn", "pb-mark pb-tone-good"]);
    expect(new Set([...block("s").querySelectorAll(".pb-state-counts .pb-mark-outline")].map((p) => p.getAttribute("d"))).size).toBe(3);
    expect(texts(block("s"), ".pb-state-counts li")).toEqual(["Check: 1", "Watch: 2", "Fine: 1"]);
  });

  it("words, truth values, empty cells and the limit", async () => {
    const rules = [{ op: "eq", value: "open", tone: "bad", text: "Open" }, { op: "eq", value: true, tone: "good", text: "Done" }, { op: "eq", value: 0, tone: "warn", text: "Zero" }] as const;
    const states = ["true", true, "open", "Open", null, 0, "0.0", ""];
    await mount(app([{ id: "s", type: "status", source: "v", labelField: "l", valueField: "s", limit: 7, rules: [...rules] }]), { v: states.map((s, i) => ({ l: `e${String(i)}`, s })) });
    const shown = [...block("s").querySelectorAll(".pb-states-item")].map((li) => [li.querySelector(".pb-states-label")?.textContent, li.querySelector(".pb-states-text")?.textContent]);
    expect(shown).toEqual([["e2", "Open"], ["e5", "Zero"], ["e6", "Zero"], ["e3", "No state"], ["e4", "No value"], ["e7", "No value"], ["e0", "Done"]]);
    expect(texts(block("s"), ".pb-notes li")).toEqual(["7 of 8 entries are shown, ordered by state. Within a state the order of the data source applies."]);
  });
});

describe("the order of a status list", () => {
  const list = async (op: "gte" | "lt", limit = 2): Promise<string[]> => {
    const rules = [{ op, value: 100, tone: "bad", text: "First" }] as const;
    const rows = [["new", 110], ["old", 900], ["word", "n/a"], ["small", 5], ["smaller", 2]].map(([l, n]) => ({ l, n }));
    handle?.destroy();
    await mount(app([{ id: "s", type: "status", source: "v", labelField: "l", valueField: "n", limit, rules: [...rules] }]), { v: rows });
    return [...texts(block("s"), ".pb-states-label"), ...texts(block("s"), ".pb-notes li")];
  };

  it("does not hide the largest value of a state behind the order of the source, and names the order", async () => {
    expect(await list("gte")).toEqual(["old", "new", "2 of 5 entries are shown, ordered by state. Within a state the highest value comes first."]);
    expect(await list("gte", 5)).toEqual(["old", "new", "small", "smaller", "word"]);
    expect(await list("lt")).toEqual(["smaller", "small", "2 of 5 entries are shown, ordered by state. Within a state the lowest value comes first."]);
  });
});

describe("a filter that matches nothing", () => {
  it("is what the key figure says, not that the data hold no dates", async () => {
    const screens = app([
      { id: "f", type: "filter", fields: [{ field: "c", control: "search" }] },
      { id: "k", type: "kpi", source: "v", label: "Value", aggregate: "sum", field: "n", compare: { field: "d", period: "month" }, spark: { field: "d", period: "month" } },
    ]);
    await mount(screens, { v: [{ c: "C-1", d: "2026-05-02", n: 108 }, { c: "C-2", d: "2026-04-02", n: 100 }] });
    await set(block("f").querySelector("input[type=search]"), "Crane", "input");
    await vi.waitFor(() => {
      expect(texts(block("k"), ".pb-kpi-value, .pb-kpi-line, .pb-kpi-detail")).toEqual(["–", "No entries match the filter."]);
    });
  });
});

describe("rows that are missing", () => {
  const TABLE: ScreensV1 = {
    version: 1,
    sources: { o: { kind: "table", table: "orders" } },
    tables: [{ name: "orders", columns: [{ name: "name", type: "text" }, { name: "n", type: "integer" }] }],
    screens: [
      {
        id: "main",
        title: "Main",
        blocks: [
          { id: "k", type: "kpi", source: "o", label: "Sum", aggregate: "sum", field: "n" },
          { id: "c", type: "chart", source: "o", x: "name" },
          { id: "s", type: "status", source: "o", labelField: "name", valueField: "n", rules: [{ op: "eq", value: 1, tone: "good", text: "Fine" }] },
          { id: "t", type: "table", source: "o" },
        ],
      },
    ],
  };
  const filled = async (count: number): Promise<StudioClient> => {
    const client = sampleClient(TABLE);
    await client.store.delete("orders", { id: { is_null: false } });
    await client.store.insert("orders", Array.from({ length: count }, (): Row => ({ name: "a", n: 1 })));
    return client;
  };

  it("exactly 2000 rows are complete", async () => {
    await mount(TABLE, {}, await filled(2000));
    expect(block("k").querySelector(".pb-kpi-value")?.textContent).toBe("2,000");
    expect(root.querySelector(".pb-note-cut")).toBeNull();
  });

  it("from 2001 on every block says that its figures are incomplete, unless the platform counts them all", async () => {
    const client = await filled(2001);
    vi.spyOn(client.store, "aggregate").mockRejectedValue(Object.assign(new Error("old platform"), { code: "method_not_allowed" }));
    await mount(TABLE, {}, client);
    for (const id of ["k", "c", "s", "t"]) expect(texts(block(id), ".pb-note-cut")).toEqual(["Incomplete: only 2,000 rows were loaded, and there are more. What is shown here leaves out the rest."]);
  });

  it("views and tools that say so themselves are marked, a complete answer of any size is not", async () => {
    const screens = app([], { v: { kind: "view", view: "v" }, t: { kind: "tool", connector: "c", tool: "x" } });
    const client = sampleClient(screens);
    const many = Array.from({ length: 2500 }, () => ({ n: 1 }));
    vi.spyOn(client.data, "view").mockResolvedValueOnce({ rows: many, truncated: false, meta: { as_of: "2026-05-01T10:00:00Z" } }).mockResolvedValue({ rows: [{ n: 1 }], truncated: true });
    const call = vi.spyOn(client.data, "call").mockResolvedValueOnce({ rows: [{ n: 1 }], next_page_token: "2" }).mockResolvedValue([{ n: 1 }]);
    const hub = new DataHub(client, screens);
    expect(await hub.load("v")).toMatchObject({ cut: false, asOf: "2026-05-01T10:00:00Z" });
    expect(await hub.rows("v")).toHaveLength(2500);
    expect((await hub.load("t")).cut).toBe(true);
    await hub.refreshAll();
    expect([(await hub.load("v")).cut, (await hub.load("t")).cut]).toEqual([true, false]);
    expect(call).toHaveBeenCalledTimes(2);
  });
});

describe("refreshing", () => {
  it("never runs twice at a time, reports failures, and an old answer does not replace a new one", async () => {
    const screens = app([]);
    const client = sampleClient(screens);
    const answers: { resolve: (value: unknown) => void; reject: (error: Error) => void }[] = [];
    vi.spyOn(client.data, "view").mockImplementation(() => new Promise((resolve, reject) => answers.push({ resolve: resolve, reject })));
    const hub = new DataHub(client, screens);
    hub.load("v").catch(() => undefined);
    hub.subscribe(() => {
      hub.load("v").catch(() => undefined);
    });
    const first = hub.refreshAll();
    expect(hub.refreshAll()).toBe(first);
    expect(answers).toHaveLength(2);
    // The load from before the refresh fails late: the new one stays.
    answers[0]?.reject(new Error("late"));
    answers[1]?.resolve({ rows: [{ n: 2 }] });
    expect(await first).toBe(true);
    expect(await hub.rows("v")).toEqual([{ n: 2 }]);
    expect(answers).toHaveLength(2);
    const second = hub.refreshAll();
    answers[2]?.reject(new Error("down"));
    expect(await second).toBe(false);
  });
});

describe("a block that failed", () => {
  it("clears the note about the refresh once every failed block was read again", async () => {
    const screens = app(
      [
        { id: "a", type: "kpi", source: "a", label: "A" },
        { id: "b", type: "kpi", source: "b", label: "B" },
      ],
      { a: { kind: "view", view: "a" }, b: { kind: "view", view: "b" } },
    );
    const client = sampleClient(screens);
    const view = vi.spyOn(client.data, "view").mockRejectedValue(new Error("down"));
    await mount(screens, {}, client);
    const partly = (): string | undefined => root.querySelector(".pb-data-partly")?.textContent;
    expect(partly()).toBe("Not everything could be refreshed.");
    view.mockResolvedValue({ rows: [{ n: 1 }] });
    button(block("a"), "Try again").click();
    await flush();
    expect(partly()).toBe("Not everything could be refreshed.");
    button(block("b"), "Try again").click();
    await flush();
    expect(partly()).toBeUndefined();
  });
});

describe("custom blocks next to filters", () => {
  const screens = app([
    { id: "f", type: "filter", fields: [{ field: "region", control: "select" }, { field: "gone", control: "search" }] },
    { id: "x", type: "custom", module: "custom/list.js", sources: ["v"] },
    { id: "k", type: "kpi", source: "v", label: "Count" },
  ]);
  const notes = (): string[] => texts(block("x"), ".pb-notes li");

  it("hear of a refresh and of a choice, and get the filtered rows", async () => {
    const list: CustomBlockFunction = (element, ctx) => {
      const show = async (): Promise<void> => {
        element.textContent = String(ctx.filter(await ctx.rows("v")).length);
      };
      ctx.onChange(() => void show());
      return show();
    };
    const client = sampleClient(screens, { viewSamples: { v: ROWS } });
    handle = renderApp(root, screens, { client, locale: "en", modules: { "custom/list.js": list } });
    await flush();
    const shown = (): string | undefined => block("x").querySelector(".pb-custom-host")?.textContent;
    expect([shown(), notes()]).toEqual(["4", []]);
    await set(block("f").querySelector("select"), "South");
    expect([shown(), notes()]).toEqual(["2", []]);
    // A field its rows do not carry is named, as in every other block.
    await set(block("f").querySelector('input[type="search"]'), "a", "input");
    expect([shown(), notes()]).toEqual(["2", ["Not filtered by: gone."]]);
    vi.spyOn(client.data, "view").mockResolvedValue({ rows: [{ region: "South" }] });
    button(root, "Refresh").click();
    await flush();
    expect(shown()).toBe("1");
  });

  it("say that they are not filtered when their code does not ask for the filters", async () => {
    const ended = vi.fn();
    const still: CustomBlockFunction = (_element, ctx) => {
      ctx.onChange(ended)();
      ctx.onChange(() => {
        throw new Error("boom");
      });
    };
    handle = renderApp(root, screens, { client: sampleClient(screens, { viewSamples: { v: ROWS } }), locale: "en", modules: { "custom/list.js": still } });
    await flush();
    expect(notes()).toEqual([]);
    await set(block("f").querySelector("select"), "South");
    expect(notes()).toEqual(["Not filtered by: region."]);
    expect(ended).not.toHaveBeenCalled();
    expect(block("x").querySelector('[role="alert"]')?.textContent).toBe("The code of this block stopped with an error.");
    expect(block("k").querySelector(".pb-kpi-value")?.textContent).toBe("2");
  });
});

describe("table block with filters", () => {
  it("asks before the download whether the file holds the filtered entries or all", async () => {
    const screens: ScreensV1 = {
      version: 1,
      sources: { o: { kind: "table", table: "orders" } },
      tables: [{ name: "orders", columns: [{ name: "name", type: "text" }, { name: "done", label: "Done", type: "boolean" }] }],
      screens: [{ id: "main", title: "Main", blocks: [{ id: "f", type: "filter", fields: [{ field: "done", control: "select" }] }, { id: "t", type: "table", source: "o", export: true }] }],
    };
    await mount(screens, {});
    expect(block("t").querySelector(".pb-notes")).toBeNull();
    expect(texts(block("f"), "option")).toEqual(["All", "No", "Yes"]);
    await set(block("f").querySelector("select"), "true");
    expect(block("t").querySelector(".pb-export-scope legend")?.textContent).toBe("Which entries go into the file?");
    expect(texts(block("t"), ".pb-export-scope label")).toEqual(["Only the 5 shown entries", "All entries, also those the search or filter hides"]);
    expect(block("f").querySelector("label")?.textContent).toBe("Done");
  });
});

describe("voice and accessibility", () => {
  it("figures and states can be read out", async () => {
    const screens = app([
      { id: "k", type: "kpi", source: "v", label: "Sum", aggregate: "sum", field: "n", target: 20, compare: { field: "d", period: "year" } },
      { id: "s", type: "status", source: "v", title: "States", labelField: "region", valueField: "n", rules: [{ op: "gte", value: 8, tone: "bad", text: "Check" }] },
    ]);
    const voiced: ScreensV1 = { ...screens, voice: { commands: [{ id: "a", phrases: ["sum"], action: { kind: "read", block: "k" } }, { id: "b", phrases: ["states"], action: { kind: "read", block: "s" } }] } };
    await mount(voiced, { v: ROWS });
    const ask = async (words: string): Promise<string> => {
      const field = root.querySelector<HTMLInputElement>(".pb-voice input");
      await set(field, words, "input");
      field?.closest("form")?.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true }));
      await flush();
      return root.querySelector(".pb-voice")?.textContent ?? "";
    };
    expect(await ask("sum")).toContain("Sum: 15. 75% of the target 20, 5 to go. This year: 12.5% lower, a change for the worse. This year: 7. Last year up to this point: 8.");
    expect(await ask("states")).toContain("States: Check: 1, No state: 3.");
  });

  it("has no accessibility violations", async () => {
    await board();
    await set(block("f").querySelectorAll("select")[1] ?? null, "custom");
    await set(block("f").querySelector("select"), "South");
    expect(await violations()).toEqual([]);
  });
});
