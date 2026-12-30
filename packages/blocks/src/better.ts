/**
 * Which direction of a key figure counts as an improvement (`better`).
 *
 * Left open, a figure whose field or label names costs or expenses says only
 * "higher" or "lower", without calling it better or worse: a rise of costs is
 * no improvement. Every other figure counts a higher value as better, as
 * before. The builder shows the same default.
 */

export type Better = "up" | "down" | "neutral";

/** German compounds end in these words: "Materialkosten", "Reiseaufwand". */
const COST_ENDINGS = ["kosten", "aufwand", "aufwände", "aufwendungen", "ausgaben"] as const;
/** English words that name costs; whole words only. */
const COST_WORDS = new Set(["cost", "costs", "expense", "expenses", "expenditure", "expenditures", "spend", "spending"]);

/** Whether a field name or label names costs or expenses; "Kostenstelle" and "Kostenart" do not. */
export function namesCosts(...names: readonly (string | undefined)[]): boolean {
  return names.some((name) =>
    (name ?? "")
      .toLocaleLowerCase("de")
      .split(/[^\p{L}]+/u)
      .some((word) => word !== "" && (COST_WORDS.has(word) || COST_ENDINGS.some((ending) => word.endsWith(ending)))),
  );
}

/** The direction a key figure is judged by: its own, else neutral for costs and up for the rest. */
export function betterOf(block: { readonly better?: Better | undefined; readonly field?: string | undefined; readonly label?: string | undefined }, columnLabel?: string): Better {
  return block.better ?? (namesCosts(block.field, block.label, columnLabel) ? "neutral" : "up");
}
