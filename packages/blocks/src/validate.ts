/**
 * Validation of `app.screens.json`.
 *
 * Two stages:
 *
 * 1. The JSON Schema `screens.v1.json` (a byte-identical copy of the core
 *    contract, see `scripts/sync-schema.mjs`), interpreted by the small
 *    evaluator below. A general-purpose validator would compile the schema
 *    with the `Function` constructor, which the app CSP and the check pipeline
 *    forbid, so the runtime carries an interpreter for exactly the keywords the
 *    contract uses.
 * 2. Rules a schema cannot express: references between sources, tables and
 *    blocks, unique ids, columns a checklist needs, and so on.
 *
 * Paths are JSON Pointers (`/screens/0/blocks/2/source`); the root is `""`.
 */
import schemaJson from "./schema/screens.v1.json" with { type: "json" };
import { confirmColumns, effectiveTableClass, sourcesOf } from "./derive.js";
import { foldPhrase } from "./phrases.js";
import { CHECK_STATES, DATA_CLASSES, DATE_RANGE_NAMES, LIMIT_STATES, type Block, type BlockType, type Column, type DocumentBlock, type FilterControl, type FilterField, type FormProcess, type ScreensV1, type Source, type Table, type TableBlock, type VoiceAction } from "./types.js";

export interface ValidationIssue {
  path: string;
  message: string;
}

export type ValidationResult = { ok: true; value: ScreensV1 } | { ok: false; errors: ValidationIssue[] };

type SchemaNode = Readonly<Record<string, unknown>>;

const ROOT = schemaJson as unknown as SchemaNode;
/** At most this many issues are reported; the rest is noise after a broken file. */
const MAX_ISSUES = 50;

function isObject(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function pointer(path: string, key: string | number): string {
  return `${path}/${String(key).replace(/~/gu, "~0").replace(/\//gu, "~1")}`;
}

function resolveRef(node: SchemaNode): SchemaNode {
  let current = node;
  for (let depth = 0; typeof current["$ref"] === "string" && depth < 16; depth += 1) {
    const ref = current["$ref"];
    if (!ref.startsWith("#/")) {
      throw new Error(`unsupported $ref ${ref}`);
    }
    let target: unknown = ROOT;
    for (const part of ref.slice(2).split("/")) {
      target = isObject(target) ? target[part] : undefined;
    }
    if (!isObject(target)) {
      throw new Error(`unresolved $ref ${ref}`);
    }
    current = target;
  }
  return current;
}

const regexCache = new Map<string, RegExp>();
function regex(source: string): RegExp {
  let compiled = regexCache.get(source);
  if (compiled === undefined) {
    compiled = new RegExp(source, "u");
    regexCache.set(source, compiled);
  }
  return compiled;
}

function typeOf(value: unknown): string {
  if (value === null) return "null";
  if (Array.isArray(value)) return "array";
  if (typeof value === "number") return Number.isInteger(value) ? "integer" : "number";
  return typeof value;
}

function typeMatches(expected: string, value: unknown): boolean {
  const actual = typeOf(value);
  return expected === actual || (expected === "number" && actual === "integer");
}

function describe(value: unknown): string {
  return JSON.stringify(value);
}

/** Branch of a `oneOf` chosen by a discriminating `const` property (`type`, `kind`). */
function discriminator(branches: readonly SchemaNode[]): string | undefined {
  const first = branches[0];
  if (first === undefined) return undefined;
  const props = first["properties"];
  if (!isObject(props)) return undefined;
  return Object.keys(props).find((key) =>
    branches.every((branch) => {
      const p = branch["properties"];
      return isObject(p) && isObject(p[key]) && "const" in p[key];
    }),
  );
}

class Evaluator {
  readonly issues: ValidationIssue[] = [];

  add(path: string, message: string): void {
    if (this.issues.length < MAX_ISSUES) {
      this.issues.push({ path, message });
    }
  }

  /** Validates without recording issues; used to try `oneOf` branches. */
  matches(schema: SchemaNode, value: unknown, path: string): boolean {
    const probe = new Evaluator();
    probe.check(schema, value, path);
    return probe.issues.length === 0;
  }

  check(raw: SchemaNode, value: unknown, path: string): void {
    const schema = resolveRef(raw);
    if ("const" in schema && value !== schema["const"]) {
      this.add(path, `must be ${describe(schema["const"])}`);
      return;
    }
    const allowed = schema["enum"];
    if (Array.isArray(allowed) && !allowed.includes(value)) {
      this.add(path, `must be one of ${allowed.map(describe).join(", ")}`);
      return;
    }
    const type = schema["type"];
    if (type !== undefined) {
      const types = Array.isArray(type) ? (type as string[]) : [type as string];
      if (!types.some((t) => typeMatches(t, value))) {
        this.add(path, `must be of type ${types.join(" or ")}`);
        return;
      }
    }
    const oneOf = schema["oneOf"];
    if (Array.isArray(oneOf)) {
      this.oneOf(oneOf.map((b) => resolveRef(b as SchemaNode)), value, path);
    }
    if (typeof value === "string") {
      this.string(schema, value, path);
    } else if (typeof value === "number") {
      if (typeof schema["minimum"] === "number" && value < schema["minimum"]) {
        this.add(path, `must be at least ${String(schema["minimum"])}`);
      }
      if (typeof schema["maximum"] === "number" && value > schema["maximum"]) {
        this.add(path, `must be at most ${String(schema["maximum"])}`);
      }
    } else if (Array.isArray(value)) {
      this.array(schema, value, path);
    } else if (isObject(value)) {
      this.object(schema, value, path);
    }
  }

  private oneOf(branches: SchemaNode[], value: unknown, path: string): void {
    const key = isObject(value) ? discriminator(branches) : undefined;
    if (key !== undefined && isObject(value)) {
      const consts = branches.map((b) => (b["properties"] as Record<string, SchemaNode | undefined>)[key]?.["const"]);
      const index = consts.indexOf(value[key]);
      const branch = branches[index];
      if (branch === undefined) {
        this.add(pointer(path, key), value[key] === undefined ? "is required" : `must be one of ${consts.map(describe).join(", ")}`);
        return;
      }
      this.check(branch, value, path);
      return;
    }
    const matching = branches.filter((b) => this.matches(b, value, path)).length;
    if (matching !== 1) {
      this.add(path, matching === 0 ? "does not match any allowed form" : "matches more than one allowed form");
    }
  }

  private string(schema: SchemaNode, value: string, path: string): void {
    // JSON Schema counts code points, not UTF-16 units or graphemes.
    // eslint-disable-next-line @typescript-eslint/no-misused-spread
    const length = [...value].length;
    if (typeof schema["minLength"] === "number" && length < schema["minLength"]) {
      this.add(path, schema["minLength"] === 1 ? "must not be empty" : `must have at least ${String(schema["minLength"])} characters`);
    }
    if (typeof schema["maxLength"] === "number" && length > schema["maxLength"]) {
      this.add(path, `must have at most ${String(schema["maxLength"])} characters`);
    }
    if (typeof schema["pattern"] === "string" && !regex(schema["pattern"]).test(value)) {
      this.add(path, `has an invalid format (expected ${schema["pattern"]})`);
    }
  }

  private array(schema: SchemaNode, value: readonly unknown[], path: string): void {
    if (typeof schema["minItems"] === "number" && value.length < schema["minItems"]) {
      this.add(path, `must have at least ${String(schema["minItems"])} item(s)`);
    }
    if (typeof schema["maxItems"] === "number" && value.length > schema["maxItems"]) {
      this.add(path, `must have at most ${String(schema["maxItems"])} items`);
    }
    const items = schema["items"];
    if (isObject(items)) {
      value.forEach((item, index) => {
        this.check(items, item, pointer(path, index));
      });
    }
  }

  private object(schema: SchemaNode, value: Record<string, unknown>, path: string): void {
    const keys = Object.keys(value);
    if (typeof schema["minProperties"] === "number" && keys.length < schema["minProperties"]) {
      this.add(path, `must have at least ${String(schema["minProperties"])} propert${schema["minProperties"] === 1 ? "y" : "ies"}`);
    }
    if (typeof schema["maxProperties"] === "number" && keys.length > schema["maxProperties"]) {
      this.add(path, `must have at most ${String(schema["maxProperties"])} properties`);
    }
    const required = schema["required"];
    if (Array.isArray(required)) {
      for (const name of required as string[]) {
        if (!Object.hasOwn(value, name)) {
          this.add(pointer(path, name), "is required");
        }
      }
    }
    const properties = isObject(schema["properties"]) ? (schema["properties"] as Record<string, SchemaNode>) : {};
    const additional = schema["additionalProperties"];
    const names = schema["propertyNames"];
    for (const key of keys) {
      const child = pointer(path, key);
      if (isObject(names)) {
        const probe = new Evaluator();
        probe.check(names, key, child);
        if (probe.issues.length > 0) {
          this.add(child, `the name ${describe(key)} is not allowed`);
          continue;
        }
      }
      // Own properties only: "constructor" is not a property of the schema.
      const sub = Object.hasOwn(properties, key) ? properties[key] : undefined;
      if (sub !== undefined) {
        this.check(sub, value[key], child);
      } else if (additional === false) {
        this.add(child, "is not allowed here");
      } else if (isObject(additional)) {
        this.check(additional, value[key], child);
      }
    }
  }
}

/** Schema stage only. Exported for tests that compare it with a reference validator. */
export function schemaIssues(input: unknown): ValidationIssue[] {
  const evaluator = new Evaluator();
  evaluator.check(ROOT, input, "");
  return evaluator.issues;
}

/** Columns every checklist table needs, with the column types that fit. */
export const CHECKLIST_COLUMNS: Readonly<Record<string, readonly string[]>> = {
  item: ["text", "longtext", "choice"],
  done: ["boolean"],
  period: ["text"],
};

/** Columns the store adds itself; app tables must not declare them. */
export const RESERVED_COLUMNS: readonly string[] = ["id"];

/** Blocks a display app cannot hold: they write, ask, or run code of the author (ADR-0089). */
export const DISPLAY_REFUSED_BLOCKS: readonly BlockType[] = ["form", "checklist", "workflow", "requests", "assignments", "ask", "custom", "filter", "document"];

/** Options a display app cannot use, per block type. */
export const DISPLAY_REFUSED_OPTIONS: Readonly<Partial<Record<BlockType, readonly string[]>>> = {
  table: ["editable", "action", "export", "file"],
  chart: ["drill"],
  documents: ["searchArg"],
};

const DATE_TYPES: readonly string[] = ["date", "datetime"];
const NUMBER_TYPES: readonly string[] = ["integer", "decimal"];
/** Form columns a spoken text cannot fill. */
const NOT_SPOKEN: readonly string[] = ["photo", "file", "boolean"];

function isRealDate(value: string): boolean {
  const time = Date.parse(`${value}T00:00:00Z`);
  return !value.startsWith("0000") && !Number.isNaN(time) && new Date(time).toISOString().startsWith(value);
}

/** Whether `value` can be the start value of a filter control. */
function fitsControl(control: FilterControl, value: unknown): boolean {
  switch (control) {
    case "daterange": {
      if (typeof value === "string") return (DATE_RANGE_NAMES as readonly string[]).includes(value);
      if (!isObject(value)) return false;
      const bounds = [value["from"], value["to"]].filter((b): b is string => typeof b === "string");
      const [first, last] = bounds;
      return bounds.every(isRealDate) && (first === undefined || last === undefined || first <= last);
    }
    case "multi":
      return Array.isArray(value);
    case "search":
      return typeof value === "string";
    case "select":
      return typeof value !== "object";
  }
}

/** A display app only shows data. */
function displayIssues(app: ScreensV1, add: (path: string, message: string) => void): void {
  if (app.display === undefined) return;
  if (app.voice !== undefined) {
    add("/voice", "a display app only shows data; it takes no voice commands");
  }
  app.screens.forEach((screen, s) => {
    screen.blocks.forEach((block, b) => {
      const path = `/screens/${String(s)}/blocks/${String(b)}`;
      if (DISPLAY_REFUSED_BLOCKS.includes(block.type)) {
        add(`${path}/type`, `a display app only shows data; it cannot hold a "${block.type}" block`);
      }
      const options = block as unknown as Readonly<Record<string, unknown>>;
      for (const option of DISPLAY_REFUSED_OPTIONS[block.type] ?? []) {
        if (options[option] !== undefined && options[option] !== false) {
          add(`${path}/${option}`, `a display app only shows data; "${option}" is not possible`);
        }
      }
    });
  });
}

const CURRENCY_CODE = /^[A-Z]{3}$/u;

/** The parts of a value format fit its kind (ADR-0097). */
function formatIssues(app: ScreensV1, add: (path: string, message: string) => void): void {
  for (const [field, format] of Object.entries(app.formats ?? {})) {
    const path = pointer("/formats", field);
    const { kind, unit, decimals } = format;
    if (unit !== undefined && (kind === "percent" || kind === "text")) add(`${path}/unit`, `the format "${kind}" takes no unit`);
    if (unit !== undefined && kind === "currency" && !CURRENCY_CODE.test(unit)) add(`${path}/unit`, "a currency is a code of three capital letters, for example EUR");
    if (decimals !== undefined && (kind === "integer" || kind === "text")) add(`${path}/decimals`, `the format "${kind}" takes no decimals`);
  }
}

/** Voice commands point at existing screens, blocks and fields. */
function voiceIssues(app: ScreensV1, add: (path: string, message: string) => void): void {
  const blocks = new Map<string, Block>();
  for (const block of app.screens.flatMap((s) => s.blocks)) {
    if (!blocks.has(block.id)) blocks.set(block.id, block);
  }
  const target = <T extends BlockType>(id: string, types: readonly T[], path: string): Extract<Block, { type: T }> | undefined => {
    const block = blocks.get(id);
    if (block === undefined || !(types as readonly BlockType[]).includes(block.type)) {
      add(path, `there is no ${types.join(" or ")} block "${id}"`);
      return undefined;
    }
    return block as Extract<Block, { type: T }>;
  };
  const checkAction = (action: VoiceAction, path: string): void => {
    switch (action.kind) {
      case "screen":
        if (!app.screens.some((s) => s.id === action.screen)) add(`${path}/screen`, `there is no screen "${action.screen}"`);
        break;
      case "read":
        target(action.block, ["kpi", "status"], `${path}/block`);
        break;
      case "filter": {
        const block = target(action.filter, ["filter"], `${path}/filter`);
        const field = block?.fields.find((f) => f.field === action.field);
        if (block !== undefined && field === undefined) {
          add(`${path}/field`, `the filter "${action.filter}" has no field "${action.field}"`);
        }
        // A command names one value, also for a control that takes several.
        if (field !== undefined && action.value !== undefined && (field.control === "daterange" || field.control === "search") && !fitsControl(field.control, action.value)) {
          add(`${path}/value`, `this value does not fit the control "${field.control}"`);
        }
        break;
      }
      case "fill": {
        const block = target(action.block, ["form"], `${path}/block`);
        if (block === undefined) break;
        if (!block.fields.some((f) => f.column === action.column)) {
          add(`${path}/column`, `the form "${action.block}" has no field "${action.column}"`);
          break;
        }
        const column = app.tables?.find((t) => t.name === block.table)?.columns.find((c) => c.name === action.column);
        if (column !== undefined && NOT_SPOKEN.includes(column.type)) {
          add(`${path}/column`, `spoken words cannot fill "${action.column}" (${column.type})`);
        }
        break;
      }
      case "reset":
      case "refresh":
        break;
    }
  };
  const ids = new Set<string>();
  const phrases = new Set<string>();
  (app.voice?.commands ?? []).forEach((command, c) => {
    const path = `/voice/commands/${String(c)}`;
    if (ids.has(command.id)) add(`${path}/id`, `the command id "${command.id}" is used twice`);
    ids.add(command.id);
    command.phrases.forEach((phrase, p) => {
      const folded = foldPhrase(phrase);
      if (folded === "") add(`${path}/phrases/${String(p)}`, "the phrase needs at least one letter or digit");
      else if (phrases.has(folded)) add(`${path}/phrases/${String(p)}`, `the phrase "${phrase}" is used twice`);
      phrases.add(folded);
    });
    checkAction(command.action, `${path}/action`);
  });
}

function semanticIssues(app: ScreensV1): ValidationIssue[] {
  const issues: ValidationIssue[] = [];
  const add = (path: string, message: string): void => {
    issues.push({ path, message });
  };
  // Without a prototype, so that a source called "constructor" is only there when the app declares it.
  const sources: Readonly<Record<string, Source>> = Object.assign(Object.create(null) as Record<string, Source>, app.sources);
  const tables = new Map<string, Table>();
  (app.tables ?? []).forEach((table, t) => {
    const path = `/tables/${String(t)}`;
    if (tables.has(table.name)) {
      add(`${path}/name`, `the table name "${table.name}" is used twice`);
    }
    tables.set(table.name, table);
    const seen = new Set<string>();
    table.columns.forEach((column, c) => {
      const cpath = `${path}/columns/${String(c)}`;
      if (seen.has(column.name)) {
        add(`${cpath}/name`, `the column name "${column.name}" is used twice`);
      }
      seen.add(column.name);
      if (RESERVED_COLUMNS.includes(column.name)) {
        add(`${cpath}/name`, `"${column.name}" is added by the platform; choose another name`);
      }
      if (column.type === "choice" && (column.options ?? []).length === 0) {
        add(`${cpath}/options`, "a choice column needs at least one option");
      }
      if (column.type !== "choice" && column.options !== undefined) {
        add(`${cpath}/options`, "options are only allowed for choice columns");
      }
    });
    const taken = new Set<string>();
    (table.assignment?.steps ?? []).forEach((step, i) => {
      for (const [key, type] of [["column", "datetime"], ["photo", "photo"]] as const) {
        const name = step[key];
        if (name === undefined) continue;
        const spath = `${path}/assignment/steps/${String(i)}/${key}`;
        if (taken.has(name)) add(spath, `the column "${name}" is used by two steps`);
        taken.add(name);
        if (table.columns.find((c) => c.name === name)?.type !== type) add(spath, `the table "${table.name}" needs a column "${name}" of type ${type}`);
      }
    });
  });

  const viewParams = new Map<string, string>();
  for (const [id, source] of Object.entries(sources)) {
    const path = pointer("/sources", id);
    if (source.kind === "table" && !tables.has(source.table)) {
      add(`${path}/table`, `there is no table "${source.table}"`);
    }
    if (source.kind === "view") {
      // The manifest binds parameters per view, not per source.
      const params = JSON.stringify(Object.entries(source.params ?? {}).sort(([a], [b]) => (a < b ? -1 : 1)));
      const previous = viewParams.get(source.view);
      if (previous !== undefined && previous !== params) {
        add(`${path}/params`, `the view "${source.view}" is already used with other parameters`);
      }
      viewParams.set(source.view, params);
    }
  }

  const columnOf = (table: Table, name: string): Column | undefined => table.columns.find((c) => c.name === name);
  const tableOfSource = (id: string): Table | undefined => {
    const source = sources[id];
    return source?.kind === "table" ? tables.get(source.table) : undefined;
  };
  const checkSource = (path: string, id: string): boolean => {
    if (!(id in sources)) {
      add(path, `there is no data source "${id}"`);
      return false;
    }
    return true;
  };
  const checkField = (path: string, sourceId: string, field: string | undefined): void => {
    const table = tableOfSource(sourceId);
    if (table !== undefined && field !== undefined && field !== "id" && columnOf(table, field) === undefined) {
      add(path, `the table "${table.name}" has no column "${field}"`);
    }
  };
  /** Type of a column of a table source; undefined when it is not known here (views, tools, Data). */
  const typeOfField = (sourceId: string, field: string): string | undefined => {
    const table = tableOfSource(sourceId);
    return table === undefined ? undefined : columnOf(table, field)?.type;
  };
  const checkNumberField = (path: string, sourceId: string, field: string | undefined, aggregate: string): void => {
    const type = field === undefined || aggregate === "count" ? undefined : typeOfField(sourceId, field);
    if (type !== undefined && !NUMBER_TYPES.includes(type)) add(path, `"${aggregate}" needs a number; "${field ?? ""}" is ${type}`);
  };
  const checkDateField = (path: string, sourceId: string, field: string): void => {
    checkField(path, sourceId, field);
    const type = typeOfField(sourceId, field);
    if (type !== undefined && !DATE_TYPES.includes(type)) add(path, `"${field}" is ${type}, not a date`);
  };
  /** Fields the screen already filters by; reset per screen. */
  let filterFields = new Set<string>();
  const checkFilterField = (path: string, field: FilterField, screenSources: readonly (readonly [string, Source])[]): void => {
    if (filterFields.has(field.field)) add(`${path}/field`, `the screen already filters by "${field.field}"`);
    filterFields.add(field.field);
    // A view or tool may return the field too; its type is not known here.
    const types = screenSources.flatMap(([id]) => typeOfField(id, field.field) ?? []);
    if (field.control === "daterange" && screenSources.every(([, source]) => source.kind === "table") && types.length > 0 && !types.some((t) => DATE_TYPES.includes(t))) {
      add(`${path}/control`, `"${field.field}" is not a date`);
    }
    if (field.default !== undefined && !fitsControl(field.control, field.default)) {
      add(`${path}/default`, `this start value does not fit the control "${field.control}"`);
    }
  };
  const checkTable = (path: string, name: string): Table | undefined => {
    const table = tables.get(name);
    if (table === undefined) {
      add(path, `there is no table "${name}"`);
    }
    return table;
  };

  /** A setting of a document block that names a column with a fixed purpose. */
  const checkTarget = (path: string, table: Table, name: string | undefined, types: readonly string[], taken: Set<string>): Column | undefined => {
    if (name === undefined) return undefined;
    if (taken.has(name)) add(path, `the column "${name}" is used twice in this block`);
    taken.add(name);
    const column = columnOf(table, name);
    if (column === undefined) add(path, `the table "${table.name}" has no column "${name}"`);
    else if (!types.includes(column.type)) add(path, `"${name}" is ${column.type}; needed is ${types.join(" or ")}`);
    return column;
  };
  /** A column for a result: a text, or a choice that offers every state. */
  const checkResult = (path: string, table: Table, name: string | undefined, states: readonly string[], taken: Set<string>): void => {
    const result = checkTarget(path, table, name, ["choice", "text"], taken);
    if (result?.type === "choice" && !states.every((s) => (result.options ?? []).includes(s))) {
      add(path, `"${result.name}" needs the options ${states.join(", ")}`);
    }
  };
  /** The customer's limits fit the fields they are about, and every unit can be compared. */
  const checkLimits = (path: string, table: Table, block: DocumentBlock): void => {
    const units = new Map<string, string>();
    block.limits?.rules.forEach((rule, r) => {
      const rpath = `${path}/limits/rules/${String(r)}`;
      const field = block.fields.find((f) => f.column === rule.field);
      const type = columnOf(table, rule.field)?.type;
      if (field === undefined || type === undefined) {
        add(`${rpath}/field`, `"${rule.field}" is no field of this block`);
        return;
      }
      const number = type === "integer" || type === "decimal";
      if (rule.op !== "eq" && !number) add(`${rpath}/op`, `"${rule.op}" compares numbers; "${rule.field}" is ${type}`);
      else if (typeof rule.value !== (number ? "number" : type === "boolean" ? "boolean" : "string")) add(`${rpath}/value`, `this value does not fit "${rule.field}" (${type})`);
      if ((field.unitColumn === undefined) !== (rule.unit === undefined)) {
        add(`${rpath}/unit`, field.unitColumn === undefined ? `no field holds the unit of "${rule.field}" (unitColumn), so it cannot be compared` : `"${rule.field}" has a field for its unit; name the unit of this limit`);
      } else if (rule.unit !== undefined && (units.get(rule.field) ?? rule.unit) !== rule.unit) {
        add(`${rpath}/unit`, `the limits of "${rule.field}" need one and the same unit`);
      }
      if (rule.unit !== undefined && !units.has(rule.field)) units.set(rule.field, rule.unit);
    });
  };
  /** Acceptance routes (ADR-0112): limits on number fields, a unit that can be compared, each route named once. */
  const checkRoutes = (path: string, table: Table, block: DocumentBlock): void => {
    const { routes } = block;
    if (routes === undefined) return;
    if (block.limits !== undefined) add(`${path}/routes`, "a block checks either limits or acceptance routes, not both");
    const units = new Map<string, string>();
    const names = new Set<string>();
    routes.routes.forEach((route, r) => {
      const rpath = `${path}/routes/routes/${String(r)}`;
      const name = route.name.trim().toLowerCase();
      if (names.has(name)) add(`${rpath}/name`, `the route "${route.name}" is there twice`);
      names.add(name);
      if (route.limits.length === 0) add(`${rpath}/limits`, `the route "${route.name}" has no limits and would take everything`);
      const seen = new Set<string>();
      route.limits.forEach((limit, l) => {
        const lpath = `${rpath}/limits/${String(l)}`;
        const field = block.fields.find((f) => f.column === limit.field);
        const type = columnOf(table, limit.field)?.type;
        if (field === undefined || type === undefined) {
          add(`${lpath}/field`, `"${limit.field}" is no field of this block`);
          return;
        }
        if (seen.has(limit.field)) add(`${lpath}/field`, `the route "${route.name}" names "${limit.field}" twice`);
        seen.add(limit.field);
        if (type !== "integer" && type !== "decimal") add(`${lpath}/field`, `a route compares numbers; "${limit.field}" is ${type}`);
        if (limit.max === undefined && limit.min === undefined) add(lpath, `the limit of "${limit.field}" needs a highest or a lowest value`);
        else if (limit.max !== undefined && limit.min !== undefined && limit.min > limit.max) add(`${lpath}/min`, `the lowest value of "${limit.field}" is above its highest`);
        if ((field.unitColumn === undefined) !== (limit.unit === undefined)) {
          add(`${lpath}/unit`, field.unitColumn === undefined ? `no field holds the unit of "${limit.field}" (unitColumn), so it cannot be compared` : `"${limit.field}" has a field for its unit; name the unit of this limit`);
        } else if (limit.unit !== undefined && (units.get(limit.field) ?? limit.unit) !== limit.unit) {
          add(`${lpath}/unit`, `the limits of "${limit.field}" need one and the same unit`);
        }
        if (limit.unit !== undefined && !units.has(limit.field)) units.set(limit.field, limit.unit);
      });
    });
  };
  /** The hand-over names columns of the table, each field of the process once (ADR-0104). */
  const checkProcess = (path: string, table: Table | undefined, process: FormProcess | undefined): void => {
    const names = new Set<string>();
    (process?.fields ?? []).forEach((field, f) => {
      const fpath = `${path}/process/fields/${String(f)}`;
      if (names.has(field.name)) add(`${fpath}/name`, `the process field "${field.name}" is filled twice`);
      names.add(field.name);
      const column = table === undefined ? undefined : columnOf(table, field.column);
      if (table !== undefined && column === undefined) add(`${fpath}/column`, `the table "${table.name}" has no column "${field.column}"`);
      if (column?.type === "photo") add(`${fpath}/column`, "a photo cannot be handed over to a process; use the link to the entry");
      if (column?.type === "file") add(`${fpath}/column`, "a file cannot be handed over to a process; use the link to the entry");
    });
    const link = process?.link;
    if (link !== undefined && names.has(link)) add(`${path}/process/link`, `the process field "${link}" is filled twice`);
  };
  // A confirmation that goes on to a process names columns like a form (ADR-0113).
  (app.tables ?? []).forEach((table, t) => {
    (table.assignment?.steps ?? []).forEach((step, i) => {
      if (step.process === undefined) return;
      const spath = `/tables/${String(t)}/assignment/steps/${String(i)}`;
      checkProcess(spath, table, step.process);
      const listed = app.screens.some((s) => s.blocks.some((b) => b.type === "assignments" && b.table === table.name));
      if (step.process.link !== undefined && !listed) add(`${spath}/process/link`, `the link needs a list of the entries of "${table.name}" to open`);
    });
  });

  /** A field matched against a source keeps its words and, once chosen, a key (ADR-0114). */
  const checkLookups = (path: string, table: Table, block: DocumentBlock, taken: Set<string>): void => {
    const keys = new Map(block.fields.flatMap((f) => (f.lookup?.keyColumn === undefined ? [] : [[f.lookup.keyColumn, f.column] as const])));
    block.fields.forEach((field, f) => {
      const { lookup } = field;
      if (lookup === undefined) return;
      const lpath = `${path}/fields/${String(f)}/lookup`;
      const type = columnOf(table, field.column)?.type;
      if (type !== undefined && type !== "text" && type !== "longtext") add(`${path}/fields/${String(f)}/column`, `a field that is looked up keeps the words; "${field.column}" has to be text`);
      if (checkSource(`${lpath}/source`, lookup.source)) {
        checkField(`${lpath}/labelField`, lookup.source, lookup.labelField);
        checkField(`${lpath}/keyField`, lookup.source, lookup.keyField);
        if (lookup.within !== undefined) checkField(`${lpath}/within/field`, lookup.source, lookup.within.field);
      }
      if (lookup.keyColumn !== undefined) {
        if (lookup.keyField === undefined) add(`${lpath}/keyColumn`, "the key column needs the field that holds the key (keyField)");
        checkTarget(`${lpath}/keyColumn`, table, lookup.keyColumn, ["text", "integer"], taken);
      }
      if (lookup.within !== undefined && (keys.get(lookup.within.column) ?? field.column) === field.column) {
        add(`${lpath}/within/column`, "this has to be the key column of another field of this block");
      }
    });
  };

  /** An import file for another system is made from an app table (ADR-0114). */
  const checkFile = (path: string, block: TableBlock): void => {
    const { file } = block;
    if (file === undefined) return;
    const fpath = `${path}/file`;
    if (block.export !== true) add(fpath, "an import file is an export; set export");
    const source = sources[block.source];
    if (source !== undefined && source.kind !== "table") {
      add(fpath, "an import file is made from a table of the app");
      return;
    }
    const table = tableOfSource(block.source);
    const column = (cpath: string, name: string): void => {
      if (table === undefined) return;
      const found = columnOf(table, name);
      if (found === undefined) add(cpath, `the table "${table.name}" has no column "${name}"`);
      else if (found.type === "photo") add(cpath, "a photo cannot go into an import file");
      else if (found.type === "file") add(cpath, "a file cannot go into an import file");
    };
    (file.only ?? []).forEach((condition, i) => {
      column(`${fpath}/only/${String(i)}/column`, condition.column);
    });
    const { lookup } = file;
    if (lookup !== undefined) {
      if (checkSource(`${fpath}/lookup/source`, lookup.source)) checkField(`${fpath}/lookup/field`, lookup.source, lookup.field);
      column(`${fpath}/lookup/column`, lookup.column);
    }
    file.columns.forEach((entry, i) => {
      const cpath = `${fpath}/columns/${String(i)}`;
      if ([entry.field, entry.lookup, entry.value].filter((x) => x !== undefined).length !== 1) add(cpath, "a column of the file takes exactly one of field, lookup and value");
      if (entry.field !== undefined) column(`${cpath}/field`, entry.field);
      if (entry.lookup !== undefined && lookup === undefined) add(`${cpath}/lookup`, "the file looks nothing up (lookup)");
    });
  };

  const checkDocument = (path: string, block: DocumentBlock): void => {
    const table = checkTable(`${path}/table`, block.table);
    const kinds = new Set<string>();
    (block.checks ?? []).forEach((check, c) => {
      const cpath = `${path}/checks/${String(c)}`;
      if (kinds.has(check.kind)) add(`${cpath}/kind`, `the check "${check.kind}" is there twice`);
      kinds.add(check.kind);
      const { articles } = check;
      if (articles === undefined) return;
      if (check.kind !== "dangerous_goods") add(`${cpath}/articles`, "a list of articles belongs to the check for dangerous goods");
      const list = checkTable(`${cpath}/articles/table`, articles.table);
      if (list === undefined) return;
      const used = new Set<string>();
      checkTarget(`${cpath}/articles/articleColumn`, list, articles.articleColumn, ["text", "integer"], used);
      checkTarget(`${cpath}/articles/unColumn`, list, articles.unColumn, ["text", "integer"], used);
    });
    if (block.input === "text" && block.pageColumn !== undefined) add(`${path}/pageColumn`, "a text has no page to keep");
    if (block.morePageColumns !== undefined && block.pageColumn === undefined) add(`${path}/morePageColumns`, "the first page has no column (pageColumn)");
    if (table === undefined) return;
    const taken = new Set<string>();
    block.fields.forEach((field, f) => {
      const fpath = `${path}/fields/${String(f)}/column`;
      if (taken.has(field.column)) add(fpath, `the column "${field.column}" appears twice in the form`);
      taken.add(field.column);
      const column = columnOf(table, field.column);
      if (column === undefined) add(fpath, `the table "${table.name}" has no column "${field.column}"`);
      else if (column.type === "photo") add(fpath, `a photo cannot be read from a document; "${field.column}" can keep the first page instead (pageColumn)`);
      else if (column.type === "file") add(fpath, `a file cannot be read from a document; "${field.column}" is a file column`);
      if (field.unitColumn === undefined) return;
      const upath = `${path}/fields/${String(f)}/unitColumn`;
      const unit = columnOf(table, field.unitColumn);
      if (column !== undefined && column.type !== "integer" && column.type !== "decimal") add(upath, `only a number has a unit; "${field.column}" is ${column.type}`);
      else if (!block.fields.some((other) => other.column === field.unitColumn) || (unit?.type !== "text" && unit?.type !== "choice")) add(upath, `"${field.unitColumn}" has to be a field of this block of the type text or choice`);
    });
    checkLookups(path, table, block, taken);
    checkTarget(`${path}/pageColumn`, table, block.pageColumn, ["photo"], taken);
    (block.morePageColumns ?? []).forEach((name, i) => {
      checkTarget(`${path}/morePageColumns/${String(i)}`, table, name, ["photo"], taken);
    });
    checkProcess(path, table, block.process);
    checkTarget(`${path}/textColumn`, table, block.textColumn, ["longtext"], taken);
    (block.checks ?? []).forEach((check, c) => {
      checkResult(`${path}/checks/${String(c)}/resultColumn`, table, check.resultColumn, CHECK_STATES, taken);
      checkTarget(`${path}/checks/${String(c)}/signsColumn`, table, check.signsColumn, ["longtext"], taken);
    });
    checkLimits(path, table, block);
    checkResult(`${path}/limits/resultColumn`, table, block.limits?.resultColumn, LIMIT_STATES, taken);
    checkTarget(`${path}/limits/reasonColumn`, table, block.limits?.reasonColumn, ["longtext"], taken);
    checkRoutes(path, table, block);
    checkResult(`${path}/routes/resultColumn`, table, block.routes?.resultColumn, LIMIT_STATES, taken);
    checkTarget(`${path}/routes/routeColumn`, table, block.routes?.routeColumn, ["text"], taken);
    checkTarget(`${path}/routes/reasonColumn`, table, block.routes?.reasonColumn, ["longtext"], taken);
  };

  const screenIds = new Set<string>();
  const blockIds = new Set<string>();
  app.screens.forEach((screen, s) => {
    const spath = `/screens/${String(s)}`;
    if (screenIds.has(screen.id)) {
      add(`${spath}/id`, `the screen id "${screen.id}" is used twice`);
    }
    screenIds.add(screen.id);
    if (screen.onlyFor !== undefined) {
      const table = checkTable(`${spath}/onlyFor/table`, screen.onlyFor.table);
      if (screen.onlyFor.right === "assign" && table !== undefined && table.assignment === undefined) add(`${spath}/onlyFor/right`, `the entries of the table "${table.name}" are not assigned to anybody`);
      if (app.display !== undefined) add(`${spath}/onlyFor`, "a display shows the same to everybody");
      if (s === 0 && app.screens.every((x) => x.onlyFor !== undefined)) add(`${spath}/onlyFor`, "one screen has to be there for everybody");
    }
    filterFields = new Set();
    const screenSources = screen.blocks.flatMap(sourcesOf).flatMap((id) => {
      const source = sources[id];
      return source === undefined ? [] : [[id, source] as const];
    });
    screen.blocks.forEach((block, b) => {
      const path = `${spath}/blocks/${String(b)}`;
      if (blockIds.has(block.id)) {
        add(`${path}/id`, `the block id "${block.id}" is used twice`);
      }
      blockIds.add(block.id);
      switch (block.type) {
        case "heading":
        case "text":
          break;
        case "kpi":
          if (checkSource(`${path}/source`, block.source)) {
            checkField(`${path}/field`, block.source, block.field);
            checkNumberField(`${path}/field`, block.source, block.field, block.aggregate ?? "count");
            if (block.compare !== undefined) checkDateField(`${path}/compare/field`, block.source, block.compare.field);
            if (block.spark !== undefined) checkDateField(`${path}/spark/field`, block.source, block.spark.field);
          }
          if ((block.aggregate ?? "count") !== "count" && block.field === undefined) {
            add(`${path}/field`, `"${block.aggregate ?? ""}" needs a field to calculate with`);
          }
          break;
        case "chart":
          if (checkSource(`${path}/source`, block.source)) {
            checkField(`${path}/x`, block.source, block.x);
            checkField(`${path}/y`, block.source, block.y);
            checkNumberField(`${path}/y`, block.source, block.y, block.aggregate ?? "count");
            checkField(`${path}/series`, block.source, block.series);
            checkField(`${path}/plan`, block.source, block.plan);
            checkNumberField(`${path}/plan`, block.source, block.plan, block.aggregate ?? "count");
            const type = typeOfField(block.source, block.x);
            if (block.dateGroup !== undefined && type !== undefined && !DATE_TYPES.includes(type)) {
              add(`${path}/dateGroup`, `grouping by period needs a date; "${block.x}" is ${type}`);
            }
          }
          if (block.series !== undefined && (block.chart === "pie" || block.chart === "donut")) {
            add(`${path}/series`, "pie and donut charts show one data set; leave out the series");
          }
          if (block.plan !== undefined && (block.series !== undefined || block.y === undefined || (block.aggregate ?? "count") === "count" || block.chart === "pie" || block.chart === "donut" || block.chart === "stacked_bar")) {
            add(`${path}/plan`, "a plan stands beside a sum or average of y, without series, in a bar, line or area chart");
          }
          if (block.chart === "stacked_bar" && block.aggregate === "avg") {
            add(`${path}/aggregate`, "stacked bars add up, and averages cannot be added; choose another chart");
          }
          if ((block.aggregate ?? "count") !== "count" && block.y === undefined) {
            add(`${path}/y`, `"${block.aggregate ?? ""}" needs a field to calculate with`);
          }
          break;
        case "table":
          if (checkSource(`${path}/source`, block.source)) {
            (block.columns ?? []).forEach((column, c) => {
              checkField(`${path}/columns/${String(c)}/field`, block.source, column.field);
            });
            if (block.editable === true && sources[block.source]?.kind !== "table") {
              add(`${path}/editable`, "only tables of the app can be edited, not data views");
            }
          }
          checkFile(path, block);
          break;
        case "form": {
          const table = checkTable(`${path}/table`, block.table);
          const seen = new Set<string>();
          block.fields.forEach((field, f) => {
            const fpath = `${path}/fields/${String(f)}/column`;
            if (seen.has(field.column)) {
              add(fpath, `the column "${field.column}" appears twice in the form`);
            }
            seen.add(field.column);
            if (table !== undefined && columnOf(table, field.column) === undefined) {
              add(fpath, `the table "${table.name}" has no column "${field.column}"`);
            }
            if (table !== undefined && confirmColumns(table).includes(field.column)) {
              add(fpath, `the person the entry is assigned to fills "${field.column}", not the form`);
            }
          });
          checkProcess(path, table, block.process);
          if (block.offline === true && table !== undefined && DATA_CLASSES.indexOf(effectiveTableClass(table)) > DATA_CLASSES.indexOf("internal")) {
            add(`${path}/offline`, "only entries up to the class internal may wait on a device");
          }
          break;
        }
        case "checklist": {
          const table = checkTable(`${path}/table`, block.table);
          if (table !== undefined) {
            const needed: Record<string, readonly string[]> = { ...CHECKLIST_COLUMNS, ...(block.notes ?? true ? { note: ["text", "longtext"] } : {}) };
            for (const [name, types] of Object.entries(needed)) {
              const column = columnOf(table, name);
              if (column === undefined || !types.includes(column.type)) {
                add(`${path}/table`, `the table "${table.name}" needs a column "${name}" of type ${types.join(" or ")}`);
              }
            }
          }
          break;
        }
        case "custom":
          (block.sources ?? []).forEach((id, i) => checkSource(`${path}/sources/${String(i)}`, id));
          (block.tables ?? []).forEach((name, i) => checkTable(`${path}/tables/${String(i)}`, name));
          break;
        case "documents":
          if (checkSource(`${path}/source`, block.source)) {
            checkField(`${path}/titleField`, block.source, block.titleField);
            checkField(`${path}/textField`, block.source, block.textField);
            checkField(`${path}/dateField`, block.source, block.dateField);
            checkField(`${path}/linkField`, block.source, block.linkField);
            if (block.searchArg !== undefined && sources[block.source]?.kind !== "tool") {
              add(`${path}/searchArg`, "searching needs a tool source; data views and tables take no input");
            }
          }
          break;
        case "page":
          if (checkSource(`${path}/source`, block.source)) {
            checkField(`${path}/field`, block.source, block.field);
            checkField(`${path}/titleField`, block.source, block.titleField);
          }
          break;
        case "ask":
          if (checkSource(`${path}/source`, block.source) && sources[block.source]?.kind !== "tool") {
            add(`${path}/source`, "a question box needs a tool source; data views and tables take no input");
          }
          if (block.unanswered !== undefined) {
            // The question goes into a text column; steps of an assignment are times, so it never fills one.
            const table = checkTable(`${path}/unanswered/table`, block.unanswered.table);
            const column = table === undefined ? undefined : columnOf(table, block.unanswered.column);
            if (table !== undefined && column === undefined) add(`${path}/unanswered/column`, `the table "${table.name}" has no column "${block.unanswered.column}"`);
            else if (column !== undefined && !["text", "longtext"].includes(column.type)) add(`${path}/unanswered/column`, `"${column.name}" is ${column.type}; a question needs text or longtext`);
          }
          break;
        case "workflow":
          (block.fields ?? []).forEach((field, f) => {
            const fpath = `${path}/fields/${String(f)}/options`;
            if (field.type === "choice" && (field.options ?? []).length === 0) add(fpath, "a choice field needs at least one option");
            if (field.type !== "choice" && field.options !== undefined) add(fpath, "options are only allowed for choice fields");
          });
          break;
        case "requests": {
          if (block.table === undefined) {
            for (const key of ["labelColumn", "columns"] as const) {
              if (block[key] !== undefined) add(`${path}/${key}`, "columns need a table");
            }
            break;
          }
          const table = checkTable(`${path}/table`, block.table);
          if (table === undefined) break;
          const named = [...(block.labelColumn === undefined ? [] : [["labelColumn", block.labelColumn] as const]), ...(block.columns ?? []).map((c, i) => [`columns/${String(i)}`, c] as const)];
          for (const [key, name] of named) {
            if (columnOf(table, name) === undefined) add(`${path}/${key}`, `the table "${table.name}" has no column "${name}"`);
          }
          break;
        }
        case "document":
          checkDocument(path, block);
          break;
        case "assignments": {
          const table = checkTable(`${path}/table`, block.table);
          if (table === undefined) break;
          if (table.assignment === undefined) add(`${path}/table`, `the entries of the table "${table.name}" are not assigned to anybody`);
          const named = [
            ...(["labelColumn", "dateColumn"] as const).flatMap((key) => (block[key] === undefined ? [] : [[key, block[key]] as const])),
            ...(block.columns ?? []).map((c, i) => [`columns/${String(i)}`, c] as const),
          ];
          for (const [key, name] of named) {
            if (columnOf(table, name) === undefined) add(`${path}/${key}`, `the table "${table.name}" has no column "${name}"`);
          }
          const date = block.dateColumn === undefined ? undefined : columnOf(table, block.dateColumn);
          if (date !== undefined && !DATE_TYPES.includes(date.type)) add(`${path}/dateColumn`, "the due date needs a date column");
          break;
        }
        case "filter":
          block.fields.forEach((field, f) => {
            checkFilterField(`${path}/fields/${String(f)}`, field, screenSources);
          });
          break;
        case "status": {
          if (checkSource(`${path}/source`, block.source)) {
            checkField(`${path}/labelField`, block.source, block.labelField);
            checkField(`${path}/valueField`, block.source, block.valueField);
          }
          const ordered = block.rules.flatMap((rule, r) => (rule.op === "eq" ? [] : [[rule, r] as const]));
          for (const [rule, r] of ordered) {
            if (typeof rule.value !== "number") add(`${path}/rules/${String(r)}/value`, `the comparison "${rule.op}" needs a number`);
          }
          const type = typeOfField(block.source, block.valueField);
          if (ordered.length > 0 && type !== undefined && !NUMBER_TYPES.includes(type)) {
            add(`${path}/valueField`, `the rules compare sizes; "${block.valueField}" is ${type}`);
          }
          break;
        }
      }
    });
  });
  formatIssues(app, add);
  voiceIssues(app, add);
  displayIssues(app, add);
  return issues;
}

/**
 * Validates `app.screens.json` against the schema and the cross-reference
 * rules. On success, `value` is the input itself, typed.
 */
export function validateScreens(input: unknown): ValidationResult {
  if (isObject(input) && input["version"] !== undefined && input["version"] !== 1) {
    return {
      ok: false,
      errors: [{ path: "/version", message: `version ${describe(input["version"])} is not supported by this runtime (expected 1)` }],
    };
  }
  const issues = schemaIssues(input);
  if (issues.length > 0) {
    return { ok: false, errors: issues };
  }
  const value = input as ScreensV1;
  const semantic = semanticIssues(value);
  return semantic.length > 0 ? { ok: false, errors: semantic.slice(0, MAX_ISSUES) } : { ok: true, value };
}
