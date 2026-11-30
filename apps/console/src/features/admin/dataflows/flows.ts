/**
 * Aggregation of the data-flow register (`GET /api/v1/admin/data-flows`) for the
 * flow views.
 *
 * The server reports, per app, its sources (with data classes) and its sinks
 * (store, LLM model, export, egress, sharing) with the policy decision for the
 * highest label that can reach them and what the gateway observed. The
 * console groups these into a class x sink matrix and ranks flows by risk;
 * it never decides whether a flow is allowed (that is `status` from the
 * server).
 */
import type { AppFlows } from "../../../api/types";
import { classRank, isRiskyFlow, maxClass } from "../shared/classes";

export type FlowStatus = AppFlows["sinks"][number]["status"];

/** Risk level of a single flow, for highlighting and sorting. */
export type FlowRisk = "violation" | "blocked" | "risky" | "ok";

/** One app's sink with the app it belongs to. */
export interface FlowEdge {
  readonly id: string;
  readonly appId: string;
  readonly appName: string;
  readonly appSlug: string;
  readonly sink: string;
  readonly target: string;
  readonly scope: string | null;
  /** Highest class that can reach the sink (policy view). */
  readonly classIn: string;
  /** Highest class the gateway saw at the sink in the last 30 days. */
  readonly observedClass: string | null;
  readonly observedAllowed: number;
  readonly observedDenied: number;
  readonly lastDay: string | null;
  readonly status: FlowStatus;
  readonly allowed: boolean;
  readonly reason: string;
  readonly obligations: readonly string[];
  readonly note: string | null;
  readonly risk: FlowRisk;
}

/** Risk of a sink: a server violation or block wins; otherwise sensitive data leaving is "risky". */
export function riskOf(sink: AppFlows["sinks"][number]): FlowRisk {
  if (sink.status === "violation") return "violation";
  if (sink.status === "blocked_by_policy") return "blocked";
  return isRiskyFlow(sink.sink, maxClass([sink.max_class_in, sink.observed.max_class])) ? "risky" : "ok";
}

const RISK_ORDER: Readonly<Record<FlowRisk, number>> = { violation: 0, risky: 1, blocked: 2, ok: 3 };

/** Flattens the register into edges, most urgent first. */
export function flowEdges(apps: readonly AppFlows[]): FlowEdge[] {
  const edges = apps.flatMap((app) =>
    app.sinks.map((s) => ({
      id: `${app.app_id}:${s.sink}:${s.target}:${s.scope ?? ""}`,
      appId: app.app_id,
      appName: app.name,
      appSlug: app.slug,
      sink: s.sink,
      target: s.target,
      scope: s.scope,
      classIn: s.max_class_in,
      observedClass: s.observed.max_class,
      observedAllowed: s.observed.allowed,
      observedDenied: s.observed.denied,
      lastDay: s.observed.last_day,
      status: s.status,
      allowed: s.allowed,
      reason: s.reason_code,
      obligations: s.obligations,
      note: s.note,
      risk: riskOf(s),
    })),
  );
  return edges.sort((a, b) => RISK_ORDER[a.risk] - RISK_ORDER[b.risk] || classRank(b.classIn) - classRank(a.classIn) || a.appName.localeCompare(b.appName));
}

/** Class an edge is filed under: the higher of what policy lets in and what was observed. */
export function edgeClass(e: Pick<FlowEdge, "classIn" | "observedClass">): string {
  return maxClass([e.classIn, e.observedClass]) ?? e.classIn;
}

/** One cell of the class x sink matrix. */
export interface MatrixCell {
  readonly cls: string;
  readonly sink: string;
  readonly count: number;
  /** Worst risk among the cell's edges. */
  readonly risk: FlowRisk;
}

/** Sinks in display order (server vocabulary; unknown sinks follow alphabetically). */
export const SINK_ORDER = ["store", "share", "export", "llm", "egress"] as const;

/** Groups edges by (class reaching the sink, sink kind). */
export function flowMatrix(edges: readonly FlowEdge[]): { readonly classes: string[]; readonly sinks: string[]; readonly cells: Map<string, MatrixCell> } {
  const cells = new Map<string, MatrixCell>();
  for (const e of edges) {
    const cls = edgeClass(e);
    const key = `${cls}|${e.sink}`;
    const prev = cells.get(key);
    const risk = prev === undefined || RISK_ORDER[e.risk] < RISK_ORDER[prev.risk] ? e.risk : prev.risk;
    cells.set(key, { cls, sink: e.sink, count: (prev?.count ?? 0) + 1, risk });
  }
  const classes = [...new Set([...cells.values()].map((c) => c.cls))].sort((a, b) => classRank(b) - classRank(a));
  const known = new Set<string>(SINK_ORDER);
  const present = new Set([...cells.values()].map((c) => c.sink));
  const sinks = [...SINK_ORDER.filter((s) => present.has(s)), ...[...present].filter((s) => !known.has(s)).sort()];
  return { classes, sinks, cells };
}

/** Counts per risk level. */
export function riskCounts(edges: readonly FlowEdge[]): Readonly<Record<FlowRisk, number>> {
  const counts: Record<FlowRisk, number> = { violation: 0, risky: 0, blocked: 0, ok: 0 };
  for (const e of edges) counts[e.risk] += 1;
  return counts;
}

/**
 * The data source a declared scope reads from, as a grouping key:
 * `connector:<name>` for tools, `view:<name>` for data views and `store` for
 * the app's own storage. LLM, export and egress scopes are destinations, not
 * sources, and return `null`.
 */
export function sourceKey(scope: string): string | null {
  const colon = scope.indexOf(":");
  if (colon < 0) return null;
  const kind = scope.slice(0, colon);
  const rest = scope.slice(colon + 1);
  if (kind === "tool") {
    const connector = rest.split("/", 1)[0] ?? "";
    return connector === "" ? null : `connector:${connector}`;
  }
  if (kind === "view") return rest === "" ? null : `view:${rest}`;
  if (kind === "store") return "store";
  return null;
}

/** Rows of the source x sink matrix: one per data source, with its highest class. */
export interface SourceRow {
  readonly key: string;
  readonly kind: "connector" | "view" | "store";
  readonly name: string;
  readonly cls: string;
}

/**
 * Groups flows by data source (connector, data view, app storage) and sink
 * (UX-15): "where can HR data go" instead of only "where can personal data
 * go". Every sink of an app can receive data from every source of that app,
 * so an app contributes one flow per (source, sink) pair. Cells use the same
 * `MatrixCell` shape as the class matrix, with the source key in `cls`.
 */
export function sourceMatrix(apps: readonly AppFlows[]): { readonly rows: SourceRow[]; readonly sinks: string[]; readonly cells: Map<string, MatrixCell> } {
  const cells = new Map<string, MatrixCell>();
  const rows = new Map<string, SourceRow>();
  for (const app of apps) {
    const edges = flowEdges([app]);
    const keys = new Map<string, string>();
    for (const source of app.sources) {
      const key = sourceKey(source.scope);
      if (key === null) continue;
      const [kind = "store", name = ""] = key === "store" ? ["store", ""] : key.split(/:(.*)/su);
      const cls = maxClass([keys.get(key) ?? null, source.data_class]) ?? source.data_class;
      keys.set(key, cls);
      const prev = rows.get(key);
      rows.set(key, { key, kind: kind as SourceRow["kind"], name, cls: maxClass([prev?.cls ?? null, cls]) ?? cls });
    }
    for (const key of keys.keys()) {
      for (const e of edges) {
        const cellKey = `${key}|${e.sink}`;
        const prev = cells.get(cellKey);
        const risk = prev === undefined || RISK_ORDER[e.risk] < RISK_ORDER[prev.risk] ? e.risk : prev.risk;
        cells.set(cellKey, { cls: key, sink: e.sink, count: (prev?.count ?? 0) + 1, risk });
      }
    }
  }
  const sorted = [...rows.values()].sort((a, b) => classRank(b.cls) - classRank(a.cls) || a.key.localeCompare(b.key));
  const known = new Set<string>(SINK_ORDER);
  const present = new Set([...cells.values()].map((c) => c.sink));
  const sinks = [...SINK_ORDER.filter((s) => present.has(s)), ...[...present].filter((s) => !known.has(s)).sort()];
  return { rows: sorted, sinks, cells };
}

/** Whether `app` reads from the source `key` (for filtering the flow list by a source cell). */
export function appUsesSource(app: Pick<AppFlows, "sources">, key: string): boolean {
  return app.sources.some((s) => sourceKey(s.scope) === key);
}
