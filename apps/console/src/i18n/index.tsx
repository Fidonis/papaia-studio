/**
 * Internationalisation (German default, English).
 *
 * A deliberately small implementation instead of a framework:
 *
 * - message keys are a TypeScript union derived from the German catalog, so a
 *   typo or a key missing in English is a compile error, and
 *   `test/i18n.test.ts` additionally checks placeholders at runtime;
 * - interpolation replaces `{name}` with plain text only; React escapes it, so
 *   values from the server can never inject markup;
 * - plurals use `Intl.PluralRules` with `{ one, other }` nodes;
 * - reason and check texts (`policy.*`, `check.*`) come from `papaia_studio_core`
 *   via the generated `core-messages.json`, so the console says exactly what
 *   the CLI and the gateway say.
 */
import { createContext, type ReactNode, useContext, useEffect, useMemo, useState } from "react";

import coreMessages from "./core-messages.json";
import { de } from "./de";
import { en } from "./en";
import { frameLanguage } from "../lib/frame";
import { browserLocale, type Locale } from "./locale";

export type { Locale } from "./locale";
export { LOCALES, browserLocale, isLocale, matchLocale } from "./locale";

/** Shape every catalog must have: the German catalog with all leaves widened to string. */
export type Messages = Widen<typeof de>;
export type Widen<T> = { readonly [K in keyof T]: T[K] extends string ? string : Widen<T[K]> };

type Leaves<T, P extends string = ""> = {
  [K in keyof T & string]: T[K] extends string ? `${P}${K}` : Leaves<T[K], `${P}${K}.`>;
}[keyof T & string];

type PluralNodes<T, P extends string = ""> = {
  [K in keyof T & string]: T[K] extends string
    ? never
    : T[K] extends { readonly one: string; readonly other: string }
      ? `${P}${K}`
      : PluralNodes<T[K], `${P}${K}.`>;
}[keyof T & string];

/** Every translatable string key. */
export type MessageKey = Leaves<Messages>;
/** Keys of `{ one, other }` plural nodes. */
export type PluralKey = PluralNodes<Messages>;
/** Interpolation values. */
export type Params = Readonly<Record<string, string | number>>;

export const CATALOGS: Readonly<Record<Locale, Messages>> = { de, en };

const CORE: Readonly<Record<string, Readonly<Record<string, string>>>> = coreMessages;

function lookup(catalog: Messages, key: string): string | undefined {
  let node: unknown = catalog;
  for (const part of key.split(".")) {
    if (typeof node !== "object" || node === null) {
      return undefined;
    }
    node = (node as Record<string, unknown>)[part];
  }
  return typeof node === "string" ? node : undefined;
}

/** Replaces `{name}` placeholders. Unknown placeholders stay visible to surface bugs in tests. */
export function interpolate(template: string, params?: Params): string {
  if (params === undefined) {
    return template;
  }
  return template.replace(/\{([a-zA-Z0-9_]+)\}/gu, (match, name: string) => {
    const value = params[name];
    return value === undefined ? match : String(value);
  });
}

/** Translation functions bound to one locale. Usable outside React (tests, error mapping). */
export interface Translator {
  readonly locale: Locale;
  readonly t: (key: MessageKey, params?: Params) => string;
  /**
   * Text for `${prefix}.${value}` where `value` comes from the server (a state,
   * a kind, a level). Falls back to the raw value, so a value the console does
   * not know yet is still shown instead of an empty label.
   */
  readonly label: (prefix: string, value: string, params?: Params) => string;
  readonly tp: (key: PluralKey, count: number, params?: Params) => string;
  /** Text for a `policy.*` / `check.*` key from `papaia_studio_core`, or a generic fallback. */
  readonly core: (messageKey: string | null | undefined) => string;
  readonly date: (value: string | Date) => string;
  readonly dateTime: (value: string | Date) => string;
  readonly number: (value: number) => string;
  /** Percentage of a ratio (0.25 → "25 %"). */
  readonly percent: (ratio: number, maximumFractionDigits?: number) => string;
  /** Compact number for KPI tiles ("1.2K" / "1.234"). */
  readonly compact: (value: number) => string;
  /** "3 hours ago" / "in 2 days", relative to `now` (default: the current time). */
  readonly relativeTime: (value: string | Date, now?: Date) => string;
  /** Locale-aware list: "a, b and c" / "a, b und c". */
  readonly list: (items: readonly string[], type?: "conjunction" | "disjunction") => string;
}

const RELATIVE_UNITS: readonly (readonly [Intl.RelativeTimeFormatUnit, number])[] = [
  ["year", 365 * 24 * 3600],
  ["month", 30 * 24 * 3600],
  ["week", 7 * 24 * 3600],
  ["day", 24 * 3600],
  ["hour", 3600],
  ["minute", 60],
  ["second", 1],
];

/** Creates a {@link Translator} for `locale`. */
export function createTranslator(locale: Locale): Translator {
  const catalog = CATALOGS[locale];
  const plural = new Intl.PluralRules(locale);
  const dateFmt = new Intl.DateTimeFormat(locale, { dateStyle: "medium" });
  const dateTimeFmt = new Intl.DateTimeFormat(locale, { dateStyle: "medium", timeStyle: "short" });
  const numberFmt = new Intl.NumberFormat(locale);
  const compactFmt = new Intl.NumberFormat(locale, { notation: "compact", maximumFractionDigits: 1 });
  const relativeFmt = new Intl.RelativeTimeFormat(locale, { numeric: "auto" });
  const toDate = (value: string | Date): Date => (typeof value === "string" ? new Date(value) : value);

  const t = (key: MessageKey, params?: Params): string =>
    interpolate(lookup(catalog, key) ?? lookup(CATALOGS.de, key) ?? "", params);

  return {
    locale,
    t,
    label: (prefix, value, params) => {
      const text = lookup(catalog, `${prefix}.${value}`) ?? lookup(CATALOGS.de, `${prefix}.${value}`);
      return text === undefined ? value : interpolate(text, params);
    },
    tp: (key, count, params) => {
      const rule = plural.select(count);
      const text = lookup(catalog, `${key}.${rule}`) ?? lookup(catalog, `${key}.other`) ?? "";
      return interpolate(text, { count: numberFmt.format(count), ...params });
    },
    core: (messageKey) => {
      if (messageKey !== null && messageKey !== undefined) {
        const text = CORE[locale]?.[messageKey];
        if (text !== undefined) {
          return text;
        }
      }
      return t("errors.generic");
    },
    date: (value) => {
      const d = toDate(value);
      return Number.isNaN(d.getTime()) ? "" : dateFmt.format(d);
    },
    dateTime: (value) => {
      const d = toDate(value);
      return Number.isNaN(d.getTime()) ? "" : dateTimeFmt.format(d);
    },
    number: (value) => numberFmt.format(value),
    percent: (ratio, maximumFractionDigits = 0) =>
      new Intl.NumberFormat(locale, { style: "percent", maximumFractionDigits }).format(ratio),
    compact: (value) => compactFmt.format(value),
    relativeTime: (value, now = new Date()) => {
      const d = toDate(value);
      if (Number.isNaN(d.getTime())) return "";
      const seconds = (d.getTime() - now.getTime()) / 1000;
      const abs = Math.abs(seconds);
      for (const [unit, size] of RELATIVE_UNITS) {
        if (abs >= size || unit === "second") {
          return relativeFmt.format(Math.round(seconds / size), unit);
        }
      }
      return "";
    },
    list: (items, type = "conjunction") => new Intl.ListFormat(locale, { style: "long", type }).format(items),
  };
}

type I18nContextValue = Translator;

const I18nContext = createContext<I18nContextValue | undefined>(undefined);

export interface I18nProviderProps {
  readonly defaultLocale: Locale;
  readonly children: ReactNode;
}

/**
 * Provides translations and keeps `<html lang>` in sync (WCAG 3.1.1).
 *
 * The language is the frame's (the platform's setting or the browser's, in
 * the first byte; PLT-28). The console keeps none of its own: no switch, no
 * browser storage, and the identity provider's locale claim is no source
 * (RE-08). Outside the frame (the Vite dev entry) the browser decides.
 */
export function I18nProvider({ defaultLocale, children }: I18nProviderProps): ReactNode {
  const [locale] = useState<Locale>(() => frameLanguage() ?? browserLocale() ?? defaultLocale);

  useEffect(() => {
    document.documentElement.lang = locale;
  }, [locale]);

  const value = useMemo<I18nContextValue>(() => createTranslator(locale), [locale]);
  return <I18nContext.Provider value={value}>{children}</I18nContext.Provider>;
}

/** Access to translations. */
export function useI18n(): I18nContextValue {
  const value = useContext(I18nContext);
  if (value === undefined) {
    throw new Error("useI18n must be used inside <I18nProvider>");
  }
  return value;
}
