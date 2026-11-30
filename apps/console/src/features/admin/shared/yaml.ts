/**
 * Minimal YAML writer for configuration-as-code exports.
 *
 * Why not a YAML library: the console only writes, never reads YAML, and only
 * plain JSON values (objects, arrays, strings, numbers, booleans, null). Every
 * string is written double-quoted with JSON escaping, which is valid YAML and
 * cannot be misread as another type ("no", "1e3", "~"), so a round trip
 * through `papaia-studio admin apply` yields exactly the values the server sent.
 */

type Json = string | number | boolean | null | readonly Json[] | { readonly [key: string]: Json };

const PLAIN_KEY = /^[A-Za-z_][A-Za-z0-9_.-]*$/u;

function key(name: string): string {
  return PLAIN_KEY.test(name) ? name : JSON.stringify(name);
}

function scalar(value: string | number | boolean | null): string {
  if (value === null) return "null";
  if (typeof value === "string") return JSON.stringify(value);
  if (typeof value === "number") return Number.isFinite(value) ? String(value) : "null";
  return value ? "true" : "false";
}

function isEmptyCollection(value: Json): boolean {
  return (Array.isArray(value) && value.length === 0) || (typeof value === "object" && value !== null && !Array.isArray(value) && Object.keys(value).length === 0);
}

function emit(value: Json, indent: string, out: string[], prefix: string): void {
  if (value === null || typeof value !== "object") {
    out.push(`${prefix}${scalar(value)}`);
    return;
  }
  if (isEmptyCollection(value)) {
    out.push(`${prefix}${Array.isArray(value) ? "[]" : "{}"}`);
    return;
  }
  if (Array.isArray(value)) {
    if (prefix !== "") out.push(prefix.trimEnd());
    for (const item of value as readonly Json[]) {
      if (item !== null && typeof item === "object" && !isEmptyCollection(item)) {
        const lines: string[] = [];
        emit(item, `${indent}  `, lines, "");
        const [first = "", ...rest] = lines;
        out.push(`${indent}- ${first.trimStart()}`, ...rest);
      } else {
        emit(item, indent, out, `${indent}- `);
      }
    }
    return;
  }
  if (prefix !== "") out.push(prefix.trimEnd());
  for (const [k, v] of Object.entries(value as Readonly<Record<string, Json>>)) {
    const head = `${indent}${key(k)}: `;
    if (v !== null && typeof v === "object" && !isEmptyCollection(v)) {
      out.push(`${indent}${key(k)}:`);
      emit(v, `${indent}  `, out, "");
    } else {
      emit(v, indent, out, head);
    }
  }
}

/** YAML text of one value (no document marker). */
export function toYaml(value: unknown): string {
  const out: string[] = [];
  emit(normalise(value), "", out, "");
  return `${out.join("\n")}\n`;
}

/** A stream of YAML documents separated by `---`. */
export function toYamlStream(documents: readonly unknown[]): string {
  return documents.map((d) => `---\n${toYaml(d)}`).join("");
}

/** Drops `undefined`, functions and other non-JSON values, as `JSON.stringify` does. */
function normalise(value: unknown): Json {
  return JSON.parse(JSON.stringify(value ?? null)) as Json;
}
