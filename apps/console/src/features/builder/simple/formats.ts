/**
 * How the numbers of a field are written (`formats` in `app.screens.json`,
 * ADR-0097, ADR-0098): what can be set, an example, and a proposal from the type
 * and the name of a field. A proposal is only ever offered; the author takes
 * it over with a click. One exception: amount columns of the app's own tables
 * start with the currency format when an app is created ({@link withMoneyFormats}).
 */
import type { FieldFormat, FieldFormatKind, FieldsOf, KnownField, Screens } from "./model";
import { compact, isNumberType, setFormat, sourceFields, sources, tables } from "./model";

/** Currencies the builder offers; any other one can be written in the code view. */
export const CURRENCIES = ["EUR", "CHF", "USD", "GBP", "PLN", "CZK", "HUF", "DKK", "SEK", "NOK", "JPY"] as const;
export const DEFAULT_CURRENCY = "EUR";
export const MAX_UNIT = 20;
/** No-break space between a number and its unit. */
const NBSP = String.fromCodePoint(0xa0);
/** Most fields with a format in one app. */
export const FORMAT_LIMIT = 100;

export const takesUnit = (kind: FieldFormatKind): boolean => kind === "number" || kind === "integer";
export const takesDecimals = (kind: FieldFormatKind): boolean => kind === "number" || kind === "currency" || kind === "percent";

/** The format with another kind; keeps the settings the new kind has as well. */
export function withKind(format: FieldFormat | undefined, kind: FieldFormatKind): FieldFormat {
  // A currency is no unit of a plain number and the other way round.
  const unit = kind === "currency" ? (format?.kind === "currency" ? format.unit : DEFAULT_CURRENCY) : takesUnit(kind) && format !== undefined && takesUnit(format.kind) ? format.unit : undefined;
  return compact({ kind, unit, decimals: takesDecimals(kind) ? format?.decimals : undefined });
}

/** An example number in the format: 0.25 for percent, 25 with the unit %, else 26455.43. */
export function formatExample(format: FieldFormat, locale: "de" | "en"): string {
  const { kind, unit, decimals } = format;
  if (kind === "text") return "26455.43";
  const tag = locale === "de" ? "de-DE" : "en-GB";
  const places = decimals === undefined ? {} : { minimumFractionDigits: decimals, maximumFractionDigits: decimals };
  if (kind === "percent") return new Intl.NumberFormat(tag, { style: "percent", maximumFractionDigits: 1, ...places }).format(0.25);
  if (kind === "currency") return new Intl.NumberFormat(tag, { style: "currency", currency: unit ?? DEFAULT_CURRENCY, ...places }).format(26_455.43);
  const text = new Intl.NumberFormat(tag, { maximumFractionDigits: kind === "integer" ? 0 : 2, ...(kind === "integer" ? {} : places) }).format(unit === "%" ? 25 : 26_455.43);
  return unit === undefined || unit === "" ? text : `${text}${NBSP}${unit}`;
}

/** `grandTotal (EUR)` -> `grand`, `total`, `eur`. */
function words(text: string): string[] {
  return text
    .replace(/%/gu, " percent ")
    .replace(/€/gu, " eur ")
    .replace(/(\p{Ll})(\p{Lu})/gu, "$1 $2")
    .toLowerCase()
    .replace(/ä/gu, "ae")
    .replace(/ö/gu, "oe")
    .replace(/ü/gu, "ue")
    .replace(/ß/gu, "ss")
    .split(/[^\p{L}]+/u)
    .filter((w) => w !== "");
}

type Meaning = "code" | "other" | "count" | "percent" | "rate" | "amount" | "measure" | "qualifier";
/** What the words of a field name say. German compounds carry the meaning at their end. */
const MEANINGS: readonly (readonly [Meaning, RegExp])[] = [
  ["code", /^(?:ids?|uuid|key|no|nr|number|code|sku|ean|iban|bic|zip|postal|postcode|account|phone|fax)$|(?:nummer|nr|konto|plz|postleitzahl|telefon)$/u],
  // Numbers that count nothing, and words that make something else out of an amount ("cost center", "price list").
  ["other", /^(?:year|month|week|day|date|version|center|centre|list|group|type|name|category|currency|status|state|text|note)$|(?:jahr|monat|woche|tag|datum|stelle|liste|gruppe|art|waehrung)$/u],
  ["count", /^(?:count|qty|quantity|pieces|pcs)$|(?:anzahl|menge|stueck|stueckzahl)$/u],
  ["percent", /^(?:percent|percentage|pct|ratio|share)$|(?:prozent|prozentsatz|anteil|quote)$/u],
  // Does not add up; whether 19 or 0.19 is stored nobody knows, and an hourly rate is a price.
  ["rate", /^(?:rates?|satz)$|(?:steuer|mwst|zins|rabatt|stunden|tages|hebe|beitrags)satz$|(?:ausfall|fehler|erfolgs|ausschuss|wachstums|abbruch|reklamations|zins)rate$/u],
  ["amount", /^(?:amount|price|costs?|revenue|turnover|balance|eur|euros?|usd|chf|gbp)$|(?:betrag|preis|kosten|umsatz|saldo|gebuehr|auftragseingang|auftragsbestand|erloes|erloese|einnahmen|ausgaben)$/u],
  ["measure", /^(?:hours|hrs|minutes|days|weeks|months|weight|length|width|height|distance|volume|kg|grams?|tons?|tonnes?|km|miles|lit(?:er|re)s?|kwh|std|hoehe|volumen|entfernung)$|(?:stunden|minuten|(?<!wochen)tage|wochen|monate|gewicht|kilogramm|tonnen|kilometer|laenge|breite|flaeche)$|(?:stunden|minuten|tage|gewichts?|kilometer)summe$/u],
  // Says how something was added up, not what: an amount only where no measure stands beside it.
  ["qualifier", /^(?:total|sum|net|gross)$|(?:summe|netto|brutto)$/u],
];

/** The last word with a meaning decides: "share price" is a price, "total count" a number of things, "net weight" a weight. */
function meaningOf(text: string): Exclude<Meaning, "qualifier"> | undefined {
  const all = words(text);
  // "Anzahl Tage", "number of days": what is counted does not make it a measure (N5).
  if ((all[0] === "number" && all[1] === "of") || all[0] === "anzahl") return "count";
  const found = [...all].reverse().flatMap((word) => MEANINGS.find(([, pattern]) => pattern.test(word))?.[0] ?? []);
  const [last] = found;
  if (last !== "qualifier" && last !== "measure") return last;
  // "Price per km" and "total cost" are amounts, "total hours" are hours.
  if (found.includes("amount")) return "amount";
  return found.includes("measure") ? "measure" : "amount";
}

/** The type of number a field of this name holds; `undefined` when the name says nothing about it. */
export function numberTypeOf(label: string): "integer" | "decimal" | undefined {
  const meaning = meaningOf(label);
  if (meaning === undefined || meaning === "code" || meaning === "other") return undefined;
  return meaning === "count" ? "integer" : "decimal";
}

type Named = Pick<KnownField, "name" | "label">;
const means = (field: Named, ...meanings: readonly Meaning[]): boolean => [meaningOf(field.name), meaningOf(field.label)].some((m) => m !== undefined && meanings.includes(m));

/** Whether a field names one thing (an id, a postcode, an account), so that nearly every entry has its own value. */
export function looksLikeCode(field: Named): boolean {
  return means(field, "code");
}

/** Whether a number is none to calculate with: a code, a year, a state. */
export function namesOnly(field: Named): boolean {
  return means(field, "code", "other");
}

/** Whether a field names the currency of an amount: nearly always the same value, so it splits nothing. */
export function namesCurrency(field: Named): boolean {
  return [field.name, field.label].some((text) => /^(?:currency|waehrung)$/u.test(words(text).at(-1) ?? ""));
}

/** Whether a field holds shares or rates, which do not add up. */
export function looksLikeShare(field: Named): boolean {
  return means(field, "percent", "rate");
}

/** Whether numbers may stand in the field at all. Systems also send amounts as text ("26455.43"). */
function mayHoldNumbers(field: KnownField): boolean {
  return field.type === undefined || isNumberType(field.type) || (field.type === "text" && field.options === undefined);
}

/**
 * The format that suits the field by its type, name and unit words; `undefined` when nothing
 * speaks for one. `own`: a column of the app's own tables, which people fill in a form.
 */
export function proposeFormat(field: KnownField & { readonly own?: boolean }): FieldFormat | undefined {
  if (!mayHoldNumbers(field) || namesOnly(field)) return undefined;
  const meaning = meaningOf(field.label) ?? meaningOf(field.name);
  // The kind "percent" makes 25 % of 0.25. A whole number cannot hold that, and in a form people type 25.
  if (meaning === "percent") return field.type === "integer" || field.own === true ? { kind: "number", unit: "%" } : { kind: "percent" };
  if (meaning === "count") return field.type === "text" ? undefined : { kind: "integer" };
  if (meaning !== "amount") return undefined;
  const all = new Set([...words(field.name), ...words(field.label)]);
  const currency = (["CHF", "USD", "GBP"] as const).find((c) => all.has(c.toLowerCase())) ?? DEFAULT_CURRENCY;
  return { kind: "currency", unit: currency };
}

/**
 * Money columns of the app's own tables written as money from the start: a
 * number column whose name says it is an amount gets the currency format (EUR
 * unless the name names another), so amounts carry € and two decimals (N5).
 * A format already set stays as it is.
 */
export function withMoneyFormats(screens: Screens): Screens {
  let next = screens;
  for (const table of tables(screens)) {
    for (const c of table.columns) {
      if (!isNumberType(c.type) || next.formats?.[c.name] !== undefined) continue;
      const format = proposeFormat({ name: c.name, label: c.label ?? c.name, type: c.type, own: true });
      if (format?.kind === "currency") next = setFormat(next, c.name, format);
    }
  }
  return next;
}

/** A field of the app that a format can be set for. */
export interface FormatField extends KnownField {
  /** Its format can be set but nothing suggests that it needs one (unknown type, a code). */
  readonly quiet: boolean;
  /** A column of the app's own tables. */
  readonly own?: boolean;
}

/** Fields a format can be set for, each name once; with a set format, a proposal or a number first in mind. */
export function formatFields(screens: Screens, fieldsOf: FieldsOf): readonly FormatField[] {
  const found = new Map<string, FormatField>();
  const add = (field: KnownField, own: boolean): void => {
    const set = screens.formats?.[field.name] !== undefined;
    // A text column of the app's own is text because the author said so.
    if (!set && (!mayHoldNumbers(field) || (own && !isNumberType(field.type)))) return;
    const quiet = !set && (own || proposeFormat(field) === undefined) && (!isNumberType(field.type) || namesOnly(field));
    const before = found.get(field.name);
    if (before === undefined || (before.quiet && !quiet)) found.set(field.name, { ...field, quiet, own });
  };
  for (const table of tables(screens)) for (const c of table.columns) add({ name: c.name, label: c.label ?? c.name, type: c.type, options: c.options }, true);
  for (const [id, source] of Object.entries(sources(screens))) if (source.kind !== "table") for (const field of sourceFields(screens, id, fieldsOf)) add(field, false);
  // Set for a field nobody describes (typed by the author or the build helper).
  for (const name of Object.keys(screens.formats ?? {})) if (!found.has(name)) found.set(name, { name, label: name, quiet: false });
  return [...found.values()];
}
