/**
 * Client-side report files (CSV and JSON) for administrators.
 *
 * Why CSV cells are neutralised: a report is opened in a spreadsheet, and a
 * cell that starts with `=`, `+`, `-`, `@`, a tab or a carriage return is
 * evaluated as a formula there ("CSV injection"). App names, group names and
 * reasons come from other people, so every such cell is prefixed with an
 * apostrophe, as the platform exporter does on the server (spec §9).
 *
 * The file is built from data the console already shows; nothing is fetched
 * for it, and nothing leaves the browser except as the file the user saves.
 */

/** A column of a CSV report. */
export interface CsvColumn<Row> {
  readonly header: string;
  readonly value: (row: Row) => string | number | boolean | null | undefined;
}

const FORMULA_START = /^[=+\-@\t\r]/u;

/** One CSV cell: quoted when needed, formulas neutralised. */
export function csvCell(value: string | number | boolean | null | undefined): string {
  if (value === null || value === undefined) return "";
  let text = String(value);
  if (typeof value === "string" && FORMULA_START.test(text)) text = `'${text}`;
  return /[",\n\r;]/u.test(text) ? `"${text.replace(/"/gu, '""')}"` : text;
}

/** CSV text (RFC 4180, CRLF line ends) with a header row. */
export function toCsv<Row>(rows: readonly Row[], columns: readonly CsvColumn<Row>[]): string {
  const lines = [columns.map((c) => csvCell(c.header)).join(",")];
  for (const row of rows) lines.push(columns.map((c) => csvCell(c.value(row))).join(","));
  return `${lines.join("\r\n")}\r\n`;
}

/** Saves `content` as a file through a temporary object URL. */
export function saveFile(name: string, content: string, type: "text/csv" | "application/json" | "application/yaml"): void {
  // A byte-order mark lets spreadsheet programs detect UTF-8 (umlauts in names).
  const body = type === "text/csv" ? `\uFEFF${content}` : content;
  const url = URL.createObjectURL(new Blob([body], { type: `${type};charset=utf-8` }));
  const link = document.createElement("a");
  link.href = url;
  link.download = safeFileName(name);
  link.rel = "noopener";
  link.click();
  URL.revokeObjectURL(url);
}

/** Saves `data` as pretty-printed JSON. */
export function saveJson(name: string, data: unknown): void {
  saveFile(name, `${JSON.stringify(data, null, 2)}\n`, "application/json");
}

/** File names from server values: only safe characters, bounded length. */
export function safeFileName(name: string): string {
  const cleaned = name.replace(/[^A-Za-z0-9._-]+/gu, "-").replace(/^-+|-+$/gu, "");
  return (cleaned === "" ? "report" : cleaned).slice(0, 120);
}

/** `YYYY-MM-DD` of `now`, for file names. */
export function stamp(now: Date = new Date()): string {
  return now.toISOString().slice(0, 10);
}
