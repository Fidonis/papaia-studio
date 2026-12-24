/**
 * How the numbers of a field are written (`formats` in `app.screens.json`,
 * ADR-0097, ADR-0098): what can be set, an example, and a proposal from the type
 * and the name of a field. A proposal is only ever offered; the author takes
 * it over with a click.
 */
import type { FieldFormat, FieldFormatKind, FieldsOf, KnownField, Screens } from "./model";
import { compact, isNumberType, sourceFields, sources, tables } from "./model";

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

/** An example number in the format: 0.25 for percent, else 26455.43. */
export function formatExample(format: FieldFormat, locale: "de" | "en"): string {
  const { kind, unit, decimals } = format;
  if (kind === "text") return "26455.43";
  const tag = locale === "de" ? "de-DE" : "en-GB";
  const places = decimals === undefined ? {} : { minimumFractionDigits: decimals, maximumFractionDigits: decimals };
  if (kind === "percent") return new Intl.NumberFormat(tag, { style: "percent", maximumFractionDigits: 1, ...places }).format(0.25);
  if (kind === "currency") return new Intl.NumberFormat(tag, { style: "currency", currency: unit ?? DEFAULT_CURRENCY, ...places }).format(26_455.43);
  const text = new Intl.NumberFormat(tag, { maximumFractionDigits: kind === "integer" ? 0 : 2, ...(kind === "integer" ? {} : places) }).format(26_455.43);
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

type Meaning = "code" | "other" | "count" | "percent" | "amount";
/** What the words of a field name say. German compounds carry the meaning at their end. */
const MEANINGS: readonly (readonly [Meaning, RegExp])[] = [
  ["code", /^(?:ids?|uuid|key|no|nr|number|code|sku|ean|iban|bic|zip|postal|postcode|account|phone|fax)$|(?:nummer|nr|konto|plz|postleitzahl|telefon)$/u],
  // Numbers that count nothing, and words that make something else out of an amount ("cost center", "price list").
  ["other", /^(?:year|month|week|day|date|version|center|centre|list|group|type|name|category|currency|status|state|text|note)$|(?:jahr|monat|woche|tag|datum|stelle|liste|gruppe|art|waehrung)$/u],
  ["count", /^(?:count|qty|quantity|pieces|pcs)$|(?:anzahl|menge|stueck|stueckzahl)$/u],
  ["percent", /^(?:percent|percentage|pct|ratio|share)$|(?:prozent|prozentsatz|anteil|quote)$/u],
  ["amount", /^(?:amount|price|costs?|total|sum|revenue|turnover|balance|net|gross|eur|euros?|usd|chf|gbp)$|(?:betrag|preis|kosten|summe|umsatz|saldo|netto|brutto|gebuehr)$/u],
];

/** The last word with a meaning decides: "share price" is a price, "total count" a number of things. */
function meaningOf(text: string): Meaning | undefined {
  const all = words(text);
  if (all[0] === "number" && all[1] === "of") return "count";
  for (const word of [...all].reverse()) {
    const found = MEANINGS.find(([, pattern]) => pattern.test(word));
    if (found !== undefined) return found[0];
  }
  return undefined;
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

/** Whether a field holds shares, which do not add up. */
export function looksLikeShare(field: Named): boolean {
  return means(field, "percent");
}

/** Whether numbers may stand in the field at all. Systems also send amounts as text ("26455.43"). */
function mayHoldNumbers(field: KnownField): boolean {
  return field.type === undefined || isNumberType(field.type) || (field.type === "text" && field.options === undefined);
}

/** The format that suits the field by its type, name and unit words; `undefined` when nothing speaks for one. */
export function proposeFormat(field: KnownField): FieldFormat | undefined {
  if (!mayHoldNumbers(field) || namesOnly(field)) return undefined;
  const meaning = meaningOf(field.label) ?? meaningOf(field.name);
  if (meaning === "percent") return { kind: "percent" };
  if (meaning === "count") return field.type === "text" ? undefined : { kind: "integer" };
  if (meaning !== "amount") return undefined;
  const all = new Set([...words(field.name), ...words(field.label)]);
  const currency = (["CHF", "USD", "GBP"] as const).find((c) => all.has(c.toLowerCase())) ?? DEFAULT_CURRENCY;
  return { kind: "currency", unit: currency };
}

/** A field of the app that a format can be set for. */
export interface FormatField extends KnownField {
  /** Its format can be set but nothing suggests that it needs one (unknown type, a code). */
  readonly quiet: boolean;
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
    if (before === undefined || (before.quiet && !quiet)) found.set(field.name, { ...field, quiet });
  };
  for (const table of tables(screens)) for (const c of table.columns) add({ name: c.name, label: c.label ?? c.name, type: c.type, options: c.options }, true);
  for (const [id, source] of Object.entries(sources(screens))) if (source.kind !== "table") for (const field of sourceFields(screens, id, fieldsOf)) add(field, false);
  // Set for a field nobody describes (typed by the author or the build helper).
  for (const name of Object.keys(screens.formats ?? {})) if (!found.has(name)) found.set(name, { name, label: name, quiet: false });
  return [...found.values()];
}
