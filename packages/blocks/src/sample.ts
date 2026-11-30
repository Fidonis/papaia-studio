/**
 * An in-memory `StudioClient` with plausible, synthetic sample rows, for the
 * builder's instant preview. Store writes stay in memory; nothing leaves the
 * page. Sample values are generated deterministically from the screens, so the
 * preview does not jump between renders.
 */
import type {
  CapturedPhoto,
  ExportRequest,
  ExportResult,
  JsonValue,
  Row,
  StoreCountResult,
  StoreInsertResult,
  StoreQueryOptions,
  StoreQueryResult,
  StudioClient,
  Where,
} from "@papaia-studio/sdk";

import type { Column, ScreensV1 } from "./types.js";

export interface SampleClientOptions {
  /** Rows per data view name; views without an entry get generated rows. */
  viewSamples?: Record<string, object[]>;
  /** Language of the generated sample words; English when left out. */
  locale?: "de" | "en";
}

const SAMPLE_ROWS = 8;
const VIEW_ROWS = 12;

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
  readonly text: readonly string[];
  readonly long: readonly string[];
}

const WORDS_BY_LOCALE: Readonly<Record<"de" | "en", Words>> = {
  en: {
    status: ["open", "in progress", "done"],
    group: ["North", "South", "East", "West"],
    name: ["Sample A", "Sample B", "Sample C", "Sample D", "Sample E", "Sample F"],
    text: ["Example entry", "Second example", "Another example", "Test entry", "Demo value", "Preview entry"],
    long: ["This is sample text for the preview.", "Sample rows disappear once real data is connected.", "A longer note, written only for the preview."],
  },
  de: {
    status: ["offen", "in Arbeit", "erledigt"],
    group: ["Nord", "Süd", "Ost", "West"],
    name: ["Beispiel A", "Beispiel B", "Beispiel C", "Beispiel D", "Beispiel E", "Beispiel F"],
    text: ["Beispieleintrag", "Zweites Beispiel", "Weiteres Beispiel", "Testeintrag", "Demowert", "Vorschaueintrag"],
    long: ["Das ist ein Beispieltext für die Vorschau.", "Beispielzeilen verschwinden, sobald echte Daten verbunden sind.", "Eine längere Notiz, nur für die Vorschau geschrieben."],
  },
};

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
  if (/name|title|titel|subject|betreff/u.test(f)) return w.name[i % w.name.length] ?? "Sample";
  return `${field} ${String(i + 1)}`;
}

/** A plausible value for a column of an app table, chosen by its type. */
function columnValue(column: Column, i: number, rnd: () => number, w: Words): JsonValue {
  switch (column.type) {
    case "integer":
      return 1 + Math.floor(rnd() * 40);
    case "decimal":
      return Math.round((50 + rnd() * 4950) * 100) / 100;
    case "boolean":
      return i % 3 !== 0;
    case "date":
      return isoDay(i * 2 + 1);
    case "datetime":
      return new Date(Date.now() - (i * 26 + 3) * 3_600_000).toISOString();
    case "choice": {
      const options = column.options ?? [];
      return options.length === 0 ? null : (options[(i + Math.floor(rnd() * options.length)) % options.length] ?? null);
    }
    case "photo":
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

/** Fields the blocks read from each data view. */
function viewFields(screens: ScreensV1): Map<string, string[]> {
  const fields = new Map<string, Set<string>>();
  const sources = screens.sources ?? {};
  const add = (sourceId: string, field: string | undefined): void => {
    const source = sources[sourceId];
    if (source?.kind !== "view") return;
    const set = fields.get(source.view) ?? new Set<string>();
    if (field !== undefined) set.add(field);
    fields.set(source.view, set);
  };
  for (const block of screens.screens.flatMap((s) => s.blocks)) {
    if (block.type === "kpi") {
      add(block.source, block.field);
    } else if (block.type === "chart") {
      add(block.source, block.x);
      add(block.source, block.y);
    } else if (block.type === "table") {
      add(block.source, undefined);
      for (const column of block.columns ?? []) add(block.source, column.field);
    }
  }
  return new Map([...fields.entries()].map(([view, set]) => [view, set.size === 0 ? ["name", "category", "amount", "date"] : [...set]]));
}

function matches(row: Row, where: Where | undefined): boolean {
  if (where === undefined) return true;
  return Object.entries(where).every(([column, condition]) => {
    const value = row[column] ?? null;
    if (condition === null || typeof condition !== "object") return value === condition;
    if ("eq" in condition) return value === condition.eq;
    if ("ne" in condition) return value !== condition.ne;
    if ("lt" in condition) return value !== null && value < condition.lt;
    if ("lte" in condition) return value !== null && value <= condition.lte;
    if ("gt" in condition) return value !== null && value > condition.gt;
    if ("gte" in condition) return value !== null && value >= condition.gte;
    if ("in" in condition) return condition.in.includes(value as never);
    if ("is_null" in condition) return (value === null) === condition.is_null;
    if ("contains" in condition) return typeof value === "string" && value.toLowerCase().includes(condition.contains.toLowerCase());
    return false;
  });
}

function unsupported(what: string): Error {
  return Object.assign(new Error(`${what} is not available in the preview`), { code: "unsupported", messageKey: "error.unsupported" });
}

/**
 * Creates the preview client. Tables used by checklists start empty (a
 * checklist is filled by ticking); every other table gets sample rows.
 */
export function sampleClient(screens: ScreensV1, opts: SampleClientOptions = {}): StudioClient {
  const words = WORDS_BY_LOCALE[opts.locale ?? "en"];
  const checklistTables = new Set(screens.screens.flatMap((s) => s.blocks).flatMap((b) => (b.type === "checklist" ? [b.table] : [])));
  const tables = new Map<string, Row[]>();
  for (const table of screens.tables ?? []) {
    const rnd = random(seedOf(table.name));
    const rows: Row[] = checklistTables.has(table.name)
      ? []
      : Array.from({ length: SAMPLE_ROWS }, (_, i) => ({
          id: `sample-${table.name}-${String(i + 1)}`,
          ...Object.fromEntries(table.columns.map((c) => [c.name, columnValue(c, i, rnd, words)])),
        }));
    tables.set(table.name, rows);
  }
  const fields = viewFields(screens);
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
      call: () => Promise.reject(unsupported("Connector tools")),
      view: <T>(name: string): Promise<T> => {
        const given = opts.viewSamples?.[name];
        if (given !== undefined) {
          return Promise.resolve({ rows: given.map((r) => ({ ...r })), truncated: false } as T);
        }
        const rnd = random(seedOf(name));
        const names = fields.get(name) ?? ["name", "category", "amount", "date"];
        const rows = Array.from({ length: VIEW_ROWS }, (_, i) => Object.fromEntries(names.map((f) => [f, viewValue(f, i, rnd, words)])));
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
          const offset = q.pageToken === undefined ? 0 : Number.parseInt(q.pageToken, 10) || 0;
          const limit = q.limit ?? 100;
          const page = rows.slice(offset, offset + limit).map((r) => ({ ...r }) as R);
          return Promise.resolve({ rows: page, nextPageToken: offset + limit < rows.length ? String(offset + limit) : null });
        } catch (error) {
          return Promise.reject(error instanceof Error ? error : new Error(String(error)));
        }
      },
      insert: (table: string, input: Row | readonly Row[]): Promise<StoreInsertResult> => {
        try {
          const rows = tableRows(table);
          const list: readonly Row[] = Array.isArray(input) ? input : [input as Row];
          const ids = list.map((row) => {
            const id = `preview-${String(nextId++)}`;
            rows.push({ ...row, id });
            return id;
          });
          return Promise.resolve({ ids });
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
      start: () => Promise.reject(unsupported("Starting a process")),
      signal: () => Promise.reject(unsupported("Starting a process")),
      run: () => Promise.reject(unsupported("Starting a process")),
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
    },
    ui: {
      copy: () => Promise.resolve(),
      notify: () => Promise.resolve(),
      setTitle: () => Promise.resolve(),
      navigate: () => Promise.resolve(),
      openLink: () => Promise.resolve(false),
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
