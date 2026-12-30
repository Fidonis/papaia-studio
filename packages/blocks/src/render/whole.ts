/**
 * Figures over a whole table (ADR-0096). The blocks load the newest entries of
 * a table; when there are more, the platform counts and adds up all of them.
 * This module says what a choice in a filter means for such a question, and
 * makes figures from the answer by the rules used for loaded rows. What it
 * cannot express exactly gives `undefined`: the block then stays with the
 * loaded entries and says so.
 */
import type { Condition, Scalar, StoreAggregateQuery, StoreAggregateResult, StoreFigures, StorePeriod, Where } from "@papaia-studio/sdk";

import type { Column, ColumnType, DataScalar, KpiAggregate, Table } from "../types.js";
import type { FilterValue, FilterValues } from "./env.js";
import { namedRange } from "./filter.js";
import { tidy, toNumber } from "./format.js";
import type { LoadedRows } from "./hub.js";
import { cellDate, isoDay, shiftPeriod } from "./periods.js";

/** Most groups the platform gives in one answer. */
export const MAX_GROUPS = 1000;
/** Most questions in one request. */
export const MAX_QUESTIONS = 8;
const MAX_VALUES = 1000;
const MAX_CONDITIONS = 32;

/** The choices of a screen as a condition on the entries of one table. */
export interface Choice {
  readonly where: Where;
  /** Chosen fields the table does not have. */
  readonly ignored: readonly string[];
}

/** Questions of one block by a name of its own; one request carries them all. */
export type Questions = Readonly<Record<string, StoreAggregateQuery>>;

/** What the platform said about a whole table, for one choice. */
export interface Whole {
  readonly where: Where;
  /** The moment "now" means in the questions; labels and periods have to agree with it. */
  readonly now: Date;
  readonly results: Readonly<Record<string, StoreAggregateResult | undefined>>;
  /** The newest entries that meet the choice, for blocks that list entries. */
  readonly rows?: LoadedRows | undefined;
}

const TEXTS: ReadonlySet<ColumnType> = new Set(["text", "longtext", "choice"]);
const NUMBERS: ReadonlySet<ColumnType> = new Set(["integer", "decimal"]);
const DAY = /^\d{4}-\d{2}-\d{2}$/u;
const PLAIN_NUMBER = /^-?\d+(?:\.\d+)?$/u;

export function columnOf(table: Table, field: string | undefined): Column | undefined {
  return field === undefined ? undefined : table.columns.find((c) => c.name === field);
}

export function isNumberColumn(column: Column | undefined): column is Column {
  return column !== undefined && NUMBERS.has(column.type);
}

export function isDateColumn(column: Column | undefined): column is Column {
  return column !== undefined && (column.type === "date" || column.type === "datetime");
}

/** Whether the platform can group by a column. */
export function isGroupable(column: Column | undefined): column is Column {
  return column !== undefined && column.type !== "photo" && column.type !== "file";
}

/** A chosen value as the column stores it; `undefined` when only the browser can compare the two. */
function stored(value: DataScalar, type: ColumnType): string | number | boolean | undefined {
  if (TEXTS.has(type)) return typeof value === "string" ? value : undefined;
  switch (type) {
    case "integer":
    case "decimal": {
      if (typeof value === "number") return value;
      if (typeof value !== "string" || !PLAIN_NUMBER.test(value.trim())) return undefined;
      // Decimals arrive as text; with more digits than a number holds they go back as text.
      const digits = value.replace(/\D/gu, "").length;
      return digits <= 15 ? Number(value) : type === "decimal" ? value.trim() : undefined;
    }
    case "boolean":
      return typeof value === "boolean" ? value : value === "true" ? true : value === "false" ? false : undefined;
    case "date":
      return typeof value === "string" && startOfDay(value) !== undefined ? value : undefined;
    case "datetime":
      // Only a moment with a zone means the same here and there.
      return typeof value === "string" && /(?:Z|[+-]\d{2}:?\d{2})$/u.test(value) && cellDate(value) !== undefined ? value : undefined;
    default:
      return undefined;
  }
}

function startOfDay(day: string): Date | undefined {
  return DAY.test(day) ? cellDate(day)?.start : undefined;
}

/** Days from `from` to `to`, both included; `undefined` when one of them is no day. */
function days(range: { readonly from?: string; readonly to?: string }, type: ColumnType): Condition | undefined {
  const from = range.from === undefined ? undefined : startOfDay(range.from);
  const to = range.to === undefined ? undefined : startOfDay(range.to);
  if ((range.from !== undefined && from === undefined) || (range.to !== undefined && to === undefined)) return undefined;
  if (from === undefined && to === undefined) return { is_null: false };
  if (type === "date") {
    if (from === undefined) return { lte: range.to ?? "" };
    return to === undefined ? { gte: range.from ?? "" } : { gte: range.from ?? "", lte: range.to ?? "" };
  }
  // A moment belongs to the day it has here, so the day begins and ends here.
  const start = from?.toISOString() ?? "";
  const end = to === undefined ? "" : shiftPeriod(to, "day", 1).toISOString();
  if (from === undefined) return { lt: end };
  return to === undefined ? { gte: start } : { gte: start, lt: end };
}

/** The condition of one choice; `undefined` when it cannot be expressed. */
function conditionOf(value: FilterValue, type: ColumnType, now: Date): Condition | undefined {
  switch (value.kind) {
    case "one": {
      const wanted = stored(value.value, type);
      return wanted === undefined ? undefined : { eq: wanted };
    }
    case "many": {
      const wanted: Scalar[] = [];
      for (const item of value.values) {
        const one = stored(item, type);
        if (one === undefined) return undefined;
        wanted.push(one);
      }
      return wanted.length > MAX_VALUES ? undefined : { in: wanted };
    }
    case "search":
      return TEXTS.has(type) ? { contains: value.text.trim() } : undefined;
    case "named":
    case "range":
      return type === "date" || type === "datetime" ? days(value.kind === "named" ? namedRange(value.range, now) : value, type) : undefined;
  }
}

/** Whether a choice lets every entry through. */
function isOpen(value: FilterValue): boolean {
  return (value.kind === "many" && value.values.length === 0) || (value.kind === "search" && value.text.trim() === "");
}

/** What the choices of the screen mean for a table; `undefined` when one of them cannot be expressed. */
export function chosen(values: FilterValues, table: Table, now: Date): Choice | undefined {
  const where: Record<string, Condition> = {};
  const ignored: string[] = [];
  for (const [field, value] of Object.entries(values)) {
    const column = columnOf(table, field);
    if (column === undefined) {
      // Every entry carries the platform's own id, but the platform groups and compares it differently.
      if (field === "id") return undefined;
      ignored.push(field);
      continue;
    }
    if (isOpen(value)) continue;
    const condition = conditionOf(value, column.type, now);
    if (condition === undefined) return undefined;
    where[field] = condition;
  }
  return Object.keys(where).length > MAX_CONDITIONS ? undefined : { where, ignored };
}

/** The choices without the one for `field`. */
export function without(values: FilterValues, field: string): FilterValues {
  return Object.fromEntries(Object.entries(values).filter(([name]) => name !== field));
}

/** From one moment to another, both included; of a date column the days they are in. */
export function between(column: Column, from: Date, to: Date): Condition {
  return column.type === "date" ? { gte: isoDay(from), lte: isoDay(to) } : { gte: from.toISOString(), lte: to.toISOString() };
}

/** One question; a table without a choice is asked without a condition. */
export function question(where: Where, column: string | undefined, groupBy: readonly { readonly column: string; readonly period?: StorePeriod | undefined }[] = [], limit = 1): StoreAggregateQuery {
  return {
    ...(Object.keys(where).length === 0 ? {} : { where }),
    ...(column === undefined ? {} : { column }),
    ...(groupBy.length === 0 ? {} : { groupBy: groupBy.map(({ column: name, period }) => ({ column: name, ...(period === undefined ? {} : { period }) })) }),
    limit,
  };
}

/** One figure from the figures of a group, as `aggregate` makes it from rows. */
export function figureOfGroup(figures: StoreFigures, kind: KpiAggregate): number | undefined {
  if (kind === "count") return figures.rows;
  if (figures.n === 0) return undefined;
  switch (kind) {
    case "min":
      return toNumber(figures.min);
    case "max":
      return toNumber(figures.max);
    case "sum":
    case "avg": {
      const sum = toNumber(figures.sum);
      return sum === undefined ? undefined : kind === "sum" ? tidy(sum) : tidy(tidy(sum) / figures.n);
    }
  }
}
