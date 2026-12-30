/**
 * Validation and in-memory evaluation of the store filter grammar (`Where`).
 *
 * The bridge uses `isWhere` to reject malformed filters before they reach the
 * gateway; the mock transport uses `matchesWhere` to emulate the gateway's
 * semantics locally. Keeping both next to each other prevents the mock and the
 * validator from drifting apart.
 */
import { isPlainObject } from "./protocol.js";
import type { Condition, Row, Scalar, Where } from "./types.js";

/** Identifier pattern for tables, columns, connectors, tools, views and models. */
export const IDENTIFIER = /^[A-Za-z0-9_][A-Za-z0-9_.:-]{0,127}$/;

/** Maximum number of column conditions in one filter. */
export const MAX_WHERE_KEYS = 32;
/** Maximum number of values in an `in` condition. */
export const MAX_IN_VALUES = 1000;

const OPERATORS = new Set(["eq", "ne", "lt", "lte", "gt", "gte", "in", "is_null", "contains"]);

/** True for JSON scalars; non-finite numbers are not valid JSON. */
export function isScalar(value: unknown): value is Scalar {
  return (
    value === null ||
    typeof value === "string" ||
    typeof value === "boolean" ||
    (typeof value === "number" && Number.isFinite(value))
  );
}

function isOrderable(value: unknown): value is string | number {
  return typeof value === "string" || (typeof value === "number" && Number.isFinite(value));
}

/** One lower and one upper bound, for example `{ gte: 10, lt: 20 }`. */
function isRange(value: Readonly<Record<string, unknown>>, keys: readonly string[]): boolean {
  return (
    keys.length === 2 &&
    keys.filter((k) => k === "gt" || k === "gte").length === 1 &&
    keys.filter((k) => k === "lt" || k === "lte").length === 1 &&
    keys.every((k) => isOrderable(value[k]))
  );
}

/** Validates one column condition. */
export function isCondition(value: unknown): value is Condition {
  if (isScalar(value)) {
    return true;
  }
  if (!isPlainObject(value)) {
    return false;
  }
  const keys = Object.keys(value);
  if (keys.length !== 1) {
    return isRange(value, keys);
  }
  const op = keys[0] ?? "";
  if (!OPERATORS.has(op)) {
    return false;
  }
  const operand = value[op];
  switch (op) {
    case "eq":
    case "ne":
      return isScalar(operand);
    case "in":
      return Array.isArray(operand) && operand.length <= MAX_IN_VALUES && operand.every(isScalar);
    case "is_null":
      return typeof operand === "boolean";
    case "contains":
      return typeof operand === "string";
    default:
      return isOrderable(operand);
  }
}

/** Validates a filter. With `nonEmpty`, at least one condition is required. */
export function isWhere(value: unknown, nonEmpty = false): value is Where {
  if (!isPlainObject(value)) {
    return false;
  }
  const entries = Object.entries(value);
  if (entries.length > MAX_WHERE_KEYS || (nonEmpty && entries.length === 0)) {
    return false;
  }
  return entries.every(([column, condition]) => IDENTIFIER.test(column) && isCondition(condition));
}

function compare(a: unknown, b: string | number): number | undefined {
  if (typeof a === "number" && typeof b === "number") {
    return a - b;
  }
  if (typeof a === "string" && typeof b === "string") {
    return a < b ? -1 : a > b ? 1 : 0;
  }
  return undefined;
}

function matchesCondition(cell: unknown, condition: Condition): boolean {
  if (isScalar(condition)) {
    return cell === condition;
  }
  // One operator, or the two bounds of a range.
  return Object.entries(condition).every(([op, operand]) => matchesOperator(cell, op, operand));
}

function matchesOperator(cell: unknown, op: string, operand: unknown): boolean {
  switch (op) {
    case "eq":
      return cell === operand;
    case "ne":
      return cell !== operand;
    case "in":
      return (operand as readonly Scalar[]).includes(cell as Scalar);
    case "is_null":
      return (cell === null || cell === undefined) === operand;
    case "contains":
      return typeof cell === "string" && cell.toLowerCase().includes((operand as string).toLowerCase());
    default: {
      const c = compare(cell, operand as string | number);
      if (c === undefined) {
        return false;
      }
      return op === "lt" ? c < 0 : op === "lte" ? c <= 0 : op === "gt" ? c > 0 : c >= 0;
    }
  }
}

/** Evaluates a (validated) filter against a row; all conditions must hold. */
export function matchesWhere(row: Row, where: Where): boolean {
  return Object.entries(where).every(([column, condition]) => matchesCondition(row[column], condition));
}
