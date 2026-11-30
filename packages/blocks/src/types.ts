/**
 * Types of `app.screens.json`, version 1 (ADR-0058).
 *
 * Hand-written after `packages/core/src/papaia_studio_core/schema/screens.v1.json`,
 * which stays the contract. `test/types.test.ts` compares every property list,
 * required list and enum below with the schema, so the two cannot drift apart
 * silently.
 */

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

export type ColumnType = "text" | "longtext" | "integer" | "decimal" | "boolean" | "date" | "datetime" | "choice" | "photo";

export interface Column {
  name: string;
  label?: string;
  type: ColumnType;
  /** Allowed values of a `choice` column. */
  options?: string[];
  required?: boolean;
  /** The column holds data about a person. */
  personal?: boolean;
}

export interface Table {
  name: string;
  label?: string;
  class?: DataClass;
  columns: Column[];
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
}

export type ChartKind = "bar" | "line" | "pie";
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
  pageSize?: number;
  /** A row button that writes into a connection after the shell's confirmation (S-04). */
  action?: TableAction;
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
}

export type WorkflowFieldType = "text" | "longtext" | "number" | "date";

export interface WorkflowField {
  name: string;
  label?: string;
  type: WorkflowFieldType;
  required?: boolean;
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

export type Block = HeadingBlock | TextBlock | KpiBlock | ChartBlock | TableBlock | FormBlock | ChecklistBlock | CustomBlock | DocumentsBlock | PageBlock | AskBlock | WorkflowBlock;

export type BlockType = Block["type"];

export interface Screen {
  id: string;
  title: string;
  mode?: ScreenMode;
  blocks: Block[];
}

/** The whole of `app.screens.json`. */
export interface ScreensV1 {
  version: 1;
  sources?: Record<string, Source>;
  tables?: Table[];
  screens: Screen[];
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

export const COLUMN_TYPES: readonly ColumnType[] = ["text", "longtext", "integer", "decimal", "boolean", "date", "datetime", "choice", "photo"];

export const BLOCK_TYPES: readonly BlockType[] = ["heading", "text", "kpi", "chart", "table", "form", "checklist", "custom", "documents", "page", "ask", "workflow"];

export const WIDTHS: readonly Width[] = ["full", "half", "third", "quarter"];
