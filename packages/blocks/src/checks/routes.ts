/**
 * Acceptance routes checked in order (ADR-0112): the author lists the routes a
 * material can take, best first, each with its own limits. The first route
 * whose limits all hold is named.
 *
 * The rules of the customer's limits hold here as well (ADR-0103). Units are
 * compared and never converted. A value the copied text does not confirm, or
 * that is missing, decides nothing. A route is ruled out only by a value that
 * is confirmed and above (or below) one of its limits; a route that is neither
 * ruled out nor complete stops the search, because it might have been the one
 * that fits. So a later, worse route is never named while a better one is open,
 * and no route is good by mistake.
 *
 * The result helps a qualified person; it accepts nothing.
 */
import type { AcceptanceRoute, RouteLimit } from "../types.js";
import { toNumber } from "../render/format.js";
import { valueGap, type LimitGap, type LimitValue } from "./limits.js";

/** One limit of a route against the value in its field. */
export interface RouteCheck {
  readonly limit: RouteLimit;
  readonly state: "holds" | "exceeded" | "open";
  /** The compared number, when there is one that counts. */
  readonly value?: number;
  /** Which end of the limit the value is beyond. */
  readonly side?: "max" | "min";
  readonly gap?: LimitGap;
}

export interface RouteVerdict {
  readonly route: AcceptanceRoute;
  /** Place of the route in the list, from 0. */
  readonly index: number;
  /** `out`: a confirmed value is beyond a limit; `open`: not ruled out, and a value is missing or unsure. */
  readonly state: "fits" | "out" | "open";
  readonly checks: readonly RouteCheck[];
}

export interface RouteGap {
  readonly field: string;
  readonly gap: LimitGap;
}

export interface RoutesResult {
  /** The tone of the route found, `bad` when every route is ruled out. */
  readonly state: "good" | "warn" | "bad" | "undecided";
  /** The route found. */
  readonly route?: AcceptanceRoute;
  /** The routes looked at, in order, up to the one that fits or stops the search. */
  readonly verdicts: readonly RouteVerdict[];
  /** Every field a route needs that is missing or not confirmed, once each, in the order of the routes. */
  readonly missing: readonly RouteGap[];
}

function checkLimit(limit: RouteLimit, found: LimitValue | undefined): RouteCheck {
  const gap = valueGap(found, limit.unit, true);
  if (gap !== undefined) return { limit, state: "open", gap };
  const value = toNumber(found?.value);
  if (value === undefined) return { limit, state: "open", gap: "missing" };
  if (limit.max !== undefined && value > limit.max) return { limit, state: "exceeded", value, side: "max" };
  if (limit.min !== undefined && value < limit.min) return { limit, state: "exceeded", value, side: "min" };
  return { limit, state: "holds", value };
}

function verdictOf(route: AcceptanceRoute, index: number, values: Readonly<Record<string, LimitValue>>): RouteVerdict {
  const checks = route.limits.map((limit) => checkLimit(limit, values[limit.field]));
  // A route without limits would take everything: it never fits (the validators refuse it too).
  const state = checks.some((c) => c.state === "exceeded") ? "out" : checks.length === 0 || checks.some((c) => c.state === "open") ? "open" : "fits";
  return { route, index, state, checks };
}

export function judgeRoutes(routes: readonly AcceptanceRoute[], values: Readonly<Record<string, LimitValue>>): RoutesResult {
  const missing: RouteGap[] = [];
  for (const route of routes) {
    for (const limit of route.limits) {
      const gap = valueGap(values[limit.field], limit.unit, true);
      if (gap !== undefined && !missing.some((m) => m.field === limit.field)) missing.push({ field: limit.field, gap });
    }
  }
  const verdicts: RouteVerdict[] = [];
  for (const [index, route] of routes.entries()) {
    const verdict = verdictOf(route, index, values);
    verdicts.push(verdict);
    if (verdict.state === "fits") return { state: route.tone, route, verdicts, missing };
    if (verdict.state === "open") return { state: "undecided", verdicts, missing };
  }
  return { state: routes.length === 0 ? "undecided" : "bad", verdicts, missing };
}
