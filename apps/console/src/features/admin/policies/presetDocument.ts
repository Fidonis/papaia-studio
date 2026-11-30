/**
 * Pure helpers of the preset editor (C6).
 *
 * Why the editor holds the preset as a plain JSON object and its YAML text
 * side by side: the form edits the object and writes the YAML from it with
 * the console's YAML writer, while edits in the YAML tab are sent to the
 * server as they are. The server's `presets:validate` answer carries the
 * parsed document, so the form follows YAML edits without a second YAML
 * parser in the browser, and the text that is validated, previewed and
 * proposed is always exactly what the person sees.
 */
import type { PolicyDiff, PresetFieldMeta, PresetValidation } from "../../../api/contract02";
import { DATA_CLASSES } from "../../../api/types";
import { toYaml } from "../shared/yaml";

/** A preset document as JSON. */
export type PresetDoc = Readonly<Record<string, unknown>>;

/** A JSON scalar shown as one input inside a map or object field. */
export type Scalar = string | number | boolean | null;

/** YAML text of a preset document. */
export function presetYaml(doc: PresetDoc): string {
  return toYaml(doc);
}

/** `doc` with `name` set to `value`; `undefined` removes the field (the preset default applies). */
export function withField(doc: PresetDoc, name: string, value: unknown): PresetDoc {
  if (value === undefined) {
    return Object.fromEntries(Object.entries(doc).filter(([key]) => key !== name));
  }
  return { ...doc, [name]: value };
}

/** `doc` with `name.key` set to `value` (only for object values). */
export function withNested(doc: PresetDoc, name: string, key: string, value: Scalar): PresetDoc {
  const current = doc[name];
  const base = isRecord(current) ? current : {};
  return withField(doc, name, { ...base, [key]: value });
}

export function isRecord(value: unknown): value is Readonly<Record<string, unknown>> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

export function isScalar(value: unknown): value is Scalar {
  return value === null || typeof value === "string" || typeof value === "number" || typeof value === "boolean";
}

/**
 * The value of a number input: a number, `undefined` for an empty input, or
 * the raw text when it is not a number (the server then reports it, so the
 * person sees the problem instead of a silently dropped value).
 */
export function numberFromInput(text: string): number | string | undefined {
  const trimmed = text.trim();
  if (trimmed === "") return undefined;
  const value = Number(trimmed);
  return Number.isFinite(value) ? value : trimmed;
}

/**
 * Validation problems by top-level field. Problems without a field (the
 * document as a whole) are listed under `""`.
 */
export function problemsByField(validation: PresetValidation | null): ReadonlyMap<string, readonly PresetValidation["errors"][number][]> {
  const out = new Map<string, PresetValidation["errors"][number][]>();
  for (const error of validation?.errors ?? []) {
    const top = error.field === "<root>" ? "" : (error.field.split(".")[0] ?? "");
    out.set(top, [...(out.get(top) ?? []), error]);
  }
  return out;
}

/** Number of changes that lower protection. */
export function weakeningCount(diff: PolicyDiff): number {
  return diff.changes.filter((c) => c.weakens).length;
}

/** Short text of a changed value for the diff table. */
export function displayValue(value: unknown, notSet: string): string {
  if (value === null || value === undefined) return notSet;
  if (typeof value === "string") return value;
  return JSON.stringify(value);
}

/** Whether the allowed values of a field are data classes (labels come from `dataClass.*`). */
export function isClassList(meta: Pick<PresetFieldMeta, "type" | "allowed">): boolean {
  return meta.type === "class" || (meta.allowed.length > 0 && meta.allowed.every((v) => (DATA_CLASSES as readonly string[]).includes(v)));
}

/** Whether a class option lies above the field's floor (cannot be chosen). */
export function aboveCeiling(meta: Pick<PresetFieldMeta, "allowed" | "ceiling">, value: string): boolean {
  if (meta.ceiling === null || meta.ceiling === undefined) return false;
  const limit = meta.allowed.indexOf(meta.ceiling);
  const index = meta.allowed.indexOf(value);
  return limit >= 0 && index > limit;
}
