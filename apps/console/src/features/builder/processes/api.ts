/**
 * Processes of papaia Flow for the block builder (ADR-0092, ADR-0095): what a
 * "Start process" block can be set to, without code.
 *
 * The gateway lists the processes the person may start, with their fields. A
 * block names the *target* an administrator enabled for the process. Until
 * that has happened, the block carries the name the enabling proposal
 * suggests, so that the finished app works as soon as the target is in force.
 */
import { useRead } from "../../../api/queries";
import type { FlowProcess, FlowProcessList } from "../../../api/gateway";
import type { Column, FormProcess, WorkflowField } from "../simple/model";

export type { FlowProcess } from "../../../api/gateway";

/** What the builder knows about the processes; a failure is "unavailable", never an error page. */
export interface Processes {
  readonly state: FlowProcessList["state"] | "loading";
  readonly items: readonly FlowProcess[];
}

export const NO_PROCESSES: Processes = { state: "unavailable", items: [] };

export function useProcesses(): Processes {
  const query = useRead("flowProcesses", [], { retry: false });
  if (query.data !== undefined) return query.data.state === "ready" ? query.data : { state: query.data.state, items: [] };
  return query.isError ? NO_PROCESSES : { state: "loading", items: [] };
}

/** Name the enabling proposal suggests for a workflow; a valid target name (`^[a-z0-9][a-z0-9:_.-]*$`). */
export function targetName(workflow: string): string {
  return workflow.toLowerCase().replace(/[^a-z0-9_.-]+/gu, "-").slice(0, 128);
}

/** The target a block for this process names. */
export function targetOf(process: FlowProcess): string {
  return process.target ?? targetName(process.workflow);
}

/** A process apps can start right now. */
export function isUsable(process: FlowProcess): boolean {
  return process.target !== null && process.unsupported.length === 0;
}

/** The process behind a target, also when it was enabled under another name than suggested. */
export function processOf(items: readonly FlowProcess[], target: string): FlowProcess | undefined {
  return items.find((p) => p.target === target) ?? items.find((p) => targetName(p.workflow) === target);
}

/** The fields of a process as a block asks for them; labels the author wrote stay. */
export function fieldsOf(process: FlowProcess, before: readonly WorkflowField[] = []): readonly WorkflowField[] {
  return process.fields.map((f): WorkflowField => {
    const label = before.find((b) => b.name === f.name)?.label ?? f.label.trim().slice(0, 120);
    return {
      name: f.name,
      ...(label === "" ? {} : { label }),
      type: f.type,
      ...(f.required ? { required: true } : {}),
      ...(f.type === "choice" ? { options: f.options } : {}),
    };
  });
}

/** Whether the process asks for something else than the block. Labels, and one line or several for a text, are the author's. */
export function hasChanged(process: FlowProcess, fields: readonly WorkflowField[]): boolean {
  const shape = (list: readonly WorkflowField[]): string => JSON.stringify(list.map((f) => [f.name, f.type === "longtext" ? "text" : f.type, f.required === true, f.options ?? []]).sort(([a], [b]) => (String(a) < String(b) ? -1 : 1)));
  return shape(fieldsOf(process)) !== shape(fields);
}

/** What a new block starts with. */
export interface ProcessStart {
  readonly target: string;
  readonly title: string;
  readonly fields: readonly WorkflowField[];
}

export function startOf(process: FlowProcess, locale: "de" | "en"): ProcessStart {
  return { target: targetOf(process), title: (process.title[locale].trim() || process.workflow).slice(0, 120), fields: fieldsOf(process) };
}

/** The process a new block takes: one that can be used, else one that can be enabled. */
export function firstStart(items: readonly FlowProcess[], locale: "de" | "en"): ProcessStart | undefined {
  const process = items.find(isUsable) ?? items.find((p) => p.unsupported.length === 0);
  return process === undefined ? undefined : startOf(process, locale);
}

/** Whether a column holds what a field of the process takes. */
export function fitsColumn(field: Pick<WorkflowField, "type">, column: Pick<Column, "type">): boolean {
  switch (field.type) {
    case "number":
      return column.type === "integer" || column.type === "decimal";
    case "date":
    case "boolean":
      return column.type === field.type;
    case "choice":
      return column.type === "choice" || column.type === "text";
    default:
      return column.type === "text" || column.type === "longtext" || column.type === "choice" || column.type === "date";
  }
}

/** A field the process needs and the form does not hand over. */
export function isUnfilled(field: FlowProcess["fields"][number], process: FormProcess): boolean {
  return field.required && process.link !== field.name && !process.fields.some((f) => f.name === field.name);
}

/** Whether the form fills a field the process no longer has. */
export function isStale(process: FlowProcess, handOver: FormProcess): boolean {
  const names = new Set(process.fields.map((f) => f.name));
  return handOver.fields.some((f) => !names.has(f.name)) || (handOver.link !== undefined && !names.has(handOver.link));
}

const LINK_NAME = /link|url|address|adresse|verweis/iu;
const folded = (text: string): string => text.toLowerCase().replace(/[^\p{L}\d]+/gu, "");

/**
 * The hand-over to `process` from a table with `columns`. What the author chose
 * before stays where it still fits; other fields get the column of the same name
 * or label, and one text field that asks for a link gets the entry's address.
 */
export function mapFields(process: FlowProcess, columns: readonly Column[], before?: FormProcess): FormProcess {
  const taken = new Set<string>();
  const fields = process.fields.flatMap((field) => {
    const free = columns.filter((c) => fitsColumn(field, c) && !taken.has(c.name));
    const names = new Set([folded(field.name), folded(field.label)]);
    const kept = before?.fields.find((f) => f.name === field.name)?.column;
    const column = free.find((c) => c.name === kept) ?? free.find((c) => names.has(folded(c.name)) || names.has(folded(c.label ?? c.name)));
    if (column === undefined) return [];
    taken.add(column.name);
    return [{ name: field.name, column: column.name }];
  });
  const open = process.fields.filter((f) => (f.type === "text" || f.type === "longtext") && !fields.some((x) => x.name === f.name));
  const link = open.find((f) => f.name === before?.link) ?? open.find((f) => LINK_NAME.test(f.name) || LINK_NAME.test(f.label));
  return { target: targetOf(process), fields, ...(link === undefined ? {} : { link: link.name }) };
}
