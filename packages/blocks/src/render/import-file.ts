/**
 * An import file for another system from the entries of an app table (ADR-0114).
 *
 * The block reads the entries that meet the file's conditions, looks each one
 * up in a source when the file says so and hands the rows to the platform's
 * exporter with the layout the other system expects. Nothing is cut: a file
 * that would miss entries, or rows of the list to look up, is not made at all.
 */
import type { CsvColumnType, CsvLayout, Where } from "@papaia-studio/sdk";

import type { DataScalar, ExportFile, Table } from "../types.js";

/**
 * Most entries in one file. The rows travel in one request to the gateway, whose
 * body limit is about 1 MB: 2,000 entries of ten short columns fit with room.
 */
export const MOST_ENTRIES = 2_000;

type Cell = string | number | boolean | null;

/** What goes to the exporter, and what the person should be told. */
export interface ImportRows {
  readonly columns: readonly string[];
  readonly rows: readonly Readonly<Record<string, Cell>>[];
  readonly layout: CsvLayout;
  /** Entries for which the list to look up holds no row. */
  readonly unmatched: number;
  /** The entries without a match, in the order of `rows`; their looked-up columns would stay empty. */
  readonly missing: readonly Readonly<Record<string, unknown>>[];
  /** Positions in `rows` of the entries without a match. */
  readonly missingAt: readonly number[];
}

/** The file without the entries that have no match in the list to look up. */
export function withoutMissing(made: ImportRows): ImportRows {
  const gone = new Set(made.missingAt);
  return { ...made, rows: made.rows.filter((_, i) => !gone.has(i)), unmatched: 0, missing: [], missingAt: [] };
}

/** The file's conditions as a filter of the store. */
export function whereOf(file: ExportFile): Where {
  return Object.fromEntries((file.only ?? []).map((condition) => [condition.column, condition.value]));
}

/** A cell as the key of a lookup; texts and numbers only. */
function keyOf(value: unknown): string | undefined {
  if (typeof value === "number") return String(value);
  return typeof value === "string" && value.trim() !== "" ? value.trim() : undefined;
}

function cellOf(value: unknown): Cell {
  return typeof value === "string" || typeof value === "number" || typeof value === "boolean" ? value : null;
}

/** How the exporter writes a value of a column of the table. */
function typeOf(table: Table, field: string): CsvColumnType {
  const type = table.columns.find((c) => c.name === field)?.type;
  if (type === "integer" || type === "decimal") return "number";
  if (type === "date" || type === "datetime") return type;
  return "text";
}

/** Whether an entry meets every condition; the store filters too, this keeps a looser answer out. */
function meets(entry: Readonly<Record<string, unknown>>, only: ExportFile["only"]): boolean {
  return (only ?? []).every(({ column, value }: { column: string; value: DataScalar }) => entry[column] === value);
}

/** The rows of the file in its columns, named `c1`, `c2`, …; the headers stand in the layout. */
export function importRows(file: ExportFile, table: Table, entries: readonly Readonly<Record<string, unknown>>[], lookupRows: readonly Readonly<Record<string, unknown>>[] = []): ImportRows {
  const columns = file.columns.map((_, i) => `c${String(i + 1)}`);
  const found = new Map<string, Readonly<Record<string, unknown>>>();
  if (file.lookup !== undefined) {
    for (const row of lookupRows) {
      const key = keyOf(row[file.lookup.field]);
      if (key !== undefined && !found.has(key)) found.set(key, row);
    }
  }
  const missing: Readonly<Record<string, unknown>>[] = [];
  const missingAt: number[] = [];
  const rows = entries
    .filter((entry) => meets(entry, file.only))
    .map((entry, index) => {
      const key = file.lookup === undefined ? undefined : keyOf(entry[file.lookup.column]);
      const looked = key === undefined ? undefined : found.get(key);
      if (file.lookup !== undefined && looked === undefined) {
        missing.push(entry);
        missingAt.push(index);
      }
      return Object.fromEntries(
        file.columns.map((column, i): [string, Cell] => {
          const raw: unknown = column.value ?? (column.field !== undefined ? entry[column.field] : column.lookup !== undefined ? looked?.[column.lookup] : undefined);
          const mapped = column.map !== undefined && (typeof raw === "string" || typeof raw === "number" || typeof raw === "boolean") ? column.map[String(raw)] : undefined;
          return [`c${String(i + 1)}`, mapped ?? cellOf(raw)];
        }),
      );
    });
  const types: Record<string, CsvColumnType> = {};
  file.columns.forEach((column, i) => {
    // A replaced value is the other system's text. A looked-up value is a number only when the
    // source says so: "000123" stays a text with its zeros.
    const key = `c${String(i + 1)}`;
    const numbers = rows.every((row) => row[key] === null || typeof row[key] === "number") && rows.some((row) => typeof row[key] === "number");
    const type = column.map !== undefined ? "text" : column.field !== undefined ? typeOf(table, column.field) : column.lookup !== undefined && numbers ? "number" : "text";
    if (type !== "text") types[key] = type;
  });
  return {
    columns,
    rows,
    unmatched: missing.length,
    missing,
    missingAt,
    layout: {
      delimiter: file.delimiter ?? ";",
      decimal: file.decimal ?? ",",
      date_format: file.dateFormat ?? "dd.mm.yyyy",
      encoding: file.encoding ?? "utf-8",
      header: file.header ?? true,
      headers: file.columns.map((c) => c.header),
      ...(Object.keys(types).length > 0 ? { types } : {}),
    },
  };
}
