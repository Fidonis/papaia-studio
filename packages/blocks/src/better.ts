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

/** Words after a cost word that make it a key, not an amount: "cost_center", "Kosten-Art". */
const KEY_WORDS = new Set(["center", "centre", "type", "unit", "code", "id", "no", "nr", "number", "category", "account", "stelle", "art", "nummer", "kategorie", "konto"]);

const isCost = (word: string): boolean => COST_WORDS.has(word) || COST_ENDINGS.some((ending) => word.endsWith(ending));

/** Whether a field name or label names costs or expenses; "Kostenstelle", "Kostenart" and "cost_center" do not. */
export function namesCosts(...names: readonly (string | undefined)[]): boolean {
  return names.some((name) => {
    const words = (name ?? "").toLocaleLowerCase("de").split(/[^\p{L}]+/u).filter((word) => word !== "");
    return words.some((word, i) => isCost(word) && !KEY_WORDS.has(words[i + 1] ?? ""));
  });
}

/** The direction a key figure is judged by: its own, else neutral for costs and up for the rest. */
export function betterOf(block: { readonly better?: Better | undefined; readonly field?: string | undefined; readonly label?: string | undefined }, columnLabel?: string): Better {
  return block.better ?? (namesCosts(block.field, block.label, columnLabel) ? "neutral" : "up");
}
