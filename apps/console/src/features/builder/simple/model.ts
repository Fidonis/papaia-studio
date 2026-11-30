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
import type { ScreensV1 } from "@papaia-studio/blocks";

export const SCREENS_PATH = "app.screens.json";

export type Width = "full" | "half" | "third" | "quarter";
export const WIDTHS: readonly Width[] = ["full", "half", "third", "quarter"];
export type ColumnType = "text" | "longtext" | "integer" | "decimal" | "boolean" | "date" | "datetime" | "choice" | "photo";
export const COLUMN_TYPES: readonly ColumnType[] = ["text", "longtext", "integer", "decimal", "boolean", "date", "datetime", "choice", "photo"];
export const DATA_CLASSES = ["public", "internal", "partner_contact", "personal", "employee", "confidential", "special", "professional_secret"] as const;
export type DataClass = (typeof DATA_CLASSES)[number];

export interface Column {
  readonly name: string;
  readonly label?: string | undefined;
  readonly type: ColumnType;
  readonly options?: readonly string[] | undefined;
  readonly required?: boolean | undefined;
  readonly personal?: boolean | undefined;
}

export interface Table {
  readonly name: string;
  readonly label?: string | undefined;
  readonly class?: DataClass | undefined;
  readonly columns: readonly Column[];
}

export type ParamBinding = { readonly from_claim: string } | { readonly value: string | number | boolean };

export type Source =
  | { readonly kind: "view"; readonly view: string; readonly params?: Readonly<Record<string, ParamBinding>> }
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

export type BlockType = "heading" | "text" | "kpi" | "chart" | "table" | "form" | "checklist" | "custom" | "documents" | "page" | "ask" | "workflow";
/**
 * Block types the palette offers. `custom` needs code and comes from the code
 * view; documents, page and ask need a connector tool and come from the
 * assistant or are switched over in the inspector.
 */
export const PALETTE: readonly Exclude<BlockType, "custom" | "documents" | "page" | "ask" | "workflow">[] = ["heading", "text", "kpi", "chart", "table", "form", "checklist"];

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
}
export interface ChartBlock extends BlockBase {
  readonly type: "chart";
  readonly source: string;
  readonly title?: string | undefined;
  readonly chart?: "bar" | "line" | "pie" | undefined;
  readonly x: string;
  readonly y?: string | undefined;
  readonly aggregate?: "count" | "sum" | "avg" | undefined;
}
export interface TableBlock extends BlockBase {
  readonly type: "table";
  readonly source: string;
  readonly title?: string | undefined;
  readonly columns?: readonly { readonly field: string; readonly label?: string }[] | undefined;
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
  readonly type: "text" | "longtext" | "number" | "date";
  readonly required?: boolean | undefined;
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
export type Block = HeadingBlock | TextBlock | KpiBlock | ChartBlock | TableBlock | FormBlock | ChecklistBlock | CustomBlock | DocumentsBlock | PageBlock | AskBlock | WorkflowBlock;

export interface Screen {
  readonly id: string;
  readonly title: string;
  readonly mode?: "normal" | "floor" | undefined;
  readonly blocks: readonly Block[];
}

export interface Screens {
  readonly version: 1;
  readonly sources?: Readonly<Record<string, Source>> | undefined;
  readonly tables?: readonly Table[] | undefined;
  readonly screens: readonly Screen[];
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

/** Column names a source offers: the table's columns, or the known fields of a view (may be empty). */
export function sourceFields(screens: Screens, sourceId: string | undefined, viewFields: (view: string) => readonly string[] = () => []): readonly { name: string; label: string; type?: ColumnType }[] {
  const source = sourceId === undefined ? undefined : sources(screens)[sourceId];
  if (source === undefined) return [];
  if (source.kind === "table") return (findTable(screens, source.table)?.columns ?? []).map((c) => ({ name: c.name, label: c.label ?? c.name, type: c.type }));
  if (source.kind === "tool") return [];
  if (source.kind === "data") return (source.dimensions ?? []).map((name) => ({ name, label: name }));
  return viewFields(source.view).map((name) => ({ name, label: name }));
}

/** Blocks that use a source or table (to keep the data tab from removing what is in use). */
export function usages(screens: Screens, ref: { readonly source?: string | undefined; readonly table?: string }): Block[] {
  const tableSources = new Set(Object.entries(sources(screens)).filter(([, s]) => s.kind === "table" && s.table === ref.table).map(([id]) => id));
  return screens.screens.flatMap((s) =>
    s.blocks.filter((b) => {
      if (ref.source !== undefined && "source" in b && b.source === ref.source) return true;
      if (ref.table === undefined) return false;
      if ((b.type === "form" || b.type === "checklist") && b.table === ref.table) return true;
      if ("source" in b && tableSources.has(b.source)) return true;
      return b.type === "custom" && ((b.tables ?? []).includes(ref.table) || (b.sources ?? []).some((x) => tableSources.has(x)));
    }),
  );
}

// --- edits -------------------------------------------------------------------

function mapScreen(screens: Screens, screenId: string, fn: (screen: Screen) => Screen): Screens {
  return { ...screens, screens: screens.screens.map((s) => (s.id === screenId ? fn(s) : s)) };
}

/** Replaces the block with id `block.id`. */
export function updateBlock(screens: Screens, block: Block): Screens {
  return { ...screens, screens: screens.screens.map((s) => ({ ...s, blocks: s.blocks.map((b) => (b.id === block.id ? block : b)) })) };
}

export function removeBlock(screens: Screens, id: string): Screens {
  return { ...screens, screens: screens.screens.map((s) => ({ ...s, blocks: s.blocks.filter((b) => b.id !== id) })) };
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
  return insertBlock(removeBlock(screens, id), screenId, found.block);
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
  return { ...screens, screens: screens.screens.filter((s) => s.id !== id) };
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
  return { ...screens, tables: exists ? tables(screens).map((t) => (t.name === table.name ? table : t)) : [...tables(screens), table] };
}

/** Removes a table and its table sources; callers check {@link usages} first. */
export function removeTable(screens: Screens, name: string): Screens {
  const kept = Object.fromEntries(Object.entries(sources(screens)).filter(([, s]) => !(s.kind === "table" && s.table === name)));
  return { ...screens, tables: tables(screens).filter((t) => t.name !== name), sources: kept };
}

export function newTable(screens: Screens, label: string, columns: readonly Column[] = [{ name: "title", label, type: "text", required: true }]): Table {
  return { name: unique(identifier(label, 40, "table"), tables(screens).map((t) => t.name), 62), label, class: "internal", columns };
}

/** Column names the store keeps for itself: every row has an `id`. */
export const RESERVED_COLUMNS: ReadonlySet<string> = new Set(["id"]);

export function newColumn(table: Table, label: string, type: ColumnType): Column {
  return { name: unique(identifier(label, 40, "field"), [...table.columns.map((c) => c.name), ...RESERVED_COLUMNS], 62), label, type };
}

/**
 * Adds `column` to table `name` and to every form that saves into it (m1):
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
      blocks: s.blocks.map((b) => (b.type === "form" && b.table === name && !b.fields.some((f) => f.column === column.name) ? { ...b, fields: [...b.fields, { column: column.name }] } : b)),
    })),
  };
}

/** The source id for app table `table`, creating the source entry when missing. */
export function ensureTableSource(screens: Screens, table: string): { screens: Screens; id: string } {
  const existing = Object.entries(sources(screens)).find(([, s]) => s.kind === "table" && s.table === table);
  if (existing !== undefined) return { screens, id: existing[0] };
  const id = unique(identifier(table, 40, "data"), Object.keys(sources(screens)));
  return { screens: { ...screens, sources: { ...sources(screens), [id]: { kind: "table", table } } }, id };
}

/** The source id for tool `connector/tool`, creating the `sources` entry when missing. */
export function ensureToolSource(screens: Screens, connector: string, tool: string): { screens: Screens; id: string } {
  const existing = Object.entries(sources(screens)).find(([, s]) => s.kind === "tool" && s.connector === connector && s.tool === tool);
  if (existing !== undefined) return { screens, id: existing[0] };
  const id = unique(identifier(tool, 40, "tool"), Object.keys(sources(screens)));
  return { screens: { ...screens, sources: { ...sources(screens), [id]: { kind: "tool", connector, tool } } }, id };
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

export function removeSource(screens: Screens, id: string): Screens {
  return { ...screens, sources: Object.fromEntries(Object.entries(sources(screens)).filter(([key]) => key !== id)) };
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
}

/**
 * Adds a new block of `type` to `screenId` (after `afterId`, else at the end)
 * with settings that render right away. Returns the new app and block id.
 */
export function addBlock(screens: Screens, screenId: string, type: (typeof PALETTE)[number], texts: DefaultTexts, at?: number): { screens: Screens; id: string } {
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
    case "form": {
      let table = tables(next).find((t) => !isChecklistTable(t));
      if (table === undefined) {
        table = newTable(next, texts.entries);
        next = upsertTable(next, table);
      }
      block = { id, type, table: table.name, title: texts.form, fields: table.columns.map((c) => ({ column: c.name })), submitLabel: texts.submit };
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
      if ((b.type === "form" || b.type === "checklist") && !names.has(b.table)) return `${screen.id}.${b.id}.table`;
    }
  }
  return undefined;
}

/** Serialised file content (stable, two-space indented, trailing newline). */
export function serialiseScreens(screens: Screens): string {
  return `${JSON.stringify(screens, null, 2)}\n`;
}
