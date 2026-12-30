/**
 * The manifest is derived, not written (ADR-0058, decision 3).
 *
 * `deriveManifestSpec` turns a screens file into the `spec.permissions`,
 * `spec.store` and media part of `papaia-studio.yaml`. It is a pure function:
 * the same screens always give the same, key-ordered output, so the builder can
 * write it on every change and a diff only shows real changes.
 *
 * Rules:
 * - a view permission for every view a block reads (sources that no block
 *   uses do not count), with the parameter bindings of the source;
 * - one read tool permission per connector, listing the tools that tool
 *   sources of the blocks call;
 * - row actions of table blocks: one tool permission per connector and
 *   access (`write` or `delete`) listing the action tools and their undo
 *   tools, after the read ones (S-04: writes are confirmed in the shell);
 * - workflow and requests blocks, forms and documents with a process: one
 *   `{kind: egress, channel: flow, targets}`;
 * - `spec.store.tables` holds every declared table, so that removing a block
 *   for a moment never drops a table definition; the `store` permission names
 *   only the tables a block uses;
 * - column types: choice and longtext are stored as text, photo and file as
 *   an attachment; personal columns stay `personal: true` and raise the table
 *   class to at least `personal`; a declaration `notPersonal` of a column or
 *   table that holds no personal data goes on as `not_personal` (ADR-0061);
 * - a table block with `export` adds `{kind: export, formats: [csv]}`;
 * - a photo column in a form, a list of entries or a step adds
 *   `{kind: media, capture: [photo], class}` with the most sensitive class of
 *   the tables involved; a file column likewise adds
 *   `{kind: media, capture: [file], class}` as an entry of its own after the
 *   photo one (ADR-0117);
 * - a table with `assignment` names the columns of its steps as
 *   `assignment.confirm`; who may assign is a grant, which the author chooses;
 * - forms with `offline: true` name their tables in `spec.offline`;
 * - a document block adds its table (and the customer's article list) to the
 *   store permission, the photo permission like a photo column, and at the end
 *   one `{kind: llm, models, with_data: true}` with every model it names;
 * - `voice` adds `{kind: media, capture: [speech], class}` with the class the
 *   voice section names, as an entry of its own after the photo one.
 *
 * A display app (`display`, ADR-0089) only shows data: the validator refuses
 * everything that writes, asks or exports, so only reading is derived from it.
 */
import { DATA_CLASSES, type Block, type ColumnType, type DataClass, type ParamBinding, type ScreensV1, type Table } from "./types.js";

/** Manifest store column types (manifest.v1.json `ColumnType`). */
export type StoreColumnType = "text" | "integer" | "decimal" | "boolean" | "date" | "datetime" | "attachment";

export interface StoreColumnSpec {
  name: string;
  type: StoreColumnType;
  personal?: true;
  /** The author's declaration that the column holds no personal data (ADR-0061). */
  not_personal?: string;
}

export interface StoreTableSpec {
  name: string;
  class: DataClass;
  columns: StoreColumnSpec[];
  assignment?: { confirm: string[]; screen?: string; handover?: StepHandoverSpec[] };
  /** The author's declaration that the table holds no personal data (ADR-0061). */
  not_personal?: string;
}

/** A confirmation that hands the entry over to a process (ADR-0113). */
export interface StepHandoverSpec {
  step: string;
  target: string;
  fields: Record<string, string>;
  link?: { field: string; screen: string };
}

export interface ViewPermissionSpec { kind: "view"; view: string; params?: Record<string, ParamBinding> }
export interface ToolPermissionSpec { kind: "tool"; connector: string; tools: string[]; access?: "write" | "delete" }
export interface FlowPermissionSpec { kind: "egress"; channel: "flow"; targets: string[] }
export interface StorePermissionSpec { kind: "store"; tables: string[] }
export interface ExportPermissionSpec { kind: "export"; formats: ["csv"] }
export interface MediaPermissionSpec { kind: "media"; capture: ["photo"] | ["file"] | ["speech"]; class: DataClass }
export interface LlmPermissionSpec { kind: "llm"; models: string[]; with_data: true }
export type DerivedPermission = LlmPermissionSpec | ViewPermissionSpec | ToolPermissionSpec | FlowPermissionSpec | StorePermissionSpec | ExportPermissionSpec | MediaPermissionSpec;

/** The part of the manifest `spec` that follows from the blocks. */
export interface ManifestSpecPart {
  permissions: object[];
  store?: { tables: object[] };
  /** Tables whose new entries may wait on a device; only when a form asks for it. */
  offline?: { tables: string[] };
  /**
   * Always undefined: the manifest has no `spec.media`. Photos and speech are
   * `{kind: "media", capture: [...], class}` entries in `permissions`.
   */
  media?: object;
}

const STORE_TYPES: Readonly<Record<ColumnType, StoreColumnType>> = {
  text: "text",
  longtext: "text",
  choice: "text",
  integer: "integer",
  decimal: "decimal",
  boolean: "boolean",
  date: "date",
  datetime: "datetime",
  photo: "attachment",
  file: "attachment",
};

/** Store column type of a screens column type. */
export function storeColumnType(type: ColumnType): StoreColumnType {
  return STORE_TYPES[type];
}

function rank(dataClass: DataClass): number {
  return DATA_CLASSES.indexOf(dataClass);
}

function maxClass(a: DataClass, b: DataClass): DataClass {
  return rank(a) >= rank(b) ? a : b;
}

/** Declared class of a table, raised to `personal` when a column holds personal data. */
export function effectiveTableClass(table: Table): DataClass {
  const declared = table.class ?? "internal";
  return table.columns.some((c) => c.personal === true) ? maxClass(declared, "personal") : declared;
}

/** Columns only the person an entry is assigned to fills, in the order of the steps (ADR-0104). */
export function confirmColumns(table: Table): string[] {
  return (table.assignment?.steps ?? []).flatMap((step) => (step.photo === undefined ? [step.column] : [step.column, step.photo]));
}

/** The first screen that lists a person's own entries of `table`: tasks open it. */
function ownList(screens: ScreensV1, table: string): { screen?: string } {
  const screen = screens.screens.find((s) => s.blocks.some((b) => b.type === "assignments" && b.table === table && b.view === "mine"));
  return screen === undefined ? {} : { screen: screen.id };
}

/** The screen a link to an assigned entry opens: the list of all entries, else the own. */
function entryScreen(screens: ScreensV1, table: string): string | undefined {
  const lists = screens.screens.flatMap((s) => s.blocks.flatMap((b) => (b.type === "assignments" && b.table === table ? [{ view: b.view, screen: s.id }] : [])));
  return (lists.find((l) => l.view === "all") ?? lists.find((l) => l.view === "mine"))?.screen;
}

/** Confirmations that hand the entry over to a process, in manifest form (ADR-0113). */
function stepHandovers(screens: ScreensV1, table: Table): { handover?: StepHandoverSpec[] } {
  const screen = entryScreen(screens, table.name);
  const handover = (table.assignment?.steps ?? []).flatMap((step): StepHandoverSpec[] => {
    if (step.process === undefined) return [];
    const link = step.process.link !== undefined && screen !== undefined ? { link: { field: step.process.link, screen } } : {};
    return [{ step: step.column, target: step.process.target, fields: Object.fromEntries(step.process.fields.map((f) => [f.name, f.column])), ...link }];
  });
  return handover.length === 0 ? {} : { handover };
}

/** Flow targets confirmations hand their entries over to (ADR-0113). */
export function stepTargets(tables: readonly Table[]): string[] {
  return tables.flatMap((t) => (t.assignment?.steps ?? []).flatMap((s) => (s.process === undefined ? [] : [s.process.target])));
}

function sortedParams(params: Record<string, ParamBinding>): Record<string, ParamBinding> {
  return Object.fromEntries(
    Object.entries(params)
      .sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0))
      .map(([key, binding]) => [key, "from_claim" in binding ? { from_claim: binding.from_claim } : { value: binding.value }]),
  );
}

/** Source ids a block reads. */
export function sourcesOf(block: Block): string[] {
  switch (block.type) {
    case "kpi":
    case "chart":
    case "table":
    case "documents":
    case "page":
    case "ask":
    case "status":
      return [block.source];
    case "custom":
      return [...(block.sources ?? [])];
    default:
      return [];
  }
}

/**
 * Sources a block reads to look values up (ADR-0114): the lists behind the
 * fields of a document block and the lookup of a table's import file. They are
 * read like any other source, so their views and tools are derived as well.
 */
export function lookupSourcesOf(block: Block): string[] {
  if (block.type === "document") return block.fields.flatMap((f) => (f.lookup === undefined ? [] : [f.lookup.source]));
  if (block.type === "table" && block.file?.lookup !== undefined) return [block.file.lookup.source];
  return [];
}

/** Flow targets a block names. */
export function targetsOf(block: Block): string[] {
  switch (block.type) {
    case "workflow":
    case "requests":
      return [block.target];
    case "form":
    case "document":
      return block.process === undefined ? [] : [block.process.target];
    default:
      return [];
  }
}

/** Columns whose photos or files a block takes or shows, with their table. */
function photoColumns(block: Block): { readonly table: string; readonly columns: readonly string[] | undefined } | undefined {
  if (block.type === "form" || block.type === "document") return { table: block.table, columns: block.fields.map((f) => f.column) };
  if (block.type === "requests" && block.table !== undefined) return { table: block.table, columns: block.columns };
  if (block.type === "assignments") return { table: block.table, columns: block.columns };
  return undefined;
}

/** Table names a block uses directly (forms, checklists, lists of entries, documents, questions left in a question box, custom blocks). */
export function tablesOf(block: Block): string[] {
  switch (block.type) {
    case "form":
    case "checklist":
    case "assignments":
      return [block.table];
    case "document":
      return [block.table, ...(block.checks ?? []).flatMap((c) => c.articles?.table ?? [])];
    case "requests":
      return block.table === undefined ? [] : [block.table];
    case "ask":
      return block.unanswered === undefined ? [] : [block.unanswered.table];
    case "custom":
      return [...(block.tables ?? [])];
    default:
      return [];
  }
}

/**
 * Derives `spec.permissions`, `spec.store` and the media permission from the
 * screens. The input is expected to be valid (`validateScreens`); references to
 * unknown sources or tables are skipped.
 */
export function deriveManifestSpec(screens: ScreensV1): ManifestSpecPart {
  const sources = screens.sources ?? {};
  const tables = screens.tables ?? [];
  const blocks = screens.screens.flatMap((s) => s.blocks);

  const usedSources = new Set<string>();
  const usedTables = new Set<string>();
  for (const block of blocks) {
    for (const id of [...sourcesOf(block), ...lookupSourcesOf(block)]) {
      const source = sources[id];
      if (source === undefined) continue;
      usedSources.add(id);
      if (source.kind === "table") usedTables.add(source.table);
    }
    for (const name of tablesOf(block)) usedTables.add(name);
  }

  const views = new Map<string, ViewPermissionSpec>();
  for (const id of [...usedSources].sort()) {
    const source = sources[id];
    if (source?.kind !== "view") continue;
    const params = sortedParams(source.params ?? {});
    const permission: ViewPermissionSpec = Object.keys(params).length > 0 ? { kind: "view", view: source.view, params } : { kind: "view", view: source.view };
    views.set(`${source.view}|${JSON.stringify(params)}`, permission);
  }

  const permissions: DerivedPermission[] = [...views.entries()].sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0)).map(([, p]) => p);

  const tools = new Map<string, Set<string>>();
  for (const id of usedSources) {
    const source = sources[id];
    if (source?.kind !== "tool") continue;
    const set = tools.get(source.connector) ?? new Set<string>();
    set.add(source.tool);
    tools.set(source.connector, set);
  }
  for (const connector of [...tools.keys()].sort()) {
    permissions.push({ kind: "tool", connector, tools: [...(tools.get(connector) ?? [])].sort() });
  }
  const writes = new Map<string, Set<string>>();
  for (const block of blocks) {
    if (block.type !== "table" || block.action === undefined || sources[block.source] === undefined) continue;
    const { connector, tool, undo, access = "write" } = block.action;
    const key = JSON.stringify([connector, access]);
    const set = writes.get(key) ?? new Set<string>();
    set.add(tool);
    if (undo !== undefined) set.add(undo);
    writes.set(key, set);
  }
  for (const key of [...writes.keys()].sort()) {
    const [connector, access] = JSON.parse(key) as [string, "write" | "delete"];
    permissions.push({ kind: "tool", connector, tools: [...(writes.get(key) ?? [])].sort(), access });
  }
  const flows = [...new Set([...blocks.flatMap(targetsOf), ...stepTargets(tables)])].sort();
  if (flows.length > 0) {
    permissions.push({ kind: "egress", channel: "flow", targets: flows });
  }

  const declared = new Map(tables.map((t) => [t.name, t]));
  const storeTables = tables.filter((t) => usedTables.has(t.name)).map((t) => t.name);
  if (storeTables.length > 0) {
    permissions.push({ kind: "store", tables: storeTables });
  }

  const exports = blocks.some((b) => b.type === "table" && b.export === true && sources[b.source] !== undefined);
  if (exports) {
    permissions.push({ kind: "export", formats: ["csv"] });
  }

  let mediaClass: DataClass | undefined;
  let fileClass: DataClass | undefined;
  for (const block of blocks) {
    const shown = photoColumns(block);
    const table = shown === undefined ? undefined : declared.get(shown.table);
    if (shown === undefined || table === undefined) continue;
    const confirmed = block.type === "assignments" ? confirmColumns(table) : [];
    // The pages of a document are photos, whether a column keeps one or not; a text has none.
    const pages = block.type === "document" && block.input !== "text";
    const photo = pages || table.columns.some((c) => c.type === "photo" && ((shown.columns?.includes(c.name) ?? true) || confirmed.includes(c.name)));
    if (photo) {
      const tableClass = effectiveTableClass(table);
      mediaClass = mediaClass === undefined ? tableClass : maxClass(mediaClass, tableClass);
    }
    // Files are never pages of a document and never a step's photo.
    const file = table.columns.some((c) => c.type === "file" && (shown.columns?.includes(c.name) ?? true));
    if (file) {
      const tableClass = effectiveTableClass(table);
      fileClass = fileClass === undefined ? tableClass : maxClass(fileClass, tableClass);
    }
  }
  if (mediaClass !== undefined) {
    const media: MediaPermissionSpec = { kind: "media", capture: ["photo"], class: mediaClass };
    permissions.push(media);
  }
  if (fileClass !== undefined) {
    // An entry of its own: photos and files can differ in class.
    const files: MediaPermissionSpec = { kind: "media", capture: ["file"], class: fileClass };
    permissions.push(files);
  }
  if (screens.voice !== undefined) {
    // An entry of its own: photos and spoken words can differ in class.
    const speech: MediaPermissionSpec = { kind: "media", capture: ["speech"], class: screens.voice.class ?? "internal" };
    permissions.push(speech);
  }

  const models = [...new Set(blocks.flatMap((b) => (b.type === "document" ? [b.model] : [])))].sort();
  if (models.length > 0) {
    // The pages are the app's data: without `with_data` nothing above public reaches the model.
    permissions.push({ kind: "llm", models, with_data: true });
  }

  const part: ManifestSpecPart = { permissions };
  if (tables.length > 0) {
    part.store = {
      tables: tables.map(
        (table): StoreTableSpec => ({
          name: table.name,
          class: effectiveTableClass(table),
          columns: table.columns.map((column): StoreColumnSpec => {
            const spec: StoreColumnSpec = { name: column.name, type: storeColumnType(column.type) };
            if (column.personal === true) spec.personal = true;
            else if (column.notPersonal !== undefined && column.notPersonal !== "") spec.not_personal = column.notPersonal;
            return spec;
          }),
          ...(table.assignment === undefined ? {} : { assignment: { confirm: confirmColumns(table), ...ownList(screens, table.name), ...stepHandovers(screens, table) } }),
          ...(table.notPersonal !== undefined && table.notPersonal !== "" && rank(effectiveTableClass(table)) < rank("personal") && table.assignment === undefined ? { not_personal: table.notPersonal } : {}),
        }),
      ),
    };
  }
  const offline = [...new Set(blocks.flatMap((b) => (b.type === "form" && b.offline === true && declared.has(b.table) ? [b.table] : [])))].sort();
  if (offline.length > 0) part.offline = { tables: offline };
  return part;
}

/**
 * Own tables a display app shows. Nothing can fill them: the app holds no form,
 * and no other app writes into them. Such a display stays empty.
 */
export function unfilledTables(screens: ScreensV1): string[] {
  if (screens.display === undefined) return [];
  const shown = new Set(screens.screens.flatMap((s) => s.blocks).flatMap(sourcesOf));
  const tables = Object.entries(screens.sources ?? {}).flatMap(([id, source]) => (source.kind === "table" && shown.has(id) ? [source.table] : []));
  return [...new Set(tables)];
}
