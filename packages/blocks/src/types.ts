/**
 * Types of `app.screens.json`, version 1 (ADR-0058).
 *
 * Hand-written after `packages/core/src/papaia_studio_core/schema/screens.v1.json`,
 * which stays the contract. `test/types.test.ts` compares every property list,
 * required list and enum below with the schema, so the two cannot drift apart
 * silently.
 */
import type { Better } from "./better.js";

/** Share of the 12-column grid: 12, 6, 4 or 3 columns. */
export type Width = "full" | "half" | "third" | "quarter";

/** Data classes, least to most sensitive (spec section 5.1). */
export type DataClass =
  | "public"
  | "internal"
  | "partner_contact"
  | "personal"
  | "employee"
  | "confidential"
  | "special"
  | "professional_secret";

/** Binds a view parameter to an attribute of the signed-in person or to a fixed value. */
export type ParamBinding = { from_claim: string } | { value: string | number | boolean };

/** An admin-curated data view. */
export interface ViewSource {
  kind: "view";
  view: string;
  params?: Record<string, ParamBinding>;
}

/** One of the app's own tables. */
export interface TableSource {
  kind: "table";
  table: string;
}

/**
 * A read-only tool of a registered connector, called through the gateway as
 * the signed-in person (ADR-0070). Arguments are fixed values; who is asking
 * never travels as an argument.
 */
export interface ToolSource {
  kind: "tool";
  connector: string;
  tool: string;
  args?: Record<string, string | number | boolean>;
  /** Dotted path to the rows in the result; default: the result or its `rows`. */
  rows?: string;
}

/** A value of a Data filter condition. */
export type DataScalar = string | number | boolean;

/** A filter condition of a Data metric, taken over from the handover; never a result. */
export interface DataFilter {
  field: string;
  op: "eq" | "in" | "between" | "gte" | "lte";
  value?: DataScalar | DataScalar[];
  viewer_changeable: boolean;
}

/**
 * One version of a metric of papaia Data (handover, S-15): identifiers and
 * versions only. The dashboard runtime reads it as the viewing person.
 */
export interface DataSource {
  kind: "data";
  metric: { id: string; version: number };
  dimensions?: string[];
  filters?: DataFilter[];
}

export type Source = ViewSource | TableSource | ToolSource | DataSource;

export type ColumnType = "text" | "longtext" | "integer" | "decimal" | "boolean" | "date" | "datetime" | "choice" | "photo" | "file";

export interface Column {
  name: string;
  label?: string;
  type: ColumnType;
  /** Allowed values of a `choice` column. */
  options?: string[];
  required?: boolean;
  /** The column holds data about a person. */
  personal?: boolean;
  /** The author's declaration, with the reason, that the column holds no personal data (ADR-0061). */
  notPersonal?: string;
}

/** One thing the person an entry is assigned to confirms (ADR-0104). */
export interface AssignmentStepDef {
  label: string;
  /** Column of type `datetime` that takes the time. */
  column: string;
  /** Column of type `photo`; the person may add one. */
  photo?: string;
  /** Hands the entry over to a papaia Flow process when the step is confirmed (ADR-0113). */
  process?: FormProcess;
}

export interface Table {
  name: string;
  label?: string;
  class?: DataClass;
  columns: Column[];
  /** Entries are given to a person who confirms them step by step (ADR-0104). */
  assignment?: { steps: AssignmentStepDef[] };
  /** The author's declaration, with the reason, that the table holds no personal data (ADR-0061). */
  notPersonal?: string;
}

export type ScreenMode = "normal" | "floor";

export interface HeadingBlock {
  id: string;
  type: "heading";
  width?: Width;
  text: string;
  level?: 1 | 2;
}

export interface TextBlock {
  id: string;
  type: "text";
  width?: Width;
  /** Plain text; blank lines separate paragraphs. */
  text: string;
}

export type KpiAggregate = "count" | "sum" | "avg" | "min" | "max";
export type KpiFormat = "number" | "currency" | "percent";

/** A calendar period. */
export type Period = "day" | "week" | "month" | "quarter" | "year";

/** Current calendar period against the previous one, up to the same point in time. */
export interface KpiCompare {
  /** Date field of the rows. */
  field: string;
  period: Period;
}

/** Small trend line, one point per period. */
export interface KpiSpark {
  /** Date field of the rows. */
  field: string;
  period: Period;
}

export interface KpiBlock {
  id: string;
  type: "kpi";
  width?: Width;
  source: string;
  label: string;
  aggregate?: KpiAggregate;
  /** Required for sum, avg, min and max. */
  field?: string;
  format?: KpiFormat;
  unit?: string;
  target?: number;
  /**
   * Direction that counts as an improvement. `neutral` says only "higher" or
   * "lower". Left out: `neutral` when the field or label names costs or
   * expenses, else `up`.
   */
  better?: "up" | "down" | "neutral";
  compare?: KpiCompare;
  spark?: KpiSpark;
}

export type ChartKind = "bar" | "line" | "pie" | "area" | "donut" | "stacked_bar" | "horizontal_bar";
export type ChartAggregate = "count" | "sum" | "avg";

export interface ChartBlock {
  id: string;
  type: "chart";
  width?: Width;
  source: string;
  title?: string;
  chart?: ChartKind;
  x: string;
  y?: string;
  aggregate?: ChartAggregate;
  /** Field that splits the values into at most 6 data sets, the rest is "other"; not for pie and donut. */
  series?: string;
  /** Groups `x` by calendar period; only when `x` is a date. */
  dateGroup?: Period;
  /** Most categories shown (3 to 50), default 12. */
  limit?: number;
  /** Choosing a category sets the screen's filter for `x`. */
  drill?: boolean;
  /** Field with the planned value: a second data set beside the actual one (`y`), with the deviation. */
  plan?: string;
  /** Which deviation from plan counts as an improvement; left out as for a key figure (`betterOf`). */
  better?: Better;
}

export interface TableColumnRef {
  field: string;
  label?: string;
}

export interface TableBlock {
  id: string;
  type: "table";
  width?: Width;
  source: string;
  title?: string;
  columns?: TableColumnRef[];
  search?: boolean;
  editable?: boolean;
  export?: boolean;
  /** A file for another system to import, made from the entries of the app table (ADR-0114). Needs `export`. */
  file?: ExportFile;
  pageSize?: number;
  /** A row button that writes into a connection after the shell's confirmation (S-04). */
  action?: TableAction;
}

/** Separators of an import file. */
export type FileDelimiter = ";" | "," | "\t" | "|";
export type FileDateFormat = "dd.mm.yyyy" | "yyyy-mm-dd" | "dd/mm/yyyy" | "mm/dd/yyyy" | "yyyymmdd";
/** `cp1252` is Windows-1252. */
export type FileEncoding = "utf-8" | "utf-8-sig" | "cp1252";

/** An entry goes into the file only when this column holds this value. */
export interface FileCondition {
  column: string;
  value: DataScalar;
}

/** One column of the file: exactly one of `field`, `lookup` and `value`. */
export interface FileColumn {
  header: string;
  /** Column of the table. */
  field?: string;
  /** Field of the row found by the file's `lookup`. */
  lookup?: string;
  /** The same text in every row. */
  value?: string;
  /** Replaces stored values; other values stay as they are. */
  map?: Record<string, string>;
}

/** Finds one row of a source per entry, for example the order by its number. */
export interface FileLookup {
  source: string;
  /** Field of the source rows that holds the value. */
  field: string;
  /** Column of the table with the value. */
  column: string;
}

/** A file for another system to import (ADR-0114). */
export interface ExportFile {
  /** Text of the button. */
  label: string;
  filename?: string;
  /** Only entries that meet every condition. */
  only?: FileCondition[];
  columns: FileColumn[];
  /** Default `;`. */
  delimiter?: FileDelimiter;
  /** Default `,`. */
  decimal?: "," | ".";
  /** Default `dd.mm.yyyy`. */
  dateFormat?: FileDateFormat;
  /** Default `utf-8`. */
  encoding?: FileEncoding;
  /** First line with the headers; default true. */
  header?: boolean;
  lookup?: FileLookup;
}

/** An argument of a row action: a field of the row or a fixed value. */
export type ActionArg = { field: string } | { value: string | number | boolean };

/**
 * A writing function of a connection, bound to a row (no code). The gateway
 * calls it only after the person confirmed the shell's dialog and only when
 * the administration released the function for apps.
 */
export interface TableAction {
  label: string;
  connector: string;
  tool: string;
  access?: "write" | "delete";
  /** Reversing function with the same arguments, as the connector declares it. */
  undo?: string;
  args: Record<string, ActionArg>;
}

export interface FormField {
  column: string;
  label?: string;
  help?: string;
  default?: string | number | boolean;
}

export interface FormBlock {
  id: string;
  type: "form";
  width?: Width;
  table: string;
  title?: string;
  fields: FormField[];
  submitLabel?: string;
  successMessage?: string;
  clearAfterSubmit?: boolean;
  /** Hands every saved entry over to a papaia Flow process in the same step (ADR-0104). */
  process?: FormProcess;
  /** Keep new entries on the device while there is no connection; left out: as the manifest says. */
  offline?: boolean;
}

export interface FormProcess {
  /** Name of a flow egress target; it fixes the process. */
  target: string;
  fields: FormProcessField[];
  /** Text field of the process that gets the address of the entry in this app. */
  link?: string;
}

/** A field of the process and the column it gets. */
export interface FormProcessField {
  name: string;
  column: string;
}

export type ChecklistPeriod = "day" | "shift" | "none";

export interface ChecklistBlock {
  id: string;
  type: "checklist";
  width?: Width;
  table: string;
  title?: string;
  items: string[];
  period?: ChecklistPeriod;
  notes?: boolean;
}

export interface CustomBlock {
  id: string;
  type: "custom";
  width?: Width;
  /** Path of an ES module in the bundle, relative to the bundle root. */
  module: string;
  sources?: string[];
  tables?: string[];
}

/** Documents or entries of a source; searchable through a tool argument. */
export interface DocumentsBlock {
  id: string;
  type: "documents";
  width?: Width;
  source: string;
  title?: string;
  titleField: string;
  textField?: string;
  dateField?: string;
  /** Field with an https link; the shell asks before opening it. */
  linkField?: string;
  /** Tool argument that receives the search text (tool sources only). */
  searchArg?: string;
  pageSize?: number;
}

/** The text of one entry (the first row of a source), as plain text. */
export interface PageBlock {
  id: string;
  type: "page";
  width?: Width;
  source: string;
  title?: string;
  titleField?: string;
  field: string;
}

/** A question box: the question goes to a tool argument, the answer is plain text. */
export interface AskBlock {
  id: string;
  type: "ask";
  width?: Width;
  source: string;
  label?: string;
  questionArg: string;
  answerField: string;
  citationsField?: string;
  /** Where the person can leave a question the answer did not help with (ADR-0115). */
  unanswered?: AskUnanswered;
}

/** A question nobody could answer, kept in an app table so that somebody writes the answer down (ADR-0115). */
export interface AskUnanswered {
  /** App table that keeps the questions. */
  table: string;
  /** Text column of that table that gets the question. */
  column: string;
}

export type WorkflowFieldType = "text" | "longtext" | "number" | "date" | "boolean" | "choice";

export interface WorkflowField {
  name: string;
  label?: string;
  type: WorkflowFieldType;
  required?: boolean;
  /** Allowed values of a `choice` field. */
  options?: string[];
}

/** Starts a papaia Flow run through a flow egress target (ADR-0071). */
export interface WorkflowBlock {
  id: string;
  type: "workflow";
  width?: Width;
  /** Name of a flow egress target; it fixes the workflow. */
  target: string;
  title?: string;
  label?: string;
  fields?: WorkflowField[];
  successMessage?: string;
}

/** The person's own requests to a papaia Flow workflow, with date and state (ADR-0095). */
export interface RequestsBlock {
  id: string;
  type: "requests";
  width?: Width;
  /** Name of the flow egress target the requests were sent through. */
  target: string;
  title?: string;
  /** Lists the entries of this app table with the state of their hand-over (ADR-0104). */
  table?: string;
  /** Column that names an entry; default the first one. */
  labelColumn?: string;
  /** Columns shown with an entry; default all. */
  columns?: string[];
}

/** Entries of a table with `assignment`: the person's own to confirm, or all of them to assign (ADR-0104). */
export interface AssignmentsBlock {
  id: string;
  type: "assignments";
  width?: Width;
  table: string;
  view: "mine" | "all";
  title?: string;
  /** Column that names an entry; default the first one. */
  labelColumn?: string;
  /** Columns shown with an entry; default all. */
  columns?: string[];
  /** Date the entry is due; the person's list then starts with today and what is still open. */
  dateColumn?: string;
}

/** A field read from a document; type, options and required come from the column. */
export interface DocumentField {
  column: string;
  label?: string;
  /** Where the value usually stands or what it looks like; for the person and the model. */
  hint?: string;
  /** Another field of the block that holds the unit of this number. */
  unitColumn?: string;
  /** Matches the value against the rows of a source; the person picks one (ADR-0114). */
  lookup?: FieldLookup;
}

/**
 * Matches what was read against the rows of a source. The person picks a
 * suggestion; a value nobody picked stays visibly without a match. The rows
 * never go to the model.
 */
export interface FieldLookup {
  /** A data view, a reading tool or a table of the app. */
  source: string;
  /** Compared with what was read and shown; the column gets it from the chosen row. */
  labelField: string;
  /** Identifies a row, for example the customer number. */
  keyField?: string;
  /** Gets the key of the chosen row; empty while none is chosen. Needs `keyField`. */
  keyColumn?: string;
  /** Only rows whose `field` holds the key another lookup of the block puts into `column`. */
  within?: { field: string; column: string };
}

/** The customer's own list: articles and their UN numbers. */
export interface DocumentArticles {
  table: string;
  articleColumn: string;
  unColumn: string;
}

export type DocumentCheckKind = "dangerous_goods" | "hazardous_waste";

/** A check of the read document by fixed rules, separate from the model. */
export interface DocumentCheck {
  kind: DocumentCheckKind;
  /** A choice column with every state of the check as an option, or a text column. */
  resultColumn?: string;
  /** Longtext column that gets what was found and where. */
  signsColumn?: string;
  /** Only for `dangerous_goods`. */
  articles?: DocumentArticles;
}

export type LimitTone = "good" | "warn" | "bad";

/** A limit of the customer. The first rule that matches decides. */
export interface LimitRule {
  /** Column of a field of the block. */
  field: string;
  op: StatusRule["op"];
  value: StatusRule["value"];
  /** Unit of `value`; needed as soon as the field has a `unitColumn`. */
  unit?: string;
  tone: LimitTone;
  /** The reason, always shown with the result. */
  text: string;
}

/** A traffic light from the customer's own limits; none are delivered. */
export interface DocumentLimits {
  title?: string;
  /** Without a rule every result is undecided. */
  rules: LimitRule[];
  /** A choice column with good, warn, bad and undecided as options, or a text column. */
  resultColumn?: string;
  /** Longtext column that gets the reasons. */
  reasonColumn?: string;
}

/** A limit of an acceptance route: the value lies between `min` and `max`, both included. */
export interface RouteLimit {
  /** Column of a number field of the block. */
  field: string;
  /** Highest value that still fits. */
  max?: number;
  /** Lowest value that still fits. */
  min?: number;
  /** Unit of `min` and `max`; needed as soon as the field has a `unitColumn`. Never converted. */
  unit?: string;
}

/** Own routes are `good`; a route outside the company is `warn`. */
export type RouteTone = "good" | "warn";

/** One way a material can be accepted, with the limits it has to keep. */
export interface AcceptanceRoute {
  name: string;
  tone: RouteTone;
  /** A price the person sees with the route, as written ("38 EUR/t"). */
  price?: string;
  limits: RouteLimit[];
}

/** Routes looked at in order; the first one whose limits all hold is named (ADR-0112). */
export interface DocumentRoutes {
  title?: string;
  /** Best route first. Without a route every result is undecided. */
  routes: AcceptanceRoute[];
  /** A choice column with good, warn, bad and undecided as options, or a text column. */
  resultColumn?: string;
  /** Text column that gets the name of the route found. */
  routeColumn?: string;
  /** Longtext column that gets the reasons. */
  reasonColumn?: string;
}

/** What the block reads: pages, a dictated or typed text, or either. */
export type DocumentInput = "document" | "text" | "both";

/** Reads a photographed document or a PDF into fields; the person confirms before saving (ADR-0103). */
export interface DocumentBlock {
  id: string;
  type: "document";
  width?: Width;
  title?: string;
  /** Alias of a model of the catalog; it has to read images unless `input` is `text`. */
  model: string;
  table: string;
  fields: DocumentField[];
  /** Default `document`. */
  input?: DocumentInput;
  /** 1 to 8, default 4. A longer document is refused, never shortened. */
  maxPages?: number;
  /** Photo column that gets the first page. */
  pageColumn?: string;
  /** Photo columns for the second page and the following ones; needs `pageColumn`. */
  morePageColumns?: string[];
  /** Longtext column that gets the copied text. */
  textColumn?: string;
  /** Each kind once. */
  checks?: DocumentCheck[];
  limits?: DocumentLimits;
  /** Acceptance routes checked in order; not together with `limits` (ADR-0112). */
  routes?: DocumentRoutes;
  submitLabel?: string;
  successMessage?: string;
  /** Hands every saved entry over to a papaia Flow process in the same step (ADR-0104). */
  process?: FormProcess;
}

export type FilterControl = "select" | "multi" | "daterange" | "search";

/** Named ranges of a `daterange` filter; they move with the calendar. */
export type DateRangeName = "today" | "last_7_days" | "last_30_days" | "this_month" | "this_quarter" | "this_year";

/** Fixed range of a `daterange` filter: ISO dates, both ends included, at least one of them. */
export interface DateRange {
  from?: string;
  to?: string;
}

/** Start value: one value (select), a list (multi), a text (search), a named or fixed range (daterange). */
export type FilterDefault = DataScalar | DataScalar[] | DateRange;

export interface FilterField {
  field: string;
  label?: string;
  control: FilterControl;
  default?: FilterDefault;
}

/** Filters the rows of the blocks on the same screen; the choice is kept in memory only. */
export interface FilterBlock {
  id: string;
  type: "filter";
  width?: Width;
  title?: string;
  fields: FilterField[];
}

export type StatusOp = "eq" | "gte" | "lte" | "gt" | "lt";
export type StatusTone = "good" | "warn" | "bad" | "neutral";

export interface StatusRule {
  op: StatusOp;
  /** Every operator but `eq` needs a number. */
  value: DataScalar;
  tone: StatusTone;
  /** Always shown with the tone. */
  text: string;
}

/** A list of entries with a state each; the first rule that matches decides. */
export interface StatusBlock {
  id: string;
  type: "status";
  width?: Width;
  source: string;
  title?: string;
  labelField: string;
  valueField: string;
  rules: StatusRule[];
  /** Most entries shown (1 to 100), default 20. */
  limit?: number;
}

export type Block = HeadingBlock | TextBlock | KpiBlock | ChartBlock | TableBlock | FormBlock | ChecklistBlock | CustomBlock | DocumentsBlock | PageBlock | AskBlock | WorkflowBlock | FilterBlock | StatusBlock | RequestsBlock | DocumentBlock | AssignmentsBlock;

export type BlockType = Block["type"];

export interface Screen {
  id: string;
  title: string;
  mode?: ScreenMode;
  /** Leaves the screen out for people without this right. A convenience, not a protection. */
  onlyFor?: { table: string; right: TableRight };
  blocks: Block[];
}

/** What a person may do in a table of the app; `assign`: say whom an entry is given to (ADR-0104). */
export type TableRight = "read" | "insert" | "update" | "delete" | "assign";

export type DisplayTheme = "auto" | "light" | "dark";

/** Marks a display app: it only shows data (ADR-0089). */
export interface Display {
  /** 30 to 3600, default 300. */
  refreshSeconds?: number;
  /** Seconds per screen, 10 to 600; omitted means no rotation. */
  rotateSeconds?: number;
  /** Default true. */
  clock?: boolean;
  theme?: DisplayTheme;
}

export type VoiceLanguage = "de" | "en";

/** What a voice command does: a closed set, and no action writes data (ADR-0090). */
export type VoiceAction =
  | { kind: "screen"; screen: string }
  /** Without `value`, the words after the phrase are matched against the values of the field. */
  | { kind: "filter"; filter: string; field: string; value?: DataScalar }
  | { kind: "reset" }
  | { kind: "refresh" }
  /** `block` is a key figure or a status block. */
  | { kind: "read"; block: string }
  /** Puts the words after the phrase into a form field; the person still saves. */
  | { kind: "fill"; block: string; column: string };

export interface VoiceCommand {
  id: string;
  phrases: string[];
  action: VoiceAction;
}

/** Operating the app by voice or typed command (ADR-0090). */
export interface Voice {
  /** How sensitive the spoken words are; default `internal`. */
  class?: DataClass;
  /** Omitted means the language of the app. */
  language?: VoiceLanguage;
  commands?: VoiceCommand[];
  /** Offer dictation at the text fields of forms; default false. */
  dictation?: boolean;
}

/** How the numbers of a field are written (ADR-0097). */
export type FieldFormatKind = "number" | "integer" | "currency" | "percent" | "text";

export interface FieldFormat {
  kind: FieldFormatKind;
  /** Behind a number or a whole number; for `currency` an ISO code, default `EUR`. */
  unit?: string;
  /** Places after the decimal sign, 0 to 6; not for `integer` and `text`. */
  decimals?: number;
}

/** The whole of `app.screens.json`. */
export interface ScreensV1 {
  version: 1;
  sources?: Record<string, Source>;
  tables?: Table[];
  screens: Screen[];
  /** What people read instead of a stored value, by field: `{status: {paid: "Paid"}}`. */
  labels?: Record<string, Record<string, string>>;
  /** How numbers are written, by field name like `labels`: `{amount: {kind: "currency"}}`. */
  formats?: Record<string, FieldFormat>;
  display?: Display;
  voice?: Voice;
}

/** Every data class in order of sensitivity. */
export const DATA_CLASSES: readonly DataClass[] = [
  "public",
  "internal",
  "partner_contact",
  "personal",
  "employee",
  "confidential",
  "special",
  "professional_secret",
];

export const COLUMN_TYPES: readonly ColumnType[] = ["text", "longtext", "integer", "decimal", "boolean", "date", "datetime", "choice", "photo", "file"];

export const BLOCK_TYPES: readonly BlockType[] = ["heading", "text", "kpi", "chart", "table", "form", "checklist", "custom", "documents", "page", "ask", "workflow", "filter", "status", "requests", "document", "assignments"];

/** Results of a check of a document as they are stored (ADR-0103). */
export const CHECK_STATES = ["found", "possible", "none", "unreadable"] as const;

/** Results of the customer's limits as they are stored (ADR-0103). */
export const LIMIT_STATES = ["good", "warn", "bad", "undecided"] as const;

export const PERIODS: readonly Period[] = ["day", "week", "month", "quarter", "year"];

export const DATE_RANGE_NAMES: readonly DateRangeName[] = ["today", "last_7_days", "last_30_days", "this_month", "this_quarter", "this_year"];

export const FIELD_FORMAT_KINDS: readonly FieldFormatKind[] = ["number", "integer", "currency", "percent", "text"];

export const FILE_DATE_FORMATS: readonly FileDateFormat[] = ["dd.mm.yyyy", "yyyy-mm-dd", "dd/mm/yyyy", "mm/dd/yyyy", "yyyymmdd"];

export const FILE_ENCODINGS: readonly FileEncoding[] = ["utf-8", "utf-8-sig", "cp1252"];

export const WIDTHS: readonly Width[] = ["full", "half", "third", "quarter"];
