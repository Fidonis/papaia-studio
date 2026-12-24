/**
 * `store.aggregate` of the mock gateway (ADR-0096).
 *
 * The same meaning as the gateway's SQL, for the rows held in memory: which
 * columns can be grouped or added up, periods in a time zone, the order of the
 * groups and exact decimals as text. `test/fixtures/store-aggregate.json` holds
 * the cases both implementations run.
 */
import { isPlainObject } from "../protocol.js";
import type { Row, Scalar, Where } from "../types.js";
import { isScalar, matchesWhere } from "../where.js";

/** Column types of the manifest (`spec.store.tables[].columns[].type`). */
export const MOCK_COLUMN_TYPES = ["text", "integer", "decimal", "boolean", "date", "datetime", "principal", "json", "attachment"] as const;

/** One of {@link MOCK_COLUMN_TYPES}. */
export type MockColumnType = (typeof MOCK_COLUMN_TYPES)[number];

/** A question the gateway answers with `invalid_params`. */
export class InvalidQuery extends Error {}

interface Figures {
  rows: number;
  n: number;
  sum: string | number | null;
  min: string | number | null;
  max: string | number | null;
}

interface GroupBy {
  readonly column: string;
  readonly period?: string;
}

interface Query {
  readonly where?: Where;
  readonly column?: string;
  readonly group_by?: readonly GroupBy[];
  readonly limit?: number;
}

/** An exact decimal: `digits` divided by ten to the power of `scale`. */
interface Exact {
  readonly digits: bigint;
  readonly scale: number;
}

const DEFAULT_GROUPS = 200;
const NUMBER = /^([+-]?)(\d*)\.?(\d*)(?:e([+-]?\d+))?$/iu;
const DATE = /^\d{4}-\d{2}-\d{2}$/u;
const DATETIME = /^\d{4}-\d{2}-\d{2}T.*(?:Z|[+-]\d{2}:?\d{2})$/u;

function exact(value: unknown): Exact | undefined {
  const parts = typeof value === "number" || typeof value === "string" ? NUMBER.exec(String(value)) : null;
  const [, sign = "", whole = "", fraction = "", exponent = "0"] = parts ?? [];
  if (parts === null || whole + fraction === "") {
    return undefined;
  }
  const digits = BigInt(`${whole}${fraction}`) * (sign === "-" ? -1n : 1n);
  const scale = fraction.length - Number(exponent);
  return scale < 0 ? { digits: digits * 10n ** BigInt(-scale), scale: 0 } : { digits, scale };
}

function atScale(value: Exact, scale: number): bigint {
  return value.digits * 10n ** BigInt(scale - value.scale);
}

function compareExact(a: Exact, b: Exact): number {
  const scale = Math.max(a.scale, b.scale);
  const difference = atScale(a, scale) - atScale(b, scale);
  return difference < 0n ? -1 : difference > 0n ? 1 : 0;
}

function addExact(a: Exact, b: Exact): Exact {
  const scale = Math.max(a.scale, b.scale);
  return { digits: atScale(a, scale) + atScale(b, scale), scale };
}

function plain(value: Exact, integer: boolean): string | number {
  if (integer) {
    const number = Number(value.digits);
    return Number.isSafeInteger(number) ? number : value.digits.toString();
  }
  const sign = value.digits < 0n ? "-" : "";
  const text = (value.digits < 0n ? -value.digits : value.digits).toString().padStart(value.scale + 1, "0");
  return value.scale === 0 ? `${sign}${text}` : `${sign}${text.slice(0, -value.scale)}.${text.slice(-value.scale)}`;
}

/** One text per number, so that 1.5 and 1.50 fall into the same group. */
function sameNumber(value: Scalar): Scalar {
  let number = exact(value);
  while (number !== undefined && number.scale > 0 && number.digits % 10n === 0n) {
    number = { digits: number.digits / 10n, scale: number.scale - 1 };
  }
  return number === undefined ? value : plain(number, false);
}

/** Type of a column judged by its values; `undefined` when every value is empty. */
function guess(values: readonly unknown[]): MockColumnType | undefined {
  const filled = values.filter((v) => v !== null && v !== undefined);
  const all = (check: (v: unknown) => boolean): boolean => filled.every(check);
  if (filled.length === 0) return undefined;
  if (!all(isScalar)) return "json";
  if (all((v) => typeof v === "boolean")) return "boolean";
  if (all((v) => Number.isInteger(v))) return "integer";
  if (all((v) => exact(v) !== undefined)) return "decimal";
  if (all((v) => typeof v === "string" && DATE.test(v))) return "date";
  if (all((v) => typeof v === "string" && DATETIME.test(v))) return "datetime";
  return "text";
}

function columnType(
  rows: readonly Row[],
  name: string,
  declared: Readonly<Record<string, MockColumnType>> | undefined,
): MockColumnType | undefined {
  if (declared !== undefined) {
    const type = Object.hasOwn(declared, name) ? declared[name] : undefined;
    if (type === undefined) throw new InvalidQuery("unknown column");
    return type;
  }
  if (rows.length > 0 && !rows.some((row) => Object.hasOwn(row, name))) {
    throw new InvalidQuery("unknown column");
  }
  return guess(rows.map((row) => row[name]));
}

function zoneFormat(timeZone: string): Intl.DateTimeFormat {
  if (!/^[A-Za-z]/u.test(timeZone)) throw new InvalidQuery("unknown time zone");
  try {
    return new Intl.DateTimeFormat("en-US", { timeZone, year: "numeric", month: "numeric", day: "numeric" });
  } catch {
    throw new InvalidQuery("unknown time zone");
  }
}

/** First day of the period a date or a moment belongs to, `YYYY-MM-DD`. */
function periodStart(value: string, period: string, zone: Intl.DateTimeFormat): string {
  let year: number;
  let month: number;
  let day: number;
  if (DATE.test(value)) {
    [year = 0, month = 1, day = 1] = value.split("-").map(Number);
  } else {
    const parts = new Map(zone.formatToParts(new Date(value)).map((part) => [part.type, Number(part.value)]));
    [year, month, day] = [parts.get("year") ?? 0, parts.get("month") ?? 1, parts.get("day") ?? 1];
  }
  if (period === "week") {
    const weekday = (new Date(Date.UTC(year, month - 1, day)).getUTCDay() + 6) % 7;
    return new Date(Date.UTC(year, month - 1, day - weekday)).toISOString().slice(0, 10);
  }
  const first = period === "year" ? 1 : period === "quarter" ? month - ((month - 1) % 3) : month;
  return new Date(Date.UTC(year, first - 1, period === "day" ? day : 1)).toISOString().slice(0, 10);
}

function figuresOf(rows: readonly Row[], column: string | undefined, integer: boolean): Figures {
  const numbers = column === undefined ? [] : rows.map((row) => exact(row[column])).filter((v) => v !== undefined);
  const [first, ...rest] = numbers;
  if (first === undefined) {
    return { rows: rows.length, n: 0, sum: null, min: null, max: null };
  }
  return {
    rows: rows.length,
    n: numbers.length,
    sum: plain(rest.reduce(addExact, first), integer),
    min: plain(rest.reduce((a, b) => (compareExact(b, a) < 0 ? b : a), first), integer),
    max: plain(rest.reduce((a, b) => (compareExact(b, a) > 0 ? b : a), first), integer),
  };
}

/** Ascending order of two keys of one column; empty values come last. */
function compareKeys(a: Scalar, b: Scalar, type: MockColumnType | undefined): number {
  if (a === null || b === null) {
    return a === b ? 0 : a === null ? 1 : -1;
  }
  const [x, y] = type === "decimal" ? [exact(a), exact(b)] : [];
  if (x !== undefined && y !== undefined) {
    return compareExact(x, y);
  }
  return a < b ? -1 : a > b ? 1 : 0;
}

function aggregateOne(
  rows: readonly Row[],
  query: Query,
  zone: Intl.DateTimeFormat,
  declared: Readonly<Record<string, MockColumnType>> | undefined,
): { groups: (Figures & { keys: Scalar[] })[]; truncated: boolean; total: Figures } {
  const { column, group_by: groupBy = [], limit = DEFAULT_GROUPS } = query;
  const number = column === undefined ? undefined : columnType(rows, column, declared);
  if (number !== undefined && number !== "integer" && number !== "decimal") {
    throw new InvalidQuery("figures need an integer or decimal column");
  }
  const types = groupBy.map((g) => {
    const type = columnType(rows, g.column, declared);
    if (type === "json" || type === "attachment") throw new InvalidQuery("this column type cannot be grouped");
    if (g.period !== undefined && type !== undefined && type !== "date" && type !== "datetime") {
      throw new InvalidQuery("a period needs a date or datetime column");
    }
    return type;
  });
  if (declared !== undefined) {
    for (const name of Object.keys(query.where ?? {})) {
      if (name !== "id") columnType(rows, name, declared);
    }
  }

  const matched = rows.filter((row) => matchesWhere(row, query.where ?? {}));
  const integer = number === "integer";
  const total = figuresOf(matched, column, integer);
  if (groupBy.length === 0) {
    return { groups: [], truncated: false, total };
  }
  const members = new Map<string, { keys: Scalar[]; rows: Row[] }>();
  for (const row of matched) {
    const keys = groupBy.map((g, i): Scalar => {
      const value = row[g.column] ?? null;
      if (!isScalar(value) || value === null) return null;
      if (g.period !== undefined) return periodStart(String(value), g.period, zone);
      return types[i] === "decimal" ? String(value) : value;
    });
    const id = JSON.stringify(keys.map((key, i) => (declared !== undefined && types[i] === "decimal" ? sameNumber(key) : key)));
    const group = members.get(id) ?? { keys, rows: [] };
    group.rows.push(row);
    members.set(id, group);
  }
  const groups = [...members.values()].map((g) => ({ keys: g.keys, ...figuresOf(g.rows, column, integer) }));
  const byPeriod = groupBy[0]?.period !== undefined;
  const newest = (a: Scalar, b: Scalar): number => (a === null || b === null ? compareKeys(a, b, undefined) : compareKeys(b, a, undefined));
  groups.sort((a, b) => {
    const first = byPeriod ? newest(a.keys[0] ?? null, b.keys[0] ?? null) : b.rows - a.rows;
    if (first !== 0) return first;
    for (let i = byPeriod ? 1 : 0; i < types.length; i += 1) {
      const tie = compareKeys(a.keys[i] ?? null, b.keys[i] ?? null, groupBy[i]?.period === undefined ? types[i] : undefined);
      if (tie !== 0) return tie;
    }
    return 0;
  });
  return { groups: groups.slice(0, limit), truncated: groups.length > limit, total };
}

/** Answers the (bridge-validated) params of `store.aggregate`; throws {@link InvalidQuery}. */
export function aggregateRows(
  rows: readonly Row[],
  params: Readonly<Record<string, unknown>>,
  declared?: Readonly<Record<string, MockColumnType>>,
): unknown[] {
  const zone = zoneFormat(typeof params["time_zone"] === "string" ? params["time_zone"] : "UTC");
  const queries = Array.isArray(params["queries"]) ? params["queries"].filter(isPlainObject) : [];
  return queries.map((query) => aggregateOne(rows, query as Query, zone, declared));
}
