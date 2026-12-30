/**
 * What keeps a block app from being saved, as a list of plain problems that
 * each lead to the field to fix (M3, the error summary pattern).
 *
 * The runtime's validator is the only judge; this module only reads its
 * JSON Pointer paths and turns them into a place in the workspace (a block,
 * a page, a table column, a data source) and the name of the setting.
 */
import { validateScreens } from "@papaia-studio/blocks";

import type { MessageKey } from "../../../i18n";
import { type BlockType, type Screens, toRuntime } from "./model";

export type ProblemTarget =
  | { readonly kind: "block"; readonly screenId: string; readonly blockId: string; readonly field?: string | undefined; readonly index?: number | undefined }
  | { readonly kind: "screen"; readonly screenId: string; readonly field?: string | undefined }
  | { readonly kind: "table"; readonly table: string; readonly column?: string | undefined; readonly field?: string | undefined }
  | { readonly kind: "source"; readonly source: string }
  | { readonly kind: "voice"; readonly command?: string | undefined; readonly field?: string | undefined }
  | { readonly kind: "display" }
  | { readonly kind: "app" };

export interface Problem {
  readonly target: ProblemTarget;
  /** The validator's path, kept for keys and the code view. */
  readonly path: string;
}

function unescape(segment: string): string {
  return segment.replace(/~1/gu, "/").replace(/~0/gu, "~");
}

/** The place in the workspace that a validator path points at. */
export function targetOf(screens: Screens, path: string): ProblemTarget {
  const parts = path.split("/").slice(1).map(unescape);
  const [root, first, second, third, fourth, fifth] = parts;
  const at = (text: string | undefined): number => (text !== undefined && /^\d+$/u.test(text) ? Number(text) : -1);
  if (root === "screens") {
    const screen = screens.screens[at(first)];
    if (screen === undefined) return { kind: "app" };
    if (second !== "blocks") return { kind: "screen", screenId: screen.id, field: second };
    const block = screen.blocks[at(third)];
    if (block === undefined) return { kind: "screen", screenId: screen.id };
    const index = at(fifth);
    return { kind: "block", screenId: screen.id, blockId: block.id, field: fourth, ...(index >= 0 ? { index } : {}) };
  }
  if (root === "tables") {
    const table = (screens.tables ?? [])[at(first)];
    if (table === undefined) return { kind: "app" };
    if (second !== "columns") return { kind: "table", table: table.name, field: second };
    const column = table.columns[at(third)];
    return { kind: "table", table: table.name, column: column?.name, field: fourth };
  }
  if (root === "voice") {
    const command = first === "commands" ? screens.voice?.commands?.[at(second)] : undefined;
    return { kind: "voice", ...(command === undefined ? {} : { command: command.id, field: third }) };
  }
  if (root === "display") return { kind: "display" };
  if (root === "sources" && first !== undefined) return { kind: "source", source: first };
  return { kind: "app" };
}

/** Problems that keep the current state from being saved; empty when it is valid. */
export function screenProblems(screens: Screens): Problem[] {
  const result = validateScreens(toRuntime(screens));
  if (result.ok) return [];
  const seen = new Set<string>();
  const problems: Problem[] = [];
  for (const error of result.errors) {
    const target = targetOf(screens, error.path);
    const key = JSON.stringify(target);
    if (seen.has(key)) continue;
    seen.add(key);
    problems.push({ target, path: error.path });
  }
  return problems;
}

/** Inspector and data-tab labels of the settings a path can name (`simple.*` keys). */
export const FIELD_LABELS: Readonly<Record<string, MessageKey>> = {
  text: "simple.inspector.text",
  label: "simple.inspector.label",
  title: "simple.inspector.title",
  items: "simple.inspector.items",
  source: "simple.inspector.source",
  field: "simple.inspector.field",
  x: "simple.inspector.groupBy",
  y: "simple.inspector.valueField",
  table: "simple.inspector.saveInto",
  fields: "simple.inspector.formFields",
  columns: "simple.inspector.columns",
  submitLabel: "simple.inspector.submitLabel",
  successMessage: "simple.inspector.successMessage",
  titleField: "simple.inspector.toolFields.titleField",
  textField: "simple.inspector.toolFields.textField",
  dateField: "simple.inspector.toolFields.dateField",
  linkField: "simple.inspector.toolFields.linkField",
  searchArg: "simple.inspector.toolFields.searchArg",
  questionArg: "simple.inspector.toolFields.questionArg",
  answerField: "simple.inspector.toolFields.answerField",
  citationsField: "simple.inspector.toolFields.citationsField",
  unit: "simple.inspector.unit",
  target: "simple.inspector.target",
  compare: "simple.inspector.compare",
  spark: "simple.inspector.spark",
  series: "simple.inspector.series",
  dateGroup: "simple.inspector.dateGroup",
  labelField: "simple.inspector.labelField",
  valueField: "simple.inspector.statusField",
  rules: "simple.inspector.rules",
  pageColumn: "simple.document.keepPage",
  textColumn: "simple.document.keepText",
  checks: "simple.document.checks",
  limits: "simple.document.limits",
  routes: "simple.document.routes",
  input: "simple.document.input",
  model: "simple.document.model",
};

/** The label of a setting, by the block it belongs to (a filter's fields are not those of a form). */
export function fieldLabel(field: string, blockType: BlockType | undefined): MessageKey | undefined {
  if (blockType === "workflow" || blockType === "requests") return field === "target" ? "simple.process.choose" : field === "fields" ? "simple.process.fields" : FIELD_LABELS[field];
  if (blockType === "document" && field === "fields") return "simple.document.fields";
  return blockType === "filter" && field === "fields" ? "simple.inspector.filterFields" : FIELD_LABELS[field];
}

/** Data-tab labels for paths below a table. */
export const TABLE_FIELD_LABELS: Readonly<Record<string, MessageKey>> = {
  label: "simple.data.tableName",
  options: "simple.data.choices",
  type: "simple.data.columnType",
  class: "simple.data.class",
};
