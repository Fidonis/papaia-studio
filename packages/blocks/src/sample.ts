/**
 * An in-memory `StudioClient` with plausible, synthetic sample rows, for the
 * builder's instant preview. Store writes stay in memory; nothing leaves the
 * page. Sample values are generated deterministically from the screens, so the
 * preview does not jump between renders.
 */
import type {
  Assignee,
  AssignmentState,
  CapturedDocument,
  StoredFile,
  CapturedPhoto,
  DocumentFieldRequest,
  DocumentReading,
  DocumentReadRequest,
  EntryState,
  ExportRequest,
  ExportResult,
  FlowRunItem,
  JsonValue,
  Row,
  Scalar,
  StoreAggregateQuery,
  StoreAggregateResult,
  StoreCountResult,
  StoreFigures,
  PersonMark,
  StoreInsertResult,
  StoreQueryOptions,
  StoreQueryResult,
  StudioClient,
  Where,
} from "@papaia-studio/sdk";

import { localDate, tidy, toNumber } from "./render/format.js";
import { cellDate, isoDay as dayOf, periodStart } from "./render/periods.js";
import type { Block, Column, ScreensV1, Source, StatusRule, ToolSource } from "./types.js";

export interface SampleClientOptions {
  /** Rows per data view name; views without an entry get generated rows. */
  viewSamples?: Record<string, object[]>;
  /** Fields of the entries a function answers with, by `connector/tool`, when they are known. */
  toolFields?: Readonly<Record<string, readonly Column[]>>;
  /** Language of the generated sample words; English when left out. */
  locale?: "de" | "en";
}

const SAMPLE_ROWS = 8;
const VIEW_ROWS = 12;
/** Rows of a source that is shown over time: enough to fill about four months. */
const PERIOD_ROWS = 36;

/** Small deterministic generator (mulberry32) so that previews are stable. */
function random(seed: number): () => number {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

function seedOf(text: string): number {
  let hash = 2166136261;
  for (let i = 0; i < text.length; i += 1) {
    hash = Math.imul(hash ^ text.charCodeAt(i), 16777619);
  }
  return hash >>> 0;
}

function isoDay(daysAgo: number): string {
  const date = new Date();
  date.setDate(date.getDate() - daysAgo);
  return `${String(date.getFullYear())}-${String(date.getMonth() + 1).padStart(2, "0")}-${String(date.getDate()).padStart(2, "0")}`;
}

function isoMonth(monthsAgo: number): string {
  const date = new Date();
  date.setDate(1);
  date.setMonth(date.getMonth() - monthsAgo);
  return `${String(date.getFullYear())}-${String(date.getMonth() + 1).padStart(2, "0")}`;
}

interface Words {
  readonly status: readonly string[];
  readonly group: readonly string[];
  readonly name: readonly string[];
  readonly company: readonly string[];
  readonly text: readonly string[];
  readonly long: readonly string[];
}

/** Invented companies in the manner of the demo connector. */
const COMPANIES: readonly string[] = ["Kranich Logistik Demo GmbH", "Ahornblatt Handel Demo GmbH", "Bergquell Lebensmittel Demo GmbH", "Lindengrund Bau Demo GmbH", "Sonnenhang Maschinenbau Demo GmbH", "Silberau Elektrotechnik Demo GmbH"];

const WORDS_BY_LOCALE: Readonly<Record<"de" | "en", Words>> = {
  en: {
    status: ["open", "in progress", "done"],
    group: ["North", "South", "East", "West"],
    name: ["Sample A", "Sample B", "Sample C", "Sample D", "Sample E", "Sample F"],
    company: COMPANIES,
    text: ["Example entry", "Second example", "Another example", "Test entry", "Demo value", "Preview entry"],
    long: ["This is sample text for the preview.", "Sample rows disappear once real data is connected.", "A longer note, written only for the preview."],
  },
  de: {
    status: ["offen", "in Arbeit", "erledigt"],
    group: ["Nord", "Süd", "Ost", "West"],
    name: ["Beispiel A", "Beispiel B", "Beispiel C", "Beispiel D", "Beispiel E", "Beispiel F"],
    company: COMPANIES,
    text: ["Beispieleintrag", "Zweites Beispiel", "Weiteres Beispiel", "Testeintrag", "Demowert", "Vorschaueintrag"],
    long: ["Das ist ein Beispieltext für die Vorschau.", "Beispielzeilen verschwinden, sobald echte Daten verbunden sind.", "Eine längere Notiz, nur für die Vorschau geschrieben."],
  },
};

/** What the blocks do with a field, so that the sample values fit. */
interface FieldUse {
  date?: true;
  number?: true;
  /** Running text (the body of a document or a page, an answer). */
  text?: true;
  /** A list of titles (the sources of an answer). */
  list?: true;
  rules?: readonly StatusRule[];
}

/** Days before today for row `i` of a source shown over time: slightly denser towards today, so that a trend is visible. */
function daysAgo(i: number): number {
  return Math.round(i * 2.6 + (i * i) / 60);
}

/** Values around the limits of ordered status rules, so that the preview shows more than one state. */
function ruledNumber(rules: readonly StatusRule[] | undefined, rnd: () => number): number | undefined {
  const limits = (rules ?? []).flatMap((rule) => (rule.op !== "eq" && typeof rule.value === "number" ? [Math.abs(rule.value)] : []));
  if (limits.length === 0) return undefined;
  return Math.round(rnd() * Math.max(...limits, 1) * 1.4);
}

/** A plausible value for a field of a data view, for what the blocks do with it. */
function usedValue(field: string, use: FieldUse, i: number, rnd: () => number, w: Words, periods: boolean): JsonValue {
  if (use.date === true) {
    return isoDay(periods ? daysAgo(i) : (VIEW_ROWS - 1 - i) * 3);
  }
  if (use.text === true) return w.long[i % w.long.length] ?? "";
  if (use.list === true) return [w.name[i % w.name.length] ?? "", w.name[(i + 1) % w.name.length] ?? ""];
  const ruled = ruledNumber(use.rules, rnd);
  if (ruled !== undefined) return ruled;
  const named = use.rules?.filter((rule) => rule.op === "eq") ?? [];
  if (named.length > 0) return named[i % named.length]?.value ?? null;
  // Months and days of `viewValue` count back from the last of VIEW_ROWS rows.
  const value = viewValue(field, i % VIEW_ROWS, rnd, w);
  return use.number === true && typeof value !== "number" ? Math.round(10 + rnd() * 490) : value;
}

/** A plausible value for a field of a data view, chosen by its name. */
function viewValue(field: string, i: number, rnd: () => number, w: Words): JsonValue {
  const f = field.toLowerCase();
  if (/month|monat/u.test(f)) return isoMonth(VIEW_ROWS - 1 - i);
  if (/date|day|datum|_on$|_at$|tag/u.test(f)) return isoDay((VIEW_ROWS - 1 - i) * 3);
  if (/rate|ratio|share|percent|quote|anteil/u.test(f)) return Math.round(rnd() * 100) / 100;
  if (/count|qty|quantity|number|anzahl|menge|^n$/u.test(f)) return 1 + Math.floor(rnd() * 80);
  if (/amount|revenue|sum|total|price|cost|value|betrag|umsatz|wert|kosten|preis/u.test(f)) return Math.round(500 + rnd() * 19500);
  if (/status|state/u.test(f)) return w.status[i % w.status.length] ?? "open";
  if (/region|area|bereich|line|linie|category|kategorie|type|typ|team|department|abteilung|group|gruppe/u.test(f)) return w.group[i % w.group.length] ?? "North";
  if (/customer|kunde|supplier|lieferant|company|firma/u.test(f)) return w.company[i % w.company.length] ?? "Demo GmbH";
  if (/name|title|titel|subject|betreff/u.test(f)) return w.name[i % w.name.length] ?? "Sample";
  return `${field} ${String(i + 1)}`;
}

/** A plausible value for a column of an app table, chosen by its type. */
function columnValue(column: Column, i: number, rnd: () => number, w: Words, periods: boolean, use: FieldUse): JsonValue {
  const ruled = column.type === "integer" || column.type === "decimal" ? ruledNumber(use.rules, rnd) : undefined;
  if (ruled !== undefined) return ruled;
  switch (column.type) {
    case "integer":
      return 1 + Math.floor(rnd() * 40);
    case "decimal":
      return Math.round((50 + rnd() * 4950) * 100) / 100;
    case "boolean":
      return i % 3 !== 0;
    case "date":
      return isoDay(periods ? daysAgo(i) : i * 2 + 1);
    case "datetime":
      return new Date(Date.now() - (periods ? daysAgo(i) * 24 + 1 : i * 26 + 3) * 3_600_000).toISOString();
    case "choice": {
      const options = column.options ?? [];
      // A field with rules shows every state, one after the other.
      if (use.rules !== undefined && options.length > 0) return options[i % options.length] ?? null;
      return options.length === 0 ? null : (options[(i + Math.floor(rnd() * options.length)) % options.length] ?? null);
    }
    case "photo":
    case "file":
      return null;
    case "longtext":
      return w.long[i % w.long.length] ?? "";
    case "text":
      return column.personal === true ? (w.name[i % w.name.length] ?? "Sample") : viewValueText(column.name, i, w);
  }
}

function viewValueText(name: string, i: number, w: Words): string {
  const value = viewValue(name, i, () => 0.5, w);
  return typeof value === "string" && !value.startsWith(`${name} `) ? value : (w.text[i % w.text.length] ?? "Example");
}

/** What is known from the blocks about the rows of one view or table. */
interface SourceUse {
  readonly fields: Map<string, FieldUse>;
  /** Shown over time: periods, a trend, a date filter or a display. */
  periods: boolean;
}

function readsRows(block: Block): block is Extract<Block, { type: "kpi" | "chart" | "table" | "status" }> {
  return block.type === "kpi" || block.type === "chart" || block.type === "table" || block.type === "status";
}

/** Key of the rows behind a source; a Data metric has no sample rows. */
function rowsKey(source: Source | undefined): string | undefined {
  switch (source?.kind) {
    case "view":
      return `view:${source.view}`;
    case "table":
      return `table:${source.table}`;
    case "tool":
      return `tool:${source.connector}/${source.tool}`;
    default:
      return undefined;
  }
}

/** The answer of a function with `rows` at every place the app's sources look for them. */
function toolAnswer(sources: readonly ToolSource[], rows: readonly Row[]): unknown {
  const paths = [...new Set(sources.flatMap((s) => (s.rows === undefined ? [] : [s.rows])))];
  if (paths.length === 0) return rows;
  const answer: Record<string, unknown> = { rows };
  for (const path of paths) {
    const parts = path.split(".");
    let at = answer;
    for (const part of parts.slice(0, -1)) {
      const next: Record<string, unknown> = {};
      at[part] = at[part] ?? next;
      at = at[part] as Record<string, unknown>;
    }
    at[parts[parts.length - 1] ?? "rows"] = rows;
  }
  return answer;
}

/** Fields the blocks read from each view and table, and what they do with them. */
function sourceUses(screens: ScreensV1): Map<string, SourceUse> {
  const uses = new Map<string, SourceUse>();
  const useOf = (sourceId: string): SourceUse | undefined => {
    const key = rowsKey(screens.sources?.[sourceId]);
    if (key === undefined) return undefined;
    const use = uses.get(key) ?? { fields: new Map<string, FieldUse>(), periods: false };
    uses.set(key, use);
    return use;
  };
  const add = (sourceId: string, field: string | undefined, how: FieldUse = {}): void => {
    const use = useOf(sourceId);
    if (use === undefined || field === undefined) return;
    use.fields.set(field, { ...use.fields.get(field), ...how });
    if (how.date === true) use.periods = true;
  };
  for (const screen of screens.screens) {
    const readers = screen.blocks.filter(readsRows);
    for (const block of readers) {
      const use = useOf(block.source);
      if (use !== undefined && screens.display !== undefined) use.periods = true;
      if (block.type === "kpi") {
        add(block.source, block.field, { number: true });
        add(block.source, block.compare?.field, { date: true });
        add(block.source, block.spark?.field, { date: true });
      } else if (block.type === "chart") {
        add(block.source, block.x, block.dateGroup === undefined ? {} : { date: true });
        add(block.source, block.y, { number: true });
        add(block.source, block.series);
      } else if (block.type === "status") {
        add(block.source, block.labelField);
        add(block.source, block.valueField, { rules: block.rules });
      } else {
        for (const column of block.columns ?? []) add(block.source, column.field);
      }
    }
    for (const block of screen.blocks) {
      if (block.type === "ask") {
        // A question box shows an answer with its sources, not a list of names.
        add(block.source, block.answerField, { text: true });
        add(block.source, block.citationsField, { list: true });
        continue;
      }
      if (block.type !== "documents" && block.type !== "page") continue;
      add(block.source, block.titleField);
      if (block.type === "page") add(block.source, block.field, { text: true });
      else {
        add(block.source, block.textField, { text: true });
        add(block.source, block.dateField, { date: true });
      }
    }
    // The preview cannot know the columns of a view. A filter field that no
    // block of the screen names is taken to be one of them, unless one of the
    // app's own tables has it.
    for (const block of screen.blocks) {
      if (block.type !== "filter") continue;
      for (const { field, control } of block.fields) {
        const how: FieldUse = control === "daterange" ? { date: true } : {};
        const carriers = readers.filter((r) => {
          const source = screens.sources?.[r.source];
          if (source?.kind === "table") return screens.tables?.some((t) => t.name === source.table && t.columns.some((c) => c.name === field)) === true;
          return useOf(r.source)?.fields.has(field) === true;
        });
        for (const reader of carriers.length > 0 ? carriers : readers) add(reader.source, field, how);
      }
    }
  }
  return uses;
}

function meetsAll(row: Row, where: Where | undefined): boolean {
  if (where === undefined) return true;
  return Object.entries(where).every(([column, condition]) => {
    const value = row[column] ?? null;
    if (condition === null || typeof condition !== "object") return value === condition;
    // One operator, or a lower and an upper bound.
    return Object.entries(condition).every(([op, operand]: [string, unknown]) => meets(value, op, operand));
  });
}

function meets(value: JsonValue, op: string, operand: unknown): boolean {
  switch (op) {
    case "eq":
      return value === operand;
    case "ne":
      return value !== operand;
    case "in":
      return Array.isArray(operand) && operand.includes(value);
    case "is_null":
      return (value === null) === operand;
    case "contains":
      return typeof value === "string" && value.toLowerCase().includes(String(operand).toLowerCase());
    default: {
      const order = typeof value === typeof operand && value !== null ? compared(value, operand as string | number) : undefined;
      if (order === undefined) return false;
      return op === "lt" ? order < 0 : op === "lte" ? order <= 0 : op === "gt" ? order > 0 : order >= 0;
    }
  }
}

function compared(a: JsonValue, b: JsonValue): number {
  if (a === b) return 0;
  if (a === null || b === null) return a === null ? 1 : -1;
  return a < b ? -1 : 1;
}

function sampleFigures(rows: readonly Row[], column: string | undefined): StoreFigures {
  const numbers = column === undefined ? [] : rows.map((row) => toNumber(row[column])).filter((n): n is number => n !== undefined);
  const of = (combine: (a: number, b: number) => number): number | null => (numbers.length === 0 ? null : tidy(numbers.reduce(combine)));
  return { rows: rows.length, n: numbers.length, sum: of((a, b) => a + b), min: of(Math.min), max: of(Math.max) };
}

/** The platform's answer to one question about a table, made from the sample rows (ADR-0096). */
function sampleAggregate(all: readonly Row[], { where, column, groupBy = [], limit = 200 }: StoreAggregateQuery): StoreAggregateResult {
  const rows = all.filter((row) => meetsAll(row, where));
  const found = new Map<string, { readonly keys: Scalar[]; readonly rows: Row[] }>();
  for (const row of groupBy.length === 0 ? [] : rows) {
    const keys = groupBy.map(({ column: name, period }): Scalar => {
      const value = row[name] ?? null;
      const date = period === undefined ? undefined : cellDate(value);
      if (period !== undefined) return date === undefined ? null : dayOf(periodStart(date.start, period));
      return typeof value === "object" ? null : value;
    });
    const key = JSON.stringify(keys);
    const group = found.get(key) ?? { keys, rows: [] };
    group.rows.push(row);
    found.set(key, group);
  }
  const latestFirst = groupBy[0]?.period !== undefined;
  const byKeys = (a: readonly Scalar[], b: readonly Scalar[]): number => a.map((key, i) => compared(key, b[i] ?? null) * (latestFirst && i === 0 && key !== null && b[i] !== null ? -1 : 1)).find((order) => order !== 0) ?? 0;
  const groups = [...found.values()].sort((a, b) => (latestFirst ? 0 : b.rows.length - a.rows.length) || byKeys(a.keys, b.keys));
  return { groups: groups.slice(0, limit).map((group) => ({ keys: group.keys, ...sampleFigures(group.rows, column) })), truncated: groups.length > limit, total: sampleFigures(rows, column) };
}

function unsupported(what: string): Error {
  return Object.assign(new Error(`${what} is not available in the preview`), { code: "unsupported", messageKey: "error.unsupported" });
}

/**
 * A made-up reading for the preview: every field but the last is filled, so
 * that an author sees how a value that was not read looks. No model is asked.
 */
function sampleReading({ fields, checks, model, text }: DocumentReadRequest, locale: "de" | "en"): DocumentReading {
  const de = locale === "de";
  const texts = ["LS-20417", de ? "Farben Beispiel KG" : "Example Paints Ltd", de ? "Kunstharzlack rot" : "Synthetic paint, red"];
  let next = 0;
  const value = (f: DocumentFieldRequest): string | number | boolean => {
    switch (f.type) {
      case "integer":
        return 18;
      case "decimal":
        return 486.5;
      case "boolean":
        return true;
      case "date":
        return "2026-12-03";
      case "datetime":
        return "2026-12-03T08:30";
      case "choice":
        return f.options?.[0] ?? "";
      default:
        next += 1;
        return texts[(next - 1) % texts.length] ?? "";
    }
  };
  const note = de
    ? "Farben Beispiel KG\nLIEFERSCHEIN LS-20417\nLieferdatum: 03.12.2026\n1 | Kunstharzlack rot, 20 l | 18 Eimer\nUN 1263 FARBE, 3, II, (D/E)\nGesamtgewicht: 486,5 kg"
    : "Example Paints Ltd\nDELIVERY NOTE LS-20417\nDate: 2026-12-03\n1 | Synthetic paint, red, 20 l | 18 cans\nUN 1263 PAINT, 3, II, (D/E)\nTotal weight: 486.5 kg";
  return {
    pages: [text ?? note],
    complete: true,
    fields: Object.fromEntries(
      fields.map((f, i) => [f.name, i > 0 && i === fields.length - 1 ? { status: "not_read" as const, value: null, inText: null } : { status: "read" as const, value: value(f), inText: true }]),
    ),
    opinions: Object.fromEntries((checks ?? []).map((kind) => [kind, kind === "dangerous_goods" ? ("yes" as const) : ("no" as const)])),
    model,
  };
}

/** Requests for the preview: one of each state people ask about; the block marks them as samples. */
function sampleRuns(): FlowRunItem[] {
  return (["waiting", "approved", "rejected"] as const).map((status, i) => {
    const sent = new Date();
    sent.setDate(sent.getDate() - 1 - 4 * i);
    sent.setHours(9 + i, 15, 0, 0);
    return { runId: `sample-${String(i + 1)}`, startedAt: sent.toISOString(), status };
  });
}

const PEOPLE: readonly [Assignee, Assignee] = [
  { ref: "00000000-0000-4000-9000-000000000001", name: "Anna Beispiel" },
  { ref: "00000000-0000-4000-9000-000000000002", name: "Ben Beispiel" },
];

/** Hand-over states for the preview: every state people ask about, the first entry waits. */
function sampleStates(ids: readonly string[]): EntryState[] {
  const runs = sampleRuns();
  return ids.map((id, i): EntryState => {
    const run = runs[i % (runs.length + 1)];
    return run === undefined ? { id, own: true, status: "open" } : { id, own: true, status: run.status, runId: String(i + 1), at: run.startedAt };
  });
}

/**
 * Creates the preview client. Tables used by checklists start empty (a
 * checklist is filled by ticking); every other table gets sample rows.
 */
export function sampleClient(screens: ScreensV1, opts: SampleClientOptions = {}): StudioClient {
  const words = WORDS_BY_LOCALE[opts.locale ?? "en"];
  const checklistTables = new Set(screens.screens.flatMap((s) => s.blocks).flatMap((b) => (b.type === "checklist" ? [b.table] : [])));
  const uses = sourceUses(screens);
  const tables = new Map<string, Row[]>();
  /** Order in which the rows of a table were added; the first sample row is the newest. */
  const added = new Map<string, number>();
  /** Who holds an entry; the first person is the viewer. */
  const holders = new Map<string, Assignee>();
  const matches = (row: Row, where: Where | undefined): boolean => {
    const { _assigned: whom, ...rest } = where ?? {};
    const holder = holders.get(JSON.stringify(row["id"]));
    return (whom === undefined || (whom === "me" ? holder === PEOPLE[0] : (whom === "nobody") === (holder === undefined))) && meetsAll(row, rest);
  };
  for (const table of screens.tables ?? []) {
    const rnd = random(seedOf(table.name));
    const use = uses.get(`table:${table.name}`);
    const periods = use?.periods === true;
    const rows: Row[] = checklistTables.has(table.name)
      ? []
      : Array.from({ length: periods ? PERIOD_ROWS : SAMPLE_ROWS }, (_, i) => ({
          id: `sample-${table.name}-${String(i + 1)}`,
          ...Object.fromEntries(table.columns.map((c) => [c.name, columnValue(c, i, rnd, words, periods, use?.fields.get(c.name) ?? {})])),
        }));
    // The entries people ask about first: due today and mine, one step further each, some with nobody.
    const steps = table.assignment?.steps ?? [];
    if (steps.length > 0) {
      const due = screens.screens.flatMap((x) => x.blocks).flatMap((b) => (b.type === "assignments" && b.table === table.name && b.dateColumn !== undefined ? [b.dateColumn] : []));
      rows.forEach((row, i) => {
        const set: Record<string, JsonValue> = { ...row };
        steps.forEach((step, n) => {
          if (n >= i % (steps.length + 1)) set[step.column] = null;
          if (step.photo !== undefined) set[step.photo] = null;
        });
        for (const name of due) if (i < 3) set[name] = table.columns.find((c) => c.name === name)?.type === "date" ? localDate(new Date()) : new Date().toISOString();
        rows[i] = set;
        if (i % 4 !== 3) holders.set(JSON.stringify(row["id"]), i < 3 ? PEOPLE[0] : PEOPLE[1]);
      });
    }
    rows.forEach((row, i) => added.set(JSON.stringify(row["id"]), -i));
    tables.set(table.name, rows);
  }
  let nextId = 1;
  let photos = 0;

  const tableRows = (name: string): Row[] => {
    const rows = tables.get(name);
    if (rows === undefined) {
      throw Object.assign(new Error(`unknown table ${name}`), { code: "not_found", messageKey: "error.not_found" });
    }
    return rows;
  };

  const client: StudioClient = {
    data: {
      // Only what the app reads has sample rows; writing functions do nothing here.
      call: <T>(connector: string, tool: string): Promise<T> => {
        const read = Object.values(screens.sources ?? {}).filter((s): s is ToolSource => s.kind === "tool" && s.connector === connector && s.tool === tool);
        if (read.length === 0) return Promise.reject(unsupported("Connector tools"));
        const name = `${connector}/${tool}`;
        const rnd = random(seedOf(name));
        const use = uses.get(`tool:${name}`);
        const periods = use?.periods === true;
        const known = opts.toolFields?.[name] ?? [];
        const names = new Set([...known.map((c) => c.name), ...(use?.fields.keys() ?? [])]);
        if (names.size === 0) for (const field of ["name", "category", "amount", "date"]) names.add(field);
        const rows = Array.from({ length: periods ? PERIOD_ROWS : VIEW_ROWS }, (_, i) =>
          Object.fromEntries(
            [...names].map((field) => {
              const column = known.find((c) => c.name === field);
              const how = use?.fields.get(field) ?? {};
              return [field, column === undefined || column.type === "text" ? usedValue(field, how, i, rnd, words, periods) : columnValue(column, i, rnd, words, periods, how)];
            }),
          ),
        );
        return Promise.resolve(toolAnswer(read, rows) as T);
      },
      view: <T>(name: string): Promise<T> => {
        const given = opts.viewSamples?.[name];
        if (given !== undefined) {
          return Promise.resolve({ rows: given.map((r) => ({ ...r })), truncated: false } as T);
        }
        const rnd = random(seedOf(name));
        const use = uses.get(`view:${name}`);
        const periods = use?.periods === true;
        const names = use === undefined || use.fields.size === 0 ? ["name", "category", "amount", "date"] : [...use.fields.keys()];
        const rows = Array.from({ length: periods ? PERIOD_ROWS : VIEW_ROWS }, (_, i) => Object.fromEntries(names.map((f) => [f, usedValue(f, use?.fields.get(f) ?? {}, i, rnd, words, periods)])));
        return Promise.resolve({ columns: names, rows, truncated: false } as T);
      },
      // Figures of Data are read only with the viewer's identity: the preview
      // never invents them and says where they come from instead.
      metric: () => Promise.reject(Object.assign(new Error("figures of a Data metric are read by the dashboard runtime"), { code: "data_metric" })),
    },
    llm: {
      chat: () => Promise.reject(unsupported("The language model")),
      stream: () => {
        throw unsupported("The language model");
      },
    },
    store: {
      query: <R extends Row = Row>(table: string, q: StoreQueryOptions = {}): Promise<StoreQueryResult<R>> => {
        try {
          let rows = tableRows(table).filter((r) => matches(r, q.where));
          for (const order of [...(q.orderBy ?? [])].reverse()) {
            rows = [...rows].sort((a, b) => {
              const x = a[order.column] ?? null;
              const y = b[order.column] ?? null;
              const cmp = x === y ? 0 : x === null ? -1 : y === null ? 1 : x < y ? -1 : 1;
              return order.direction === "desc" ? -cmp : cmp;
            });
          }
          if (q.newestFirst === true) {
            const place = (row: Row): number => added.get(JSON.stringify(row["id"])) ?? 0;
            rows = rows.sort((a, b) => place(b) - place(a));
          }
          const offset = q.pageToken === undefined ? 0 : Number.parseInt(q.pageToken, 10) || 0;
          const limit = q.limit ?? 100;
          const page = rows.slice(offset, offset + limit).map((r) => ({ ...r }) as R);
          return Promise.resolve({ rows: page, nextPageToken: offset + limit < rows.length ? String(offset + limit) : null });
        } catch (error) {
          return Promise.reject(error instanceof Error ? error : new Error(String(error)));
        }
      },
      aggregate: (table: string, queries: readonly StoreAggregateQuery[]): Promise<readonly StoreAggregateResult[]> => {
        try {
          const rows = tableRows(table);
          return Promise.resolve(queries.map((query) => sampleAggregate(rows, query)));
        } catch (error) {
          return Promise.reject(error instanceof Error ? error : new Error(String(error)));
        }
      },
      insert: (table: string, input: Row | readonly Row[], options): Promise<StoreInsertResult> => {
        try {
          const rows = tableRows(table);
          const list: readonly Row[] = Array.isArray(input) ? input : [input as Row];
          const ids = list.map((row) => {
            const id = `preview-${String(nextId)}`;
            added.set(JSON.stringify(id), nextId);
            nextId += 1;
            rows.push({ ...row, id });
            return id;
          });
          return Promise.resolve(options?.process === undefined ? { ids } : { ids, process: { status: "started", runId: "1" } });
        } catch (error) {
          return Promise.reject(error instanceof Error ? error : new Error(String(error)));
        }
      },
      update: (table: string, where: Where, set: Row): Promise<StoreCountResult> => {
        try {
          const rows = tableRows(table);
          let count = 0;
          rows.forEach((row, i) => {
            if (matches(row, where)) {
              rows[i] = { ...row, ...set };
              count += 1;
            }
          });
          return Promise.resolve({ count });
        } catch (error) {
          return Promise.reject(error instanceof Error ? error : new Error(String(error)));
        }
      },
      delete: (table: string, where: Where): Promise<StoreCountResult> => {
        try {
          const rows = tableRows(table);
          const keep = rows.filter((r) => !matches(r, where));
          const count = rows.length - keep.length;
          rows.splice(0, rows.length, ...keep);
          return Promise.resolve({ count });
        } catch (error) {
          return Promise.reject(error instanceof Error ? error : new Error(String(error)));
        }
      },
      assign: () => Promise.reject(unsupported("Assigning")),
      assignees: () => Promise.resolve({ people: PEOPLE, more: false }),
      assignments: (_table: string, ids: readonly string[]) =>
        Promise.resolve(
          ids.map((id): AssignmentState => {
            const holder = holders.get(JSON.stringify(id));
            const at = new Date(Date.now() - 3_600_000).toISOString();
            const mark = (p: Assignee): PersonMark => ({ me: p === PEOPLE[0], ...p });
            return holder === undefined ? { id, steps: [] } : { id, assignee: mark(holder), steps: [{ kind: "assigned", at, by: mark(PEOPLE[1]), to: mark(holder) }] };
          }),
        ),
    },
    export: {
      create: ((request: ExportRequest): Promise<ExportResult> => {
        const filename = request.filename ?? "export.csv";
        return Promise.resolve({ filename: filename.endsWith(`.${request.format}`) ? filename : `${filename}.${request.format}`, format: request.format, size: 0 });
      }) as StudioClient["export"]["create"],
    },
    egress: {
      send: () => Promise.reject(unsupported("Sending")),
    },
    flow: {
      start: () => Promise.reject(unsupported("Starting a workflow")),
      signal: () => Promise.reject(unsupported("Starting a workflow")),
      run: () => Promise.reject(unsupported("Starting a workflow")),
      runs: () => Promise.resolve(sampleRuns()),
      submit: () => Promise.reject(unsupported("Starting a workflow")),
      submitStep: () => Promise.reject(unsupported("Starting a workflow")),
      entries: (_table: string, ids: readonly string[]) => Promise.resolve(sampleStates(ids)),
    },
    task: {
      context: () => Promise.reject(unsupported("Working on a task")),
      complete: () => Promise.reject(unsupported("Working on a task")),
    },
    media: {
      capturePhoto: (): Promise<CapturedPhoto> => {
        photos += 1;
        return Promise.resolve({ attachmentId: `00000000-0000-4000-8000-${String(photos).padStart(12, "0")}`, width: 640, height: 480, bytes: 0, mime: "image/jpeg" });
      },
      read: () => Promise.resolve(new Blob([], { type: "image/jpeg" })),
      captureDocument: (): Promise<CapturedDocument> => {
        photos += 1;
        return Promise.resolve({ pages: [{ attachmentId: `00000000-0000-4000-8000-${String(photos).padStart(12, "0")}`, width: 1240, height: 1754, bytes: 0, mime: "image/jpeg" }] });
      },
      // The preview never records.
      listen: () => Promise.reject(unsupported("Speech")),
    },
    files: {
      pick: (): Promise<StoredFile> => {
        photos += 1;
        return Promise.resolve({ attachmentId: `00000000-0000-4000-8000-${String(photos).padStart(12, "0")}`, name: "sample.pdf", bytes: 0, mime: "application/pdf", status: "clean" });
      },
      info: (attachmentId: string): Promise<StoredFile> => Promise.resolve({ attachmentId, name: "sample.pdf", bytes: 0, mime: "application/pdf", status: "clean" }),
      // The preview hands out nothing.
      open: () => Promise.reject(unsupported("Downloading")),
    },
    documents: {
      read: (request) => Promise.resolve(sampleReading(request, opts.locale ?? "en")),
    },
    ui: {
      copy: () => Promise.resolve(),
      notify: () => Promise.resolve(),
      setTitle: () => Promise.resolve(),
      navigate: () => Promise.resolve(),
      openLink: () => Promise.resolve(false),
      speak: () => Promise.resolve({ spoken: false }),
    },
    user: {
      me: () => Promise.resolve({ displayName: "Preview", locale: "de-DE" }),
    },
    app: {
      info: () => Promise.resolve({ slug: "preview", name: "Preview", version: "preview", status: "draft" }),
    },
    on: () => () => undefined,
    close: () => undefined,
  };
  return client;
}
