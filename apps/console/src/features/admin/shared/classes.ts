/**
 * Data-class arithmetic for the administration views.
 *
 * The order is the core order (`papaia_studio_core.classes.DataClass`). Unknown
 * names count as the highest class (spec §5.1): a newer server or gateway
 * cannot make a flow look harmless by naming a class this console does not
 * know.
 */
import { asDataClass, DATA_CLASSES, type DataClass } from "../../../api/types";

/** Position of `value` in the class order (unknown = highest). */
export function classRank(value: string | null | undefined): number {
  return DATA_CLASSES.indexOf(asDataClass(value));
}

/** The highest of `values`, or `null` for an empty list. */
export function maxClass(values: readonly (string | null | undefined)[]): DataClass | null {
  let best: DataClass | null = null;
  for (const value of values) {
    if (value === null || value === undefined) continue;
    const cls = asDataClass(value);
    if (best === null || classRank(cls) > classRank(best)) best = cls;
  }
  return best;
}

/** Classes from `personal` up: personal data or secrets (review tier H or K). */
export function isSensitive(value: string | null | undefined): boolean {
  return classRank(value) >= DATA_CLASSES.indexOf("personal");
}

/** Sinks that move data out of the platform's own storage. */
export const EXTERNAL_SINKS: ReadonlySet<string> = new Set(["llm", "egress", "export"]);

/**
 * A flow that needs an administrator's attention even when policy allows it:
 * sensitive data leaving through an LLM, an export or an egress channel.
 */
export function isRiskyFlow(sink: string, cls: string | null | undefined): boolean {
  return EXTERNAL_SINKS.has(sink) && isSensitive(cls);
}
