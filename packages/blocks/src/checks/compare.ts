/** The comparison of a rule with a value: the same for states and for limits. */
import { toNumber, type Value } from "../render/format.js";
import type { StatusRule } from "../types.js";

export function matches(cell: Value, rule: Pick<StatusRule, "op" | "value">): boolean {
  if (rule.op === "eq" && typeof rule.value !== "number") {
    return (typeof cell === "string" || typeof cell === "number" || typeof cell === "boolean") && String(cell) === String(rule.value);
  }
  const value = toNumber(cell);
  const bound = typeof rule.value === "number" ? rule.value : undefined;
  if (value === undefined || bound === undefined) return false;
  switch (rule.op) {
    case "eq":
      return value === bound;
    case "gte":
      return value >= bound;
    case "lte":
      return value <= bound;
    case "gt":
      return value > bound;
    case "lt":
      return value < bound;
  }
}
