/**
 * The block app as the simple builder edits it (`app.screens.json`, schema
 * `screens.v1.json`, ADR-0058), and the pure edit operations behind the
 * palette, outline, inspector and data tab.
 *
 * Every operation returns a new object (the history keeps the old one) and
 * keeps the file valid against the schema: ids and names follow the schema
 * patterns, a block only points at sources and tables that exist, and a
 * source for an app table is created when a block needs one. The runtime and
 * the server validate again; nothing here is trusted.
 */
import type { ManifestOptions } from "../../../api/types";
import type { ProcessStart } from "../processes/api";
import { DISPLAY_REFUSED_BLOCKS, DISPLAY_REFUSED_OPTIONS, foldPhrase, type ScreensV1 } from "@papaia-studio/blocks";

export const SCREENS_PATH = "app.screens.json";

export type Width = "full" | "half" | "third" | "quarter";
export const WIDTHS: readonly Width[] = ["full", "half", "third", "quarter"];
export type ColumnType = "text" | "longtext" | "integer" | "decimal" | "boolean" | "date" | "datetime" | "choice" | "photo" | "file";
export const COLUMN_TYPES: readonly ColumnType[] = ["text", "longtext", "integer", "decimal", "boolean", "date", "datetime", "choice", "photo", "file"];
export const DATA_CLASSES = ["public", "internal", "partner_contact", "personal", "employee", "confidential", "special", "professional_secret"] as const;
export type DataClass = (typeof DATA_CLASSES)[number];

export interface Column {
  readonly name: string;
  readonly label?: string | undefined;
  readonly type: ColumnType;
  readonly options?: readonly string[] | undefined;
  readonly required?: boolean | undefined;
  readonly personal?: boolean | undefined;
  /** The author's declaration, with the reason, that the column holds no personal data (ADR-0061). */
  readonly notPersonal?: string | undefined;
}

/** One thing the person an entry is assigned to confirms, with the columns for its time and photo. */
export interface AssignmentStep {
  readonly label: string;
  readonly column: string;
  readonly photo?: string | undefined;
}
export interface Table {
  readonly name: string;
  readonly label?: string | undefined;
  readonly class?: DataClass | undefined;
  readonly columns: readonly Column[];
  /** Entries are given to a person who confirms them step by step (ADR-0104). */
  readonly assignment?: { readonly steps: readonly AssignmentStep[] } | undefined;
  /** The author's declaration, with the reason, that the table holds no personal data (ADR-0061). */
  readonly notPersonal?: string | undefined;
}

export type ParamBinding = { readonly from_claim: string } | { readonly value: string | number | boolean };

export type Source =
  | { readonly kind: "view"; readonly view: string; readonly params?: Readonly<Record<string, ParamBinding>> | undefined }
  | { readonly kind: "table"; readonly table: string }
  | ToolSource
  | DataMetricSource;

/**
 * A metric version in papaia Data (S-15): bound by id and version, read-only
 * in Studio. The binding is changed in Data, never here.
 */
export interface DataMetricSource {
  readonly kind: "data";
  readonly metric: { readonly id: string; readonly version: number };
  readonly dimensions?: readonly string[] | undefined;
  readonly filters?: readonly unknown[] | undefined;
}

/** A read-only connector tool, called through the gateway as the person (ADR-0070). */
export interface ToolSource {
  readonly kind: "tool";
  readonly connector: string;
  readonly tool: string;
  readonly args?: Readonly<Record<string, string | number | boolean>> | undefined;
  readonly rows?: string | undefined;
}

export type BlockType = "heading" | "text" | "kpi" | "chart" | "table" | "form" | "checklist" | "custom" | "documents" | "page" | "ask" | "workflow" | "filter" | "status" | "requests" | "document" | "assignments";
/**
 * Block types the palette offers. `custom` needs code and comes from the code
 * view; documents, page and ask need a connector tool and come from the
 * assistant or are switched over in the inspector.
 */
export type PaletteType = Exclude<BlockType, "custom" | "documents" | "page" | "ask">;
export const PALETTE: readonly PaletteType[] = ["heading", "text", "kpi", "chart", "status", "table", "filter", "form", "document", "checklist", "workflow", "requests", "assignments"];

/** Block types the palette offers for this app: a display app only shows data (ADR-0089). */
export function paletteFor(screens: Screens): readonly PaletteType[] {
  return screens.display === undefined ? PALETTE : PALETTE.filter((type) => !(DISPLAY_REFUSED_BLOCKS as readonly string[]).includes(type));
}

/** Calendar periods of comparisons, trend lines and charts. */
export type Period = "day" | "week" | "month" | "quarter" | "year";
export const PERIODS: readonly Period[] = ["day", "week", "month", "quarter", "year"];
export type Scalar = string | number | boolean;

interface BlockBase {
  readonly id: string;
  readonly width?: Width | undefined;
}
export interface HeadingBlock extends BlockBase { readonly type: "heading"; readonly text: string; readonly level?: 1 | 2 }
export interface TextBlock extends BlockBase { readonly type: "text"; readonly text: string }
export interface KpiBlock extends BlockBase {
  readonly type: "kpi";
  readonly source: string;
  readonly label: string;
  readonly aggregate?: "count" | "sum" | "avg" | "min" | "max" | undefined;
  readonly field?: string | undefined;
  readonly format?: "number" | "currency" | "percent" | undefined;
  readonly unit?: string | undefined;
  readonly target?: number | undefined;
  readonly better?: "up" | "down" | "neutral" | undefined;
  readonly compare?: PeriodField | undefined;
  readonly spark?: PeriodField | undefined;
}
/** A date field and the calendar period it is grouped by. */
export interface PeriodField { readonly field: string; readonly period: Period }
export type ChartKind = "bar" | "line" | "pie" | "area" | "donut" | "stacked_bar" | "horizontal_bar";
export const CHART_KINDS: readonly ChartKind[] = ["bar", "horizontal_bar", "stacked_bar", "line", "area", "pie", "donut"];
export interface ChartBlock extends BlockBase {
  readonly type: "chart";
  readonly source: string;
  readonly title?: string | undefined;
  readonly chart?: ChartKind | undefined;
  readonly x: string;
  readonly y?: string | undefined;
  readonly aggregate?: "count" | "sum" | "avg" | undefined;
  readonly series?: string | undefined;
  readonly dateGroup?: Period | undefined;
  readonly limit?: number | undefined;
  readonly drill?: boolean | undefined;
  readonly plan?: string | undefined;
  readonly better?: "up" | "down" | "neutral" | undefined;
}
/** One column of a table with the heading the author gave it. */
export interface TableColumnRef {
  readonly field: string;
  readonly label?: string | undefined;
}
export interface TableBlock extends BlockBase {
  readonly type: "table";
  readonly source: string;
  readonly title?: string | undefined;
  readonly columns?: readonly TableColumnRef[] | undefined;
  readonly search?: boolean | undefined;
  readonly editable?: boolean | undefined;
  readonly export?: boolean | undefined;
  readonly pageSize?: number | undefined;
}
export interface FormField {
  readonly column: string;
  readonly label?: string | undefined;
  readonly help?: string | undefined;
  readonly default?: string | number | boolean | undefined;
}
export interface FormBlock extends BlockBase {
  readonly type: "form";
  readonly table: string;
  readonly title?: string | undefined;
  readonly fields: readonly FormField[];
  readonly submitLabel?: string | undefined;
  readonly successMessage?: string | undefined;
  readonly clearAfterSubmit?: boolean | undefined;
  /** Hands every saved entry over to a process (ADR-0104). */
  readonly process?: FormProcess | undefined;
  readonly offline?: boolean | undefined;
}
export interface FormProcess {
  readonly target: string;
  readonly fields: readonly { readonly name: string; readonly column: string }[];
  readonly link?: string | undefined;
}
export interface ChecklistBlock extends BlockBase {
  readonly type: "checklist";
  readonly table: string;
  readonly title?: string | undefined;
  readonly items: readonly string[];
  readonly period?: "day" | "shift" | "none" | undefined;
  readonly notes?: boolean | undefined;
}
export interface CustomBlock extends BlockBase {
  readonly type: "custom";
  readonly module: string;
  readonly sources?: readonly string[] | undefined;
  readonly tables?: readonly string[] | undefined;
}
export interface DocumentsBlock extends BlockBase {
  readonly type: "documents";
  readonly source: string;
  readonly title?: string | undefined;
  readonly titleField: string;
  readonly textField?: string | undefined;
  readonly dateField?: string | undefined;
  readonly linkField?: string | undefined;
  readonly searchArg?: string | undefined;
  readonly pageSize?: number | undefined;
}
export interface PageBlock extends BlockBase {
  readonly type: "page";
  readonly source: string;
  readonly title?: string | undefined;
  readonly titleField?: string | undefined;
  readonly field: string;
}
export interface AskBlock extends BlockBase {
  readonly type: "ask";
  readonly source: string;
  readonly label?: string | undefined;
  readonly questionArg: string;
  readonly answerField: string;
  readonly citationsField?: string | undefined;
}
export interface WorkflowField {
  readonly name: string;
  readonly label?: string | undefined;
  readonly type: "text" | "longtext" | "number" | "date" | "boolean" | "choice";
  readonly required?: boolean | undefined;
  readonly options?: readonly string[] | undefined;
}
/** Starts a papaia Flow run through a flow egress target (ADR-0071). */
export interface WorkflowBlock extends BlockBase {
  readonly type: "workflow";
  readonly target: string;
  readonly title?: string | undefined;
  readonly label?: string | undefined;
  readonly fields?: readonly WorkflowField[] | undefined;
  readonly successMessage?: string | undefined;
}
/** The person's own requests through a flow egress target, with date and state (ADR-0095). */
export interface RequestsBlock extends BlockBase {
  readonly type: "requests";
  readonly target: string;
  readonly title?: string | undefined;
  /** Lists the entries of this table with the state of their hand-over (ADR-0104). */
  readonly table?: string | undefined;
  readonly labelColumn?: string | undefined;
  readonly columns?: readonly string[] | undefined;
}
/** Entries given to a person: their own to confirm, or all of them to assign (ADR-0104). */
export interface AssignmentsBlock extends BlockBase {
  readonly type: "assignments";
  readonly table: string;
  readonly view: "mine" | "all";
  readonly title?: string | undefined;
  readonly labelColumn?: string | undefined;
  readonly columns?: readonly string[] | undefined;
  readonly dateColumn?: string | undefined;
}
export interface DocumentField {
  readonly column: string;
  readonly label?: string | undefined;
  readonly hint?: string | undefined;
  /** Another field that holds the unit of this number. */
  readonly unitColumn?: string | undefined;
}
/** The customer's own list: articles and their UN numbers. */
export interface DocumentArticles { readonly table: string; readonly articleColumn: string; readonly unColumn: string }
export type DocumentCheckKind = "dangerous_goods" | "hazardous_waste";
export interface DocumentCheck {
  readonly kind: DocumentCheckKind;
  readonly resultColumn?: string | undefined;
  readonly signsColumn?: string | undefined;
  readonly articles?: DocumentArticles | undefined;
}
export type LimitTone = "good" | "warn" | "bad";
export const LIMIT_TONES: readonly LimitTone[] = ["good", "warn", "bad"];
/** A limit of the customer; the first rule that matches decides. */
export interface LimitRule { readonly field: string; readonly op: StatusOp; readonly value: Scalar; readonly unit?: string | undefined; readonly tone: LimitTone; readonly text: string }
export interface DocumentLimits {
  readonly title?: string | undefined;
  readonly rules: readonly LimitRule[];
  readonly resultColumn?: string | undefined;
  readonly reasonColumn?: string | undefined;
}
export const MAX_LIMITS = 40;
/** Own routes are good, a route outside the company is a warning (ADR-0112). */
export type RouteTone = "good" | "warn";
export const ROUTE_TONES: readonly RouteTone[] = ["good", "warn"];
/** A limit of a route: the value lies between `min` and `max`, both included. */
export interface RouteLimit { readonly field: string; readonly max?: number | undefined; readonly min?: number | undefined; readonly unit?: string | undefined }
export interface AcceptanceRoute { readonly name: string; readonly tone: RouteTone; readonly price?: string | undefined; readonly limits: readonly RouteLimit[] }
/** Acceptance routes checked in order; the first one whose limits all hold is named. */
export interface DocumentRoutes {
  readonly title?: string | undefined;
  readonly routes: readonly AcceptanceRoute[];
  readonly resultColumn?: string | undefined;
  readonly routeColumn?: string | undefined;
  readonly reasonColumn?: string | undefined;
}
export const MAX_ROUTES = 8;
/** Fields one document block reads at most, as the gateway takes them. */
export const MAX_DOCUMENT_FIELDS = 56;
export type DocumentInput = "document" | "text" | "both";
export const DOCUMENT_INPUTS: readonly DocumentInput[] = ["document", "text", "both"];
/** Reads a photographed document, a PDF or a dictated text into the columns of a table (ADR-0103). */
export interface DocumentBlock extends BlockBase {
  readonly type: "document";
  readonly title?: string | undefined;
  readonly model: string;
  readonly table: string;
  readonly fields: readonly DocumentField[];
  readonly maxPages?: number | undefined;
  readonly pageColumn?: string | undefined;
  /** Photo columns for the second page and the following ones. */
  readonly morePageColumns?: readonly string[] | undefined;
  readonly textColumn?: string | undefined;
  readonly input?: DocumentInput | undefined;
  readonly checks?: readonly DocumentCheck[] | undefined;
  readonly limits?: DocumentLimits | undefined;
  readonly routes?: DocumentRoutes | undefined;
  readonly submitLabel?: string | undefined;
  readonly successMessage?: string | undefined;
  /** Hands every saved entry over to a process (ADR-0104). */
  readonly process?: FormProcess | undefined;
}
export const MAX_DOCUMENT_PAGES = 8;

export type FilterControl = "select" | "multi" | "daterange" | "search";
export const FILTER_CONTROLS: readonly FilterControl[] = ["select", "multi", "daterange", "search"];
export const DATE_RANGES = ["today", "last_7_days", "last_30_days", "this_month", "this_quarter", "this_year"] as const;
export type FilterDefault = Scalar | readonly Scalar[] | { readonly from?: string | undefined; readonly to?: string | undefined };
export interface FilterField {
  readonly field: string;
  readonly label?: string | undefined;
  readonly control: FilterControl;
  readonly default?: FilterDefault | undefined;
}
/** Choices for everything on the same page; kept in memory only (ADR-0088). */
export interface FilterBlock extends BlockBase {
  readonly type: "filter";
  readonly title?: string | undefined;
  readonly fields: readonly FilterField[];
}
export const MAX_FILTER_FIELDS = 6;

export type StatusOp = "eq" | "gte" | "lte" | "gt" | "lt";
export const STATUS_OPS: readonly StatusOp[] = ["eq", "gte", "gt", "lte", "lt"];
export type StatusTone = "good" | "warn" | "bad" | "neutral";
export const STATUS_TONES: readonly StatusTone[] = ["good", "warn", "bad", "neutral"];
export interface StatusRule { readonly op: StatusOp; readonly value: Scalar; readonly tone: StatusTone; readonly text: string }
/** Entries with a state each; the first rule that matches decides (ADR-0088). */
export interface StatusBlock extends BlockBase {
  readonly type: "status";
  readonly source: string;
  readonly title?: string | undefined;
  readonly labelField: string;
  readonly valueField: string;
  readonly rules: readonly StatusRule[];
  readonly limit?: number | undefined;
}
export const MAX_RULES = 8;
export type Block = FilterBlock | StatusBlock | HeadingBlock | TextBlock | KpiBlock | ChartBlock | TableBlock | FormBlock | ChecklistBlock | CustomBlock | DocumentsBlock | PageBlock | AskBlock | WorkflowBlock | RequestsBlock | DocumentBlock | AssignmentsBlock;

export interface Screen {
  readonly id: string;
  readonly title: string;
  readonly mode?: "normal" | "floor" | undefined;
  /** Leaves the screen out for people without this right on a table; a convenience, not a protection. */
  readonly onlyFor?: { readonly table: string; readonly right: TableRight } | undefined;
  readonly blocks: readonly Block[];
}
export type TableRight = "read" | "insert" | "update" | "delete" | "assign";

/** Makes the app show-only (ADR-0089). */
export interface Display {
  readonly refreshSeconds?: number | undefined;
  readonly rotateSeconds?: number | undefined;
  readonly clock?: boolean | undefined;
  readonly theme?: "auto" | "light" | "dark" | undefined;
}

/** What a voice command does; none of them writes (ADR-0090). */
export type VoiceAction =
  | { readonly kind: "screen"; readonly screen: string }
  | { readonly kind: "filter"; readonly filter: string; readonly field: string; readonly value?: Scalar | undefined }
  | { readonly kind: "reset" }
  | { readonly kind: "refresh" }
  | { readonly kind: "read"; readonly block: string }
  | { readonly kind: "fill"; readonly block: string; readonly column: string };
export interface VoiceCommand { readonly id: string; readonly phrases: readonly string[]; readonly action: VoiceAction }
export interface Voice {
  readonly class?: DataClass | undefined;
  readonly language?: "de" | "en" | undefined;
  readonly commands?: readonly VoiceCommand[] | undefined;
  readonly dictation?: boolean | undefined;
}
export const MAX_COMMANDS = 40;
export const MAX_PHRASES = 8;

/** How the numbers of a field are written. Nothing about the data changes. */
export type FieldFormatKind = "number" | "integer" | "currency" | "percent" | "text";
export const FORMAT_KINDS: readonly FieldFormatKind[] = ["number", "integer", "currency", "percent", "text"];
export interface FieldFormat { readonly kind: FieldFormatKind; readonly unit?: string | undefined; readonly decimals?: number | undefined }

export interface Screens {
  readonly version: 1;
  readonly sources?: Readonly<Record<string, Source>> | undefined;
  readonly tables?: readonly Table[] | undefined;
  readonly screens: readonly Screen[];
  /** What people read instead of a stored value, by field and value. */
  readonly labels?: Readonly<Record<string, Readonly<Record<string, string>>>> | undefined;
  /** How numbers are written, by field name. */
  readonly formats?: Readonly<Record<string, FieldFormat>> | undefined;
  readonly display?: Display | undefined;
  readonly voice?: Voice | undefined;
}

/** The runtime's type for the same document (its own declaration; structurally the same file). */
export function toRuntime(screens: Screens): ScreensV1 {
  return screens as unknown as ScreensV1;
}

export function fromRuntime(screens: ScreensV1): Screens {
  return screens;
}

/** Columns the checklist block expects in its table (schema description of ChecklistBlock). */
export const CHECKLIST_COLUMNS: readonly Column[] = [
  { name: "item", type: "text" },
  { name: "done", type: "boolean" },
  { name: "period", type: "text" },
  { name: "note", type: "longtext" },
];

// --- names -------------------------------------------------------------------

/** `Störgrund (Text)` -> `stoergrund_text`: a schema-valid identifier (`^[a-z][a-z0-9_]*$`). */
export function identifier(text: string, max = 40, fallback = "item"): string {
  const base = text
    .toLowerCase()
    .replace(/ä/gu, "ae")
    .replace(/ö/gu, "oe")
    .replace(/ü/gu, "ue")
    .replace(/ß/gu, "ss")
    .normalize("NFKD")
    .replace(/[̀-ͯ]/gu, "")
    .replace(/[^a-z0-9]+/gu, "_")
    .replace(/^[^a-z]+/u, "")
    .replace(/_+$/u, "")
    .slice(0, max)
    .replace(/_+$/u, "");
  return base === "" ? fallback : base;
}

/** `base`, or `base_2`, `base_3`, ... whichever is not taken. */
export function unique(base: string, taken: Iterable<string>, max = 40): string {
  const used = new Set(taken);
  if (!used.has(base)) return base;
  for (let i = 2; ; i += 1) {
    const suffix = `_${String(i)}`;
    const candidate = `${base.slice(0, max - suffix.length)}${suffix}`;
    if (!used.has(candidate)) return candidate;
  }
}

/** Every block id in the app (block ids are unique across screens). */
export function blockIds(screens: Screens): string[] {
  return screens.screens.flatMap((s) => s.blocks.map((b) => b.id));
}

/** A new block id like `chart`, `chart_2`; block ids allow `-` but we keep to `_`. */
export function newBlockId(screens: Screens, type: string): string {
  return unique(type, blockIds(screens));
}

// --- lookups -----------------------------------------------------------------

export function tables(screens: Screens): readonly Table[] {
  return screens.tables ?? [];
}

export function sources(screens: Screens): Readonly<Record<string, Source>> {
  return screens.sources ?? {};
}

export function findTable(screens: Screens, name: string | undefined): Table | undefined {
  return name === undefined ? undefined : tables(screens).find((t) => t.name === name);
}

export function findBlock(screens: Screens, id: string | undefined): { block: Block; screen: Screen; index: number } | undefined {
  if (id === undefined) return undefined;
  for (const screen of screens.screens) {
    const index = screen.blocks.findIndex((b) => b.id === id);
    const block = screen.blocks[index];
    if (block !== undefined) return { block, screen, index };
  }
  return undefined;
}

/**
 * Fields of company data, as far as the catalog names them: of a view by its
 * name, of a function from the schema of its answer. Empty when nothing is known.
 */
export type FieldsOf = (view: string, source: Source) => readonly (string | KnownField)[];

/** Column names a source offers: the table's columns, or the known fields of a view or function (may be empty). */
export function sourceFields(screens: Screens, sourceId: string | undefined, viewFields: FieldsOf = () => []): readonly KnownField[] {
  const source = sourceId === undefined ? undefined : sources(screens)[sourceId];
  if (source === undefined) return [];
  if (source.kind === "table") return (findTable(screens, source.table)?.columns ?? []).map((c) => ({ name: c.name, label: c.label ?? c.name, type: c.type, options: c.options }));
  if (source.kind === "data") return (source.dimensions ?? []).map((name) => ({ name, label: name }));
  return viewFields(source.kind === "view" ? source.view : "", source).map((field) => (typeof field === "string" ? { name: field, label: field } : field));
}

/** A list of entries in the answer of a function, as the catalog describes it. */
export interface AnswerList {
  /** Dotted path from the answer to the list; empty when the answer is the list. */
  readonly path: string;
  readonly fields: readonly KnownField[];
}

const FIELD_TYPES: Readonly<Record<string, ColumnType>> = { text: "text", number: "decimal", boolean: "boolean", date: "date", datetime: "datetime" };

/** The lists a function answers with; empty when the catalog does not say. */
export function answerLists(options: ManifestOptions | undefined, connector: string, tool: string): readonly AnswerList[] {
  const found = options?.connectors.find((c) => c.name === connector)?.tools.find((x) => x.name === tool);
  // A platform of an older version does not send the lists yet.
  const lists = (found as Partial<NonNullable<typeof found>> | undefined)?.output_lists ?? [];
  // A list under a name the file cannot hold is not offered.
  return lists.filter(({ path }) => path === "" || /^[A-Za-z_]\w{0,63}(?:\.[A-Za-z_]\w{0,63}){0,4}$/u.test(path)).map(({ path, fields }) => ({
    path,
    fields: fields.map((f): KnownField => {
      const options = f.options ?? undefined;
      const type = options === undefined ? (f.type == null ? undefined : FIELD_TYPES[f.type]) : ("choice" as const);
      return { name: f.name, label: f.name, ...(type === undefined ? {} : { type }), ...(options === undefined ? {} : { options }) };
    }),
  }));
}

/** Fields of the entries a function source reads: of the list it names, else of the only one there is. */
export function toolFields(options: ManifestOptions | undefined, source: Source): readonly KnownField[] {
  if (source.kind !== "tool") return [];
  const lists = answerLists(options, source.connector, source.tool);
  const named = lists.find((l) => l.path === (source.rows ?? ""));
  return (named ?? (source.rows === undefined && lists.length === 1 ? lists[0] : undefined))?.fields ?? [];
}

/** Type names administrators use for the columns of a view, next to those of functions. */
const VIEW_TYPES: Readonly<Record<string, ColumnType>> = {
  ...FIELD_TYPES, string: "text", varchar: "text", integer: "integer", int: "integer", bigint: "integer", decimal: "decimal", numeric: "decimal", float: "decimal", double: "decimal", bool: "boolean", timestamp: "datetime", "date-time": "datetime",
};

/** Fields of a company view as the catalog declares them. */
function viewColumns(options: ManifestOptions | undefined, view: string): readonly KnownField[] {
  return (options?.views.find((v) => v.name === view)?.columns ?? []).map((c): KnownField => {
    const type = c.type == null ? undefined : VIEW_TYPES[c.type.toLowerCase()];
    return { name: c.name, label: c.name, ...(type === undefined ? {} : { type }) };
  });
}

/** What the catalog knows about the fields of company data. */
export function catalogFields(options: ManifestOptions | undefined): FieldsOf {
  return (view, source) => (source.kind === "view" ? viewColumns(options, view) : toolFields(options, source));
}

/** A setting of a block that names a field its source does not have. */
export interface UnknownField {
  readonly block: Block;
  readonly field: string;
}

/** Fields the blocks use that their view or function does not return; own tables are checked by the validator. */
export function unknownFields(screens: Screens, fieldsOf: FieldsOf): UnknownField[] {
  return screens.screens.flatMap((s) =>
    s.blocks.flatMap((block) => {
      if (!("source" in block) || sources(screens)[block.source]?.kind === "table") return [];
      const known = new Set(sourceFields(screens, block.source, fieldsOf).map((f) => f.name));
      if (known.size === 0) return [];
      const used =
        block.type === "kpi"
          ? [block.field, block.compare?.field, block.spark?.field]
          : block.type === "chart"
            ? [block.x, block.y, block.series]
            : block.type === "table"
              ? (block.columns ?? []).map((c) => c.field)
              : block.type === "status"
                ? [block.labelField, block.valueField]
                : [];
      return [...new Set(used)].flatMap((field) => (field === undefined || known.has(field) ? [] : [{ block, field }]));
    }),
  );
}

/** Sets or (without `text`) removes what people read instead of a stored value. */
export function setLabel(screens: Screens, field: string, value: string, text: string | undefined): Screens {
  const others = Object.entries(screens.labels?.[field] ?? {}).filter(([key]) => key !== value);
  const mine = Object.fromEntries(text === undefined ? others : [...others, [value, text]]);
  const labels = Object.fromEntries([...Object.entries(screens.labels ?? {}).filter(([name]) => name !== field), ...(Object.keys(mine).length === 0 ? [] : [[field, mine] as const])]);
  return compact({ ...screens, labels: Object.keys(labels).length === 0 ? undefined : labels });
}

/** Sets or (without `format`) removes how the numbers of a field are written. */
export function setFormat(screens: Screens, field: string, format: FieldFormat | undefined): Screens {
  const next = new Map(Object.entries(screens.formats ?? {}));
  if (format === undefined) next.delete(field);
  else next.set(field, compact(format));
  return compact({ ...screens, formats: next.size === 0 ? undefined : Object.fromEntries(next) });
}

/** Removes the formats of fields that no table, view or function of the app has. Kept while a source does not say what it returns. */
export function tidyFormats(screens: Screens, fieldsOf: FieldsOf): Screens {
  if (screens.formats === undefined) return screens;
  const known = new Set(tables(screens).flatMap((t) => t.columns.map((c) => c.name)));
  for (const [id, source] of Object.entries(sources(screens))) {
    if (source.kind === "table") continue;
    const fields = sourceFields(screens, id, fieldsOf);
    if (fields.length === 0) return screens;
    for (const field of fields) known.add(field.name);
  }
  const kept = Object.entries(screens.formats).filter(([name]) => known.has(name));
  return kept.length === Object.keys(screens.formats).length ? screens : compact({ ...screens, formats: kept.length === 0 ? undefined : Object.fromEntries(kept) });
}

/** A field blocks can read, with its type and choices when they are known (own tables). */
export interface KnownField { readonly name: string; readonly label: string; readonly type?: ColumnType; readonly options?: readonly string[] | undefined }

export const isDateType = (type: ColumnType | undefined): boolean => type === "date" || type === "datetime";
export const isNumberType = (type: ColumnType | undefined): boolean => type === "integer" || type === "decimal";

/** Fields of every source the blocks of a page read, each name once: what a filter on that page can use. */
export function screenFields(screens: Screens, screen: Screen, viewFields: FieldsOf = () => []): readonly KnownField[] {
  const found = new Map<string, KnownField>();
  for (const block of screen.blocks) {
    if (!("source" in block)) continue;
    for (const field of sourceFields(screens, block.source, viewFields)) if (field.type !== "photo" && field.type !== "file" && !found.has(field.name)) found.set(field.name, field);
  }
  return [...found.values()];
}

/** The control that suits a field: a choice for known values, a period for dates, else a search. */
export function controlFor(type: ColumnType | undefined): FilterControl {
  if (isDateType(type)) return "daterange";
  return type === "choice" || type === "boolean" ? "select" : "search";
}

/** Blocks that use a source or table (to keep the data tab from removing what is in use). */
export function usages(screens: Screens, ref: { readonly source?: string | undefined; readonly table?: string }): Block[] {
  const tableSources = new Set(Object.entries(sources(screens)).filter(([, s]) => s.kind === "table" && s.table === ref.table).map(([id]) => id));
  return screens.screens.flatMap((s) =>
    s.blocks.filter((b) => {
      if (ref.source !== undefined && "source" in b && b.source === ref.source) return true;
      if (ref.table === undefined) return false;
      if ((b.type === "form" || b.type === "checklist" || b.type === "requests" || b.type === "assignments") && b.table === ref.table) return true;
      if (b.type === "document" && (b.table === ref.table || (b.checks ?? []).some((c) => c.articles?.table === ref.table))) return true;
      if ("source" in b && tableSources.has(b.source)) return true;
      return b.type === "custom" && ((b.tables ?? []).includes(ref.table) || (b.sources ?? []).some((x) => tableSources.has(x)));
    }),
  );
}

// --- edits -------------------------------------------------------------------

function mapScreen(screens: Screens, screenId: string, fn: (screen: Screen) => Screen): Screens {
  return { ...screens, screens: screens.screens.map((s) => (s.id === screenId ? fn(s) : s)) };
}

/** Without keys that are `undefined`: a cleared setting is a missing one, as in the file. */
export function compact<T extends object>(value: T): T {
  return Object.fromEntries(Object.entries(value).filter(([, v]) => v !== undefined)) as T;
}

/** Replaces the block with id `next.id`. */
export function updateBlock(screens: Screens, next: Block): Screens {
  const block = compact(next);
  return tidyVoice({ ...screens, screens: screens.screens.map((s) => ({ ...s, blocks: s.blocks.map((b) => (b.id === block.id ? block : b)) })) });
}

export function removeBlock(screens: Screens, id: string): Screens {
  return tidyVoice({ ...screens, screens: screens.screens.map((s) => ({ ...s, blocks: s.blocks.filter((b) => b.id !== id) })) });
}

/** Inserts `block` into `screenId` at `index` (end when omitted). */
export function insertBlock(screens: Screens, screenId: string, block: Block, index?: number): Screens {
  return mapScreen(screens, screenId, (s) => {
    const blocks = [...s.blocks];
    blocks.splice(index ?? blocks.length, 0, block);
    return { ...s, blocks };
  });
}

/** Moves a block to the end of another screen (the keyboard alternative to dragging it there). */
export function moveBlockToScreen(screens: Screens, id: string, screenId: string): Screens {
  const found = findBlock(screens, id);
  if (found === undefined || found.screen.id === screenId || !screens.screens.some((s) => s.id === screenId)) return screens;
  // Not `removeBlock`: the block stays in the app, and so do the voice commands that use it.
  const without = mapScreen(screens, found.screen.id, (s) => ({ ...s, blocks: s.blocks.filter((b) => b.id !== id) }));
  return insertBlock(without, screenId, found.block);
}

/** Moves a block within its screen to `to` (clamped). */
export function moveBlock(screens: Screens, id: string, to: number): Screens {
  const found = findBlock(screens, id);
  if (found === undefined) return screens;
  return mapScreen(screens, found.screen.id, (s) => {
    const blocks = s.blocks.filter((b) => b.id !== id);
    blocks.splice(Math.max(0, Math.min(to, blocks.length)), 0, found.block);
    return { ...s, blocks };
  });
}

export function updateScreen(screens: Screens, screen: Screen): Screens {
  return mapScreen(screens, screen.id, () => screen);
}

export function addScreen(screens: Screens, title: string): { screens: Screens; id: string } {
  const id = unique(identifier(title, 40, "screen"), screens.screens.map((s) => s.id));
  return { screens: { ...screens, screens: [...screens.screens, { id, title, blocks: [] }] }, id };
}

export function removeScreen(screens: Screens, id: string): Screens {
  if (screens.screens.length <= 1) return screens;
  return tidyVoice({ ...screens, screens: screens.screens.filter((s) => s.id !== id) });
}

export function moveScreen(screens: Screens, id: string, to: number): Screens {
  const from = screens.screens.findIndex((s) => s.id === id);
  const screen = screens.screens[from];
  if (screen === undefined) return screens;
  const list = screens.screens.filter((s) => s.id !== id);
  list.splice(Math.max(0, Math.min(to, list.length)), 0, screen);
  return { ...screens, screens: list };
}

export function upsertTable(screens: Screens, table: Table): Screens {
  const exists = tables(screens).some((t) => t.name === table.name);
  const clean = compact({ ...table, columns: table.columns.map(compact) });
  return { ...screens, tables: exists ? tables(screens).map((t) => (t.name === table.name ? clean : t)) : [...tables(screens), clean] };
}

/** Removes a table and its table sources; callers check {@link usages} first. */
export function removeTable(screens: Screens, name: string, fieldsOf: FieldsOf = () => []): Screens {
  const kept = Object.fromEntries(Object.entries(sources(screens)).filter(([, s]) => !(s.kind === "table" && s.table === name)));
  return withoutLimit(tidyFormats({ ...screens, tables: tables(screens).filter((t) => t.name !== name), sources: kept }, fieldsOf), name);
}

/** Screens limited by a right on a table that is gone, or by `right` when nobody can have it any more, are there for everybody. */
function withoutLimit(screens: Screens, table: string, right?: TableRight): Screens {
  const gone = (s: Screen): boolean => s.onlyFor?.table === table && (right === undefined || s.onlyFor.right === right);
  return { ...screens, screens: screens.screens.map((s) => (gone(s) ? compact({ ...s, onlyFor: undefined }) : s)) };
}

export function newTable(screens: Screens, label: string, columns: readonly Column[] = [{ name: "title", label, type: "text", required: true }]): Table {
  return { name: unique(identifier(label, 40, "table"), tables(screens).map((t) => t.name), 62), label, class: "internal", columns };
}

/** Column names the store keeps for itself: every row has an `id`. */
export const RESERVED_COLUMNS: ReadonlySet<string> = new Set(["id"]);

/** Rank of a data class from public (0) up. */
export function classRank(dataClass: DataClass): number {
  return DATA_CLASSES.indexOf(dataClass);
}

/** The class a table counts with: its own, raised to personal by a personal column (as the manifest derives it). */
export function effectiveClass(table: Table): DataClass {
  const declared = table.class ?? "internal";
  return table.columns.some((c) => c.personal === true) && classRank(declared) < classRank("personal") ? "personal" : declared;
}

export function newColumn(table: Table, label: string, type: ColumnType): Column {
  return { name: unique(identifier(label, 40, "field"), [...table.columns.map((c) => c.name), ...RESERVED_COLUMNS], 62), label, type };
}

/**
 * Adds `column` to table `name` and to every form and document block that saves into it (m1):
 * a new column is a new question in the forms, not a field nobody can fill.
 * Remove it from a form in the inspector when it should not be asked.
 */
export function addColumn(screens: Screens, name: string, column: Column): Screens {
  const table = tables(screens).find((t) => t.name === name);
  if (table === undefined) return screens;
  const next = upsertTable(screens, { ...table, columns: [...table.columns, column] });
  return {
    ...next,
    screens: next.screens.map((s) => ({
      ...s,
      blocks: s.blocks.map((b) => {
        // A photo or a file cannot be read from a document.
        const asks = b.type === "form" || (b.type === "document" && column.type !== "photo" && column.type !== "file");
        return asks && b.table === name && !b.fields.some((f) => f.column === column.name) ? { ...b, fields: [...b.fields, { column: column.name }] } : b;
      }),
    })),
  };
}

/** `block` without a column of table `name`: form fields, what is handed over and what a list shows go with it. */
export function withoutColumn(block: Block, name: string, column: string): Block {
  if (block.type === "form" && block.table === name) {
    return {
      ...block,
      ...(block.fields.length > 1 ? { fields: block.fields.filter((f) => f.column !== column) } : {}),
      ...(block.process === undefined ? {} : { process: { ...block.process, fields: block.process.fields.filter((f) => f.column !== column) } }),
    };
  }
  if (block.type === "document" && block.table === name) {
    const gone = (c: string | undefined): string | undefined => (c === column ? undefined : c);
    const fields = block.fields.filter((f) => f.column !== column);
    const more = block.morePageColumns?.filter((c) => c !== column);
    const { limits, routes, process } = block;
    return compact({
      ...block,
      ...(fields.length === 0 ? {} : withFields(block, fields)),
      pageColumn: gone(block.pageColumn),
      morePageColumns: block.pageColumn === column || more === undefined || more.length === 0 ? undefined : more,
      textColumn: gone(block.textColumn),
      checks: block.checks?.map((c) => compact({ ...c, resultColumn: gone(c.resultColumn), signsColumn: gone(c.signsColumn) })),
      ...(limits === undefined || (limits.resultColumn !== column && limits.reasonColumn !== column) ? {} : { limits: compact({ ...limits, resultColumn: gone(limits.resultColumn), reasonColumn: gone(limits.reasonColumn) }) }),
      ...(routes === undefined || ![routes.resultColumn, routes.routeColumn, routes.reasonColumn].includes(column) ? {} : { routes: compact({ ...routes, resultColumn: gone(routes.resultColumn), routeColumn: gone(routes.routeColumn), reasonColumn: gone(routes.reasonColumn) }) }),
      ...(process === undefined ? {} : { process: { ...process, fields: process.fields.filter((f) => f.column !== column) } }),
    });
  }
  if (block.type === "requests" && block.table === name) {
    const columns = block.columns?.filter((c) => c !== column);
    return compact({ ...block, labelColumn: block.labelColumn === column ? undefined : block.labelColumn, columns: columns === undefined || columns.length === 0 ? undefined : columns });
  }
  if (block.type === "assignments" && block.table === name) {
    const columns = block.columns?.filter((c) => c !== column);
    return compact({
      ...block,
      labelColumn: block.labelColumn === column ? undefined : block.labelColumn,
      dateColumn: block.dateColumn === column ? undefined : block.dateColumn,
      columns: columns === undefined || columns.length === 0 ? undefined : columns,
    });
  }
  return block;
}

// --- assigned entries (ADR-0104) ----------------------------------------------

/** Steps a person can confirm at most (schema of `Table.assignment`). */
export const MAX_STEPS = 5;

/** Columns only the person an entry is assigned to fills. */
export function stepColumns(table: Table | undefined): ReadonlySet<string> {
  return new Set((table?.assignment?.steps ?? []).flatMap((s) => (s.photo === undefined ? [s.column] : [s.column, s.photo])));
}

/** Changes the steps of a table together with their columns; forms never ask for these. */
function withSteps(screens: Screens, name: string, edit: (table: Table, add: (label: string, type: "datetime" | "photo") => string) => readonly AssignmentStep[] | undefined): Screens {
  const table = findTable(screens, name);
  if (table === undefined) return screens;
  let columns = [...table.columns];
  const add = (label: string, type: "datetime" | "photo"): string => {
    const column = newColumn({ ...table, columns }, label, type);
    columns = [...columns, column];
    return column.name;
  };
  const steps = edit(table, add);
  if (steps === undefined) return screens;
  return upsertTable(screens, { ...table, columns, assignment: { steps } });
}

/** The table with steps to confirm; one that has them stays as it is. */
export function ensureAssignment(screens: Screens, name: string, texts: Pick<DefaultTexts, "accepted" | "done">): Screens {
  return withSteps(screens, name, (table, add) =>
    table.assignment === undefined ? [{ label: texts.accepted, column: add(texts.accepted, "datetime") }, { label: texts.done, column: add(texts.done, "datetime") }] : undefined,
  );
}

export function addStep(screens: Screens, name: string, label: string): Screens {
  return withSteps(screens, name, (table, add) => ((table.assignment?.steps.length ?? 0) >= MAX_STEPS ? undefined : [...(table.assignment?.steps ?? []), { label, column: add(label, "datetime") }]));
}

/** What people press; the label of the column with the time follows it. */
export function updateStep(screens: Screens, name: string, index: number, label: string): Screens {
  const step = findTable(screens, name)?.assignment?.steps[index];
  const next = withSteps(screens, name, (table) => table.assignment?.steps.map((s, i) => (i === index ? { ...s, label: label.slice(0, 60) } : s)));
  const table = findTable(next, name);
  return table === undefined || step === undefined ? next : upsertTable(next, { ...table, columns: table.columns.map((c) => (c.name === step.column ? { ...c, label } : c)) });
}

/** The step goes; its columns stay, because they may hold entries. */
export function removeStep(screens: Screens, name: string, index: number): Screens {
  return withSteps(screens, name, (table) => {
    const left = table.assignment?.steps.filter((_, i) => i !== index) ?? [];
    return left.length === 0 ? undefined : left;
  });
}

/** With `label`, the step takes a photo into a column of that name; without, it takes none. */
export function setStepPhoto(screens: Screens, name: string, index: number, label: string | undefined): Screens {
  return withSteps(screens, name, (table, add) => table.assignment?.steps.map((s, i) => (i === index ? compact({ ...s, photo: label === undefined ? undefined : add(label, "photo") }) : s)));
}

/** Nobody is assigned to entries of this table any more; the columns of the steps stay. */
export function removeAssignment(screens: Screens, name: string): Screens {
  const table = findTable(screens, name);
  return table === undefined ? screens : withoutLimit(upsertTable(screens, compact({ ...table, assignment: undefined })), name, "assign");
}

/** Points a block at another table, which then has steps to confirm. */
export function assignTable(screens: Screens, blockId: string, name: string, texts: Pick<DefaultTexts, "accepted" | "done">): Screens {
  const found = findBlock(screens, blockId);
  if (found?.block.type !== "assignments") return screens;
  const next = ensureAssignment(screens, name, texts);
  const date = findTable(next, name)?.columns.find((c) => c.type === "date");
  return updateBlock(next, compact({ ...found.block, table: name, labelColumn: undefined, columns: undefined, dateColumn: date?.name }));
}

/** The source id for app table `table`, creating the source entry when missing. */
export function ensureTableSource(screens: Screens, table: string): { screens: Screens; id: string } {
  const existing = Object.entries(sources(screens)).find(([, s]) => s.kind === "table" && s.table === table);
  if (existing !== undefined) return { screens, id: existing[0] };
  const id = unique(identifier(table, 40, "data"), Object.keys(sources(screens)));
  return { screens: { ...screens, sources: { ...sources(screens), [id]: { kind: "table", table } } }, id };
}

/**
 * The source id for tool `connector/tool`, creating the `sources` entry when
 * missing. `rows` is the path to the list in the answer, when it is known.
 */
export function ensureToolSource(screens: Screens, connector: string, tool: string, rows?: string): { screens: Screens; id: string } {
  const existing = Object.entries(sources(screens)).find(([, s]) => s.kind === "tool" && s.connector === connector && s.tool === tool);
  if (existing !== undefined) return { screens, id: existing[0] };
  const id = unique(identifier(tool, 40, "tool"), Object.keys(sources(screens)));
  return { screens: { ...screens, sources: { ...sources(screens), [id]: { kind: "tool", connector, tool, ...(rows === undefined || rows === "" ? {} : { rows }) } } }, id };
}

/** The source id for data view `view`, creating the `sources` entry when missing. */
export function ensureViewSource(screens: Screens, view: string): { screens: Screens; id: string } {
  const existing = Object.entries(sources(screens)).find(([, s]) => s.kind === "view" && s.view === view);
  if (existing !== undefined) return { screens, id: existing[0] };
  const id = unique(identifier(view, 40, "view"), Object.keys(sources(screens)));
  return { screens: { ...screens, sources: { ...sources(screens), [id]: { kind: "view", view } } }, id };
}

export function setSource(screens: Screens, id: string, source: Source): Screens {
  return { ...screens, sources: { ...sources(screens), [id]: source } };
}

/** Removes a source and the number formats of fields no other source has; callers check {@link usages} first. */
export function removeSource(screens: Screens, id: string, fieldsOf: FieldsOf = () => []): Screens {
  return tidyFormats({ ...screens, sources: Object.fromEntries(Object.entries(sources(screens)).filter(([key]) => key !== id)) }, fieldsOf);
}

/** Any source to bind a new data block to; creates a table when the app has no data yet. */
function anySource(screens: Screens, tableLabel: string): { screens: Screens; id: string } {
  const first = Object.keys(sources(screens))[0];
  if (first !== undefined) return { screens, id: first };
  const existing = tables(screens)[0];
  if (existing !== undefined) return ensureTableSource(screens, existing.name);
  const table = newTable(screens, tableLabel);
  return ensureTableSource(upsertTable(screens, table), table.name);
}

/** Targets of the processes this app starts, each once. */
export function processTargets(screens: Screens): readonly string[] {
  return [...new Set(screens.screens.flatMap((s) => s.blocks).flatMap((b) => (b.type === "workflow" ? [b.target] : (b.type === "form" || b.type === "document") && b.process !== undefined ? [b.process.target] : [])))];
}

/** Labels new blocks and tables get, in the author's language. */
export interface DefaultTexts {
  readonly heading: string;
  readonly text: string;
  readonly kpi: string;
  readonly chart: string;
  readonly table: string;
  readonly form: string;
  readonly checklist: string;
  readonly item: string;
  readonly entries: string;
  readonly submit: string;
  readonly status: string;
  readonly statusGood: string;
  readonly statusOther: string;
  readonly statusHigh: string;
  readonly document?: string;
  /** Alias of a model that reads images; without one the block starts with `default`. */
  readonly imageModel?: string | undefined;
  readonly accepted: string;
  readonly done: string;
}

/** The alias a document block starts with: a model that reads images, best one the author may use. */
export function imageModel(options: ManifestOptions | undefined): string | undefined {
  const reading = (options?.llm_models ?? []).filter((m) => m.images);
  return (reading.find((m) => m.with_data.allowed) ?? reading[0])?.alias;
}

/** Results of a check as the app stores them. */
export const CHECK_RESULTS = ["found", "possible", "none", "unreadable"] as const;
/** Results of the customer's limits as the app stores them. */
export const LIMIT_RESULTS = ["good", "warn", "bad", "undecided"] as const;

/** Columns of a document block that are filled by the block itself, not read from the document. */
export function ownColumns(block: DocumentBlock): ReadonlySet<string> {
  const { limits, routes } = block;
  return new Set([block.pageColumn, ...(block.morePageColumns ?? []), block.textColumn, limits?.resultColumn, limits?.reasonColumn, routes?.resultColumn, routes?.routeColumn, routes?.reasonColumn, ...(block.checks ?? []).flatMap((c) => [c.resultColumn, c.signsColumn])].flatMap((c) => c ?? []));
}

/** Names and labels of what the switches of a document block add to its table. */
export interface DocumentTexts {
  readonly page: string;
  readonly nextPage: (page: number) => string;
  readonly text: string;
  readonly checks: Readonly<Record<DocumentCheckKind, { readonly result: string; readonly signs: string }>>;
  readonly results: Readonly<Record<(typeof CHECK_RESULTS)[number], string>>;
  readonly limit: { readonly result: string; readonly reason: string };
  readonly limitResults: Readonly<Record<(typeof LIMIT_RESULTS)[number], string>>;
  readonly route: { readonly result: string; readonly route: string; readonly reason: string };
}

/** A free column of `type` in the table of `block`, or a new one. A field of the document gives its place up only when others remain. */
function columnFor(screens: Screens, block: DocumentBlock, label: string, column: Omit<Column, "name" | "label">): { readonly screens: Screens; readonly name: string } | undefined {
  const table = findTable(screens, block.table);
  if (table === undefined) return undefined;
  const same = (c: Column): boolean => c.type === column.type && JSON.stringify(c.options ?? []) === JSON.stringify(column.options ?? []);
  const taken = new Set([...ownColumns(block), ...block.fields.map((f) => f.column)]);
  const found = table.columns.find((c) => c.label === label && same(c) && !taken.has(c.name)) ?? (column.type === "photo" ? table.columns.find((c) => same(c) && !taken.has(c.name)) : undefined);
  if (found !== undefined) return { screens, name: found.name };
  const made = { ...newColumn(table, label, column.type), ...column };
  return { screens: upsertTable(screens, { ...table, columns: [...table.columns, made] }), name: made.name };
}

/** Switches the picture of the first page or the copied text on or off. The column stays, with what is in it. */
export function keepOfDocument(screens: Screens, blockId: string, what: "pageColumn" | "textColumn", on: boolean, texts: DocumentTexts): Screens {
  const block = findBlock(screens, blockId)?.block;
  if (block?.type !== "document") return screens;
  if (what === "pageColumn") return keepPages(screens, block, on ? (block.maxPages ?? DEFAULT_DOCUMENT_PAGES) : 0, texts);
  if (!on) return updateBlock(screens, { ...block, [what]: undefined });
  const made = columnFor(screens, block, texts.text, { type: "longtext" });
  return made === undefined ? screens : updateBlock(made.screens, { ...block, [what]: made.name });
}

/** Pages a document block reads when it says nothing about them. */
const DEFAULT_DOCUMENT_PAGES = 4;

/** Keeps the pictures of the first `count` pages, a column each, so that nobody misses the page with the finding. */
function keepPages(screens: Screens, block: DocumentBlock, count: number, texts: DocumentTexts): Screens {
  let next = screens;
  const names: string[] = [];
  const bare = { ...block, pageColumn: undefined, morePageColumns: undefined };
  const before = [block.pageColumn, ...(block.morePageColumns ?? [])];
  for (let page = 0; page < count; page += 1) {
    const kept = before[page];
    if (kept !== undefined) {
      names.push(kept);
      continue;
    }
    const [first, ...more] = names;
    const made = columnFor(next, { ...bare, pageColumn: first, morePageColumns: more }, page === 0 ? texts.page : texts.nextPage(page + 1), { type: "photo" });
    if (made === undefined) return screens;
    next = made.screens;
    names.push(made.name);
  }
  const [first, ...more] = names;
  return updateBlock(next, compact({ ...block, pageColumn: first, morePageColumns: more.length === 0 ? undefined : more }));
}

/** Changes how many pages are read; kept pictures follow, so that every page read is a page kept. */
export function pagesOfDocument(screens: Screens, blockId: string, maxPages: number, texts: DocumentTexts): Screens {
  const block = findBlock(screens, blockId)?.block;
  if (block?.type !== "document") return screens;
  const next = { ...block, maxPages };
  return block.pageColumn === undefined ? updateBlock(screens, next) : keepPages(screens, next, maxPages, texts);
}

/** A choice column for a result, with readable names for its values, and a long text for what led to it. */
function resultColumns(screens: Screens, block: DocumentBlock, labels: { readonly result: string; readonly why: string }, results: Readonly<Record<string, string>>): { readonly screens: Screens; readonly result: string; readonly why: string } | undefined {
  const result = columnFor(screens, block, labels.result, { type: "choice", options: Object.keys(results) });
  if (result === undefined) return undefined;
  const why = columnFor(result.screens, block, labels.why, { type: "longtext" });
  if (why === undefined) return undefined;
  return { screens: Object.entries(results).reduce((s, [value, text]) => setLabel(s, result.name, value, text), why.screens), result: result.name, why: why.name };
}

/** Switches a check on (with its columns and readable results) or off. */
export function checkDocument(screens: Screens, blockId: string, kind: DocumentCheckKind, on: boolean, texts: DocumentTexts): Screens {
  const block = findBlock(screens, blockId)?.block;
  if (block?.type !== "document") return screens;
  const others = (block.checks ?? []).filter((c) => c.kind !== kind);
  if (!on) return updateBlock(screens, { ...block, checks: others.length === 0 ? undefined : others });
  const own = resultColumns(screens, { ...block, checks: others }, { result: texts.checks[kind].result, why: texts.checks[kind].signs }, texts.results);
  if (own === undefined) return screens;
  return updateBlock(own.screens, { ...block, checks: [...others, { kind, resultColumn: own.result, signsColumn: own.why }] });
}

/** A rule for `field` that matches as little as possible until the author sets its value. */
export function newLimit(column: Column, text: string): LimitRule {
  if (isNumberType(column.type)) return { field: column.name, op: "gt", value: 0, tone: "bad", text };
  return { field: column.name, op: "eq", value: column.type === "boolean" ? true : (column.options?.[0] ?? "?"), tone: "warn", text };
}

/** Switches the customer's limits on or off. They start empty: only the author knows them, and until then the result is open. */
export function limitDocument(screens: Screens, blockId: string, on: boolean, texts: DocumentTexts): Screens {
  const block = findBlock(screens, blockId)?.block;
  if (block?.type !== "document") return screens;
  if (!on) return updateBlock(screens, { ...block, limits: undefined, fields: block.fields.map((f) => compact({ ...f, unitColumn: undefined })) });
  const own = resultColumns(screens, block, { result: texts.limit.result, why: texts.limit.reason }, texts.limitResults);
  if (own === undefined) return screens;
  return updateBlock(own.screens, { ...block, limits: { rules: [], resultColumn: own.result, reasonColumn: own.why } });
}

/** The fields a document block reads; limits and units of fields that are gone go too. */
export function withFields(block: DocumentBlock, fields: readonly DocumentField[]): Partial<DocumentBlock> {
  const names = new Set(fields.map((f) => f.column));
  const kept = fields.map((f) => (f.unitColumn === undefined || names.has(f.unitColumn) ? f : compact({ ...f, unitColumn: undefined })));
  const units = new Set(kept.filter((f) => f.unitColumn !== undefined).map((f) => f.column));
  const fit = <T extends { readonly field: string; readonly unit?: string | undefined }>(list: readonly T[]): T[] => list.filter((r) => names.has(r.field)).map((r) => (units.has(r.field) ? r : compact({ ...r, unit: undefined })));
  return {
    fields: kept,
    ...(block.limits === undefined ? {} : { limits: { ...block.limits, rules: fit(block.limits.rules) } }),
    ...(block.routes === undefined ? {} : { routes: { ...block.routes, routes: block.routes.routes.map((r) => ({ ...r, limits: fit(r.limits) })) } }),
  };
}

/** Names the field that holds the unit of `column`, or none; its limits and those of the routes then carry a unit or lose it. */
export function withUnit(block: DocumentBlock, column: string, unitColumn: string | undefined, unit: string): Partial<DocumentBlock> {
  const fields = block.fields.map((f) => (f.column === column ? compact({ ...f, unitColumn }) : f));
  const set = <T extends { readonly field: string; readonly unit?: string | undefined }>(r: T): T => (r.field === column ? compact({ ...r, unit: unitColumn === undefined ? undefined : unit }) : r);
  return {
    fields,
    ...(block.limits === undefined ? {} : { limits: { ...block.limits, rules: block.limits.rules.map(set) } }),
    ...(block.routes === undefined ? {} : { routes: { ...block.routes, routes: block.routes.routes.map((r) => ({ ...r, limits: r.limits.map(set) })) } }),
  };
}

/**
 * Switches the acceptance routes on or off (ADR-0112). They start without a route:
 * only the author knows them. A block checks either limits or routes.
 */
export function routeDocument(screens: Screens, blockId: string, on: boolean, texts: DocumentTexts): Screens {
  const block = findBlock(screens, blockId)?.block;
  if (block?.type !== "document") return screens;
  if (!on) return updateBlock(screens, { ...block, routes: undefined, fields: block.fields.map((f) => compact({ ...f, unitColumn: undefined })) });
  const bare = { ...block, limits: undefined };
  const own = resultColumns(screens, bare, { result: texts.route.result, why: texts.route.reason }, texts.limitResults);
  if (own === undefined) return screens;
  const route = columnFor(own.screens, { ...bare, routes: { routes: [], resultColumn: own.result, reasonColumn: own.why } }, texts.route.route, { type: "text" });
  if (route === undefined) return screens;
  return updateBlock(route.screens, { ...bare, routes: { routes: [], resultColumn: own.result, routeColumn: route.name, reasonColumn: own.why } });
}

/**
 * A new route after the others. It takes over the limits of the route before it, so that
 * the author only changes values; the first one starts with a limit that lets nothing through.
 */
export function newRoute(block: DocumentBlock, columns: readonly Column[], name: string): AcceptanceRoute {
  const last = block.routes?.routes.at(-1);
  if (last !== undefined) return { name, tone: last.tone, limits: last.limits };
  const first = columns.find((c) => isNumberType(c.type) && block.fields.some((f) => f.column === c.name));
  return { name, tone: "good", limits: first === undefined ? [] : [newRouteLimit(block, first.name)] };
}

/** A limit for `field` with the unit its other limits already have; it lets nothing above 0 through until the author sets it. */
export function newRouteLimit(block: DocumentBlock, field: string): RouteLimit {
  const holder = block.fields.find((f) => f.column === field)?.unitColumn;
  const unit = holder === undefined ? undefined : (block.routes?.routes.flatMap((r) => r.limits).find((l) => l.field === field)?.unit ?? "?");
  return compact({ field, max: 0, unit });
}

/**
 * Adds a new block of `type` to `screenId` (after `afterId`, else at the end)
 * with settings that render right away. Returns the new app and block id. A
 * page is filtered by a field only once: when nothing is left to filter, the
 * app stays as it is and the id is that of the filter already there. A process
 * start needs `process`, "My requests" a process the app starts or that one;
 * without it the app stays as it is and there is no id.
 */
export function addBlock(screens: Screens, screenId: string, type: PaletteType, texts: DefaultTexts, at?: number, process?: ProcessStart): { screens: Screens; id: string | undefined } {
  const id = newBlockId(screens, type);
  let next = screens;
  let block: Block;
  switch (type) {
    case "heading":
      block = { id, type, text: texts.heading, level: 2 };
      break;
    case "text":
      block = { id, type, text: texts.text };
      break;
    case "kpi": {
      const s = anySource(next, texts.entries);
      next = s.screens;
      block = { id, type, source: s.id, label: texts.kpi, aggregate: "count", width: "third" };
      break;
    }
    case "chart": {
      const s = anySource(next, texts.entries);
      next = s.screens;
      // Group by a field with few values (a choice, then a date) rather than free text.
      const fields = sourceFields(next, s.id);
      const x = (fields.find((f) => f.type === "choice") ?? fields.find((f) => f.type === "date") ?? fields[0])?.name ?? "name";
      block = { id, type, source: s.id, title: texts.chart, chart: "bar", x, aggregate: "count", width: "half" };
      break;
    }
    case "table": {
      const s = anySource(next, texts.entries);
      next = s.screens;
      block = { id, type, source: s.id, title: texts.table, search: true };
      break;
    }
    case "status": {
      const s = anySource(next, texts.entries);
      next = s.screens;
      const fields = sourceFields(next, s.id);
      const value = fields.find((f) => f.type === "choice") ?? fields.find((f) => isNumberType(f.type)) ?? fields.find((f) => f.type === "boolean") ?? fields[0];
      const label = fields.find((f) => f.type === "text" && f.name !== value?.name) ?? fields[0];
      block = { id, type, source: s.id, title: texts.status, labelField: label?.name ?? "name", valueField: value?.name ?? "status", rules: defaultRules(value, texts), width: "half" };
      break;
    }
    case "filter": {
      const page = next.screens.find((s) => s.id === screenId);
      let fields = page === undefined ? [] : screenFields(next, page);
      const taken = new Set((page?.blocks ?? []).flatMap((b) => (b.type === "filter" ? b.fields.map((f) => f.field) : [])));
      if (fields.length === 0) {
        const s = anySource(next, texts.entries);
        next = s.screens;
        fields = sourceFields(next, s.id);
      }
      const free = fields.filter((f) => !taken.has(f.name));
      const chosen = [...free.filter((f) => f.type === "choice").slice(0, 2), ...free.filter((f) => isDateType(f.type)).slice(0, 1)];
      const start = chosen.length > 0 ? chosen : free.slice(0, 1);
      if (start.length === 0) {
        const existing = page?.blocks.find((b) => b.type === "filter");
        if (existing !== undefined) return { screens, id: existing.id };
        start.push({ name: "name", label: "name" });
      }
      block = { id, type, fields: start.map((f) => ({ field: f.name, control: controlFor(f.type) })) };
      break;
    }
    case "form": {
      let table = tables(next).find((t) => !isChecklistTable(t));
      if (table === undefined) {
        table = newTable(next, texts.entries);
        next = upsertTable(next, table);
      }
      block = { id, type, table: table.name, title: texts.form, fields: table.columns.filter((c) => !stepColumns(table).has(c.name)).map((c) => ({ column: c.name })), submitLabel: texts.submit };
      break;
    }
    case "document": {
      let table = tables(next).find((t) => !isChecklistTable(t) && t.columns.some((c) => c.type !== "photo" && c.type !== "file"));
      if (table === undefined) {
        table = newTable(next, texts.entries);
        next = upsertTable(next, table);
      }
      block = { id, type, title: texts.document, model: texts.imageModel ?? "default", table: table.name, fields: table.columns.filter((c) => c.type !== "photo" && c.type !== "file").slice(0, 40).map((c) => ({ column: c.name })), maxPages: 4 };
      if (texts.document === undefined) block = compact(block);
      break;
    }
    case "workflow":
      if (process === undefined) return { screens, id: undefined };
      block = { id, type, ...process };
      break;
    case "requests": {
      const started = processTargets(screens);
      const shown = new Set(screens.screens.flatMap((s) => s.blocks).flatMap((b) => (b.type === "requests" ? [b.target] : [])));
      const target = started.find((t) => !shown.has(t)) ?? started[0] ?? process?.target;
      if (target === undefined) return { screens, id: undefined };
      block = { id, type, target };
      break;
    }
    case "assignments": {
      const blocks = screens.screens.flatMap((x) => x.blocks);
      let table = tables(next).find((x) => x.assignment !== undefined) ?? tables(next).find((x) => !isChecklistTable(x));
      if (table === undefined) {
        table = newTable(next, texts.entries);
        next = upsertTable(next, table);
      }
      const { name } = table;
      next = ensureAssignment(next, name, texts);
      // The person's own list first, then the one to assign from.
      const view = blocks.some((b) => b.type === "assignments" && b.table === name && b.view === "mine") ? "all" : "mine";
      const date = table.columns.find((c) => c.type === "date");
      block = compact({ id, type, table: name, view, dateColumn: date?.name });
      break;
    }
    case "checklist": {
      let table = tables(next).find(isChecklistTable);
      if (table === undefined) {
        table = { name: unique("checklist", tables(next).map((t) => t.name), 62), label: texts.checklist, class: "internal", columns: CHECKLIST_COLUMNS };
        next = upsertTable(next, table);
      }
      block = { id, type, table: table.name, title: texts.checklist, items: [`${texts.item} 1`, `${texts.item} 2`], period: "day", notes: true };
      break;
    }
  }
  return { screens: insertBlock(next, screenId, block, at), id };
}

/** Words in a choice that say how things are, German and English. */
const TONE_WORDS: readonly (readonly [StatusTone, RegExp])[] = [
  ["bad", /(stör|stoer|fehler|defekt|mangel|kritisch|gesperrt|überfällig|ueberfaellig|ausfall|stopp|fault|defect|broken|critical|blocked|overdue|failed|down\b)/iu],
  ["good", /(erledigt|fertig|\bok\b|in ordnung|läuft|laeuft|gut|abgeschlossen|frei\b|done|complete|running|good|closed|\bfine\b)/iu],
  ["warn", /(offen|arbeit|wart|prüf|pruef|rüst|ruest|achtung|knapp|open|progress|wait|check|attention|setup|pending|low\b)/iu],
];

/** A first set of rules for a field: one per choice, two for yes/no, else a threshold or "anything else". */
export function defaultRules(field: KnownField | undefined, texts: Pick<DefaultTexts, "statusGood" | "statusOther" | "statusHigh">): StatusRule[] {
  const options = field?.type === "choice" ? (field.options ?? []) : [];
  if (options.length > 0) {
    return options.slice(0, MAX_RULES).map((option) => ({ op: "eq", value: option, tone: TONE_WORDS.find(([, words]) => words.test(option))?.[0] ?? "neutral", text: option.slice(0, 60) }));
  }
  if (field?.type === "boolean") {
    return [{ op: "eq", value: true, tone: "good", text: texts.statusGood }, { op: "eq", value: false, tone: "warn", text: texts.statusOther }];
  }
  if (isNumberType(field?.type)) {
    return [{ op: "gte", value: 100, tone: "warn", text: texts.statusHigh }, { op: "lt", value: 100, tone: "good", text: texts.statusGood }];
  }
  return [{ op: "eq", value: texts.statusGood, tone: "good", text: texts.statusGood }];
}

/** The block's rules when they still fit the field, else new ones for it. */
export function rulesFor(field: KnownField | undefined, rules: readonly StatusRule[], texts: Pick<DefaultTexts, "statusGood" | "statusOther" | "statusHigh">): readonly StatusRule[] {
  const type = field?.type;
  if (type === undefined) return rules;
  const fits = (rule: StatusRule): boolean => {
    if (isNumberType(type)) return typeof rule.value === "number";
    if (type === "boolean") return rule.op === "eq" && typeof rule.value === "boolean";
    if (type === "choice") return rule.op === "eq" && (field?.options ?? []).includes(String(rule.value));
    return rule.op === "eq" && typeof rule.value === "string";
  };
  return rules.every(fits) ? rules : defaultRules(field, texts);
}

/** Replaces one field of a filter; voice commands that set it follow the field. */
export function updateFilterField(screens: Screens, filterId: string, index: number, field: FilterField): Screens {
  const found = findBlock(screens, filterId);
  if (found?.block.type !== "filter") return screens;
  const { block } = found;
  const before = block.fields[index];
  if (before === undefined) return screens;
  const moved = before.field !== field.field || before.control !== field.control;
  const commands = screens.voice?.commands?.map((c): VoiceCommand =>
    // A value belongs to the old field or control; without one, the spoken words are matched.
    moved && c.action.kind === "filter" && c.action.filter === filterId && c.action.field === before.field ? { ...c, action: { kind: "filter", filter: filterId, field: field.field } } : c,
  );
  const next = commands === undefined ? screens : { ...screens, voice: { ...screens.voice, commands } };
  // Both at once: between the two steps the commands would point at a missing field.
  return tidyVoice(mapScreen(next, found.screen.id, (s) => ({ ...s, blocks: s.blocks.map((b) => (b.id === filterId ? { ...block, fields: block.fields.map((f, i) => (i === index ? compact(field) : f)) } : b)) })));
}

// --- show only and voice ------------------------------------------------------

/** What a display app cannot hold, so that the author decides before it goes. */
export function displayConflicts(screens: Screens): { readonly blocks: readonly Block[]; readonly options: readonly Block[]; readonly voice: boolean } {
  const all = screens.screens.flatMap((s) => s.blocks);
  const refused = (b: Block): boolean => DISPLAY_REFUSED_BLOCKS.includes(b.type);
  return {
    blocks: all.filter(refused),
    options: all.filter((b) => !refused(b) && (DISPLAY_REFUSED_OPTIONS[b.type] ?? []).some((o) => ![undefined, false].includes((b as unknown as Readonly<Record<string, false | undefined>>)[o]))),
    voice: screens.voice !== undefined,
  };
}

export const DEFAULT_DISPLAY: Display = { refreshSeconds: 300, clock: true, theme: "auto" };

/**
 * Turns the app into a display app: drops the blocks and options that act and
 * the voice section. Pages left empty go too, except the last one.
 */
export function makeDisplay(screens: Screens, display: Display = DEFAULT_DISPLAY): Screens {
  const pages = screens.screens.map((s) => ({
    ...s,
    blocks: s.blocks
      .filter((b) => !DISPLAY_REFUSED_BLOCKS.includes(b.type))
      .map((b) => {
        const refused = DISPLAY_REFUSED_OPTIONS[b.type] ?? [];
        return Object.fromEntries(Object.entries(b).filter(([key]) => !refused.includes(key))) as unknown as Block;
      }),
  }));
  const kept = pages.filter((p, i) => p.blocks.length > 0 || screens.screens[i]?.blocks.length === 0);
  return { ...compact({ ...screens, voice: undefined }), screens: kept.length > 0 ? kept : pages.slice(0, 1), display };
}

/** Changes the display section of a display app. */
export function setDisplay(screens: Screens, patch: Partial<Display>): Screens {
  return screens.display === undefined ? screens : { ...screens, display: compact({ ...screens.display, ...patch }) };
}

/** Back to an ordinary app: every block is available again. */
export function endDisplay(screens: Screens): Screens {
  return compact({ ...screens, display: undefined });
}

/** Texts of the entry page that an app with its own tables gets instead of the display section. */
export interface EntryTexts { readonly page: string; readonly form: string }

/**
 * The app as it can be filled: a display over tables of the app itself would
 * stay empty for good, because a display takes no input and no other app writes
 * into them. It becomes an ordinary app with a form per such table instead.
 * Anything else is returned as it is.
 */
export function fillable(screens: Screens, texts: EntryTexts): { readonly screens: Screens; readonly changed: boolean } {
  const empty = displayedTables(screens);
  if (screens.display === undefined || empty.length === 0) return { screens, changed: false };
  let next = endDisplay(screens);
  let blocks: readonly Block[] = [];
  for (const table of empty) {
    const id = unique("entry_form", [...blockIds(next), ...blocks.map((b) => b.id)]);
    const title = empty.length === 1 ? texts.form : `${texts.form}: ${table.label ?? table.name}`.slice(0, 120);
    blocks = [...blocks, { id, type: "form", table: table.name, title, fields: table.columns.slice(0, 40).map((c) => ({ column: c.name })) }];
  }
  const last = next.screens[next.screens.length - 1];
  // A file holds at most twelve pages: with all of them in use the forms go below the last one.
  if (next.screens.length >= 12 && last !== undefined) next = updateScreen(next, { ...last, blocks: [...last.blocks, ...blocks] });
  else next = { ...next, screens: [...next.screens, { id: unique("new", next.screens.map((s) => s.id)), title: texts.page, blocks }] };
  return { screens: next, changed: true };
}

/** Tables of the app a display reads. Nobody can enter anything there through the display itself. */
export function displayedTables(screens: Screens): readonly Table[] {
  const used = new Set(screens.screens.flatMap((s) => s.blocks).flatMap((b) => ("source" in b ? [b.source] : [])));
  return tables(screens).filter((t) => Object.entries(sources(screens)).some(([id, s]) => used.has(id) && s.kind === "table" && s.table === t.name));
}

/** Whether everything the command names is still in the app. */
function reachable(screens: Screens, action: VoiceAction): boolean {
  switch (action.kind) {
    case "screen":
      return screens.screens.some((s) => s.id === action.screen);
    case "read":
      return ["kpi", "status"].includes(findBlock(screens, action.block)?.block.type ?? "");
    case "filter": {
      const block = findBlock(screens, action.filter)?.block;
      return block?.type === "filter" && block.fields.some((f) => f.field === action.field);
    }
    case "fill": {
      const block = findBlock(screens, action.block)?.block;
      return block?.type === "form" && block.fields.some((f) => f.column === action.column);
    }
    case "reset":
    case "refresh":
      return true;
  }
}

/** Drops voice commands whose page, block or field is gone (the same undo step brings both back). */
export function tidyVoice(screens: Screens): Screens {
  const commands = screens.voice?.commands;
  if (commands === undefined || commands.every((c) => reachable(screens, c.action))) return screens;
  return { ...screens, voice: { ...screens.voice, commands: commands.filter((c) => reachable(screens, c.action)) } };
}

/** Form fields that take spoken words. */
export function spokenColumns(screens: Screens, form: FormBlock): readonly Column[] {
  const columns = findTable(screens, form.table)?.columns ?? [];
  return form.fields.flatMap((f) => columns.find((c) => c.name === f.column) ?? []).filter((c) => c.type !== "photo" && c.type !== "file" && c.type !== "boolean");
}

/** Changes the voice section; an app without one gets it. */
export function setVoice(screens: Screens, patch: Partial<Voice>): Screens {
  return { ...screens, voice: compact({ ...screens.voice, ...patch }) };
}

export function removeVoice(screens: Screens): Screens {
  return compact({ ...screens, voice: undefined });
}

/** Phrases of the suggested commands, in the author's language; `{name}` is the name on the screen. */
export interface VoiceTexts {
  readonly read: string;
  readonly fill: string;
  readonly thisMonth: string;
  readonly last7Days: string;
}

/** Every phrase in use, folded the way commands are compared. */
function usedPhrases(screens: Screens): Set<string> {
  return new Set([...(screens.voice?.commands ?? []).flatMap((c) => c.phrases), ...screens.screens.map((s) => s.title)].map(foldPhrase));
}

export function newCommandId(screens: Screens, base = "command"): string {
  return unique(base, (screens.voice?.commands ?? []).map((c) => c.id));
}

/** A phrase nobody uses yet: `base`, `base 2`, ... */
export function freePhrase(screens: Screens, base: string): string {
  const used = usedPhrases(screens);
  for (let i = 1; ; i += 1) {
    const phrase = i === 1 ? base : `${base} ${String(i)}`;
    if (!used.has(foldPhrase(phrase))) return phrase;
  }
}

/**
 * Commands that follow from what the app holds: read a figure or a state
 * aloud, set a filter ("Region North"), fill a text field. Targets that
 * already have a command are left alone; pages, refresh, reset and help work
 * without one.
 */
export function suggestCommands(screens: Screens, texts: VoiceTexts): VoiceCommand[] {
  const existing = screens.voice?.commands ?? [];
  const covered = new Set(existing.map((c) => targetKey(c.action)));
  const phrases = usedPhrases(screens);
  const ids = new Set(existing.map((c) => c.id));
  const result: VoiceCommand[] = [];
  const add = (action: VoiceAction, phrase: string): void => {
    const text = phrase.trim().slice(0, 80);
    const folded = foldPhrase(text);
    if (existing.length + result.length >= MAX_COMMANDS || covered.has(targetKey(action)) || folded === "" || phrases.has(folded)) return;
    const id = unique(identifier(text, 40, "command"), ids);
    ids.add(id);
    phrases.add(folded);
    covered.add(targetKey(action));
    result.push({ id, phrases: [text], action });
  };
  const fill = (text: string, name: string): string => text.replace("{name}", name);
  for (const screen of screens.screens) {
    const fields = screenFields(screens, screen);
    for (const block of screen.blocks) {
      if (block.type === "kpi") add({ kind: "read", block: block.id }, fill(texts.read, block.label));
      else if (block.type === "status" && block.title !== undefined) add({ kind: "read", block: block.id }, fill(texts.read, block.title));
      else if (block.type === "filter") {
        for (const f of block.fields) {
          if (f.control === "daterange") {
            add({ kind: "filter", filter: block.id, field: f.field, value: "this_month" }, texts.thisMonth);
            add({ kind: "filter", filter: block.id, field: f.field, value: "last_7_days" }, texts.last7Days);
          } else add({ kind: "filter", filter: block.id, field: f.field }, f.label ?? fields.find((x) => x.name === f.field)?.label ?? f.field);
        }
      } else if (block.type === "form") {
        for (const c of spokenColumns(screens, block)) if (c.type === "text" || c.type === "longtext") add({ kind: "fill", block: block.id, column: c.name }, fill(texts.fill, c.label ?? c.name));
      }
    }
  }
  return result;
}

function targetKey(action: VoiceAction): string {
  return JSON.stringify(Object.entries(action).filter(([, v]) => v !== undefined).sort(([a], [b]) => (a < b ? -1 : 1)));
}

/** True when the table has the columns a checklist block needs. */
export function isChecklistTable(table: Table): boolean {
  return ["item", "done", "period"].every((name) => table.columns.some((c) => c.name === name));
}

/** A copy of the block with a new id, placed right after it. */
export function duplicateBlock(screens: Screens, id: string): { screens: Screens; id: string } | undefined {
  const found = findBlock(screens, id);
  if (found === undefined) return undefined;
  const copy = { ...found.block, id: newBlockId(screens, found.block.type) } as Block;
  return { screens: insertBlock(screens, found.screen.id, copy, found.index + 1), id: copy.id };
}

/** The first problem that would make the runtime refuse the file, as a plain path (or undefined). */
export function danglingReference(screens: Screens): string | undefined {
  const srcs = sources(screens);
  const names = new Set(tables(screens).map((t) => t.name));
  for (const [id, s] of Object.entries(srcs)) if (s.kind === "table" && !names.has(s.table)) return `sources.${id}`;
  for (const screen of screens.screens) {
    for (const b of screen.blocks) {
      if ("source" in b && !(b.source in srcs)) return `${screen.id}.${b.id}.source`;
      if ((b.type === "form" || b.type === "checklist" || b.type === "document" || b.type === "assignments") && !names.has(b.table)) return `${screen.id}.${b.id}.table`;
      if (b.type === "requests" && b.table !== undefined && !names.has(b.table)) return `${screen.id}.${b.id}.table`;
    }
  }
  return undefined;
}

/** Serialised file content (stable, two-space indented, trailing newline). */
export function serialiseScreens(screens: Screens): string {
  return `${JSON.stringify(screens, null, 2)}\n`;
}
