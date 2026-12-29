/**
 * A traffic light from the customer's own limits (ADR-0103): the author enters
 * rules per field, the first one that matches decides.
 *
 * Nothing is ever good by mistake: a rule that cannot be decided stops the
 * evaluation, because it might have been the one that matches. And a good
 * result needs every rule decided, also those that come after it.
 *
 * A value the copied text does not confirm (`2.350` read as 2.35), or about which
 * it says nothing (a yes/no), decides nothing until a person has confirmed or changed it.
 *
 * Units are compared and never converted. `mg` and `Mg` differ by nine zeros,
 * so upper and lower case count.
 */
import type { LimitRule, LimitTone } from "../types.js";
import type { Value } from "../render/format.js";
import { matches } from "./compare.js";
import { toNumber } from "../render/format.js";

export interface LimitValue {
  /** The confirmed value; `null` when the field is empty or holds no valid value. */
  readonly value: Value;
  /** The unit in the field for it; `undefined` when the app has no such field. */
  readonly unit?: string | undefined;
  /** The value or its unit is not confirmed by the copied text, nor by a person. */
  readonly unsure?: boolean;
}

export type LimitGap = "missing" | "unsure" | "unit_missing" | "unit";

export interface LimitFinding {
  readonly rule: LimitRule;
  readonly gap?: LimitGap;
}

export interface LimitResult {
  readonly state: LimitTone | "undecided";
  /** The rule that decided. */
  readonly decided?: LimitRule;
  /** Rules that could not be decided. */
  readonly open: readonly LimitFinding[];
  /** Other rules that match and are not good: "fine" next to an exceeded limit would only mislead. */
  readonly also: readonly LimitRule[];
}

/** `mg / kg` and `mg/kg` are the same, and so are the two signs for micro. */
export function sameUnit(a: string, b: string): boolean {
  const plain = (unit: string): string => unit.normalize("NFKC").replace(/\s/gu, "");
  return plain(a) === plain(b);
}

/** Why a value cannot be compared with a limit in `unit`, or nothing when it can; acceptance routes ask the same (ADR-0112). */
export function valueGap(found: LimitValue | undefined, unit: string | undefined, number: boolean): LimitGap | undefined {
  if (found?.value === undefined || found.value === null || found.value === "") return "missing";
  if (number && toNumber(found.value) === undefined) return "missing";
  if (found.unsure === true) return "unsure";
  if (unit === undefined) return undefined;
  if (found.unit === undefined || found.unit.trim() === "") return "unit_missing";
  return sameUnit(found.unit, unit) ? undefined : "unit";
}

function gapOf(rule: LimitRule, found: LimitValue | undefined): LimitGap | undefined {
  return valueGap(found, rule.unit, rule.op !== "eq");
}

export function judge(rules: readonly LimitRule[], values: Readonly<Record<string, LimitValue>>): LimitResult {
  const open: LimitFinding[] = [];
  const hits: { readonly rule: LimitRule; readonly blocked: boolean }[] = [];
  for (const rule of rules) {
    const found = values[rule.field];
    const gap = gapOf(rule, found);
    if (gap !== undefined) open.push({ rule, gap });
    else if (matches(found?.value, rule)) hits.push({ rule, blocked: open.length > 0 });
  }
  const [first, ...later] = hits;
  const also = (found: typeof hits): LimitRule[] => found.flatMap((h) => (h.rule.tone === "good" ? [] : [h.rule]));
  if (first === undefined || first.blocked || (first.rule.tone === "good" && open.length > 0)) {
    return { state: "undecided", open, also: also(hits) };
  }
  return { state: first.rule.tone, decided: first.rule, open, also: also(later) };
}
