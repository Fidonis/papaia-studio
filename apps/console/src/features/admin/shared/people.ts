/**
 * Small helpers for person data that several pages share. The page "Personen"
 * itself is the manager's (PLT-77, RE-78); Studio keeps only what its other
 * pages show.
 */

/** Comma or newline separated list -> trimmed, unique, non-empty entries. */
export function parseList(text: string): string[] {
  return [...new Set(text.split(/[,\n]/u).map((s) => s.trim()).filter((s) => s !== ""))];
}

/**
 * Department for display. The IdP sends an empty string for people without a
 * department as often as it sends nothing; both read as "–" (B-DEPT).
 */
export function departmentLabel(value: string | null | undefined): string {
  return value === null || value === undefined || value.trim() === "" ? "–" : value;
}
