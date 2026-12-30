/**
 * The CSV download of a table block, written the way the table shows it.
 *
 * A spreadsheet opens the file with a double click: the columns carry their
 * labels, choices the texts the app shows for them, and numbers and dates the
 * notation of the person's language (semicolon, decimal comma and
 * `dd.mm.yyyy` in German). The platform's exporter writes it with the layout of
 * an import file (ADR-0114), so numbers stay numbers and every text is still
 * escaped. The plain CSV of `export.create` without a layout stays the
 * machine-readable variant for apps and systems.
 */
import type { CsvColumnType, CsvLayout } from "@papaia-studio/sdk";

import type { Column, ScreensV1 } from "../types.js";
import { fieldFormat } from "./env.js";
import { isNumeric } from "./format.js";
import type { Locale, Translate } from "./i18n.js";

/** The most entries a download of only the shown entries names one by one (the store's `in` limit). */
export const MOST_SHOWN = 1_000;

/** A column of the table as the block shows it. */
export interface FileColumnOfTable {
  readonly field: string;
  readonly label: string;
  readonly column: Column | undefined;
}

const ISO_DATE = /^\d{4}-\d{2}-\d{2}$/u;
const ISO_DATETIME = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}/u;

/** How a column is written: by its type, else by its format, else by its values (columns of views). */
function typeOf(screens: Pick<ScreensV1, "formats">, c: FileColumnOfTable, rows: readonly Readonly<Record<string, unknown>>[]): CsvColumnType | undefined {
  const type = c.column?.type;
  if (type === "integer" || type === "decimal") return "number";
  if (type === "date" || type === "datetime") return type;
  if (type !== undefined) return undefined;
  const format = fieldFormat(screens, c.field);
  if (format !== undefined && format.kind !== "text") return "number";
  const filled = rows.map((row) => row[c.field]).filter((value) => value !== null && value !== undefined && value !== "");
  if (filled.length === 0) return undefined;
  // Decimals of a view often come as text ("-12.50"); the table shows them as numbers. "000123" stays text.
  if (filled.every((value) => isNumeric(value as string | number))) return "number";
  if (!filled.every((value) => typeof value === "string")) return undefined;
  if (filled.every((value) => ISO_DATE.test(value))) return "date";
  return filled.every((value) => ISO_DATETIME.test(value)) ? "datetime" : undefined;
}

/** The layout of the download in the notation of `locale`. */
export function shownLayout(env: { readonly screens: Pick<ScreensV1, "formats" | "labels">; readonly locale: Locale; readonly t: Translate }, columns: readonly FileColumnOfTable[], rows: readonly Readonly<Record<string, unknown>>[] = []): CsvLayout {
  const german = env.locale === "de";
  const types: Record<string, CsvColumnType> = {};
  const labels: Record<string, Record<string, string>> = {};
  for (const c of columns) {
    const type = typeOf(env.screens, c, rows);
    if (type !== undefined) types[c.field] = type;
    const named = env.screens.labels !== undefined && Object.hasOwn(env.screens.labels, c.field) ? env.screens.labels[c.field] : undefined;
    const yesNoColumn = c.column === undefined ? rows.some((row) => typeof row[c.field] === "boolean") : c.column.type === "boolean";
    const yesNo = yesNoColumn ? { true: env.t("value.yes"), false: env.t("value.no") } : {};
    const all = { ...yesNo, ...(named ?? {}) };
    if (Object.keys(all).length > 0) labels[c.field] = all;
  }
  return {
    delimiter: german ? ";" : ",",
    decimal: german ? "," : ".",
    date_format: german ? "dd.mm.yyyy" : "yyyy-mm-dd",
    // With a byte order mark a spreadsheet reads the umlauts right.
    encoding: "utf-8-sig",
    header: true,
    headers: columns.map((c) => c.label),
    ...(Object.keys(types).length > 0 ? { types } : {}),
    ...(Object.keys(labels).length > 0 ? { labels } : {}),
  };
}
