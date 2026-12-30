/** Formatting and aggregation helpers shared by the blocks. */
import type { ColumnType, FieldFormat, KpiAggregate, KpiFormat } from "../types.js";
import { localeTag, type Locale, type MessageKey, type Translate } from "./i18n.js";

export type Value = string | number | boolean | null | undefined | object;
export type DataRow = Readonly<Record<string, Value>>;

/** No-break space between a figure and its unit. */
const NBSP = String.fromCodePoint(0xa0);
const ISO_DATE = /^\d{4}-\d{2}-\d{2}$/u;
const ISO_MONTH = /^\d{4}-\d{2}$/u;
const ISO_DATETIME = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}/u;

/** A number from a cell, or `undefined` when the cell is not numeric. */
export function toNumber(value: Value): number | undefined {
  if (typeof value === "number") return Number.isFinite(value) ? value : undefined;
  if (typeof value === "string" && value.trim() !== "") {
    const n = Number(value);
    return Number.isFinite(n) ? n : undefined;
  }
  return undefined;
}

/** A number that arrives as text with its fraction, as connectors send decimals ("19.00"). */
const DECIMAL_TEXT = /^-?(?:0|[1-9]\d*)\.\d{1,12}$/u;

/** Whether a cell of a field without a known type is shown as a number. */
export function isNumeric(value: Value): boolean {
  return typeof value === "number" || (typeof value === "string" && DECIMAL_TEXT.test(value));
}

/** Whether two values are the same choice; 19 and "19.00" are, two different texts never. */
export function sameValue(a: Value, b: Value): boolean {
  if (typeof a === "object" || typeof b === "object" || a === undefined || b === undefined) return false;
  if (String(a) === String(b)) return true;
  if (typeof a !== "number" && typeof b !== "number") return false;
  const x = toNumber(a);
  return x !== undefined && x === toNumber(b);
}

/**
 * A number as a person writes it: "2.400,5" in German, "2,400.5" in English.
 * The sign of the other language is taken as the decimal sign only when it
 * cannot be a thousands separator ("2.4" in German); everything else that is
 * not certain is refused.
 */
export function parseNumber(text: string, locale: Locale): number | undefined {
  const [group, point] = locale === "de" ? [".", ","] : [",", "."];
  const compact = text.replace(/\s+/gu, "").replace("−", "-");
  const [, sign = "", body = ""] = /^([+-]?)(.*)$/u.exec(compact) ?? [];
  const [whole = "", fraction, ...more] = body.split(point);
  if (more.length > 0 || (fraction !== undefined && !/^\d+$/u.test(fraction))) return undefined;
  const groups = whole.split(group);
  let digits: string;
  if (groups.length === 1 && /^\d+$/u.test(whole)) digits = whole;
  else if (/^[1-9]\d{0,2}$/u.test(groups[0] ?? "") && groups.slice(1).every((g) => /^\d{3}$/u.test(g))) digits = groups.join("");
  else if (fraction === undefined && groups.length === 2 && /^\d+$/u.test(groups[0] ?? "") && /^\d+$/u.test(groups[1] ?? "")) digits = groups.join(".");
  else return undefined;
  const value = Number(`${sign === "-" ? "-" : ""}${digits}${fraction === undefined ? "" : `.${fraction}`}`);
  return Number.isFinite(value) ? value : undefined;
}

/** A stored number as `parseNumber` reads it back, without thousands separators. */
export function editableNumber(value: number, locale: Locale): string {
  // Never in the form 1e-7, which nobody types.
  return new Intl.NumberFormat(localeTag(locale), { useGrouping: false, maximumFractionDigits: 20 }).format(value);
}

/** Sum without the noise of binary fractions: 0.1 + 0.2 is 0.3. */
export function tidy(sum: number): number {
  return Number(sum.toPrecision(14));
}

/** Whether a cell holds something that should be a number but cannot be read as one. */
export function isUnreadable(value: Value): boolean {
  return value !== null && value !== undefined && !(typeof value === "string" && value.trim() === "") && toNumber(value) === undefined;
}

/** Aggregates one field over rows. `count` counts rows. */
export function aggregate(rows: readonly DataRow[], kind: KpiAggregate, field: string | undefined): number | undefined {
  if (kind === "count") return rows.length;
  if (field === undefined) return undefined;
  const numbers = rows.map((r) => toNumber(r[field])).filter((n): n is number => n !== undefined);
  if (numbers.length === 0) return undefined;
  switch (kind) {
    case "sum":
      return tidy(numbers.reduce((a, b) => a + b, 0));
    case "avg":
      // The sum is tidied first, so that the mean does not depend on the order of the numbers.
      return tidy(tidy(numbers.reduce((a, b) => a + b, 0)) / numbers.length);
    case "min":
      return numbers.reduce((a, b) => Math.min(a, b));
    case "max":
      return numbers.reduce((a, b) => Math.max(a, b));
  }
}

/** Formats a key figure. Percent values are ratios (0.25 is 25 %). */
export function formatKpi(value: number, format: KpiFormat, unit: string | undefined, locale: Locale): string {
  const tag = localeTag(locale);
  if (format === "currency") {
    const currency = unit !== undefined && /^[A-Z]{3}$/u.test(unit) ? unit : "EUR";
    return new Intl.NumberFormat(tag, { style: "currency", currency, maximumFractionDigits: Math.abs(value) >= 1000 ? 0 : 2 }).format(value);
  }
  if (format === "percent") {
    return new Intl.NumberFormat(tag, { style: "percent", maximumFractionDigits: 1 }).format(value);
  }
  const text = new Intl.NumberFormat(tag, { maximumFractionDigits: Number.isInteger(value) ? 0 : 2 }).format(value);
  return unit === undefined || unit === "" ? text : `${text}${NBSP}${unit}`;
}

/** How much something changed in percent, without a sign: the words around it say the direction. `undefined` when it rounds to nothing. */
export function formatPercentChange(ratio: number, locale: Locale): string | undefined {
  const rounded = Math.round(Math.abs(ratio) * 1000) / 1000;
  return rounded === 0 ? undefined : new Intl.NumberFormat(localeTag(locale), { style: "percent", maximumFractionDigits: 1 }).format(rounded);
}

export function formatNumber(value: number, locale: Locale): string {
  // Two decimals, but a small rate keeps two significant digits instead of turning into 0.
  const small = value !== 0 && Math.abs(value) < 0.1;
  return new Intl.NumberFormat(localeTag(locale), small ? { maximumSignificantDigits: 2 } : { maximumFractionDigits: 2 }).format(value);
}

/** A decimal that arrived as text: at least two places, zeros at the end beyond them say nothing. */
function formatDecimalText(value: string, locale: Locale): string {
  const digits = Math.max(2, value.slice(value.indexOf(".") + 1).replace(/0+$/u, "").length);
  return new Intl.NumberFormat(localeTag(locale), { minimumFractionDigits: digits, maximumFractionDigits: digits }).format(Number(value));
}

/** A cell that is a number, also as text; other than `toNumber` it takes no notation of programs such as `0x1F`. */
const NUMBER_TEXT = /^[+-]?\d+(?:\.\d+)?(?:e[+-]?\d{1,3})?$/iu;

/** Currency a format without a unit means. */
const DEFAULT_CURRENCY = "EUR";

/**
 * A number in the format of its field (ADR-0097). On an `axis` a format says how
 * many places there may be, not how many there have to be: "€10,000".
 */
export function formatNumberAs(value: number, format: FieldFormat, locale: Locale, axis = false): string {
  const { kind, unit, decimals } = format;
  const places = decimals === undefined ? {} : { minimumFractionDigits: axis ? 0 : decimals, maximumFractionDigits: decimals };
  const write = (options: Intl.NumberFormatOptions): string => new Intl.NumberFormat(localeTag(locale), options).format(value);
  switch (kind) {
    case "currency":
      return write({ style: "currency", currency: unit ?? DEFAULT_CURRENCY, ...(axis ? { minimumFractionDigits: 0 } : {}), ...places });
    case "percent":
      return write({ style: "percent", maximumFractionDigits: 1, ...places });
    case "text":
      return String(value);
    case "integer":
    case "number": {
      const text = kind === "integer" ? write({ maximumFractionDigits: 0 }) : decimals === undefined ? formatNumber(value, locale) : write(places);
      return unit === undefined || unit === "" ? text : `${text}${NBSP}${unit}`;
    }
  }
}

/** A cell in the format of its field; `undefined` when the format says nothing about it (empty, no number). */
export function formatField(value: Value, format: FieldFormat, locale: Locale): string | undefined {
  if (typeof value !== "number" && typeof value !== "string") return undefined;
  if (format.kind === "text") return String(value);
  if (typeof value === "string") {
    if (!NUMBER_TEXT.test(value.trim())) return undefined;
    if (format.kind === "number" && format.decimals === undefined && DECIMAL_TEXT.test(value)) {
      const text = formatDecimalText(value, locale);
      return format.unit === undefined || format.unit === "" ? text : `${text}${NBSP}${format.unit}`;
    }
  }
  const number = toNumber(value);
  return number === undefined ? undefined : formatNumberAs(number, format, locale);
}

function formatDate(text: string, locale: Locale): string {
  const [y, m, d] = text.split("-").map(Number);
  const date = new Date(Date.UTC(y ?? 1970, (m ?? 1) - 1, d ?? 1));
  return new Intl.DateTimeFormat(localeTag(locale), { dateStyle: "medium", timeZone: "UTC" }).format(date);
}

function formatMonth(text: string, locale: Locale): string {
  const [y, m] = text.split("-").map(Number);
  const date = new Date(Date.UTC(y ?? 1970, (m ?? 1) - 1, 1));
  return new Intl.DateTimeFormat(localeTag(locale), { month: "short", year: "numeric", timeZone: "UTC" }).format(date);
}

function formatDateTime(text: string, locale: Locale): string {
  const date = new Date(text);
  return Number.isNaN(date.getTime()) ? text : new Intl.DateTimeFormat(localeTag(locale), { dateStyle: "medium", timeStyle: "short" }).format(date);
}

/** File size in words: bytes, KB or MB in the notation of the language. */
export function fileSize(bytes: number, locale: Locale): string {
  const format = (value: number, digits: number): string => new Intl.NumberFormat(locale === "de" ? "de-DE" : "en-GB", { maximumFractionDigits: digits }).format(value);
  if (bytes < 1024) return `${format(bytes, 0)} B`;
  if (bytes < 1024 * 1024) return `${format(bytes / 1024, 0)} KB`;
  return `${format(bytes / (1024 * 1024), 1)} MB`;
}

/**
 * Text for one cell. With a column type (app tables) the type decides; for
 * data views the value itself does (numbers, ISO dates, booleans).
 */
export function formatCell(value: Value, type: ColumnType | undefined, locale: Locale, t: Translate): string {
  if (value === null || value === undefined || value === "") return "";
  if (type === "photo") return t("value.photo");
  if (type === "file") return t("value.file");
  if (typeof value === "boolean") return t(value ? "value.yes" : "value.no");
  if (typeof value === "number") return formatNumber(value, locale);
  if (typeof value === "object") return JSON.stringify(value);
  if ((type === "date" || type === undefined) && ISO_DATE.test(value)) return formatDate(value, locale);
  if ((type === "datetime" || type === undefined) && ISO_DATETIME.test(value)) return formatDateTime(value, locale);
  if (type === undefined && DECIMAL_TEXT.test(value)) return formatDecimalText(value, locale);
  const number = type === "integer" || type === "decimal" ? toNumber(value) : undefined;
  return number === undefined ? value : formatNumber(number, locale);
}

/** Label of a chart category (months and dates read as such). */
export function formatCategory(value: Value, locale: Locale, t: Translate): string {
  if (value === null || value === undefined || value === "") return t("chart.empty_label");
  if (typeof value === "string" && ISO_MONTH.test(value)) return formatMonth(value, locale);
  return formatCell(value, undefined, locale, t);
}

export function isDateLike(value: Value): boolean {
  return typeof value === "string" && (ISO_DATE.test(value) || ISO_MONTH.test(value) || ISO_DATETIME.test(value));
}

/** Compares two cells for sorting: numbers numerically, everything else as text. */
export function compareValues(a: Value, b: Value, locale: Locale): number {
  const emptyA = a === null || a === undefined || a === "";
  const emptyB = b === null || b === undefined || b === "";
  if (emptyA || emptyB) return emptyA === emptyB ? 0 : emptyA ? 1 : -1;
  const x = toNumber(a);
  const y = toNumber(b);
  if (x !== undefined && y !== undefined) return x - y;
  const text = (v: Value): string => (typeof v === "object" ? JSON.stringify(v) : String(v));
  return text(a).localeCompare(text(b), localeTag(locale), { numeric: true, sensitivity: "base" });
}

/** What papaia Flow says about a start, by the gateway's reason (ADR-0095). */
const FLOW_REASONS: Readonly<Record<string, MessageKey>> = {
  "gateway.flow_delegation_required": "error.flow_delegation",
  "gateway.flow_not_startable": "error.flow_not_startable",
  "gateway.flow_quota": "error.flow_quota",
  "gateway.flow_input_invalid": "error.flow_input",
  "gateway.flow_sign_in_again": "error.flow_sign_in",
  "gateway.assignee_unknown": "assign.unknown",
  "gateway.assignment_limit": "assign.limit",
  "gateway.entry_changed": "entry.changed",
  "gateway.flow_not_connected": "entry.no_process",
  "gateway.flow_target_missing": "entry.no_process",
};

/** Why a document was not read, by the gateway's reason (ADR-0103). */
const DOCUMENT_REASONS: Readonly<Record<string, MessageKey>> = {
  "gateway.document_no_image_model": "document.no_model",
  "gateway.document_failed": "document.failed",
  "gateway.document_too_long": "document.too_long",
  "gateway.document_too_large": "document.too_large",
};

/** Why a file or an entry was not stored, by the gateway's reason (ADR-0117, ADR-0118). */
const STORAGE_REASONS: Readonly<Record<string, MessageKey>> = {
  "gateway.storage_quota_exceeded": "error.storage_full",
  "gateway.file_type_refused": "error.file_type",
  "gateway.file_unsafe": "error.file_unsafe",
  "gateway.file_too_large": "error.file_too_large",
  "gateway.file_infected": "error.file_infected",
  "gateway.file_scanner_required": "error.file_scanner",
  "gateway.file_scanner_unavailable": "error.file_scanner",
  "gateway.file_not_ready": "error.file_not_ready",
};

/** Plain-language message for an error thrown by the SDK (or anything else). */
export function errorKey(error: unknown, fallback: MessageKey): MessageKey {
  const code = typeof error === "object" && error !== null && "code" in error ? error.code : undefined;
  const messageKey = typeof error === "object" && error !== null && "messageKey" in error ? error.messageKey : undefined;
  // The gateway refuses an export of figures above Data's export limit (STUDIO-DATA-004).
  if (messageKey === "gateway.data_export_refused") return "error.data_export";
  // Writes wait while the platform is being updated.
  if (messageKey === "gateway.platform_update") return "error.update";
  // The entry would be above the person's own clearance: nothing was saved (ADR-0104).
  if (messageKey === "gateway.ifc_store_above_clearance") return "error.above_clearance";
  const reason = typeof messageKey === "string" ? (FLOW_REASONS[messageKey] ?? DOCUMENT_REASONS[messageKey] ?? STORAGE_REASONS[messageKey]) : undefined;
  if (reason !== undefined) return reason;
  switch (code) {
    case "killed":
      return "error.killed";
    case "data_metric":
      return "error.data_metric";
    case "data_unavailable":
      return "error.data_unavailable";
    case "data_withdrawn":
      return "error.data_withdrawn";
    case "data_selection":
      return "error.data_selection";
    case "data_refused":
      return "error.data_refused";
    case "undeclared":
    case "unapproved":
    case "user_forbidden":
    case "author_ceiling":
    case "data_class":
    case "constraint":
    case "forbidden_or_not_found":
      return "error.scope";
    case "rate_limited":
    case "quota_exceeded":
      return "error.rate";
    case "not_embedded":
    case "timeout":
    case "transport_error":
    case "unavailable":
    case "session_expired":
      return "error.offline";
    case "invalid_params":
    case "schema_drift":
      return "error.invalid";
    case "conflict":
      return "error.conflict";
    case "confirmation_required":
      return "error.confirm";
    default:
      return fallback;
  }
}

export function isKilled(error: unknown): boolean {
  return typeof error === "object" && error !== null && "code" in error && error.code === "killed";
}

/** Today as `YYYY-MM-DD` in local time. */
export function localDate(now: Date): string {
  const pad = (n: number): string => String(n).padStart(2, "0");
  return `${String(now.getFullYear())}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`;
}

export type Shift = "early" | "late" | "night";

/** Shift of a moment: early 06–14, late 14–22, night 22–06 (counted to the day it started). */
export function shiftOf(now: Date): { shift: Shift; date: string } {
  const hour = now.getHours();
  if (hour >= 6 && hour < 14) return { shift: "early", date: localDate(now) };
  if (hour >= 14 && hour < 22) return { shift: "late", date: localDate(now) };
  const start = new Date(now);
  if (hour < 6) start.setDate(start.getDate() - 1);
  return { shift: "night", date: localDate(start) };
}

/** Key stored in the `period` column of a checklist row. */
export function periodKey(period: "day" | "shift" | "none", now: Date): string {
  if (period === "none") return "all";
  if (period === "day") return localDate(now);
  const { shift, date } = shiftOf(now);
  return `${date}/${shift}`;
}

export function formatDayLabel(date: string, locale: Locale): string {
  return formatDate(date, locale);
}
