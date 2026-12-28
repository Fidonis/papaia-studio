/**
 * Calendar arithmetic of the dashboard parts: periods, the same point in time
 * one period earlier, and labels. Everything is counted in the time zone of the
 * person looking at the app. A date without a time ("2026-05-20") is a calendar
 * day and never moves; a point in time belongs to the day it has here.
 */
import type { Period } from "../types.js";
import type { Value } from "./format.js";
import { localeTag, type Locale, type Translate } from "./i18n.js";

/** How exact a cell is: a whole month, a day, or a point in time. */
export type Grain = "month" | "day" | "moment";

export interface CellDate {
  readonly grain: Grain;
  /** Local start of the month or day, or the point in time itself. */
  readonly start: Date;
}

/** Local date; unlike the constructor it does not read the years 0 to 99 as 19xx. */
function local(year: number, month: number, day: number, hours = 0, minutes = 0, seconds = 0, ms = 0): Date {
  const date = new Date(2000, 0, 1, hours, minutes, seconds, ms);
  date.setFullYear(year, month, day);
  // Setting the day may have crossed a clock change; set the time again.
  date.setHours(hours, minutes, seconds, ms);
  return date;
}

/** Local calendar day as `YYYY-MM-DD`. */
export function isoDay(date: Date): string {
  const pad = (n: number, length = 2): string => String(n).padStart(length, "0");
  return `${pad(date.getFullYear(), 4)}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
}

/** The date in a cell; `undefined` for anything that is no real date. */
export function cellDate(value: Value): CellDate | undefined {
  if (typeof value !== "string") return undefined;
  const parts = /^(\d{4})-(\d{2})(?:-(\d{2}))?$/u.exec(value);
  if (parts !== null) {
    const month = Number(parts[2]) - 1;
    const day = Number(parts[3] ?? 1);
    const start = local(Number(parts[1]), month, day);
    return start.getMonth() === month && start.getDate() === day ? { grain: parts[3] === undefined ? "month" : "day", start } : undefined;
  }
  if (!/^\d{4}-\d{2}-\d{2}[T ]\d{2}/u.test(value)) return undefined;
  const start = new Date(value.replace(" ", "T"));
  return Number.isNaN(start.getTime()) ? undefined : { grain: "moment", start };
}

/** First moment of the period `date` is in. Weeks start on Monday. */
export function periodStart(date: Date, period: Period): Date {
  const year = date.getFullYear();
  const month = date.getMonth();
  switch (period) {
    case "day":
      return local(year, month, date.getDate());
    case "week":
      return local(year, month, date.getDate() - ((date.getDay() + 6) % 7));
    case "month":
      return local(year, month, 1);
    case "quarter":
      return local(year, month - (month % 3), 1);
    case "year":
      return local(year, 0, 1);
  }
}

const MONTHS: Readonly<Record<"month" | "quarter" | "year", number>> = { month: 1, quarter: 3, year: 12 };

/** Start of the period `n` periods after the one that starts at `start`. */
export function shiftPeriod(start: Date, period: Period, n: number): Date {
  if (period === "day" || period === "week") return local(start.getFullYear(), start.getMonth(), start.getDate() + n * (period === "day" ? 1 : 7));
  return local(start.getFullYear(), start.getMonth() + n * MONTHS[period], 1);
}

/** Last day of the period that starts at `start`. */
export function periodEnd(start: Date, period: Period): Date {
  const next = shiftPeriod(start, period, 1);
  return local(next.getFullYear(), next.getMonth(), next.getDate() - 1);
}

function dayNumber(date: Date): number {
  return Math.round(Date.UTC(date.getFullYear(), date.getMonth(), date.getDate()) / 86_400_000);
}

/** Number of periods from the one starting at `from` to the one starting at `to`, both included. */
export function periodCount(from: Date, to: Date, period: Period): number {
  if (period === "day" || period === "week") return Math.round((dayNumber(to) - dayNumber(from)) / (period === "day" ? 1 : 7)) + 1;
  return Math.round(((to.getFullYear() - from.getFullYear()) * 12 + to.getMonth() - from.getMonth()) / MONTHS[period]) + 1;
}

/** Whether cells of this grain can be counted into periods of this length. */
export function fitsPeriod(grain: Grain, period: Period): boolean {
  return grain !== "month" || (period !== "day" && period !== "week");
}

/**
 * The same point in time one period earlier. 31 March has no counterpart in
 * February: then the whole of February counts.
 */
export function samePointBefore(now: Date, period: Period): Date {
  const [year, month, day] = [now.getFullYear(), now.getMonth(), now.getDate()];
  const at = (y: number, m: number, d: number): Date => local(y, m, d, now.getHours(), now.getMinutes(), now.getSeconds(), now.getMilliseconds());
  if (period === "day" || period === "week") return at(year, month, day - (period === "day" ? 1 : 7));
  const last = local(year, month - MONTHS[period] + 1, 0);
  return day > last.getDate() ? local(last.getFullYear(), last.getMonth(), last.getDate(), 23, 59, 59, 999) : at(last.getFullYear(), last.getMonth(), day);
}

/** ISO week number and the year it belongs to. */
export function isoWeek(date: Date): { week: number; year: number } {
  const thursday = local(date.getFullYear(), date.getMonth(), date.getDate() - ((date.getDay() + 6) % 7) + 3);
  const first = local(thursday.getFullYear(), 0, 1);
  return { week: Math.floor((dayNumber(thursday) - dayNumber(first)) / 7) + 1, year: thursday.getFullYear() };
}

/** "20 May 2026", "Week 21, 2026", "May 2026", "Q2 2026", "2026". */
export function periodLabel(start: Date, period: Period, locale: Locale, t: Translate): string {
  switch (period) {
    case "day":
      return new Intl.DateTimeFormat(localeTag(locale), { dateStyle: "medium" }).format(start);
    case "week":
      return t("period.week_label", { ...isoWeek(start) });
    case "month":
      return new Intl.DateTimeFormat(localeTag(locale), { month: "short", year: "numeric" }).format(start);
    case "quarter":
      return `Q${String(start.getMonth() / 3 + 1)} ${String(start.getFullYear())}`;
    case "year":
      return String(start.getFullYear());
  }
}
