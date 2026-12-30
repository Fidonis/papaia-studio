/**
 * Links between apps and papaia Flow ("Prozesse"): types of the control plane's
 * answer and the addresses of Flow's console.
 *
 * Studio owns screens and data, Flow owns processes. The links are derived from
 * the release; this module only words and links them.
 */
import type { components } from "../../api/generated/control-plane";

export type AppFlowLinks = components["schemas"]["AppFlowLinksOut"];
export type FlowLink = components["schemas"]["FlowLinkOut"];
export type FlowLinkKind = FlowLink["kind"];
export type FlowDirection = FlowLink["direction"];

/** Names Flow's console takes in `/workflows/{name}/versions`. */
const WORKFLOW_NAME = /^[A-Za-z0-9._-]{1,128}$/u;
/** Flow's run ids are integers. */
const RUN_ID = /^[0-9]{1,18}$/u;

function base(console: string | null | undefined): string | null {
  if (typeof console !== "string") return null;
  try {
    const url = new URL(console);
    if (url.protocol !== "https:" || url.username !== "" || url.password !== "" || url.search !== "" || url.hash !== "") return null;
    return url.href.replace(/\/+$/u, "");
  } catch {
    return null;
  }
}

/** Flow's page of a workflow (its versions), or null when the address or the name does not fit. */
export function workflowUrl(console: string | null | undefined, workflow: string | null | undefined): string | null {
  const root = base(console);
  if (root === null || typeof workflow !== "string" || !WORKFLOW_NAME.test(workflow)) return null;
  return `${root}/workflows/${encodeURIComponent(workflow)}/versions`;
}

/** Flow's page of a run, or null. Flow shows it only to people who may see the run. */
export function runUrl(console: string | null | undefined, runId: string | number | null | undefined): string | null {
  const root = base(console);
  const id = runId === null || runId === undefined ? "" : String(runId);
  if (root === null || !RUN_ID.test(id)) return null;
  return `${root}/runs/${id}`;
}

/** Flow's list of workflows, where its administrators set up new ones. */
export function libraryUrl(console: string | null | undefined): string | null {
  const root = base(console);
  return root === null ? null : `${root}/workflows`;
}

/** The workflow a link names: the one of the target in force, else none. */
export function workflowOf(link: FlowLink): string | null {
  return link.workflow ?? null;
}

/** Which data crosses, as a short line: process field ← column, or what the person types. */
export function fieldLine(link: FlowLink, labels: { readonly typed: string; readonly link: string; readonly person: string }): string {
  return link.fields
    .map((f) => {
      if (f.source === "column") return `${f.name} ← ${link.table === null ? "" : `${link.table}.`}${f.column ?? ""}`;
      if (f.source === "typed") return `${f.name} (${f.label ?? labels.typed})`;
      if (f.source === "link") return `${f.name} ← ${labels.link}`;
      return labels.person;
    })
    .join(", ");
}

/** The highest class of what crosses: the table's, else the target's ceiling. */
export function classOf(link: FlowLink): string | null {
  return link.table_class ?? link.max_class ?? null;
}

export interface OverviewRow {
  readonly app: AppFlowLinks;
  readonly link: FlowLink;
}

export interface OverviewFilter {
  readonly query: string;
  readonly direction: FlowDirection | "";
  readonly workflow: string;
}

/** Rows of the overview that match the filter (app, target or workflow contain the text). */
export function filterRows(items: readonly AppFlowLinks[], filter: OverviewFilter): readonly OverviewRow[] {
  const text = filter.query.trim().toLowerCase();
  return items.flatMap((app) =>
    app.links
      .filter((link) => filter.direction === "" || link.direction === filter.direction)
      .filter((link) => filter.workflow === "" || link.workflow === filter.workflow || link.target === filter.workflow)
      .filter((link) => text === "" || [app.name, app.slug, link.target ?? "", link.workflow ?? ""].some((v) => v.toLowerCase().includes(text)))
      .map((link) => ({ app, link })),
  );
}

/** Workflows and targets named anywhere, sorted, for the filter. */
export function workflowsOf(items: readonly AppFlowLinks[]): readonly string[] {
  const names = new Set<string>();
  for (const app of items) for (const link of app.links) {
    const name = link.workflow ?? link.target;
    if (name !== null) names.add(name);
  }
  return [...names].sort();
}

/** The text a builder hands to the people who maintain workflows when one is missing. */
export function wishText(input: { readonly app: string; readonly inputs: string; readonly outputs: string; readonly note: string }, words: { readonly app: string; readonly inputs: string; readonly outputs: string; readonly note: string }): string {
  return [`${words.app}: ${input.app}`, `${words.inputs}: ${input.inputs.trim() || "–"}`, `${words.outputs}: ${input.outputs.trim() || "–"}`, `${words.note}: ${input.note.trim() || "–"}`].join("\n");
}
