/**
 * Suggestions for a value read from a document or a dictated text (ADR-0114).
 *
 * What was read is compared with the rows of a source by fixed rules: case,
 * umlauts, accents, punctuation and common legal forms do not matter, words
 * may stand in another order, and a number counts when it is the key. The
 * rules only order the suggestions; they never choose one. The person picks a
 * row, or the value stays without a match. The rows never go to the model.
 */
import { foldPhrase } from "../phrases.js";

/** One row of the source as it is offered. */
export interface Candidate {
  /** What the column gets; the label when the lookup names no key. */
  readonly key: string;
  readonly label: string;
}

export interface Suggestion extends Candidate {
  /** 0 to 1; 1 means the words are the label or the key. */
  readonly score: number;
}

/** Most suggestions shown at once. */
export const MOST_SUGGESTIONS = 5;
/** Below this a row is not offered. */
const LEAST_SCORE = 0.45;

/** Words that say what kind of company it is, not which one. */
const LEGAL_FORMS: ReadonlySet<string> = new Set(["gmbh", "mbh", "ag", "kg", "ohg", "gbr", "ug", "ek", "e", "k", "co", "und", "eg", "se", "ltd", "inc", "llc", "plc", "corp", "sa", "sarl", "bv", "nv"]);

/** The words of a text that tell rows apart. */
export function words(text: string): string[] {
  const all = foldPhrase(text).split(" ").filter((w) => w !== "");
  const telling = all.filter((w) => !LEGAL_FORMS.has(w));
  return telling.length > 0 ? telling : all;
}

/** Pairs of letters of a word, for words that are heard or written a little differently. */
function pairs(word: string): string[] {
  const padded = ` ${word} `;
  return Array.from({ length: padded.length - 1 }, (_, i) => padded.slice(i, i + 2));
}

/** Dice coefficient of the letter pairs of two words. */
function alike(a: string, b: string): number {
  if (a === b) return 1;
  const left = pairs(a);
  const right = pairs(b);
  let shared = 0;
  const rest = [...right];
  for (const pair of left) {
    const at = rest.indexOf(pair);
    if (at >= 0) {
      shared += 1;
      rest.splice(at, 1);
    }
  }
  return (2 * shared) / (left.length + right.length);
}

/** The words name the key itself, or a number key stands among them ("Kunde C-0012"). */
function saysKey(folded: string, key: string): boolean {
  if (key === "") return false;
  if (folded === key) return true;
  return /\d/u.test(key) && key.length >= 3 && ` ${folded} `.includes(` ${key} `);
}

/** How well the words that were read fit a row: each word with its best partner in the row. */
export function score(read: string, candidate: Candidate): number {
  const asked = words(read);
  if (asked.length === 0) return 0;
  const folded = asked.join(" ");
  const key = foldPhrase(candidate.key);
  const label = words(candidate.label);
  if (folded === label.join(" ") || saysKey(foldPhrase(read), key)) return 1;
  if (label.length === 0) return 0;
  const best = (word: string): number =>
    Math.max(...label.map((other) => (other.startsWith(word) && word.length >= 3 ? Math.max(0.9, alike(word, other)) : alike(word, other))));
  const sum = asked.reduce((total, word) => total + best(word), 0);
  // Words of the row that nobody said weigh a little: "Muster" fits "Muster Bau" better than "Muster Bau Nord Süd".
  const missing = Math.max(0, label.length - asked.length);
  return Math.min(0.99, sum / asked.length - missing * 0.04);
}

/** The best rows for what was read, best first; equal scores by label. */
export function suggest(read: string, candidates: readonly Candidate[], most = MOST_SUGGESTIONS): Suggestion[] {
  if (words(read).length === 0) return [];
  return candidates
    .map((candidate) => ({ ...candidate, score: score(read, candidate) }))
    .filter((s) => s.score >= LEAST_SCORE)
    .sort((a, b) => b.score - a.score || a.label.localeCompare(b.label) || a.key.localeCompare(b.key))
    .slice(0, most);
}

/** A cell as text; a list holds texts and numbers. */
function text(value: unknown): string {
  return typeof value === "string" ? value.trim() : typeof value === "number" ? String(value) : "";
}

/** The rows of a source as candidates; rows without a label are left out, and each key once. */
export function candidates(rows: readonly Readonly<Record<string, unknown>>[], labelField: string, keyField: string | undefined, within?: { readonly field: string; readonly value: string }): Candidate[] {
  const seen = new Set<string>();
  const found: Candidate[] = [];
  for (const row of rows) {
    if (within !== undefined && text(row[within.field]) !== within.value) continue;
    const label = text(row[labelField]);
    const key = keyField === undefined ? label : text(row[keyField]);
    if (label === "" || key === "" || seen.has(key)) continue;
    seen.add(key);
    found.push({ key, label });
  }
  return found;
}
