/** Calendar arithmetic, with results worked out by hand, in time zones with and without clock changes. */
import { afterEach, describe, expect, it, vi } from "vitest";

import { compareValuesOf, sparkPath, sparkPoints } from "../src/render/blocks-simple.js";
import { applyFilters } from "../src/render/filter.js";
import type { DataRow } from "../src/render/format.js";
import { translator } from "../src/render/i18n.js";
import { cellDate, fitsPeriod, isoDay, isoWeek, periodCount, periodEnd, periodLabel, periodStart, samePointBefore, shiftPeriod } from "../src/render/periods.js";
import type { Period } from "../src/types.js";

const PERIODS: readonly Period[] = ["day", "week", "month", "quarter", "year"];
const zone = (name: string): void => {
  vi.stubEnv("TZ", name);
};
afterEach(() => {
  vi.unstubAllEnvs();
});
const text = (date: Date): string => `${isoDay(date)} ${String(date.getHours()).padStart(2, "0")}:${String(date.getMinutes()).padStart(2, "0")}`;

describe("dates in cells", () => {
  it("a day never moves, a point in time belongs to the day it has here", () => {
    const late = "2026-05-31T22:30:00Z";
    for (const [name, day] of [["Europe/Berlin", "2026-06-01"], ["America/New_York", "2026-05-31"], ["Pacific/Auckland", "2026-06-01"]] as const) {
      zone(name);
      expect([name, isoDay(cellDate("2026-05-31")?.start ?? new Date(0))]).toEqual([name, "2026-05-31"]);
      expect([name, isoDay(cellDate(late)?.start ?? new Date(0))]).toEqual([name, day]);
    }
  });

  it("knows months, days and points in time, and refuses what is no real date", () => {
    expect([cellDate("2026-05")?.grain, cellDate("2026-05-01")?.grain, cellDate("2026-05-01 08:00")?.grain]).toEqual(["month", "day", "moment"]);
    for (const wrong of ["2026-02-30", "2026-13", "2026-13-01", "2026-05-01Tnoon", "May", "", null, undefined, 20260501, true]) expect(cellDate(wrong)).toBeUndefined();
    expect(isoDay(cellDate("0099-03-01")?.start ?? new Date())).toBe("0099-03-01");
    expect(fitsPeriod("month", "week")).toBe(false);
    expect(fitsPeriod("month", "quarter")).toBe(true);
  });

  it("a range filter counts points in time by the local day", () => {
    zone("Europe/Berlin");
    const rows = [{ at: "2026-05-31T21:59:00Z" }, { at: "2026-05-31T22:00:00Z" }];
    expect(applyFilters(rows, { at: { kind: "range", from: "2026-06-01" } }).rows).toEqual([rows[1]]);
    zone("UTC");
    expect(applyFilters(rows, { at: { kind: "range", from: "2026-06-01" } }).rows).toEqual([]);
  });
});

describe("periods", () => {
  it("start, end and neighbours, over the turn of the year and clock changes", () => {
    zone("Europe/Berlin");
    const day = new Date(2026, 0, 1, 15, 30); // a Thursday
    expect(PERIODS.map((p) => isoDay(periodStart(day, p)))).toEqual(["2026-01-01", "2025-12-29", "2026-01-01", "2026-01-01", "2026-01-01"]);
    expect(PERIODS.map((p) => isoDay(periodEnd(periodStart(day, p), p)))).toEqual(["2026-01-01", "2026-01-04", "2026-01-31", "2026-03-31", "2026-12-31"]);
    expect(PERIODS.map((p) => isoDay(shiftPeriod(periodStart(day, p), p, -1)))).toEqual(["2025-12-31", "2025-12-22", "2025-12-01", "2025-10-01", "2025-01-01"]);
    // 29 March 2026 has 23 hours, 25 October 2026 has 25.
    expect(text(shiftPeriod(new Date(2026, 2, 29), "day", 1))).toBe("2026-03-30 00:00");
    expect(text(shiftPeriod(new Date(2026, 9, 25), "day", 1))).toBe("2026-10-26 00:00");
    expect(periodCount(new Date(2026, 2, 28), new Date(2026, 2, 31), "day")).toBe(4);
    expect(periodCount(new Date(2026, 9, 19), new Date(2026, 10, 2), "week")).toBe(3);
    expect(periodCount(new Date(2025, 10, 1), new Date(2026, 1, 1), "month")).toBe(4);
    expect(periodCount(new Date(2025, 9, 1), new Date(2026, 3, 1), "quarter")).toBe(3);
    expect(periodCount(new Date(2024, 0, 1), new Date(2026, 0, 1), "year")).toBe(3);
  });

  it("ISO weeks belong to the year of their Thursday", () => {
    expect(isoWeek(new Date(2026, 0, 1))).toEqual({ week: 1, year: 2026 });
    expect(isoWeek(new Date(2025, 11, 29))).toEqual({ week: 1, year: 2026 });
    expect(isoWeek(new Date(2026, 11, 31))).toEqual({ week: 53, year: 2026 });
    expect(isoWeek(new Date(2027, 0, 3))).toEqual({ week: 53, year: 2026 });
    expect(isoWeek(new Date(2027, 0, 4))).toEqual({ week: 1, year: 2027 });
  });

  it("names them in both languages", () => {
    const start = new Date(2026, 3, 1);
    expect(PERIODS.map((p) => periodLabel(start, p, "de", translator("de")))).toEqual(["01.04.2026", "KW 14, 2026", "Apr. 2026", "Q2 2026", "2026"]);
    expect(PERIODS.map((p) => periodLabel(start, p, "en", translator("en")))).toEqual(["1 Apr 2026", "Week 14, 2026", "Apr 2026", "Q2 2026", "2026"]);
  });

  it("the same point one period before; a day the month before does not have counts it whole", () => {
    const before = (now: Date): string[] => PERIODS.map((p) => text(samePointBefore(now, p)));
    expect(before(new Date(2026, 4, 20, 14, 30))).toEqual(["2026-05-19 14:30", "2026-05-13 14:30", "2026-04-20 14:30", "2026-02-20 14:30", "2025-05-20 14:30"]);
    expect(before(new Date(2026, 2, 31, 9, 0))).toEqual(["2026-03-30 09:00", "2026-03-24 09:00", "2026-02-28 23:59", "2025-12-31 09:00", "2025-03-31 09:00"]);
    expect(text(samePointBefore(new Date(2024, 1, 29, 9), "year"))).toBe("2023-02-28 23:59");
    expect(text(samePointBefore(new Date(2026, 0, 15, 9), "month"))).toBe("2025-12-15 09:00");
  });
});

describe("comparison", () => {
  const NOW = new Date(2026, 4, 20, 12, 0);
  const rows: DataRow[] = [
    { d: "2026-05-01", v: 10 },
    { d: "2026-05-20", v: 20 },
    { d: "2026-05-21", v: 1000 }, // still to come
    { d: "2026-04-01", v: 5 },
    { d: "2026-04-20", v: "15" },
    { d: "2026-04-21", v: 1000 }, // after the same point
    { d: "2026-03-31", v: 1000 },
    { d: null, v: 1000 },
  ];
  const month = { field: "d", period: "month" } as const;

  it("counts both periods up to the same point", () => {
    expect(compareValuesOf(rows, "sum", "v", month, NOW)).toEqual({ kind: "values", current: 30, previous: 20, wholeMonths: false, wholeDays: false });
    expect(compareValuesOf(rows, "count", undefined, month, NOW)).toEqual({ kind: "values", current: 2, previous: 2, wholeMonths: false, wholeDays: false });
    expect(compareValuesOf(rows, "avg", "v", month, NOW)).toEqual({ kind: "values", current: 15, previous: 10, wholeMonths: false, wholeDays: false });
    expect(compareValuesOf(rows, "max", "v", month, NOW)).toEqual({ kind: "values", current: 20, previous: 15, wholeMonths: false, wholeDays: false });
  });

  it("points in time are compared to the minute, across the clock change", () => {
    zone("Europe/Berlin");
    // 29 March 2026: clocks go from 02:00 to 03:00. Now 12:00 summer time (10:00Z), the day before up to 12:00 (11:00Z).
    const now = new Date("2026-03-29T10:00:00Z");
    const moments = [
      { d: "2026-03-28T10:59:00Z", v: 1 },
      { d: "2026-03-28T11:01:00Z", v: 100 },
      { d: "2026-03-28T22:59:00Z", v: 100 },
      { d: "2026-03-28T23:00:00Z", v: 4 }, // midnight, already today
      { d: "2026-03-29T09:59:00Z", v: 8 },
      { d: "2026-03-29T10:01:00Z", v: 100 },
    ];
    expect(compareValuesOf(moments, "sum", "v", { field: "d", period: "day" }, now)).toEqual({ kind: "values", current: 12, previous: 1, wholeMonths: false, wholeDays: false });
  });

  it("at the end of March the whole of February counts", () => {
    const now = new Date(2026, 2, 31, 8);
    const data = [{ d: "2026-02-28", v: 7 }, { d: "2026-02-01", v: 1 }, { d: "2026-01-31", v: 100 }, { d: "2026-03-31", v: 4 }];
    expect(compareValuesOf(data, "sum", "v", month, now)).toEqual({ kind: "values", current: 4, previous: 8, wholeMonths: false, wholeDays: false });
  });

  it("says why there is no comparison, and never invents a 0 before", () => {
    expect(compareValuesOf([{ d: "2026-05-02", v: 1 }], "sum", "v", month, NOW)).toEqual({ kind: "no_previous" });
    expect(compareValuesOf([{ d: "2026-04-02", v: null }, { d: "2026-05-02", v: 1 }], "sum", "v", month, NOW)).toEqual({ kind: "no_previous" });
    expect(compareValuesOf([{ d: "2026-04-02", v: 3 }], "avg", "v", month, NOW)).toEqual({ kind: "no_current" });
    expect(compareValuesOf([{ d: "2026-04-02", v: 3 }], "sum", "v", month, NOW)).toEqual({ kind: "values", current: 0, previous: 3, wholeMonths: false, wholeDays: false });
    expect(compareValuesOf([{ d: "soon", v: 3 }], "sum", "v", month, NOW)).toEqual({ kind: "no_dates" });
    expect(compareValuesOf([], "count", undefined, month, NOW)).toEqual({ kind: "no_dates" });
  });

  it("data that name only months are compared in whole months, and not in weeks", () => {
    const months = [{ d: "2026-05", v: 6 }, { d: "2026-04", v: 4 }, { d: "2026-02", v: 1 }, { d: "2026-01", v: 2 }, { d: "2026-03", v: 50 }];
    expect(compareValuesOf(months, "sum", "v", month, NOW)).toEqual({ kind: "values", current: 6, previous: 4, wholeMonths: true, wholeDays: false });
    expect(compareValuesOf(months, "sum", "v", { field: "d", period: "quarter" }, NOW)).toEqual({ kind: "values", current: 10, previous: 3, wholeMonths: true, wholeDays: false });
    expect(compareValuesOf(months, "sum", "v", { field: "d", period: "week" }, NOW)).toEqual({ kind: "no_dates" });
  });
});

describe("trend", () => {
  const env = { locale: "en", t: translator("en") } as const;
  const NOW = new Date(2026, 4, 20, 12, 0);

  it("one point per period up to now; without entries a sum is 0 and an average is missing", () => {
    const rows = [{ d: "2026-02-03", v: 4 }, { d: "2026-02-28", v: 6 }, { d: "2026-04-30", v: -2 }, { d: "2026-05-21", v: 99 }];
    const spark = { field: "d", period: "month" } as const;
    expect(sparkPoints(rows, "sum", "v", spark, NOW, env)).toEqual([
      { label: "Feb 2026", value: 10 },
      { label: "Mar 2026", value: 0 },
      { label: "Apr 2026", value: -2 },
      { label: "May 2026", value: 0 },
    ]);
    expect(sparkPoints(rows, "avg", "v", spark, NOW, env).map((p) => p.value)).toEqual([5, undefined, -2, undefined]);
    expect(sparkPoints([], "sum", "v", spark, NOW, env)).toEqual([]);
    const years = Array.from({ length: 20 }, (_, i) => ({ d: `${String(2007 + i)}-01-01`, v: i }));
    const points = sparkPoints(years, "sum", "v", { field: "d", period: "year" }, NOW, env);
    expect([points.length, points[0]?.label, points.at(-1)?.value]).toEqual([12, "2015", 19]);
  });

  it("the line breaks where a value is missing and stays in the middle when nothing changes", () => {
    expect(sparkPath([0, 10])).toEqual({ path: "M5 31L155 5", last: [155, 5] });
    expect(sparkPath([1, undefined, 3])).toEqual({ path: "M5 31M155 5", last: [155, 5] });
    expect(sparkPath([4, 4]).path).toBe("M5 18L155 18");
    expect(sparkPath([])).toEqual({ path: "", last: undefined });
  });
});
