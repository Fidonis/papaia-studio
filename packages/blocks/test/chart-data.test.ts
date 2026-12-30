/** Figures of the chart block, worked out by hand. */
import { describe, expect, it } from "vitest";

import { chartData, type ChartData } from "../src/render/chart.js";
import { ColorSlots } from "../src/render/colors.js";
import type { DataRow } from "../src/render/format.js";
import { translator } from "../src/render/i18n.js";
import type { ChartBlock } from "../src/types.js";

const t = translator("en");
const run = (block: Partial<ChartBlock>, rows: readonly DataRow[], all?: readonly DataRow[]): ChartData => chartData({ id: "c", type: "chart", source: "s", x: "x", ...block }, rows, "en", t, all);
const labels = (data: ChartData): string[] => data.categories.map((c) => c.label);
const values = (data: ChartData): (readonly (number | null)[])[] => data.sets.map((s) => s.values);
const sum = { y: "y", aggregate: "sum" } as const;

describe("chartData", () => {
  it("counts, sums and averages; empty cells are not zeros", () => {
    const rows = [{ x: "a", y: 1 }, { x: "a", y: null }, { x: "a", y: "3.5" }, { x: "b", y: null }, { x: "c", y: -4 }];
    expect([labels(run({}, rows)), values(run({}, rows))]).toEqual([["a", "b", "c"], [[3, 1, 1]]]);
    expect([labels(run(sum, rows)), values(run(sum, rows))]).toEqual([["a", "c", "b"], [[4.5, -4, null]]]);
    expect(values(run({ y: "y", aggregate: "avg" }, rows))).toEqual([[2.25, -4, null]]);
  });

  it("reports cells that are no number instead of dropping them in silence", () => {
    const data = run(sum, [{ x: "a", y: "1.234,50" }, { x: "a", y: 2 }, { x: "a", y: " " }, { x: "a", y: Number.NaN }]);
    expect([values(data), data.unreadable]).toEqual([[[2]], 2]);
  });

  it("does not show the noise of binary fractions", () => {
    expect(values(run(sum, [{ x: "a", y: 0.1 }, { x: "a", y: 0.2 }, { x: "b", y: 1.005 }, { x: "b", y: 1e-9 }]))).toEqual([[1.005000001, 0.3]]);
  });

  it("small rates are values of their own, not 0", () => {
    const data = run({ y: "y", aggregate: "avg", chart: "pie" }, [{ x: "a", y: 0.001 }, { x: "b", y: 0.004 }]);
    expect([labels(data), values(data)]).toEqual([["b", "a"], [[0.004, 0.001]]]);
  });

  it("round charts name six slices at most, each with a colour of its own, and add up the rest", () => {
    const rows = Array.from({ length: 30 }, (_, i) => ({ x: `k${String(i)}`, y: 100 - i }));
    for (const part of [{ limit: 20 }, {}, { aggregate: "avg" as const }]) {
      const data = run({ ...sum, chart: "donut", ...part }, rows);
      expect(data.categories.map((c) => c.label)).toEqual(["k0", "k1", "k2", "k3", "k4", "k5", "Other"]);
      expect(new Set(data.categories.map((c) => c.slot)).size).toBe(7);
      expect(data.categories[6]?.slot).toBeUndefined();
    }
    expect(run({ ...sum, chart: "pie", limit: 3 }, rows).categories).toHaveLength(3);
    // Dates beyond the colours are not dropped either.
    const days = run({ ...sum, chart: "pie" }, Array.from({ length: 9 }, (_, i) => ({ x: `2026-05-0${String(i + 1)}`, y: 1 })));
    expect([days.categories.length, values(days)[0]?.[6]]).toEqual([7, 3]);
  });

  it("a value has the same colour in every chart of the app", () => {
    const colors = new ColorSlots();
    const chart = (block: Partial<ChartBlock>, rows: DataRow[]): ChartData => chartData({ id: "c", type: "chart", source: "s", x: "x", ...block }, rows, "en", t, rows, colors);
    const split = chart({ series: "status" }, [{ x: "a", status: "open" }, { x: "a", status: "overdue" }, { x: "a", status: "paid" }]);
    // The ring sorts by size and reads another source, in which one value is missing.
    const ring = chart({ x: "status", chart: "donut" }, [{ status: "paid" }, { status: "paid" }, { status: "overdue" }]);
    const slots = (names: readonly { label: string; slot?: number | undefined }[]): Record<string, number | undefined> => Object.fromEntries(names.map((n) => [n.label, n.slot]));
    expect(slots(split.sets)).toMatchObject(slots(ring.categories));
  });

  it("sums the smaller categories up as other, nothing gets lost", () => {
    const rows = Array.from({ length: 20 }, (_, i) => ({ x: `k${String(i + 1)}`, y: i + 1 }));
    const twelve = run(sum, rows);
    // 20 … 10 on their own, 9 + … + 1 = 45 as other.
    expect([twelve.categories.length, twelve.categories[11]?.label, values(twelve)[0]?.[11]]).toEqual([12, "Other", 45]);
    expect(twelve.categories[11]?.choice).toBeUndefined();
    expect(values(run({ ...sum, limit: 3 }, rows))).toEqual([[20, 19, 171]]);
    // Averages: the mean of all rows behind "other", not a sum of averages: (1 + … + 18) / 18.
    expect(values(run({ y: "y", aggregate: "avg", limit: 3 }, rows))).toEqual([[20, 19, 9.5]]);
    expect(run({ y: "y", aggregate: "avg" }, rows).categories).toHaveLength(20);
  });

  it("a category that is really called Other stays apart", () => {
    const rows = [{ x: "Other", y: 9 }, { x: "a", y: 8 }, { x: "b", y: 2 }, { x: "c", y: 1 }];
    const data = run({ ...sum, limit: 3 }, rows);
    expect([labels(data), values(data)]).toEqual([["Other", "a", "Other"], [[9, 8, 3]]]);
    expect(data.categories.map((c) => c.choice !== undefined)).toEqual([true, true, false]);
  });

  it("splits into data sets, with a value at every category", () => {
    const rows = [{ x: "a", s: "new", y: 1 }, { x: "b", s: "old", y: 5 }, { x: "a", s: "new", y: 2 }, { x: "b", s: null, y: 1 }];
    const data = run({ ...sum, series: "s", chart: "stacked_bar" }, rows);
    expect(labels(data)).toEqual(["b", "a"]);
    expect(data.sets).toEqual([
      { label: "new", slot: 0, values: [0, 3] },
      { label: "old", slot: 1, values: [5, 0] },
      { label: "(empty)", slot: 2, values: [1, 0] },
    ]);
    expect(run({ y: "y", aggregate: "avg", series: "s" }, rows).sets[0]?.values).toEqual([null, 1.5]);
  });

  it("at most six data sets, the smaller ones together as other", () => {
    const rows = Array.from({ length: 8 }, (_, i) => ({ x: "a", s: `s${String(i + 1)}`, y: i + 1 }));
    const data = run({ ...sum, series: "s" }, rows);
    expect(data.sets.map((s) => [s.label, s.slot, s.values[0]])).toEqual([["s4", 0, 4], ["s5", 1, 5], ["s6", 2, 6], ["s7", 3, 7], ["s8", 4, 8], ["Other", undefined, 6]]);
  });

  it("a data set keeps its colour when others are filtered out", () => {
    const all = ["a", "b", "c"].map((s) => ({ x: "k", s }));
    expect(run({ series: "s" }, all.slice(2), all).sets).toEqual([{ label: "c", slot: 2, values: [1] }]);
  });

  it("groups dates by period, shows the gaps and names what does not fit", () => {
    const rows = [{ x: "2026-01-31", y: 1 }, { x: "2026-02-01", y: 2 }, { x: "2026-04-30", y: 4 }, { x: null, y: 100 }, { x: "later", y: 100 }];
    const months = run({ ...sum, dateGroup: "month" }, rows);
    expect([labels(months), values(months), months.undated]).toEqual([["Jan 2026", "Feb 2026", "Mar 2026", "Apr 2026"], [[1, 2, 0, 4]], 2]);
    expect(months.categories[1]?.choice).toEqual({ kind: "range", from: "2026-02-01", to: "2026-02-28" });
    expect(values(run({ y: "y", aggregate: "avg", dateGroup: "month" }, rows))).toEqual([[1, 2, null, 4]]);
    expect(values(run({ ...sum, dateGroup: "quarter" }, rows))).toEqual([[3, 4]]);
    // 31 January 2026 is a Saturday, 1 February the Sunday of the same week.
    const weeks = run({ ...sum, dateGroup: "week", limit: 50 }, rows);
    expect([labels(weeks)[0], values(weeks)[0]?.[0], weeks.categories.length]).toEqual(["Week 5, 2026", 3, 14]);
    expect(run({ dateGroup: "week" }, [{ x: "2026-01" }]).undated).toBe(1);
  });

  it("goes on with 0 up to today, unless nothing would be left to see", () => {
    const rows = [{ x: "2026-09-10", y: 1 }, { x: "2026-10-10", y: 2 }];
    const at = (block: Partial<ChartBlock>, until: Date): ChartData => chartData({ id: "c", type: "chart", source: "s", x: "x", dateGroup: "month", ...block }, rows, "en", t, rows, undefined, undefined, until);
    const december = new Date(2026, 11, 24);
    expect(values(at(sum, december))).toEqual([[1, 2, 0, 0]]);
    expect(values(at({}, december))).toEqual([[1, 1, 0, 0]]);
    expect(values(at({ y: "y", aggregate: "avg" }, december))).toEqual([[1, 2]]);
    expect(values(at(sum, new Date(2029, 0, 1)))).toEqual([[1, 2]]);
  });

  it("keeps the latest periods and says how many there are", () => {
    const rows = [{ x: "2024-01-01", y: 1 }, { x: "2026-03-01", y: 2 }];
    const data = run({ ...sum, dateGroup: "month", limit: 3 }, rows);
    expect([labels(data), values(data), data.total]).toEqual([["Jan 2026", "Feb 2026", "Mar 2026"], [[0, 0, 2]], 27]);
    const lines = run({ ...sum, chart: "line", limit: 3 }, [5, 1, 4, 2].map((x) => ({ x, y: x })));
    expect([labels(lines), lines.total]).toEqual([["2", "4", "5"], 4]);
  });

  it("choices: values as they are, days and months as ranges, structured values not at all", () => {
    const choices = (x: DataRow["x"]): unknown => run({}, [{ x }]).categories[0]?.choice;
    expect(choices("North")).toEqual({ kind: "one", value: "North" });
    expect(choices(false)).toEqual({ kind: "one", value: false });
    expect(choices("2026-05-20")).toEqual({ kind: "range", from: "2026-05-20", to: "2026-05-20" });
    expect(choices("2024-02")).toEqual({ kind: "range", from: "2024-02-01", to: "2024-02-29" });
    expect(choices(null)).toBeUndefined();
    expect(choices({ a: 1 })).toBeUndefined();
  });

  it("no rows, no values", () => {
    expect(run({}, [])).toEqual({ categories: [], sets: [], undated: 0, unreadable: 0, total: 0, blocked: false });
    expect(run({ dateGroup: "day" }, []).categories).toEqual([]);
  });
});
