/**
 * The first page of a dashboard or display over company data (ADR-0098): built
 * from what the catalog says about the source. A type decides what a field is
 * used for; its name can only rule it out (a customer number is not added up).
 * No block names a field that is not known: without known fields the page holds
 * the number of entries and the list.
 */
import type { ManifestOptions } from "../../../api/types";
import { looksLikeCode, looksLikeShare, namesCurrency, namesOnly } from "./formats";
import {
  answerLists, type Block, catalogFields, compact, controlFor, DEFAULT_DISPLAY, ensureToolSource, ensureViewSource, type FilterField, isDateType, isNumberType, type KnownField,
  type ParamBinding, type Scalar, type Screens, setSource, sourceFields, type ToolSource,
} from "./model";

/** Where the figures of a new dashboard or display come from. */
export type StartData =
  | { readonly kind: "tool"; readonly connector: string; readonly tool: string; readonly rows?: string | undefined; readonly args?: Readonly<Record<string, Scalar>> | undefined }
  | { readonly kind: "view"; readonly view: string; readonly params?: Readonly<Record<string, ParamBinding>> | undefined }
  /** A table of the app itself, filled with a form; `fields` as the author named them. */
  | { readonly kind: "table"; readonly fields: string };

export type CompanyData = Exclude<StartData, { readonly kind: "table" }>;

/** Titles of the first page, in the author's language; `{field}` is the name of a field. */
export interface PageTexts {
  readonly count: string;
  readonly sum: string;
  readonly by: string;
  readonly trend: string;
  readonly list: string;
}

const MAX_LIST_FIELDS = 6;

/** `grand_total` -> `Grand total`: the name of the field as a person reads it, nothing added. */
export function readableName(name: string): string {
  const text = name.replace(/[_.-]+/gu, " ").replace(/(\p{Ll})(\p{Lu})/gu, (_, a: string, b: string) => `${a} ${b.toLowerCase()}`).trim();
  return text === "" ? name : text.charAt(0).toUpperCase() + text.slice(1);
}

/** What the fields of a source are used for on the first page. */
export function pageFields(fields: readonly KnownField[]): {
  readonly sum: KnownField | undefined;
  readonly group: KnownField | undefined;
  readonly date: KnownField | undefined;
  readonly filter: readonly KnownField[];
  readonly list: readonly KnownField[];
} {
  const values = fields.filter((f) => f.type === "choice" || (f.type === "text" && !looksLikeCode(f) && !namesCurrency(f)));
  const date = fields.find((f) => isDateType(f.type));
  const typed = new Set([...fields].sort((a, b) => Number(a.type === undefined) - Number(b.type === undefined)).slice(0, MAX_LIST_FIELDS));
  return {
    sum: fields.find((f) => isNumberType(f.type) && !namesOnly(f) && !looksLikeShare(f)),
    group: values.find((f) => f.type === "choice") ?? values[0],
    date,
    filter: [...(date === undefined ? [] : [date]), ...values.slice(0, 2)],
    // Fields of unknown type may hold more than a table cell can show; they only fill up the row.
    list: fields.filter((f) => typed.has(f)),
  };
}

type Tool = ManifestOptions["connectors"][number]["tools"][number];

/** Name of the input every listing function has for how many entries it answers with (connector conformance). */
export const PAGE_SIZE = "limit";

export function findTool(options: ManifestOptions | undefined, connector: string, tool: string): Tool | undefined {
  return options?.connectors.find((c) => c.name === connector)?.tools.find((x) => x.name === tool);
}

/** The most entries a function gives in one answer; `undefined` when it does not say. */
export function pageLimit(tool: Tool | undefined): number | undefined {
  const spec = tool?.input_schema.properties[PAGE_SIZE];
  return spec?.type === "integer" && typeof spec.maximum === "number" && spec.maximum >= 1 ? spec.maximum : undefined;
}

/** Without this a list answers with its small standard page, and every figure counts only that. */
export function largestPage(tool: Tool | undefined): Readonly<Record<string, Scalar>> {
  const limit = pageLimit(tool);
  return limit === undefined ? {} : { [PAGE_SIZE]: limit };
}

function bind(data: CompanyData, catalog: ManifestOptions | undefined): { readonly screens: Screens; readonly id: string } {
  const empty: Screens = { version: 1, screens: [] };
  if (data.kind === "view") {
    const { screens, id } = ensureViewSource(empty, data.view);
    const params = data.params ?? {};
    return { screens: Object.keys(params).length === 0 ? screens : setSource(screens, id, { kind: "view", view: data.view, params }), id };
  }
  const { screens, id } = ensureToolSource(empty, data.connector, data.tool, data.rows);
  const args = { ...largestPage(findTool(catalog, data.connector, data.tool)), ...(data.args ?? {}) };
  const source = screens.sources?.[id] as ToolSource;
  return { screens: Object.keys(args).length === 0 ? screens : setSource(screens, id, { ...source, args }), id };
}

export interface PageOptions {
  readonly title: string;
  readonly intro: string;
  readonly texts: PageTexts;
  readonly catalog: ManifestOptions | undefined;
}

/** A complete app of `kind` that reads `data`; `known` says whether the catalog names its fields. */
export function screensFromSource(kind: "dashboard" | "display", data: CompanyData, options: PageOptions): { readonly screens: Screens; readonly known: boolean } {
  const { screens: base, id: source } = bind(data, options.catalog);
  const { texts } = options;
  const fields = sourceFields(base, source, catalogFields(options.catalog));
  const { sum, group, date, filter, list } = pageFields(fields);
  const title = (text: string, field: KnownField): string => text.replace("{field}", () => readableName(field.label)).slice(0, 120);
  const figure = sum === undefined ? ("full" as const) : ("half" as const);
  const chart = group === undefined || date === undefined ? ("full" as const) : ("half" as const);
  const figures: Block[] = [
    { id: "kpi_count", type: "kpi", width: figure, source, label: texts.count, aggregate: "count" },
    ...(sum === undefined ? [] : [{ id: "kpi_sum", type: "kpi", width: figure, source, label: title(texts.sum, sum), aggregate: "sum", field: sum.name } as const]),
    ...(group === undefined ? [] : [{ id: "chart", type: "chart", width: chart, source, title: title(texts.by, group), chart: "bar", x: group.name, aggregate: "count" } as const]),
    ...(date === undefined ? [] : [{ id: "chart_trend", type: "chart", width: chart, source, title: texts.trend, chart: "area", x: date.name, dateGroup: "month", aggregate: "count" } as const]),
  ];
  const table: Block = compact({
    id: "entries",
    type: "table",
    source,
    title: texts.list,
    search: kind === "dashboard",
    columns: list.length === 0 ? undefined : list.map((f) => ({ field: f.name, label: readableName(f.label).slice(0, 120) })),
  });
  const intro: Block[] = options.intro === "" ? [] : [{ id: "intro", type: "text", text: options.intro.slice(0, 2000) }];
  const main = { id: "main", title: options.title.slice(0, 120) };
  const known = fields.length > 0;
  if (kind === "dashboard") {
    const choices: Block[] = filter.length === 0 ? [] : [{ id: "filter", type: "filter", width: "full", fields: filter.map((f): FilterField => ({ field: f.name, label: readableName(f.label).slice(0, 120), control: controlFor(f.type) })) }];
    return { screens: { ...base, screens: [{ ...main, blocks: [...intro, ...choices, ...figures, table] }] }, known };
  }
  // On a screen the list gets a page of its own as soon as there is more than one figure to show.
  const pages = figures.length === 1 ? [{ ...main, blocks: [...intro, ...figures, table] }] : [{ ...main, blocks: [...intro, ...figures] }, { id: "entries", title: texts.list, blocks: [table] }];
  return { screens: { ...base, screens: pages, display: { ...DEFAULT_DISPLAY, ...(pages.length > 1 ? { rotateSeconds: 30 } : {}) } }, known };
}

// --- what can be chosen --------------------------------------------------------

/** One value to ask for: an argument of a function or a parameter of a view. */
export interface InputSpec {
  readonly name: string;
  readonly type: "text" | "number" | "integer" | "boolean" | "date";
  /** Allowed values, when the source names them. */
  readonly options?: readonly Scalar[] | undefined;
  readonly description?: string | undefined;
}

type View = ManifestOptions["views"][number];

const INPUT_TYPES: Readonly<Record<string, InputSpec["type"]>> = { string: "text", number: "number", integer: "integer", boolean: "boolean", date: "date" };

/** Why an entry cannot be chosen; `level` names the qualification it needs. */
export type Refusal = { readonly reason: "level"; readonly level: string } | { readonly reason: "refused" } | { readonly reason: "argument"; readonly names: readonly string[] };

function refusalOf(decision: { readonly allowed: boolean; readonly reason_code: string; readonly required_level: string } | undefined): Refusal | undefined {
  if (decision === undefined || decision.allowed) return undefined;
  return decision.reason_code === "qualification_required" ? { reason: "level", level: decision.required_level } : { reason: "refused" };
}

/** Required arguments of a function that a fixed value can fill, and the names of those it cannot. */
export function requiredArgs(tool: Tool): { readonly inputs: readonly InputSpec[]; readonly unfit: readonly string[] } {
  const inputs: InputSpec[] = [];
  const unfit: string[] = [];
  for (const name of tool.input_schema.required) {
    const spec = tool.input_schema.properties[name];
    const options = spec?.enum ?? undefined;
    const type = options === undefined ? INPUT_TYPES[spec?.type ?? ""] : ("text" as const);
    if (type === undefined || !/^[A-Za-z_]\w{0,63}$/u.test(name) || inputs.length >= 16) unfit.push(name);
    else inputs.push({ name, type, options, description: spec?.description ?? undefined });
  }
  return { inputs, unfit };
}

/** Parameters of a view with a value to ask for. */
export function viewInput(param: View["params"][number]): InputSpec {
  return { name: param.name, type: INPUT_TYPES[param.type] ?? "text", options: param.enum.length === 0 ? undefined : param.enum };
}

export function toolRefusal(tool: Tool): Refusal | undefined {
  const { unfit } = requiredArgs(tool);
  return refusalOf(tool.access.find((a) => a.access === "read")) ?? (unfit.length === 0 ? undefined : { reason: "argument", names: unfit });
}

export function viewRefusal(view: View): Refusal | undefined {
  return refusalOf(view.decision);
}

/** Reading functions of the connected systems, usable or not. */
export function readingTools(options: ManifestOptions | undefined): readonly { readonly connector: string; readonly tool: Tool }[] {
  return (options?.connectors ?? []).flatMap((c) => c.tools.filter((tool) => tool.max_access === "read").map((tool) => ({ connector: c.name, tool })));
}

/** Lists of a function the author has to choose between; empty when there is at most one. */
export function listChoices(options: ManifestOptions | undefined, connector: string, tool: string): ReturnType<typeof answerLists> {
  const lists = answerLists(options, connector, tool);
  return lists.length > 1 ? lists : [];
}
