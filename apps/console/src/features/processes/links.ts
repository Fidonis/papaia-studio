/**
 * Links between apps and papaia Flow ("Prozesse"): types of the control plane's
 * answer and the addresses of Flow's console.
 *
 * Studio owns screens and data, Flow owns processes. The links are derived from
 * the release; this module only words and links them.
 */
import type { FlowAppAsked, FlowAppUse, FlowAppUses, FlowProcess } from "../../api/gateway";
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
/**
 * The names people read for workflows, by workflow and by start target, from the
 * processes the person may start. Lists show these instead of the technical names;
 * a workflow the person may not start keeps its technical name.
 */
export function titlesOf(items: readonly FlowProcess[] | undefined, locale: "de" | "en"): ReadonlyMap<string, string> {
  const titles = new Map<string, string>();
  for (const item of items ?? []) {
    const title = item.title[locale].trim() || item.title.de.trim();
    if (title === "") continue;
    titles.set(item.workflow, title);
    if (item.target !== null && !titles.has(item.target)) titles.set(item.target, title);
  }
  return titles;
}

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
  // A request from the workflows page names no app: no empty "App:" line then.
  const app = input.app.trim() === "" ? [] : [`${words.app}: ${input.app.trim()}`];
  return [...app, `${words.inputs}: ${input.inputs.trim() || "–"}`, `${words.outputs}: ${input.outputs.trim() || "–"}`, `${words.note}: ${input.note.trim() || "–"}`].join("\n");
}

/** Apps one call of `app-uses` names at most; the gateway refuses more. */
export const MAX_ASKED_APPS = 50;

/**
 * What Flow is asked about an app (ADR-0123): only where the release has a link
 * that Flow decides (a step the app serves, entries a run assigns); else nothing.
 */
export function usesAsked(app: AppFlowLinks): FlowAppAsked | null {
  const serves = app.links.some((l) => l.kind === "task");
  const assigns = app.links.some((l) => l.kind === "assign");
  return serves || assigns ? { id: app.app_id, slug: app.slug, serves, assigns } : null;
}

/** What the person reads in the workflow cell of a link Flow decides. */
export type FlowUsesView =
  | { readonly state: "ready"; readonly uses: readonly FlowAppUse[]; readonly truncated: boolean }
  | { readonly state: "earlier" };

/**
 * Flow's workflows for one link: a step the app serves for `task`, assigning for
 * `assign`. `earlier`: no answer (yet), Flow missing or before 0.4; the cell
 * keeps its earlier words.
 */
export function usesFor(link: FlowLink, appId: string, answer: FlowAppUses | undefined): FlowUsesView {
  const found = answer?.state === "ready" ? answer.apps[appId] : undefined;
  if (found === undefined || link.direction !== "flow_uses" || link.target !== null) return { state: "earlier" };
  const uses = found.uses.filter((u) => (link.kind === "task" ? u.serves_step : link.kind === "assign" ? u.assigns !== null : false));
  return { state: "ready", uses, truncated: found.truncated };
}
