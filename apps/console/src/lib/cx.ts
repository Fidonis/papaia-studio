/** Joins class names, skipping falsy values. Tiny on purpose: no dependency for string concatenation. */
export function cx(...parts: readonly (string | false | null | undefined)[]): string {
  return parts.filter((p): p is string => typeof p === "string" && p !== "").join(" ");
}
