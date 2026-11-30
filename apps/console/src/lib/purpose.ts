/**
 * Label of a preset purpose category (UI-08), shared by the works-council feed
 * and the manifest form. Custom presets may name their own categories; those
 * are shown readable ("shift_swap" -> "Shift swap") instead of as raw
 * identifiers.
 */
export function purposeLabel(label: (prefix: string, value: string) => string, value: string): string {
  if (value === "") return "–";
  const text = label("worksCouncil.purposes", value);
  if (text !== value) return text;
  return readableKey(value);
}

/**
 * A technical key in readable form ("invoice-kpis" -> "Invoice kpis"), for
 * values that have no display name of their own, such as the data sources
 * in the catalog filters.
 */
export function readableKey(value: string): string {
  const words = value.replace(/[_-]+/gu, " ").replace(/\s+/gu, " ").trim();
  return words.charAt(0).toUpperCase() + words.slice(1);
}
