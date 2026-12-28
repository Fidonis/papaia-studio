/**
 * How spoken and typed commands are compared (ADR-0090): case, umlauts, accents
 * and punctuation do not matter. `fold_phrase` in `papaia_studio_core.screens`
 * gives the same result.
 */
const UMLAUTS: Readonly<Record<string, string>> = { ä: "ae", ö: "oe", ü: "ue", ß: "ss" };

/** `"Öffne: Übersicht!"` and `"oeffne uebersicht"` both become `"oeffne uebersicht"`. */
export function foldPhrase(text: string): string {
  return text
    .normalize("NFC")
    .toLowerCase()
    .replace(/[äöüß]/gu, (ch) => UMLAUTS[ch] ?? ch)
    .normalize("NFKD")
    .replace(/\p{M}/gu, "")
    .replace(/[^\p{L}\p{N}]+/gu, " ")
    .trim();
}
