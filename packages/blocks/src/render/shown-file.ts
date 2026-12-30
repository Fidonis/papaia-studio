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
import type { Locale, Translate } from "./i18n.js";

/** The most entries a download of only the shown entries names one by one (the store's `in` limit). */
export const MOST_SHOWN = 1_000;

/** A column of the table as the block shows it. */
export interface FileColumnOfTable {
  readonly field: string;
  readonly label: string;
  readonly column: Column | undefined;
}

function typeOf(screens: Pick<ScreensV1, "formats">, c: FileColumnOfTable): CsvColumnType | undefined {
  const type = c.column?.type;
  if (type === "integer" || type === "decimal") return "number";
  if (type === "date" || type === "datetime") return type;
  if (type === undefined) {
    const format = fieldFormat(screens, c.field);
    if (format !== undefined && format.kind !== "text") return "number";
  }
  return undefined;
}

/** The layout of the download in the notation of `locale`. */
export function shownLayout(env: { readonly screens: Pick<ScreensV1, "formats" | "labels">; readonly locale: Locale; readonly t: Translate }, columns: readonly FileColumnOfTable[]): CsvLayout {
  const german = env.locale === "de";
  const types: Record<string, CsvColumnType> = {};
  const labels: Record<string, Record<string, string>> = {};
  for (const c of columns) {
    const type = typeOf(env.screens, c);
    if (type !== undefined) types[c.field] = type;
    const named = env.screens.labels !== undefined && Object.hasOwn(env.screens.labels, c.field) ? env.screens.labels[c.field] : undefined;
    const yesNo = c.column?.type === "boolean" ? { true: env.t("value.yes"), false: env.t("value.no") } : {};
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
