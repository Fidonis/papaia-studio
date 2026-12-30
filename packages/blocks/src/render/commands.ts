/**
 * Finds the command in a spoken or typed sentence (ADR-0090). The comparison is
 * fixed: folded words, whole words only, the longest phrase wins. What does not
 * fit exactly one command runs nothing.
 */
import { foldPhrase } from "../phrases.js";
import type { Block, Column, DataScalar, DateRangeName, FilterField, ScreensV1, VoiceAction } from "../types.js";
import { tableByName, type FilterValue, type VoiceRequest } from "./env.js";
import { editableNumber, parseNumber } from "./format.js";
import type { Locale } from "./i18n.js";
import type { Draft } from "./inputs.js";

/** A value a filter can take, with the words people use for it. */
export interface FilterOption {
  readonly label: string;
  readonly value: FilterValue;
}

export type CommandAction = VoiceAction | { readonly kind: "help" };

export interface Command {
  /** Folded phrase. */
  readonly folded: string;
  /** Phrase as written, for examples and choices. */
  readonly phrase: string;
  readonly action: CommandAction;
}

export type CommandMatch =
  | {
      readonly kind: "command";
      readonly command: Command;
      /** Words after the phrase, as they were written. */
      readonly rest: string;
      /** Words around the phrase that may carry a condition and that the command does not use; empty when there are none. */
      readonly ignored: string;
    }
  | { readonly kind: "ambiguous"; readonly commands: readonly Command[] }
  | { readonly kind: "unknown" };

/** Words understood without configuration, in both languages. The first one of a language is its example. */
const BUILT_IN: readonly { readonly action: CommandAction; readonly phrases: Readonly<Record<Locale, readonly string[]>> }[] = [
  { action: { kind: "refresh" }, phrases: { de: ["Aktualisieren", "Neu laden"], en: ["Refresh", "Reload"] } },
  { action: { kind: "reset" }, phrases: { de: ["Filter zurücksetzen", "Zurücksetzen", "Alles zeigen"], en: ["Reset filters", "Reset filter", "Reset", "Show everything"] } },
  { action: { kind: "help" }, phrases: { de: ["Hilfe", "Was kann ich sagen"], en: ["Help", "What can I say"] } },
];

const OPEN_WORDS: Readonly<Record<Locale, string>> = { de: "Öffne", en: "Open" };

/** Polite words around a command that mean nothing. */
const POLITE: ReadonlySet<string> = new Set(["bitte", "please"]);

/**
 * Words around a phrase that change nothing about what it means, folded. Every
 * other word may be a condition ("in Musterstadt", "today", "not") and is reported.
 */
const FILLER: ReadonlySet<string> = new Set(
  (
    "ach also bitte danke der die das den dem denn doch du dir einmal es eigentlich gern gerne gerade gibt haben hab habe hallo ich ihr insgesamt ist jetzt kann kannst koennen koennte koenntest " +
    "koennten mach mache mal mich mir moechte nochmal nun oeffne oeffnen sag sage sagen schnell sie sind uns unser unsere wir will wuerde wuerdest zeig zeige zeigen anzeigen bitteschoen " +
    "a an are can could do does have hello hey i is it just me now of our please show tell thanks the there to us want we would you open"
  ).split(" "),
);

const DATE_RANGE_WORDS: Readonly<Record<DateRangeName, Readonly<Record<Locale, readonly string[]>>>> = {
  today: { de: ["Heute"], en: ["Today"] },
  last_7_days: { de: ["Letzte 7 Tage", "Letzten 7 Tage", "Letzte sieben Tage", "Letzten sieben Tage"], en: ["Last 7 days", "Last seven days"] },
  last_30_days: { de: ["Letzte 30 Tage", "Letzten 30 Tage", "Letzte dreißig Tage", "Letzten dreißig Tage"], en: ["Last 30 days", "Last thirty days"] },
  this_month: { de: ["Dieser Monat", "Diesen Monat", "Diesem Monat"], en: ["This month"] },
  this_quarter: { de: ["Dieses Quartal", "Diesem Quartal"], en: ["This quarter"] },
  this_year: { de: ["Dieses Jahr", "Diesem Jahr"], en: ["This year"] },
};

/** Whether the words after the phrase belong to the command. */
export function takesWords(action: CommandAction): boolean {
  return action.kind === "fill" || (action.kind === "filter" && action.value === undefined);
}

function both(locale: Locale): readonly Locale[] {
  return locale === "de" ? ["de", "en"] : ["en", "de"];
}

/**
 * Every command of the app. Phrases of the app come before screen titles, those
 * before built-in words: a phrase that is taken keeps its first meaning.
 */
export function commandsOf(screens: ScreensV1, locale: Locale): Command[] {
  const commands: Command[] = [];
  const add = (group: readonly Command[]): void => {
    const taken = new Set(commands.map((c) => c.folded));
    commands.push(...group.filter((c) => c.folded !== "" && !taken.has(c.folded)));
  };
  const command = (phrase: string, action: CommandAction): Command => ({ folded: foldPhrase(phrase), phrase, action });
  add((screens.voice?.commands ?? []).flatMap((c) => c.phrases.map((phrase) => command(phrase, c.action))));
  add(screens.screens.map((s) => command(s.title, { kind: "screen", screen: s.id })));
  add(screens.screens.flatMap((s) => both(locale).map((l) => command(`${OPEN_WORDS[l]} ${s.title}`, { kind: "screen", screen: s.id }))));
  add(BUILT_IN.flatMap(({ action, phrases }) => both(locale).flatMap((l) => phrases[l].map((phrase) => command(phrase, action)))));
  return commands;
}

/** One example per command in the language of the app: its own first, then screens, then built-in words. */
export function examplesOf(screens: ScreensV1, locale: Locale): Command[] {
  const commands = commandsOf(screens, locale);
  const wanted = [
    ...(screens.voice?.commands ?? []).map((c) => c.phrases[0] ?? ""),
    ...(screens.screens.length > 1 ? screens.screens.map((s) => s.title) : []),
    ...BUILT_IN.filter(({ action }) => action.kind !== "reset" || screens.screens.some((s) => s.blocks.some((b) => b.type === "filter"))).map(({ phrases }) => phrases[locale][0] ?? ""),
  ].map(foldPhrase);
  return [...new Set(wanted)].flatMap((folded) => commands.find((c) => c.folded === folded) ?? []);
}

interface Word {
  readonly folded: string;
  /** Position of the word in the original text. */
  readonly start: number;
  /** Position after the word in the original text. */
  readonly end: number;
}

/** Folded words with their place in the text; one written word can fold to several. */
function wordsOf(text: string): Word[] {
  return [...text.matchAll(/[\p{L}\p{N}\p{M}]+/gu)].flatMap((match) =>
    foldPhrase(match[0])
      .split(" ")
      .filter((part) => part !== "")
      .map((folded) => ({ folded, start: match.index, end: match.index + match[0].length })),
  );
}

/** Position of `needle` in `words` as whole words from `from` on; -1 when it is not there. */
function find(words: readonly string[], needle: readonly string[], from = 0): number {
  for (let i = from; i + needle.length <= words.length; i += 1) {
    if (needle.every((word, k) => words[i + k] === word)) return i;
  }
  return -1;
}

/** Same effect: two phrases of one command, or two commands that do the same. */
function sameAction(a: CommandAction, b: CommandAction): boolean {
  return JSON.stringify(a) === JSON.stringify(b);
}

interface Hit {
  readonly command: Command;
  readonly rest: string;
  readonly ignored: string;
}

/** The words of a part of the sentence from the first to the last one that is not filler, as written. */
function meaningful(text: string, words: readonly Word[]): string {
  const counts = words.filter((w) => !FILLER.has(w.folded));
  const [first, last] = [counts[0], counts.at(-1)];
  return first === undefined || last === undefined ? "" : text.slice(first.start, last.end);
}

function decide(hits: readonly Hit[]): CommandMatch | undefined {
  const longest = Math.max(0, ...hits.map((h) => h.command.folded.length));
  const best = hits.filter((h) => h.command.folded.length === longest);
  const first = best[0];
  if (first === undefined) return undefined;
  const different = best.filter((h, i) => best.findIndex((o) => sameAction(o.command.action, h.command.action)) === i);
  return different.length > 1 ? { kind: "ambiguous", commands: different.map((h) => h.command) } : { kind: "command", ...first };
}

/**
 * 1. Sentences that are a phrase, or start with the phrase of a command that
 *    takes words ("customer is Ada"). These come first, so that a name in the
 *    dictated words never runs another command.
 * 2. Phrases inside a longer sentence ("could you open the orders"). Commands
 *    that fill a form field do not take part: only the start marks their text.
 *    What the command does not use of the sentence is reported as `ignored`.
 */
export function matchCommand(text: string, commands: readonly Command[]): CommandMatch {
  const all = wordsOf(text);
  const start = all.findIndex((w) => !POLITE.has(w.folded));
  const words = all.map((w) => w.folded);
  const restAt = (index: number): string => text.slice(all[index - 1]?.end ?? text.length).replace(/^(?:[\s,:;.!?…]|[-–—](?=\s))+/u, "").trim();

  const starting = commands.flatMap((command) => {
    const phrase = command.folded.split(" ");
    for (const from of new Set([0, Math.max(0, start)])) {
      const end = from + phrase.length;
      if (find(words.slice(0, end), phrase, from) !== from) continue;
      if (takesWords(command.action) || words.slice(end).every((w) => POLITE.has(w))) return [{ command, rest: takesWords(command.action) ? restAt(end) : "", ignored: "" }];
    }
    return [];
  });
  const inside = (): Hit[] =>
    commands.flatMap((command) => {
      if (command.action.kind === "fill") return [];
      const phrase = command.folded.split(" ");
      const at = find(words, phrase);
      if (at < 0) return [];
      const end = at + phrase.length;
      if (takesWords(command.action)) return [{ command, rest: restAt(end), ignored: "" }];
      return [{ command, rest: "", ignored: [meaningful(text, all.slice(0, at)), meaningful(text, all.slice(end))].filter((part) => part !== "").join(" … ") }];
    });
  return decide(starting) ?? decide(inside()) ?? { kind: "unknown" };
}

/** Every command whose phrase is somewhere in the sentence, the longest phrase first. */
export function commandsIn(text: string, commands: readonly Command[]): Command[] {
  const words = wordsOf(text).map((w) => w.folded);
  return commands.filter((c) => find(words, c.folded.split(" ")) >= 0).sort((a, b) => b.folded.length - a.folded.length);
}

export type OptionMatch = { readonly kind: "one"; readonly option: FilterOption } | { readonly kind: "many"; readonly options: readonly FilterOption[] } | { readonly kind: "none" };

/**
 * The option that the words name: exactly; else the longest option inside the
 * words ("is north"); else the only option that contains the words ("north" for
 * "North wing").
 */
export function matchOption(text: string, options: readonly FilterOption[]): OptionMatch {
  const words = wordsOf(text)
    .map((w) => w.folded)
    .filter((w) => !POLITE.has(w));
  if (words.length === 0) return { kind: "none" };
  const folded = options.map((option) => ({ option, words: foldPhrase(option.label).split(" ") })).filter((o) => o.words[0] !== "");
  const pick = (found: readonly { option: FilterOption }[]): OptionMatch | undefined => {
    const [first] = found;
    if (first === undefined) return undefined;
    const values = new Set(found.map((f) => JSON.stringify(f.option.value)));
    return values.size === 1 ? { kind: "one", option: first.option } : { kind: "many", options: found.map((f) => f.option) };
  };
  const inside = folded.filter((o) => find(words, o.words) >= 0);
  const longest = Math.max(0, ...inside.map((o) => o.words.join(" ").length));
  return (
    pick(folded.filter((o) => o.words.join(" ") === words.join(" "))) ??
    pick(inside.filter((o) => o.words.join(" ").length === longest)) ??
    pick(folded.filter((o) => find(o.words, words) >= 0)) ?? { kind: "none" }
  );
}

/** The value of a configured command as the control of the filter holds it. */
export function filterValue(field: FilterField, value: DataScalar): FilterValue {
  switch (field.control) {
    case "daterange":
      return { kind: "named", range: value as DateRangeName };
    case "search":
      return { kind: "search", text: String(value) };
    case "multi":
      return { kind: "many", values: [value] };
    case "select":
      return { kind: "one", value };
  }
}

/** The named ranges with the words for them; the first ones are in the language of the app. */
export function dateRangeOptions(locale: Locale): FilterOption[] {
  return both(locale).flatMap((l) =>
    (Object.keys(DATE_RANGE_WORDS) as DateRangeName[]).flatMap((range) => DATE_RANGE_WORDS[range][l].map((label) => ({ label, value: { kind: "named", range } as const }))),
  );
}

/** Screen a block is on; the current one comes first. */
export function screenOfBlock(screens: ScreensV1, current: string, blockId: string): string | undefined {
  const holds = screens.screens.filter((s) => s.blocks.some((b) => b.id === blockId));
  return (holds.find((s) => s.id === current) ?? holds[0])?.id;
}

export function blockById<T extends Block["type"]>(screens: ScreensV1, id: string, type: T): Extract<Block, { type: T }> | undefined {
  return screens.screens.flatMap((s) => s.blocks).find((b): b is Extract<Block, { type: T }> => b.id === id && b.type === type);
}

/** The table column behind a `fill` action. */
export function filledColumn(screens: ScreensV1, request: Pick<Extract<VoiceRequest, { kind: "fill" }>, "block" | "column">): Column | undefined {
  return tableByName(screens, blockById(screens, request.block, "form")?.table)?.columns.find((c) => c.name === request.column);
}

/** Recognised sentences end with a full stop; in a short field it is not part of the text. */
export function withoutFullStop(text: string): string {
  return text.trim().replace(/[.!?]$/u, "").trim();
}

const MONTHS: readonly (readonly string[])[] = [
  ["januar", "jaenner", "january"],
  ["februar", "february"],
  ["maerz", "march"],
  ["april"],
  ["mai", "may"],
  ["juni", "june"],
  ["juli", "july"],
  ["august"],
  ["september"],
  ["oktober", "october"],
  ["november"],
  ["dezember", "december"],
];
const DAYS: Readonly<Record<string, number>> = { heute: 0, today: 0, morgen: 1, tomorrow: 1, uebermorgen: 2, gestern: -1, yesterday: -1, vorgestern: -2 };

function isoDay(year: number, month: number, day: number): string | undefined {
  const date = new Date(year, month - 1, day);
  if (year < 1000 || date.getFullYear() !== year || date.getMonth() !== month - 1 || date.getDate() !== day) return undefined;
  const pad = (n: number): string => String(n).padStart(2, "0");
  return `${String(year)}-${pad(month)}-${pad(day)}`;
}

/** Date in words or digits. Without a year it is the current one; `03/04/2026` is refused, its order is not certain. */
function spokenDate(text: string, now: Date): string | undefined {
  const folded = foldPhrase(text);
  const offset = Object.hasOwn(DAYS, folded) ? DAYS[folded] : undefined;
  if (offset !== undefined) {
    const day = new Date(now.getFullYear(), now.getMonth(), now.getDate() + offset);
    return isoDay(day.getFullYear(), day.getMonth() + 1, day.getDate());
  }
  const iso = /^(\d{4}) (\d{2}) (\d{2})$/u.exec(folded);
  if (iso !== null) return isoDay(Number(iso[1]), Number(iso[2]), Number(iso[3]));
  const dotted = /^(\d{1,2})\.\s*(\d{1,2})\.(?:\s*(\d{4}))?$/u.exec(text.trim());
  if (dotted !== null) return isoDay(Number(dotted[3] ?? now.getFullYear()), Number(dotted[2]), Number(dotted[1]));
  const parts = folded.split(" ").filter((w) => w !== "of" && w !== "the");
  const month = MONTHS.findIndex((names) => parts.some((w) => names.includes(w))) + 1;
  const numbers = parts.filter((w) => !MONTHS[month - 1]?.includes(w)).map((w) => Number(w.replace(/(?<=\d)(?:st|nd|rd|th)$/u, "")));
  const [day, year] = numbers;
  if (month === 0 || day === undefined || numbers.length > 2 || numbers.some((n) => !Number.isInteger(n))) return undefined;
  return isoDay(year ?? now.getFullYear(), month, day);
}

/** What a form field takes from spoken or typed words; `undefined` when they do not fit. */
export function draftFromWords(column: Column, text: string, locale: Locale, now: Date = new Date()): Draft | undefined {
  const words = text.trim();
  if (words === "") return undefined;
  switch (column.type) {
    case "text":
    case "longtext":
      return words.length > 4000 ? undefined : words;
    case "integer":
    case "decimal": {
      const value = parseNumber(withoutFullStop(words), locale);
      if (value === undefined || (column.type === "integer" && !Number.isSafeInteger(value))) return undefined;
      return editableNumber(value, locale);
    }
    case "date":
      return spokenDate(words, now) ?? spokenDate(withoutFullStop(words), now);
    case "datetime": {
      const typed = /^(\d{4}-\d{2}-\d{2})[T ]([01]\d|2[0-3]):([0-5]\d)$/u.exec(words);
      const day = typed?.[1] === undefined ? undefined : spokenDate(typed[1], now);
      return typed === null || day === undefined ? undefined : `${day}T${typed[2] ?? ""}:${typed[3] ?? ""}`;
    }
    case "choice": {
      const found = matchOption(words, (column.options ?? []).map((label) => ({ label, value: { kind: "one", value: label } })));
      return found.kind === "one" ? found.option.label : undefined;
    }
    case "boolean":
    case "photo":
    case "file":
      return undefined;
  }
}
