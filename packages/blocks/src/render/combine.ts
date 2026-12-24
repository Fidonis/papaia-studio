/**
 * How the groups of a Data metric may be combined into one figure (ADR-0095).
 *
 * Data answers one row per group with the finished figure of the group. Two
 * sums or two counts add up, and the smallest of two smallest values is the
 * smallest of all. An average or a number of different values cannot be
 * calculated from the figures of the groups; neither can a figure whose
 * calculation is not known here. Such figures are shown one by one or not at
 * all, never added up.
 */
import type { DataMetricColumn, DataMetricResult } from "@papaia-studio/sdk";

import { tidy, toNumber, type DataRow } from "./format.js";

/** `single`: only a group on its own has a figure. */
export type Combining = "sum" | "min" | "max" | "single";

const WAYS: ReadonlyMap<string, Combining> = new Map([
  ["sum", "sum"],
  ["count", "sum"],
  ["min", "min"],
  ["max", "max"],
]);

/** The measure column of a Data answer. */
export function measureColumn(meta: DataMetricResult | undefined): DataMetricColumn | undefined {
  return meta?.columns.find((c) => c.role === "measure");
}

/** How groups with this aggregate are combined; `wanted` is what the block asks for on its own. */
export function combiningOf(aggregate: string | undefined, wanted?: string): Combining {
  const way = aggregate === undefined ? undefined : WAYS.get(aggregate);
  // Counts are added up, so "sum" fits a counting metric. Everything else contradicts the metric.
  if (way === undefined || (wanted !== undefined && wanted !== aggregate && !(aggregate === "count" && wanted === "sum"))) return "single";
  return way;
}

/** The way of the figures in `meta`; `undefined` when they do not come from Data. */
export function combiningFor(meta: DataMetricResult | undefined, wanted: string | undefined): Combining | undefined {
  return meta === undefined ? undefined : combiningOf(measureColumn(meta)?.aggregate, wanted);
}

export interface Figure {
  readonly value: number | undefined;
  /** Several groups would have to become one figure, and they cannot. */
  readonly blocked: boolean;
}

/** One figure from the groups in `rows`. */
export function combine(rows: readonly DataRow[], way: Combining, field: string | undefined): Figure {
  if (field === undefined) return { value: undefined, blocked: false };
  if (way === "single") return rows.length > 1 ? { value: undefined, blocked: true } : { value: toNumber(rows[0]?.[field]), blocked: false };
  const numbers = rows.map((row) => toNumber(row[field])).filter((n): n is number => n !== undefined);
  if (numbers.length === 0) return { value: undefined, blocked: false };
  return { value: way === "sum" ? tidy(numbers.reduce((a, b) => a + b, 0)) : numbers.reduce((a, b) => (way === "min" ? Math.min(a, b) : Math.max(a, b))), blocked: false };
}
