/**
 * Client-side checks of the manifest against its JSON Schema, for instant
 * feedback in the settings form.
 *
 * The schema is the one the core library generates from its models
 * (`packages/core/.../schema/manifest.v1.json`), imported as is, so enum
 * values, patterns and limits cannot drift from the server. Only the subset
 * of JSON Schema that generator emits is interpreted (`$ref`, `type`,
 * `enum`, `const`, `pattern`, lengths, bounds, `items`, `properties`,
 * `required`, `additionalProperties`, `patternProperties`, `anyOf`, and
 * `oneOf` with a discriminator). A few cheap cross-field rules of the models
 * that a schema cannot express follow at the end.
 *
 * This is a convenience, not a gate: the check pipeline on the server stays
 * authoritative and its findings are shown next to the fields as well.
 */
import schemaJson from "../../../../../../packages/core/src/papaia_studio_core/schema/manifest.v1.json";

import type { Path } from "./yamlDoc";

type Node = Readonly<Record<string, unknown>>;

const SCHEMA = schemaJson as unknown as Node;
const DEFS = SCHEMA["$defs"] as Readonly<Record<string, Node>>;

/** A problem found on the client. `code` selects the message; `params` fill it. */
export interface SchemaIssue {
  readonly path: Path;
  readonly code:
    | "required"
    | "type"
    | "enum"
    | "pattern"
    | "minLength"
    | "maxLength"
    | "minimum"
    | "maximum"
    | "minItems"
    | "maxItems"
    | "unknownKey"
    | "invalid"
    | "duplicate"
    | "undeclaredTable"
    | "offlineNeedsStore"
    | "usersOnlyTestgroup"
    | "constraintEmpty"
    | "constraintInAndEq"
    | "bindingExactlyOne"
    | "maxBytesOnlyAttachment";
  readonly params?: Readonly<Record<string, string | number>>;
}

/** Values of an enum definition of the schema (`Reach`, `DataClass`, ...), in schema order. */
export function schemaEnum(name: string): readonly string[] {
  const def = DEFS[name];
  const values = def?.["enum"];
  if (!Array.isArray(values)) throw new Error(`no enum ${name} in the manifest schema`);
  return values as string[];
}

/** A property schema below a definition, e.g. `limits("Metadata", "name")` → `{maxLength: 120, ...}`. */
export function propertySchema(def: string, property: string): Node {
  const props = DEFS[def]?.["properties"] as Readonly<Record<string, Node>> | undefined;
  const node = props?.[property];
  if (node === undefined) throw new Error(`no property ${def}.${property} in the manifest schema`);
  return resolve(node);
}

/** The regular expression of a string property (also inside `anyOf` with null). */
export function propertyPattern(def: string, property: string): RegExp | undefined {
  const node = propertySchema(def, property);
  const direct = node["pattern"];
  if (typeof direct === "string") return new RegExp(direct, "u");
  for (const option of (node["anyOf"] as readonly Node[] | undefined) ?? []) {
    const resolved = resolve(option);
    if (typeof resolved["pattern"] === "string") return new RegExp(resolved["pattern"], "u");
  }
  return undefined;
}

function resolve(node: Node): Node {
  const ref = node["$ref"];
  if (typeof ref !== "string") return node;
  const name = ref.replace("#/$defs/", "");
  const target = DEFS[name];
  if (target === undefined) throw new Error(`unresolved ${ref}`);
  return resolve(target);
}

function typeOf(value: unknown): string {
  if (value === null) return "null";
  if (Array.isArray(value)) return "array";
  if (typeof value === "number") return Number.isInteger(value) ? "integer" : "number";
  return typeof value;
}

function typeMatches(expected: unknown, actual: string): boolean {
  if (typeof expected !== "string") return true;
  if (expected === actual) return true;
  return expected === "number" && actual === "integer";
}

const patterns = new Map<string, RegExp>();
function regex(source: string): RegExp {
  let compiled = patterns.get(source);
  if (compiled === undefined) {
    compiled = new RegExp(source, "u");
    patterns.set(source, compiled);
  }
  return compiled;
}

function validate(raw: Node, value: unknown, path: Path, out: SchemaIssue[]): void {
  const node = resolve(raw);
  const anyOf = node["anyOf"] as readonly Node[] | undefined;
  if (anyOf !== undefined) {
    const attempts = anyOf.map((option) => {
      const issues: SchemaIssue[] = [];
      validate(option, value, path, issues);
      return issues;
    });
    if (attempts.some((issues) => issues.length === 0)) return;
    // Report the branch that is not just "null": its messages are the useful ones.
    const best = attempts.find((_, i) => resolve(anyOf[i] ?? {})["type"] !== "null") ?? attempts[0] ?? [];
    out.push(...best);
    return;
  }
  const oneOf = node["oneOf"] as readonly Node[] | undefined;
  const discriminator = node["discriminator"] as { propertyName: string; mapping: Record<string, string> } | undefined;
  if (oneOf !== undefined && discriminator !== undefined) {
    const tag = typeOf(value) === "object" ? (value as Record<string, unknown>)[discriminator.propertyName] : undefined;
    const target = typeof tag === "string" ? discriminator.mapping[tag] : undefined;
    if (target === undefined) {
      out.push({ path: [...path, discriminator.propertyName], code: "enum", params: { allowed: Object.keys(discriminator.mapping).join(", ") } });
      return;
    }
    validate({ $ref: target }, value, path, out);
    return;
  }

  const actual = typeOf(value);
  if ("const" in node && value !== node["const"]) {
    out.push({ path, code: "enum", params: { allowed: String(node["const"]) } });
    return;
  }
  if (!typeMatches(node["type"], actual)) {
    out.push({ path, code: "type", params: { expected: String(node["type"]) } });
    return;
  }
  const values = node["enum"];
  if (Array.isArray(values) && !values.includes(value)) {
    out.push({ path, code: "enum", params: { allowed: values.join(", ") } });
    return;
  }
  if (actual === "string") {
    const text = value as string;
    const length = Array.from(text).length;
    if (typeof node["minLength"] === "number" && length < node["minLength"]) out.push({ path, code: length === 0 ? "required" : "minLength", params: { min: node["minLength"] } });
    if (typeof node["maxLength"] === "number" && length > node["maxLength"]) out.push({ path, code: "maxLength", params: { max: node["maxLength"] } });
    if (typeof node["pattern"] === "string" && !regex(node["pattern"]).test(text)) out.push({ path, code: "pattern" });
  }
  if (actual === "integer" || actual === "number") {
    const n = value as number;
    if (typeof node["minimum"] === "number" && n < node["minimum"]) out.push({ path, code: "minimum", params: { min: node["minimum"] } });
    if (typeof node["maximum"] === "number" && n > node["maximum"]) out.push({ path, code: "maximum", params: { max: node["maximum"] } });
  }
  if (actual === "array") {
    const items = value as readonly unknown[];
    if (typeof node["minItems"] === "number" && items.length < node["minItems"]) out.push({ path, code: "minItems", params: { min: node["minItems"] } });
    if (typeof node["maxItems"] === "number" && items.length > node["maxItems"]) out.push({ path, code: "maxItems", params: { max: node["maxItems"] } });
    const itemSchema = node["items"] as Node | undefined;
    if (itemSchema !== undefined) items.forEach((item, i) => { validate(itemSchema, item, [...path, i], out); });
  }
  if (actual === "object") {
    const object = value as Readonly<Record<string, unknown>>;
    const props = (node["properties"] as Readonly<Record<string, Node>> | undefined) ?? {};
    const patternProps = (node["patternProperties"] as Readonly<Record<string, Node>> | undefined) ?? {};
    for (const key of (node["required"] as readonly string[] | undefined) ?? []) {
      if (!(key in object) || object[key] === null || object[key] === undefined) out.push({ path: [...path, key], code: "required" });
    }
    for (const [key, item] of Object.entries(object)) {
      const own = props[key];
      if (own !== undefined) {
        validate(own, item, [...path, key], out);
        continue;
      }
      const matching = Object.entries(patternProps).find(([source]) => regex(source).test(key));
      if (matching !== undefined) {
        validate(matching[1], item, [...path, key], out);
        continue;
      }
      if (Object.keys(patternProps).length > 0) {
        out.push({ path: [...path, key], code: "pattern" });
        continue;
      }
      const additional = node["additionalProperties"];
      if (additional === false) out.push({ path: [...path, key], code: "unknownKey", params: { key } });
      else if (typeof additional === "object" && additional !== null) validate(additional as Node, item, [...path, key], out);
    }
  }
}

function isRecord(value: unknown): value is Readonly<Record<string, unknown>> {
  return typeOf(value) === "object";
}

function list(value: unknown): readonly unknown[] {
  return Array.isArray(value) ? value : [];
}

/** Cross-field rules of the manifest models that the schema cannot express. */
function crossField(data: Readonly<Record<string, unknown>>, out: SchemaIssue[]): void {
  const spec = isRecord(data["spec"]) ? data["spec"] : {};
  const store = isRecord(spec["store"]) ? spec["store"] : {};
  const tables = list(store["tables"]).filter(isRecord);
  const declared = new Set(tables.map((t) => t["name"]).filter((n): n is string => typeof n === "string"));
  const seenTables = new Set<string>();
  tables.forEach((table, ti) => {
    const name = table["name"];
    if (typeof name === "string") {
      if (seenTables.has(name)) out.push({ path: ["spec", "store", "tables", ti, "name"], code: "duplicate", params: { value: name } });
      seenTables.add(name);
    }
    const seenColumns = new Set<string>();
    list(table["columns"]).forEach((column, ci) => {
      if (!isRecord(column)) return;
      const columnName = column["name"];
      if (typeof columnName === "string") {
        if (seenColumns.has(columnName)) out.push({ path: ["spec", "store", "tables", ti, "columns", ci, "name"], code: "duplicate", params: { value: columnName } });
        seenColumns.add(columnName);
      }
      if (column["max_bytes"] !== undefined && column["max_bytes"] !== null && column["type"] !== "attachment") {
        out.push({ path: ["spec", "store", "tables", ti, "columns", ci, "max_bytes"], code: "maxBytesOnlyAttachment" });
      }
    });
  });
  const permitted = new Set<string>();
  list(spec["permissions"]).forEach((permission, pi) => {
    if (!isRecord(permission)) return;
    const base = ["spec", "permissions", pi];
    if (permission["kind"] === "store") {
      list(permission["tables"]).forEach((table, i) => {
        if (typeof table !== "string") return;
        permitted.add(table);
        if (!declared.has(table)) out.push({ path: [...base, "tables", i], code: "undeclaredTable", params: { value: table } });
      });
    }
    if (permission["kind"] === "tool" && isRecord(permission["constraints"])) {
      for (const [key, constraint] of Object.entries(permission["constraints"])) {
        if (!isRecord(constraint)) continue;
        const has = (k: string): boolean => constraint[k] !== undefined && constraint[k] !== null;
        if (!has("in") && !has("eq") && !has("prefix") && !has("max_rows")) out.push({ path: [...base, "constraints", key], code: "constraintEmpty" });
        if (has("in") && has("eq")) out.push({ path: [...base, "constraints", key], code: "constraintInAndEq" });
      }
    }
    if (permission["kind"] === "view" && isRecord(permission["params"])) {
      for (const [key, binding] of Object.entries(permission["params"])) {
        if (!isRecord(binding)) continue;
        const claim = binding["from_claim"] !== undefined && binding["from_claim"] !== null;
        const fixed = binding["value"] !== undefined && binding["value"] !== null;
        if (claim === fixed) out.push({ path: [...base, "params", key], code: "bindingExactlyOne" });
      }
    }
  });
  const offline = isRecord(spec["offline"]) ? spec["offline"] : undefined;
  list(offline?.["tables"]).forEach((table, i) => {
    if (typeof table !== "string") return;
    if (!declared.has(table)) out.push({ path: ["spec", "offline", "tables", i], code: "undeclaredTable", params: { value: table } });
    else if (!permitted.has(table)) out.push({ path: ["spec", "offline", "tables", i], code: "offlineNeedsStore", params: { value: table } });
  });
  const visibility = isRecord(spec["visibility"]) ? spec["visibility"] : {};
  if (list(visibility["users"]).length > 0 && (visibility["reach"] ?? "private") !== "testgroup") {
    out.push({ path: ["spec", "visibility", "users"], code: "usersOnlyTestgroup" });
  }
}

/** All client-side issues of a parsed manifest (empty when it looks valid). */
export function validateManifest(data: unknown): SchemaIssue[] {
  const out: SchemaIssue[] = [];
  validate(SCHEMA, data, [], out);
  if (isRecord(data)) crossField(data, out);
  // One message per field: a missing value is not also reported as a wrong type.
  const seen = new Set<string>();
  return out.filter((issue) => {
    const key = JSON.stringify(issue.path);
    if (seen.has(key)) return false;
    seen.add(key);
    return true;
  });
}
