/**
 * Plain-language data-access summary for the frame bar.
 *
 * The server sends one {@link DataAccessItem} per permission, with display
 * labels already filtered for the viewing user. This module only turns them
 * into sentences; it does not decide anything about access.
 */
import { DATA_CLASSES, type DataAccessItem, type DataClass } from "../../api/types";
import type { MessageKey, Params } from "../../i18n";

/** One sentence: an i18n key plus parameters. */
export interface AccessLine {
  readonly key: MessageKey;
  readonly params: Params;
  readonly dataClass: DataClass;
}

export interface AccessSummary {
  /** Most sensitive class among all items, or null if the app uses no data. */
  readonly highest: DataClass | null;
  readonly lines: readonly AccessLine[];
}

function rank(cls: DataClass): number {
  return DATA_CLASSES.indexOf(cls);
}

/** `demo/list_invoices` as a person reads it: `list invoices (demo)`. The catalog holds no display names. */
export function readableResource(kind: string, resource: string): string {
  const readable = (name: string): string => name.replace(/[_-]+/gu, " ").trim();
  if (kind === "view") return readable(resource);
  if (kind !== "tool") return resource;
  const [connector = "", tool = ""] = resource.split("/", 2);
  return tool === "" ? readable(connector) : `${readable(tool)} (${connector})`;
}

/** The microphone and the camera are two different permissions; the resource says which one. */
function mediaKey(resource: string | null): MessageKey {
  return resource === "speech" ? "runner.access.speech" : "runner.access.media";
}

function lineFor(item: DataAccessItem, fallbackLabel: string): AccessLine {
  const label = item.label === null ? fallbackLabel : readableResource(item.kind, item.label);
  const base = { dataClass: item.data_class };
  switch (item.kind) {
    case "tool":
      if (item.access === "write") return { ...base, key: "runner.access.toolWrite", params: { label } };
      if (item.access === "delete") return { ...base, key: "runner.access.toolDelete", params: { label } };
      return { ...base, key: "runner.access.toolRead", params: { label } };
    case "view":
      return { ...base, key: "runner.access.view", params: { label } };
    case "llm":
      return { ...base, key: item.with_data ? "runner.access.llmWithData" : "runner.access.llm", params: {} };
    case "store":
      return { ...base, key: "runner.access.store", params: {} };
    case "export":
      return { ...base, key: "runner.access.export", params: { label: label.toUpperCase() } };
    case "egress":
      return { ...base, key: "runner.access.egress", params: { label } };
    case "media":
      return { ...base, key: mediaKey(item.label), params: {} };
    case "offline":
      return { ...base, key: "runner.access.offline", params: {} };
  }
}

/**
 * Builds the summary. Lines are sorted by sensitivity (most sensitive first)
 * so that the important information is read first.
 *
 * @param fallbackLabel text used when the server withheld a label
 */
export function summarizeDataAccess(items: readonly DataAccessItem[], fallbackLabel: string): AccessSummary {
  let highest: DataClass | null = null;
  for (const item of items) {
    if (highest === null || rank(item.data_class) > rank(highest)) {
      highest = item.data_class;
    }
  }
  const lines = items
    .map((item) => lineFor(item, fallbackLabel))
    .sort((a, b) => rank(b.dataClass) - rank(a.dataClass));
  return { highest, lines };
}

/** Distinct data classes of the granted items, most sensitive first (frame bar chips). */
export function usedClasses(items: readonly DataAccessItem[]): DataClass[] {
  const seen = new Set<DataClass>();
  for (const item of items) {
    if (item.granted) seen.add(item.data_class);
  }
  return [...seen].sort((a, b) => rank(b) - rank(a));
}

/**
 * A plain-language sentence for a declared scope string
 * (`tool:<connector>/<tool>:<access>`, `view:<name>`, `store:<table>`,
 * `llm:<model>[:data]`, `export:<format>`, `egress:<target>`), for screens
 * that list an app's sources to business users (UX-16). The catalog holds no
 * separate display names, so the resource name is made readable
 * ("get_document" -> "get document") and the connector named in brackets;
 * callers keep the exact scope in a tooltip.
 */
export function describeScope(scope: string): { readonly key: MessageKey; readonly params: Params } {
  const colon = scope.indexOf(":");
  const kind = colon < 0 ? "" : scope.slice(0, colon);
  const rest = colon < 0 ? scope : scope.slice(colon + 1);
  switch (kind) {
    case "tool": {
      const access = rest.slice(rest.lastIndexOf(":") + 1);
      const resource = rest.includes(":") ? rest.slice(0, rest.lastIndexOf(":")) : rest;
      const label = readableResource("tool", resource);
      if (access === "write") return { key: "runner.access.toolWrite", params: { label } };
      if (access === "delete") return { key: "runner.access.toolDelete", params: { label } };
      return { key: "runner.access.toolRead", params: { label } };
    }
    case "view":
      return { key: "runner.access.view", params: { label: readableResource("view", rest) } };
    case "store":
      return { key: "runner.access.store", params: {} };
    case "llm":
      return { key: rest.endsWith(":data") ? "runner.access.llmWithData" : "runner.access.llm", params: {} };
    case "export":
      return { key: "runner.access.export", params: { label: rest.toUpperCase() } };
    case "egress":
      return { key: "runner.access.egress", params: { label: rest } };
    case "media":
      return { key: mediaKey(rest), params: {} };
    case "offline":
      return { key: "runner.access.offline", params: {} };
    case "assistant":
      return { key: "runner.access.assistant", params: { label: readableResource("view", rest) } };
    default:
      return { key: "runner.access.unknownScope", params: { label: scope } };
  }
}
