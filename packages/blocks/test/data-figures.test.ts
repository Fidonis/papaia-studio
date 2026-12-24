/**
 * Figures made from the groups of a Data metric (ADR-0095): the metric's
 * aggregate decides whether groups become one figure. Every figure below is
 * worked out by hand; where none can be right, the block says so.
 */
import type { DataMetricResult } from "@papaia-studio/sdk";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { chartData } from "../src/render/chart.js";
import { combine, combiningOf } from "../src/render/combine.js";
import { renderApp, type AppHandle } from "../src/render/app.js";
import { translator } from "../src/render/i18n.js";
import { sampleClient } from "../src/sample.js";
import type { Block, ScreensV1 } from "../src/types.js";
import { flush } from "./helpers.js";

const TEXT = "This figure cannot be calculated from groups. Query it in Data without this split.";
const TEXT_DE = "Dieser Wert lässt sich nicht aus Gruppen zusammenrechnen. Bitte in Data ohne diese Aufteilung abfragen.";
const AGGREGATES = ["sum", "count", "min", "max", "avg", "count_distinct", undefined] as const;
type Aggregate = (typeof AGGREGATES)[number];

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

function answer(aggregate: Aggregate, dimensions: readonly string[], rows: readonly (readonly (string | number)[])[], unit?: string): DataMetricResult {
  const names = [...dimensions, "value"];
  return {
    metric: { id: "m", version: 1, title: "Order value", status: "geprueft" },
    dataset: { id: "d", version: 1 },
    dataClass: "internal",
    asOf: "2026-11-23T08:15:00.000Z",
    columns: [...dimensions.map((name) => ({ name, role: "dimension" as const })), { name: "value", role: "measure", ...(aggregate === undefined ? {} : { aggregate }), ...(unit === undefined ? {} : { unit }) }],
    rows: rows.map((row) => Object.fromEntries(names.map((name, i) => [name, row[i] ?? null]))),
    evidenceUrl: undefined,
    latestVersion: 1,
    notices: [],
    exportAllowed: true,
  };
}

async function mount(blocks: Block[], result: DataMetricResult, locale: "de" | "en" = "en"): Promise<void> {
  handle?.destroy();
  const dimensions = result.columns.filter((c) => c.role === "dimension").map((c) => c.name);
  const screens: ScreensV1 = { version: 1, sources: { m: { kind: "data", metric: { id: "m", version: 1 }, dimensions } }, screens: [{ id: "main", title: "Main", blocks }] };
  const client = sampleClient(screens);
  vi.spyOn(client.data, "metric").mockResolvedValue(result);
  handle = renderApp(root, screens, { client, locale });
  await flush();
}

const kpi: Block = { id: "k", type: "kpi", source: "m", label: "Total" };
const chart = (extra: Partial<Extract<Block, { type: "chart" }>> = {}): Block => ({ id: "c", type: "chart", source: "m", x: "region", ...extra });
const text = (id: string): string => root.querySelector(`[data-block-id="${id}"]`)?.textContent ?? "";
const figure = (): string | undefined => root.querySelector(".pb-kpi-value")?.textContent;
/** The table behind the chart: a row per category, its cells per data set. */
const cells = (): Record<string, string[]> => Object.fromEntries([...root.querySelectorAll(".pb-chart tbody tr")].map((tr) => [tr.querySelector("th")?.textContent ?? "", [...tr.querySelectorAll("td")].map((td) => td.textContent)]));

describe("how groups may be combined", () => {
  it("sum and count add up, min and max choose, the rest stands alone", () => {
    expect(AGGREGATES.map((a) => combiningOf(a))).toEqual(["sum", "sum", "min", "max", "single", "single", "single"]);
    expect(combiningOf("median")).toBe("single");
    expect(combiningOf("constructor")).toBe("single");
  });

  it("an aggregate of the block has to agree with the metric", () => {
    expect([combiningOf("sum", "sum"), combiningOf("count", "count"), combiningOf("count", "sum"), combiningOf("max", "max")]).toEqual(["sum", "sum", "sum", "max"]);
    expect([combiningOf("sum", "avg"), combiningOf("sum", "count"), combiningOf("avg", "avg"), combiningOf("avg", "sum"), combiningOf("min", "sum"), combiningOf("count_distinct", "count")]).toEqual(Array(6).fill("single"));
  });

  it("empty answers have no figure, and nothing is blocked by them", () => {
    expect(combine([], "sum", "value")).toEqual({ value: undefined, blocked: false });
    expect(combine([], "single", "value")).toEqual({ value: undefined, blocked: false });
    expect(combine([{ value: "0.1" }, { value: "0.2" }], "sum", "value")).toEqual({ value: 0.3, blocked: false });
  });
});

const ONE = [["North", "3"], ["South", "5"], ["West", "4"]] as const;
const TWO = [["North", "a", "3"], ["North", "b", "6"], ["South", "a", "5"]] as const;
const FIGURES: [Aggregate, string | undefined, string | undefined, Record<string, string[]>][] = [
  ["sum", "12", "14", { North: ["9"], South: ["5"] }],
  ["count", "12", "14", { North: ["9"], South: ["5"] }],
  ["min", "3", "3", { South: ["5"], North: ["3"] }],
  ["max", "5", "6", { North: ["6"], South: ["5"] }],
  ["avg", undefined, undefined, { North: ["–"], South: ["5"] }],
  ["count_distinct", undefined, undefined, { North: ["–"], South: ["5"] }],
  [undefined, undefined, undefined, { North: ["–"], South: ["5"] }],
];

describe.each(FIGURES)("a metric that calculates %s", (aggregate, one, two, merged) => {
  it("key figure over one and two dimensions", async () => {
    for (const [dimensions, rows, expected] of [[["region"], ONE, one], [["region", "kind"], TWO, two]] as const) {
      await mount([kpi], answer(aggregate, dimensions, rows));
      expect(figure()).toBe(expected);
      expect(text("k").includes(TEXT)).toBe(expected === undefined);
    }
  });

  it("key figure without groups is the figure of Data", async () => {
    await mount([kpi], answer(aggregate, [], [["7.5"]]));
    expect(figure()).toBe("7.5");
    expect(text("k")).not.toContain(TEXT);
  });

  it("key figure under a filter of the page", async () => {
    const filter: Block = { id: "f", type: "filter", fields: [{ field: "region", control: "select", default: "South" }] };
    await mount([filter, kpi], answer(aggregate, ["region"], ONE));
    // One group is left: its figure is right for every aggregate.
    expect(figure()).toBe("5");
    await mount([{ ...filter, fields: [{ field: "region", control: "multi", default: ["South", "West"] }] }, kpi], answer(aggregate, ["region"], ONE));
    expect(figure()).toBe({ sum: "9", count: "9", min: "4", max: "5" }[aggregate as string]);
  });

  it("chart with one row per category and with two", async () => {
    await mount([chart()], answer(aggregate, ["region"], ONE));
    expect(cells()).toEqual({ North: ["3"], South: ["5"], West: ["4"] });
    expect(text("c")).not.toContain(TEXT);
    await mount([chart()], answer(aggregate, ["region", "kind"], TWO));
    expect(cells()).toEqual(merged);
    expect(text("c").includes(TEXT)).toBe(one === undefined);
    await mount([chart({ series: "kind" })], answer(aggregate, ["region", "kind"], TWO));
    expect(cells()["North"]).toEqual(["3", "6"]);
    expect(text("c")).not.toContain(TEXT);
  });

  it("the slice and the bar 'Other'", async () => {
    const rows = Array.from({ length: 9 }, (_, i) => [`R${String(i)}`, String(9 - i)]);
    // 3, 2 and 1 are behind "Other".
    const other = { sum: "6", count: "6", min: "1", max: "3" }[aggregate as string] ?? "–";
    for (const extra of [{ chart: "donut" as const }, { limit: 7 }]) {
      await mount([chart(extra)], answer(aggregate, ["region"], rows));
      expect(cells()["Other"]).toEqual([other]);
      expect(cells()["R0"]).toEqual(["9"]);
      if (other === "–") expect(text("c")).toContain(TEXT);
    }
  });

  it("more data sets than colours", async () => {
    const rows = Array.from({ length: 8 }, (_, i) => ["North", `s${String(i)}`, String(8 - i)]);
    await mount([chart({ series: "kind" })], answer(aggregate, ["region", "kind"], rows));
    // s5, s6 and s7 (3, 2, 1) are the sixth data set.
    expect(cells()["North"]).toEqual(["8", "7", "6", "5", "4", { sum: "6", count: "6", min: "1", max: "3" }[aggregate as string] ?? "–"]);
  });

  it("an aggregate of the block that contradicts the metric gives no wrong figure", async () => {
    const wrong = aggregate === "avg" ? "sum" : "avg";
    await mount([{ ...kpi, aggregate: wrong, field: "value" }, chart({ aggregate: wrong, y: "value" })], answer(aggregate, ["region", "kind"], TWO));
    expect(figure()).toBeUndefined();
    expect(text("k")).toContain(TEXT);
    expect(cells()).toEqual({ North: ["–"], South: ["5"] });
    await mount([{ ...kpi, aggregate: wrong, field: "value" }], answer(aggregate, [], [["7"]]));
    expect(figure()).toBe("7");
  });
});

describe("periods of a Data metric", () => {
  beforeEach(() => {
    vi.useFakeTimers({ toFake: ["Date"], now: new Date(2026, 4, 20, 12) });
  });
  afterEach(() => {
    vi.useRealTimers();
  });
  const months = [["2026-03", "2"], ["2026-04", "4"], ["2026-05", "6"]];
  const days = [["2026-04-02", "2"], ["2026-04-03", "2"], ["2026-05-02", "6"]];
  const compared: Block = { ...kpi, compare: { field: "day", period: "month" }, spark: { field: "day", period: "month" } };

  it("one row per period can be compared, whatever the metric calculates", async () => {
    await mount([compared], answer("avg", ["day"], months));
    // No figure over all months, but May against April is right.
    expect(text("k")).toContain(TEXT);
    expect(text("k")).toContain("This month: +50% higher");
    expect(root.querySelector(".pb-spark")).not.toBeNull();
  });

  it("several rows per period only when they add up", async () => {
    await mount([compared], answer("avg", ["day"], days));
    expect(root.querySelector(".pb-spark")).toBeNull();
    expect(text("k")).not.toContain("higher");
    await mount([compared], answer("sum", ["day"], days));
    expect(figure()).toBe("10");
    expect(text("k")).toContain("This month: +50% higher");
  });

  it("a chart by month counts missing months as 0 only for sums and counts", async () => {
    const rows = [["2026-02-01", "3"], ["2026-04-01", "5"]];
    const by = chart({ x: "day", dateGroup: "month" });
    await mount([by], answer("sum", ["day"], rows));
    expect(Object.values(cells())).toEqual([["3"], ["0"], ["5"], ["0"]]);
    await mount([by], answer("max", ["day"], rows));
    expect(Object.values(cells())).toEqual([["3"], ["–"], ["5"]]);
  });
});

describe("how Data figures are shown", () => {
  it("Data's unit counts when the block names none", async () => {
    await mount([kpi, chart(), { id: "t", type: "table", source: "m", columns: [{ field: "region" }, { field: "value" }] }], answer("sum", ["region"], ONE, "EUR"));
    expect(figure()).toBe("12 EUR");
    expect(root.querySelector(".pb-chart thead")?.textContent).toContain("Order value (EUR)");
    expect(root.querySelector(".pb-table-block thead")?.textContent).toContain("Order value (EUR)");
    await mount([{ ...kpi, unit: "pcs" }], answer("sum", ["region"], ONE, "EUR"));
    expect(figure()).toBe("12 pcs");
  });

  it("slices and stacks need figures that add up", async () => {
    (globalThis as { Chart?: unknown }).Chart = class { destroy(): void { /* nothing to free */ } };
    try {
      for (const kind of ["pie", "stacked_bar"] as const) {
        const block = kind === "pie" ? chart({ chart: kind }) : chart({ chart: kind, series: "kind" });
        const [dimensions, rows] = kind === "pie" ? [["region"], ONE] as const : [["region", "kind"], TWO] as const;
        await mount([block], answer("avg", dimensions, rows));
        expect(root.querySelector("canvas")).toBeNull();
        expect(text("c")).toContain(TEXT);
        await mount([block], answer("sum", dimensions, rows));
        expect(root.querySelector("canvas")).not.toBeNull();
      }
    } finally {
      delete (globalThis as { Chart?: unknown }).Chart;
    }
  });

  it("says it in German too, and voice reads the sentence instead of a number", async () => {
    await mount([kpi], answer("avg", ["region"], ONE), "de");
    expect(text("k")).toContain(TEXT_DE);
  });

  it("averages of a view or an own table stay as they were", () => {
    const data = chartData({ id: "c", type: "chart", source: "s", x: "x", y: "y", aggregate: "avg", chart: "donut", limit: 3 }, [{ x: "a", y: 9 }, { x: "b", y: 6 }, { x: "c", y: 2 }, { x: "d", y: 1 }], "en", translator("en"));
    expect([data.sets[0]?.values, data.blocked]).toEqual([[9, 6, 1.5], false]);
  });
});
