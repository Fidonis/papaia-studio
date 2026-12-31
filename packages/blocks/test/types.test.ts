/**
 * The hand-written types in src/types.ts against the contract: every object
 * definition must list exactly the schema's properties (with the same
 * required ones), and every enum the same values. The key records below are
 * typed so that tsc fails when a property is added to or removed from a type
 * without updating them; the test fails when the schema changes.
 */
import { join } from "node:path";

import { describe, expect, it } from "vitest";

import {
  BLOCK_TYPES,
  COLUMN_TYPES,
  DATA_CLASSES,
  PERIODS,
  WIDTHS,
  FIELD_FORMAT_KINDS,
  FILE_DATE_FORMATS,
  FILE_ENCODINGS,
  type Display,
  type FieldFormat,
  type FilterBlock,
  type FilterField,
  type KpiCompare,
  type KpiSpark,
  type StatusBlock,
  type StatusRule,
  type Voice,
  type VoiceAction,
  type VoiceCommand,
  type ChartBlock,
  type ChecklistBlock,
  type Column,
  type AskBlock,
  type AskUnanswered,
  type CustomBlock,
  type DocumentArticles,
  type DocumentBlock,
  type DocumentCheck,
  type DocumentLimits,
  type DocumentRoutes,
  type AcceptanceRoute,
  type RouteLimit,
  type LimitRule,
  type DocumentField,
  type ExportFile,
  type FieldLookup,
  type FileColumn,
  type FileCondition,
  type FileLookup,
  type DocumentsBlock,
  type PageBlock,
  type ToolSource,
  type DataSource,
  type DataFilter,
  type FormBlock,
  type FormField,
  type FormProcess,
  type FormProcessField,
  type HeadingBlock,
  type KpiBlock,
  type Screen,
  type ScreensV1,
  type Table,
  type TableAction,
  type TableBlock,
  type TableColumnRef,
  type TableSource,
  type TextBlock,
  type ViewSource,
  type RequestsBlock,
  type WorkflowBlock,
  type WorkflowField,
} from "../src/types.js";
import { CORE_SCHEMA_DIR, readJson } from "./helpers.js";

type Schema = Record<string, unknown>;

function at<T>(value: T | undefined, what: string): T {
  if (value === undefined) throw new Error(`missing ${what}`);
  return value;
}

/** Every key of T, with whether it is required. Missing or extra keys are type errors. */
type Keys<T> = { [K in keyof T]-?: object extends Pick<T, K> ? "optional" : "required" };

const schema = readJson(join(CORE_SCHEMA_DIR, "screens.v1.json")) as Schema;
const defs = schema["$defs"] as Record<string, Schema>;

function shape(node: Schema): Record<string, "required" | "optional"> {
  const required = new Set((node["required"] as string[] | undefined) ?? []);
  return Object.fromEntries(Object.keys(node["properties"] as Schema).map((k) => [k, required.has(k) ? "required" : "optional"]));
}

function def(name: string): Schema {
  const node = defs[name];
  if (node === undefined) throw new Error(`no $def ${name}`);
  return node;
}

function prop(node: Schema, name: string): Schema {
  return at((node["properties"] as Record<string, Schema | undefined>)[name], name);
}

function items(node: Schema, property: string): Schema {
  return at((node["properties"] as Record<string, Schema | undefined>)[property], property)["items"] as Schema;
}

function enumOf(node: Schema): unknown[] {
  return node["enum"] as unknown[];
}

const sources = (def("Source")["oneOf"] as Schema[]);
const actions = def("VoiceAction")["oneOf"] as Schema[];

const CASES: [string, Schema, Record<string, string>][] = [
  ["ScreensV1", schema, { version: "required", sources: "optional", tables: "optional", screens: "required", labels: "optional", formats: "optional", display: "optional", voice: "optional" } satisfies Keys<ScreensV1>],
  ["FieldFormat", def("FieldFormat"), { kind: "required", unit: "optional", decimals: "optional" } satisfies Keys<FieldFormat>],
  ["Display", def("Display"), { refreshSeconds: "optional", rotateSeconds: "optional", clock: "optional", theme: "optional" } satisfies Keys<Display>],
  ["Voice", def("Voice"), { class: "optional", language: "optional", commands: "optional", dictation: "optional" } satisfies Keys<Voice>],
  ["VoiceCommand", def("VoiceCommand"), { id: "required", phrases: "required", action: "required" } satisfies Keys<VoiceCommand>],
  ["VoiceAction screen", at(actions[0], "action 0"), { kind: "required", screen: "required" } satisfies Keys<Extract<VoiceAction, { kind: "screen" }>>],
  ["VoiceAction filter", at(actions[1], "action 1"), { kind: "required", filter: "required", field: "required", value: "optional" } satisfies Keys<Extract<VoiceAction, { kind: "filter" }>>],
  ["VoiceAction read", at(actions[4], "action 4"), { kind: "required", block: "required" } satisfies Keys<Extract<VoiceAction, { kind: "read" }>>],
  ["VoiceAction fill", at(actions[5], "action 5"), { kind: "required", block: "required", column: "required" } satisfies Keys<Extract<VoiceAction, { kind: "fill" }>>],
  ["KpiCompare", prop(def("KpiBlock"), "compare"), { field: "required", period: "required" } satisfies Keys<KpiCompare>],
  ["KpiSpark", prop(def("KpiBlock"), "spark"), { field: "required", period: "required" } satisfies Keys<KpiSpark>],
  ["FilterBlock", def("FilterBlock"), { id: "required", type: "required", width: "optional", title: "optional", fields: "required" } satisfies Keys<FilterBlock>],
  ["FilterField", items(def("FilterBlock"), "fields"), { field: "required", label: "optional", control: "required", default: "optional" } satisfies Keys<FilterField>],
  [
    "StatusBlock",
    def("StatusBlock"),
    { id: "required", type: "required", width: "optional", source: "required", title: "optional", labelField: "required", valueField: "required", rules: "required", limit: "optional" } satisfies Keys<StatusBlock>,
  ],
  ["StatusRule", items(def("StatusBlock"), "rules"), { op: "required", value: "required", tone: "required", text: "required" } satisfies Keys<StatusRule>],
  [
    "DocumentBlock",
    def("DocumentBlock"),
    { id: "required", type: "required", width: "optional", title: "optional", model: "required", table: "required", fields: "required", maxPages: "optional", pageColumn: "optional", morePageColumns: "optional", process: "optional", textColumn: "optional", input: "optional", checks: "optional", limits: "optional", routes: "optional", submitLabel: "optional", successMessage: "optional" } satisfies Keys<DocumentBlock>,
  ],
  ["DocumentField", items(def("DocumentBlock"), "fields"), { column: "required", label: "optional", hint: "optional", unitColumn: "optional", lookup: "optional" } satisfies Keys<DocumentField>],
  ["DocumentLimits", def("DocumentLimits"), { title: "optional", rules: "required", resultColumn: "optional", reasonColumn: "optional" } satisfies Keys<DocumentLimits>],
  ["DocumentRoutes", def("DocumentRoutes"), { title: "optional", routes: "required", resultColumn: "optional", routeColumn: "optional", reasonColumn: "optional" } satisfies Keys<DocumentRoutes>],
  ["AcceptanceRoute", items(def("DocumentRoutes"), "routes"), { name: "required", tone: "required", price: "optional", limits: "required" } satisfies Keys<AcceptanceRoute>],
  ["RouteLimit", items(items(def("DocumentRoutes"), "routes"), "limits"), { field: "required", max: "optional", min: "optional", unit: "optional" } satisfies Keys<RouteLimit>],
  ["LimitRule", items(def("DocumentLimits"), "rules"), { field: "required", op: "required", value: "required", unit: "optional", tone: "required", text: "required" } satisfies Keys<LimitRule>],
  ["DocumentCheck", def("DocumentCheck"), { kind: "required", resultColumn: "optional", signsColumn: "optional", articles: "optional" } satisfies Keys<DocumentCheck>],
  ["DocumentArticles", prop(def("DocumentCheck"), "articles"), { table: "required", articleColumn: "required", unColumn: "required" } satisfies Keys<DocumentArticles>],
  ["ViewSource", at(sources[0], "source 0"), { kind: "required", view: "required", params: "optional" } satisfies Keys<ViewSource>],
  ["TableSource", at(sources[1], "source 1"), { kind: "required", table: "required" } satisfies Keys<TableSource>],
  ["ToolSource", at(sources[2], "source 2"), { kind: "required", connector: "required", tool: "required", args: "optional", rows: "optional" } satisfies Keys<ToolSource>],
  ["DataSource", at(sources[3], "source 3"), { kind: "required", metric: "required", dimensions: "optional", filters: "optional" } satisfies Keys<DataSource>],
  ["DataFilter", def("DataFilter"), { field: "required", op: "required", value: "optional", viewer_changeable: "required" } satisfies Keys<DataFilter>],
  ["Table", def("Table"), { name: "required", label: "optional", class: "optional", columns: "required", assignment: "optional", notPersonal: "optional" } satisfies Keys<Table>],
  ["Column", def("Column"), { name: "required", label: "optional", type: "required", options: "optional", required: "optional", personal: "optional", notPersonal: "optional" } satisfies Keys<Column>],
  ["Screen", def("Screen"), { id: "required", title: "required", mode: "optional", onlyFor: "optional", blocks: "required" } satisfies Keys<Screen>],
  ["HeadingBlock", def("HeadingBlock"), { id: "required", type: "required", width: "optional", text: "required", level: "optional" } satisfies Keys<HeadingBlock>],
  ["TextBlock", def("TextBlock"), { id: "required", type: "required", width: "optional", text: "required" } satisfies Keys<TextBlock>],
  [
    "KpiBlock",
    def("KpiBlock"),
    { id: "required", type: "required", width: "optional", source: "required", label: "required", aggregate: "optional", field: "optional", format: "optional", unit: "optional", target: "optional", better: "optional", compare: "optional", spark: "optional" } satisfies Keys<KpiBlock>,
  ],
  [
    "ChartBlock",
    def("ChartBlock"),
    { id: "required", type: "required", width: "optional", source: "required", title: "optional", chart: "optional", x: "required", y: "optional", aggregate: "optional", series: "optional", dateGroup: "optional", limit: "optional", drill: "optional", plan: "optional", better: "optional" } satisfies Keys<ChartBlock>,
  ],
  [
    "TableBlock",
    def("TableBlock"),
    {
      id: "required",
      type: "required",
      width: "optional",
      source: "required",
      title: "optional",
      columns: "optional",
      search: "optional",
      editable: "optional",
      export: "optional",
      file: "optional",
      pageSize: "optional",
      action: "optional",
    } satisfies Keys<TableBlock>,
  ],
  [
    "ExportFile",
    prop(def("TableBlock"), "file"),
    { label: "required", filename: "optional", only: "optional", columns: "required", delimiter: "optional", decimal: "optional", dateFormat: "optional", encoding: "optional", header: "optional", lookup: "optional" } satisfies Keys<ExportFile>,
  ],
  ["FileColumn", items(prop(def("TableBlock"), "file"), "columns"), { header: "required", field: "optional", lookup: "optional", value: "optional", map: "optional" } satisfies Keys<FileColumn>],
  ["FileCondition", items(prop(def("TableBlock"), "file"), "only"), { column: "required", value: "required" } satisfies Keys<FileCondition>],
  ["FileLookup", prop(prop(def("TableBlock"), "file"), "lookup"), { source: "required", field: "required", column: "required" } satisfies Keys<FileLookup>],
  ["FieldLookup", prop(items(def("DocumentBlock"), "fields"), "lookup"), { source: "required", labelField: "required", keyField: "optional", keyColumn: "optional", within: "optional" } satisfies Keys<FieldLookup>],
  [
    "TableAction",
    at((def("TableBlock")["properties"] as Record<string, Schema | undefined>)["action"], "action"),
    { label: "required", connector: "required", tool: "required", access: "optional", undo: "optional", args: "required" } satisfies Keys<TableAction>,
  ],
  ["TableColumnRef", items(def("TableBlock"), "columns"), { field: "required", label: "optional" } satisfies Keys<TableColumnRef>],
  [
    "FormBlock",
    def("FormBlock"),
    {
      id: "required",
      type: "required",
      width: "optional",
      table: "required",
      title: "optional",
      fields: "required",
      submitLabel: "optional",
      successMessage: "optional",
      clearAfterSubmit: "optional", process: "optional", offline: "optional",
    } satisfies Keys<FormBlock>,
  ],
  ["FormField", items(def("FormBlock"), "fields"), { column: "required", label: "optional", help: "optional", default: "optional" } satisfies Keys<FormField>],
  [
    "ChecklistBlock",
    def("ChecklistBlock"),
    { id: "required", type: "required", width: "optional", table: "required", title: "optional", items: "required", period: "optional", notes: "optional" } satisfies Keys<ChecklistBlock>,
  ],
  [
    "DocumentsBlock",
    def("DocumentsBlock"),
    {
      id: "required",
      type: "required",
      width: "optional",
      source: "required",
      title: "optional",
      titleField: "required",
      textField: "optional",
      dateField: "optional",
      linkField: "optional",
      searchArg: "optional",
      pageSize: "optional",
    } satisfies Keys<DocumentsBlock>,
  ],
  ["PageBlock", def("PageBlock"), { id: "required", type: "required", width: "optional", source: "required", title: "optional", titleField: "optional", field: "required" } satisfies Keys<PageBlock>],
  [
    "AskBlock",
    def("AskBlock"),
    { id: "required", type: "required", width: "optional", source: "required", label: "optional", questionArg: "required", answerField: "required", citationsField: "optional", unanswered: "optional" } satisfies Keys<AskBlock>,
  ],
  ["AskUnanswered", prop(def("AskBlock"), "unanswered"), { table: "required", column: "required" } satisfies Keys<AskUnanswered>],
  ["WorkflowBlock", def("WorkflowBlock"), { id: "required", type: "required", width: "optional", target: "required", title: "optional", label: "optional", fields: "optional", successMessage: "optional" } satisfies Keys<WorkflowBlock>],
  ["WorkflowField", items(def("WorkflowBlock"), "fields"), { name: "required", label: "optional", type: "required", required: "optional", options: "optional" } satisfies Keys<WorkflowField>],
  ["RequestsBlock", def("RequestsBlock"), { id: "required", type: "required", width: "optional", target: "required", title: "optional", table: "optional", labelColumn: "optional", columns: "optional" } satisfies Keys<RequestsBlock>],
  ["FormProcess", prop(def("FormBlock"), "process"), { target: "required", fields: "required", link: "optional" } satisfies Keys<FormProcess>],
  ["FormProcessField", items(prop(def("FormBlock"), "process"), "fields"), { name: "required", column: "required" } satisfies Keys<FormProcessField>],
  ["CustomBlock", def("CustomBlock"), { id: "required", type: "required", width: "optional", module: "required", sources: "optional", tables: "optional" } satisfies Keys<CustomBlock>],
];

describe("types match screens.v1.json", () => {
  it.each(CASES)("%s has the schema's properties", (_, node, keys) => {
    expect(keys).toEqual(shape(node));
  });

  it("block types follow the Block oneOf", () => {
    const types = (def("Block")["oneOf"] as Schema[]).map((ref) => {
      const name = (ref["$ref"] as string).split("/").pop() ?? "";
      return prop(def(name), "type")["const"];
    });
    expect(types).toEqual([...BLOCK_TYPES]);
  });

  it("enums are the same", () => {
    expect(enumOf(def("Width"))).toEqual([...WIDTHS]);
    expect(enumOf(def("DataClass"))).toEqual([...DATA_CLASSES]);
    expect(enumOf(prop(def("Column"), "type"))).toEqual([...COLUMN_TYPES]);
    expect(enumOf(prop(def("FieldFormat"), "kind"))).toEqual([...FIELD_FORMAT_KINDS]);
    const kpi = def("KpiBlock");
    expect(enumOf(prop(kpi, "aggregate"))).toEqual(["count", "sum", "avg", "min", "max"] satisfies KpiBlock["aggregate"][]);
    expect(enumOf(prop(kpi, "format"))).toEqual(["number", "currency", "percent"] satisfies KpiBlock["format"][]);
    const chart = def("ChartBlock");
    expect(enumOf(prop(chart, "chart"))).toEqual(["bar", "line", "pie", "area", "donut", "stacked_bar", "horizontal_bar"] satisfies ChartBlock["chart"][]);
    expect(enumOf(prop(chart, "aggregate"))).toEqual(["count", "sum", "avg"] satisfies ChartBlock["aggregate"][]);
    expect(enumOf(def("Period"))).toEqual([...PERIODS]);
    const file = prop(def("TableBlock"), "file");
    expect(enumOf(prop(file, "delimiter"))).toEqual([";", ",", "\t", "|"] satisfies ExportFile["delimiter"][]);
    expect(enumOf(prop(file, "decimal"))).toEqual([",", "."] satisfies ExportFile["decimal"][]);
    expect(enumOf(prop(file, "dateFormat"))).toEqual([...FILE_DATE_FORMATS]);
    expect(enumOf(prop(file, "encoding"))).toEqual([...FILE_ENCODINGS]);
    expect(enumOf(prop(kpi, "better"))).toEqual(["up", "down", "neutral"] satisfies KpiBlock["better"][]);
    expect(enumOf(prop(items(def("FilterBlock"), "fields"), "control"))).toEqual(["select", "multi", "daterange", "search"] satisfies FilterField["control"][]);
    const rule = items(def("StatusBlock"), "rules");
    expect(enumOf(prop(rule, "op"))).toEqual(["eq", "gte", "lte", "gt", "lt"] satisfies StatusRule["op"][]);
    expect(enumOf(prop(rule, "tone"))).toEqual(["good", "warn", "bad", "neutral"] satisfies StatusRule["tone"][]);
    expect(enumOf(prop(def("Display"), "theme"))).toEqual(["auto", "light", "dark"] satisfies Display["theme"][]);
    expect(enumOf(prop(def("Voice"), "language"))).toEqual(["de", "en"] satisfies Voice["language"][]);
    expect(actions.map((a) => prop(a, "kind")["const"])).toEqual(["screen", "filter", "reset", "refresh", "read", "fill"] satisfies VoiceAction["kind"][]);
    expect(enumOf(prop(items(def("WorkflowBlock"), "fields"), "type"))).toEqual(["text", "longtext", "number", "date", "boolean", "choice"] satisfies WorkflowField["type"][]);
    const checklist = def("ChecklistBlock");
    expect(enumOf(prop(checklist, "period"))).toEqual(["day", "shift", "none"] satisfies ChecklistBlock["period"][]);
    expect(enumOf(prop(def("Screen"), "mode"))).toEqual(["normal", "floor"] satisfies Screen["mode"][]);
    expect(enumOf(prop(def("HeadingBlock"), "level"))).toEqual([1, 2] satisfies HeadingBlock["level"][]);
  });

  it("parameter bindings are one of from_claim and value", () => {
    expect(Object.keys(def("ParamBinding")["properties"] as Schema)).toEqual(["from_claim", "value"]);
    expect(def("ParamBinding")["maxProperties"]).toBe(1);
  });
});
