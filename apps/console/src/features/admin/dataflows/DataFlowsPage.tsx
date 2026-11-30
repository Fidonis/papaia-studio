/**
 * Data flows: where data of which class can go, per app and for the whole
 * tenant, and whether policy allows it.
 *
 * - The diagram and the class x sink matrix show the global picture; risky
 *   cells (personal data and above towards an LLM, an export or an egress
 *   channel) and violations (the gateway observed a higher class than policy
 *   allows) stand out.
 * - The flow list ranks every app sink by risk; selecting one opens the
 *   policy that allows or blocks it (reason, obligations, observed traffic)
 *   with links to the app, the access simulator and the kill switch.
 * - `?app=<id>` shows one app: its sources with classes -> the app -> its
 *   sinks.
 */
import { classes } from "@papaia/kit";
import { type ReactNode, useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router";

import { useRead } from "../../../api/queries";
import { type AppFlows, asDataClass } from "../../../api/types";
import { Button } from "../../../components/Button";
import { Card, DescriptionList, Grid } from "../../../components/Card";
import { type Column, DataTable } from "../../../components/DataTable";
import { Drawer } from "../../../components/Dialog";
import { Alert, Badge, type BadgeTone, EmptyState } from "../../../components/Feedback";
import { Switch } from "../../../components/Form";
import { useDataClassLabel } from "../../../components/Governance";
import { PageHeader } from "../../../components/PageHeader";
import { Stat } from "../../../components/Stat";
import { Tabs } from "../../../components/Tabs";
import { useI18n } from "../../../i18n";
import { useCan } from "../permissions";
import { classRank } from "../shared/classes";
import { type CsvColumn, saveFile, stamp, toCsv } from "../shared/download";
import { ClassPill, DecisionBadge, Obligations, QueryView, RequireCapability } from "../shared/ui";
import { FlowGraph, type GraphLink, type GraphNode } from "./FlowGraph";
import { appUsesSource, edgeClass, type FlowEdge, flowEdges, flowMatrix, type FlowRisk, type MatrixCell, riskCounts, type SourceRow, sourceMatrix } from "./flows";
import { TableWrap } from "../../../components/TableWrap";

const RISK_TONE: Readonly<Record<FlowRisk, BadgeTone>> = { violation: "danger", risky: "warning", blocked: "neutral", ok: "success" };

export function RiskBadge({ risk }: { readonly risk: FlowRisk }): ReactNode {
  const { t } = useI18n();
  return (
    <Badge tone={RISK_TONE[risk]} icon={risk === "violation" ? "shield-alert" : risk === "risky" ? "triangle-alert" : risk === "blocked" ? "ban" : "circle-check"}>
      {t(`adminArea.flows.risk.${risk}`)}
    </Badge>
  );
}

const CLASS_TONE: Readonly<Record<string, string>> = {
  public: "public",
  internal: "internal",
  partner_contact: "partner",
  personal: "personal",
  employee: "employee",
  confidential: "confidential",
  special: "special",
  professional_secret: "secret",
};

function FlowDetail({ edge, onClose }: { readonly edge: FlowEdge | null; readonly onClose: () => void }): ReactNode {
  const { t, label, date, number } = useI18n();
  const can = useCan();
  return (
    <Drawer open={edge !== null} title={edge === null ? "" : t("adminArea.flows.detailTitle", { app: edge.appName, sink: label("adminArea.sinks", edge.sink) })} onClose={onClose} size="md">
      {edge === null ? null : (
        <div className="stack">
          <RiskBadge risk={edge.risk} />
          {edge.risk === "violation" ? (
            <Alert tone="danger" title={t("adminArea.flows.violationTitle")}>
              <p>{t("adminArea.flows.violationText")}</p>
            </Alert>
          ) : edge.risk === "risky" ? (
            <Alert tone="warning" title={t("adminArea.flows.riskyTitle")}>
              <p>{t("adminArea.flows.riskyText")}</p>
            </Alert>
          ) : null}
          {edge.sink === "share" ? (
            <Alert tone="info" title={t("adminArea.flows.shareTitle")}>
              <p>{t("adminArea.flows.shareExplain", { audience: label("reach", edge.target) })}</p>
            </Alert>
          ) : null}
          <DescriptionList
            items={[
              { term: t("adminArea.flows.app"), value: <Link to={`/inventory/${encodeURIComponent(edge.appId)}`}>{edge.appName}</Link> },
              { term: t("adminArea.flows.sink"), value: label("adminArea.sinks", edge.sink) },
              { term: t("adminArea.flows.target"), value: edge.sink === "share" ? label("reach", edge.target) : edge.target === "" ? "–" : <code>{edge.target}</code> },
              { term: t("adminArea.flows.scope"), value: edge.scope === null ? "–" : <code>{edge.scope}</code> },
              { term: t("adminArea.flows.classIn"), value: <ClassPill value={edge.classIn} /> },
              { term: t("adminArea.flows.observedClass"), value: <ClassPill value={edge.observedClass} /> },
              { term: t("adminArea.flows.observed"), value: t("adminArea.flows.observedCounts", { allowed: number(edge.observedAllowed), denied: number(edge.observedDenied) }) },
              { term: t("adminArea.flows.lastDay"), value: edge.lastDay === null ? "–" : date(edge.lastDay) },
            ]}
          />
          <section className="stack-sm" aria-labelledby="flow-policy">
            <h3 id="flow-policy">{t("adminArea.flows.policyTitle")}</h3>
            <DecisionBadge allow={edge.allowed} reason={edge.reason} constrained={edge.obligations.length > 0} />
            <Obligations items={edge.obligations} />
            {edge.note === null || edge.sink === "share" ? null : <p className="meta">{label("adminArea.flows.notes", edge.note)}</p>}
            <p className="meta">{t("adminArea.flows.policySource")}</p>
          </section>
          <div className="btn-row">
            <Link className="btn btn--secondary btn--sm" to={`/admin/policies?tab=classes`}>{t("adminArea.flows.openPolicy")}</Link>
            <Link className="btn btn--secondary btn--sm" to={`/admin/data-paths?app=${encodeURIComponent(edge.appId)}`}>{t("adminArea.flows.openApp")}</Link>
            {can("simulateAccess") ? <Link className="btn btn--secondary btn--sm" to={`/admin/access?app=${encodeURIComponent(edge.appId)}`}>{t("adminArea.flows.simulate")}</Link> : null}
            {can("killWrite") ? <Link className="btn btn--danger btn--sm" to={`/admin/emergency-stop?level=app&target=${encodeURIComponent(edge.appId)}`}>{t("adminArea.flows.kill")}</Link> : null}
          </div>
        </div>
      )}
    </Drawer>
  );
}

/** One matrix row: a data class or a data source. */
interface MatrixRow {
  readonly key: string;
  /** Plain name for the cell's accessible label. */
  readonly name: string;
  readonly header: ReactNode;
}

function Matrix({ rows, sinks, cells, rowHeader, caption, onPick }: {
  readonly rows: readonly MatrixRow[];
  readonly sinks: readonly string[];
  readonly cells: ReadonlyMap<string, MatrixCell>;
  readonly rowHeader: string;
  readonly caption: string;
  readonly onPick: (row: string, sink: string) => void;
}): ReactNode {
  const { t, label } = useI18n();
  if (rows.length === 0) return <EmptyState>{t("adminArea.flows.empty")}</EmptyState>;
  return (
    <TableWrap label={caption}>
      <table className="table flow-matrix">
        <caption>{caption}</caption>
        <thead>
          <tr>
            <th scope="col">{rowHeader}</th>
            {sinks.map((s) => <th scope="col" key={s}>{label("adminArea.sinks", s)}</th>)}
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.key}>
              <th scope="row">{row.header}</th>
              {sinks.map((sink) => {
                const cell = cells.get(`${row.key}|${sink}`);
                return (
                  <td key={sink} className={cell === undefined ? "flow-matrix__empty" : `flow-matrix__cell flow-matrix__cell--${cell.risk}`}>
                    {cell === undefined ? (
                      <span className="meta" aria-label={t("adminArea.flows.none")}>–</span>
                    ) : (
                      <button
                        type="button"
                        className="flow-matrix__button"
                        onClick={() => { onPick(row.key, sink); }}
                      >
                        {/* Visible count and risk start the name (WCAG 2.5.3), the rest is for screen readers. */}
                        <span>{cell.count}</span>
                        {cell.risk === "ok" ? null : <span className="flow-matrix__risk"> {t(`adminArea.flows.risk.${cell.risk}`)}</span>}
                        <span className={classes.srOnly}>
                          {": "}
                          {t("adminArea.flows.cellDetail", { cls: row.name, sink: label("adminArea.sinks", sink), risk: t(`adminArea.flows.risk.${cell.risk}`) })}
                        </span>
                      </button>
                    )}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </TableWrap>
  );
}

/** Display name of a data source row ("demo", "App storage") and its kind. */
function useSourceName(): (row: SourceRow) => string {
  const { t, label } = useI18n();
  return (row) => (row.kind === "store" ? t("adminArea.sinks.store") : `${row.name} (${label("adminArea.flows.sourceKinds", row.kind)})`);
}

function sourceGraph(m: ReturnType<typeof sourceMatrix>, sourceName: (r: SourceRow) => string, classLabel: (c: string) => string, sinkLabel: (s: string) => string): { columns: GraphNode[][]; links: GraphLink[] } {
  const left = m.rows.map((r) => ({ id: `r:${r.key}`, label: sourceName(r), sublabel: classLabel(r.cls), tone: `dc-${CLASS_TONE[r.cls] ?? "secret"}` }));
  const right = m.sinks.map((s) => ({ id: `s:${s}`, label: sinkLabel(s) }));
  const names = new Map(m.rows.map((r) => [r.key, sourceName(r)]));
  const links = [...m.cells.values()].map((cell) => ({
    id: `${cell.cls}|${cell.sink}`,
    from: `r:${cell.cls}`,
    to: `s:${cell.sink}`,
    weight: cell.count,
    risk: cell.risk,
    title: `${names.get(cell.cls) ?? cell.cls} → ${sinkLabel(cell.sink)}: ${String(cell.count)}`,
  }));
  return { columns: [left, right], links };
}

function globalGraph(edges: readonly FlowEdge[], classLabel: (c: string) => string, sinkLabel: (s: string) => string): { columns: GraphNode[][]; links: GraphLink[] } {
  const m = flowMatrix(edges);
  const left = m.classes.map((c) => ({ id: `c:${c}`, label: classLabel(c), tone: `dc-${CLASS_TONE[c] ?? "secret"}` }));
  const right = m.sinks.map((s) => ({ id: `s:${s}`, label: sinkLabel(s) }));
  const links = [...m.cells.values()].map((cell) => ({
    id: `${cell.cls}|${cell.sink}`,
    from: `c:${cell.cls}`,
    to: `s:${cell.sink}`,
    weight: cell.count,
    risk: cell.risk,
    title: `${classLabel(cell.cls)} → ${sinkLabel(cell.sink)}: ${String(cell.count)}`,
  }));
  return { columns: [left, right], links };
}

function appGraph(app: AppFlows, classLabel: (c: string) => string, sinkLabel: (s: string) => string, edges: readonly FlowEdge[]): { columns: GraphNode[][]; links: GraphLink[] } {
  const sources = app.sources.map((s) => ({ id: `src:${s.scope}`, label: s.scope.replace(/^[a-z]+:/u, ""), sublabel: classLabel(s.data_class), tone: `dc-${CLASS_TONE[s.data_class] ?? "secret"}` }));
  const center = [{ id: `app:${app.app_id}`, label: app.name, sublabel: classLabel(app.label_ceiling), tone: "app" }];
  const sinks = edges.map((e) => ({ id: `sink:${e.id}`, label: e.target === "" ? sinkLabel(e.sink) : e.target, sublabel: sinkLabel(e.sink) }));
  const links: GraphLink[] = [
    ...app.sources.map((s) => ({ id: `in:${s.scope}`, from: `src:${s.scope}`, to: `app:${app.app_id}`, weight: 1 + classRank(s.data_class), risk: "ok" as const, title: `${s.scope} (${classLabel(s.data_class)})` })),
    ...edges.map((e) => ({ id: e.id, from: `app:${app.app_id}`, to: `sink:${e.id}`, weight: 1 + classRank(e.classIn), risk: e.risk, title: `${sinkLabel(e.sink)} ${e.target}` })),
  ];
  return { columns: [sources, center, sinks], links };
}

const EDGE_CSV: CsvColumn<FlowEdge>[] = [
  { header: "app_id", value: (e) => e.appId },
  { header: "app", value: (e) => e.appName },
  { header: "sink", value: (e) => e.sink },
  { header: "target", value: (e) => e.target },
  { header: "scope", value: (e) => e.scope },
  { header: "class_in", value: (e) => e.classIn },
  { header: "observed_class", value: (e) => e.observedClass },
  { header: "status", value: (e) => e.status },
  { header: "risk", value: (e) => e.risk },
  { header: "reason_code", value: (e) => e.reason },
  { header: "obligations", value: (e) => e.obligations.join(" ") },
  { header: "observed_allowed", value: (e) => e.observedAllowed },
  { header: "observed_denied", value: (e) => e.observedDenied },
];

function FlowList({ edges, selected, onSelect }: { readonly edges: readonly FlowEdge[]; readonly selected: string | null; readonly onSelect: (e: FlowEdge) => void }): ReactNode {
  const { t, label } = useI18n();
  const columns: Column<FlowEdge>[] = [
    {
      id: "app",
      header: t("adminArea.flows.app"),
      rowHeader: true,
      sortValue: (e) => e.appName,
      filterValue: (e) => `${e.appName} ${e.appSlug} ${e.target} ${e.scope ?? ""}`,
      cell: (e) => (
        <button type="button" className="link-button" aria-pressed={selected === e.id} onClick={() => { onSelect(e); }}>
          {e.appName}
        </button>
      ),
    },
    { id: "sink", header: t("adminArea.flows.sink"), sortValue: (e) => e.sink, cell: (e) => label("adminArea.sinks", e.sink) },
    {
      id: "target",
      header: t("adminArea.flows.target"),
      sortValue: (e) => e.target,
      cell: (e) =>
        e.sink === "share" ? (
          // Sharing names an audience, not a recipient of data: say what that means (UX-15).
          <span className="flow-target">
            <span>{label("reach", e.target)}</span>
            <span className="meta">{t("adminArea.flows.shareShort")}</span>
          </span>
        ) : e.target === "" ? (
          "–"
        ) : (
          <code>{e.target}</code>
        ),
    },
    { id: "class", header: t("adminArea.flows.classIn"), sortValue: (e) => classRank(e.classIn), cell: (e) => <ClassPill value={e.classIn} /> },
    { id: "observed", header: t("adminArea.flows.observedClass"), sortValue: (e) => classRank(e.observedClass), cell: (e) => <ClassPill value={e.observedClass} /> },
    { id: "risk", header: t("adminArea.flows.riskHeader"), sortValue: (e) => ["violation", "risky", "blocked", "ok"].indexOf(e.risk), cell: (e) => <RiskBadge risk={e.risk} /> },
  ];
  return (
    <DataTable
      caption={t("adminArea.flows.listCaption")}
      showCaption
      columns={columns}
      rows={edges}
      getRowId={(e) => e.id}
      filterable
      pageSize={20}
      defaultSort={{ column: "risk", direction: "asc" }}
      rowClassName={(e) => (e.risk === "violation" ? "is-denied" : undefined)}
      emptyTitle={t("adminArea.flows.emptyTitle")}
      emptyText={t("adminArea.flows.empty")}
      toolbar={
        <Button small icon="download" disabled={edges.length === 0} onClick={() => { saveFile(`data-flows-${stamp()}.csv`, toCsv(edges, EDGE_CSV), "text/csv"); }}>
          {t("adminArea.common.exportCsv")}
        </Button>
      }
    />
  );
}

type Grouping = "class" | "source";

function Global({ apps }: { readonly apps: readonly AppFlows[] }): ReactNode {
  const { t, label, number } = useI18n();
  const classLabel = useDataClassLabel();
  const sourceName = useSourceName();
  const [params, setParams] = useSearchParams();
  const all = useMemo(() => flowEdges(apps), [apps]);
  const bySource = useMemo(() => sourceMatrix(apps), [apps]);
  const grouping: Grouping = params.get("group") === "source" ? "source" : "class";
  const [pick, setPick] = useState<{ readonly grouping: Grouping; readonly row: string; readonly sink: string } | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const issuesOnly = params.get("issues") === "1";
  const appsById = useMemo(() => new Map(apps.map((a) => [a.app_id, a])), [apps]);
  const inPick = (e: FlowEdge): boolean => {
    if (pick === null) return true;
    if (e.sink !== pick.sink) return false;
    if (pick.grouping === "class") return edgeClass(e) === pick.row;
    const app = appsById.get(e.appId);
    return app !== undefined && appUsesSource(app, pick.row);
  };
  const edges = all.filter((e) => inPick(e) && (!issuesOnly || e.risk !== "ok"));
  const counts = riskCounts(all);
  const sinkLabel = (s: string): string => label("adminArea.sinks", s);
  const warnings = apps.flatMap((a) => a.warnings.map((w) => ({ app: a, warning: w })));
  const sourceNames = new Map(bySource.rows.map((r) => [r.key, sourceName(r)]));
  const pickName = pick === null ? "" : pick.grouping === "class" ? classLabel(asDataClass(pick.row)) : (sourceNames.get(pick.row) ?? pick.row);

  const classView = (() => {
    const m = flowMatrix(all);
    const graph = globalGraph(all, (c) => classLabel(asDataClass(c)), sinkLabel);
    const rows = m.classes.map((cls) => ({ key: cls, name: classLabel(asDataClass(cls)), header: <ClassPill value={cls} /> }));
    return { graph, rows, sinks: m.sinks, cells: m.cells };
  })();
  const sourceView = (() => {
    const graph = sourceGraph(bySource, sourceName, (c) => classLabel(asDataClass(c)), sinkLabel);
    const rows = bySource.rows.map((r) => ({
      key: r.key,
      name: sourceName(r),
      header: (
        <span className="flow-matrix__source">
          <span>{sourceName(r)}</span>
          <ClassPill value={r.cls} />
        </span>
      ),
    }));
    return { graph, rows, sinks: bySource.sinks, cells: bySource.cells };
  })();

  const view = (g: Grouping): ReactNode => {
    const v = g === "class" ? classView : sourceView;
    return (
      <div className="stack-lg">
        <Card title={t(g === "class" ? "adminArea.flows.diagramTitle" : "adminArea.flows.diagramSourceTitle")} description={t(g === "class" ? "adminArea.flows.diagramIntro" : "adminArea.flows.diagramSourceIntro")} level={2}>
          {v.rows.length === 0 ? (
            <EmptyState title={t("adminArea.flows.emptyTitle")} illustration="shield">{t("adminArea.flows.empty")}</EmptyState>
          ) : (
            <div className="flow-layout">
              <FlowGraph
                columns={v.graph.columns}
                links={v.graph.links}
                selected={pick?.grouping === g ? `${pick.row}|${pick.sink}` : null}
                onSelect={(l) => {
                  const [row = "", sink = ""] = l.id.split("|");
                  setPick({ grouping: g, row, sink });
                }}
              />
              <FlowLegend />
            </div>
          )}
        </Card>
        <Matrix
          rows={v.rows}
          sinks={v.sinks}
          cells={v.cells}
          rowHeader={t(g === "class" ? "adminArea.flows.classIn" : "adminArea.flows.source")}
          caption={t(g === "class" ? "adminArea.flows.matrixCaption" : "adminArea.flows.matrixSourceCaption")}
          onPick={(row, sink) => { setPick({ grouping: g, row, sink }); }}
        />
      </div>
    );
  };

  return (
    <div className="stack-lg">
      <Grid min="11rem">
        <Stat label={t("adminArea.flows.kpi.apps")} value={number(apps.length)} icon="boxes" hint={t("adminArea.flows.kpi.appsHint")} />
        <Stat label={t("adminArea.flows.kpi.flows")} value={number(all.length)} icon="workflow" />
        <Stat label={t("adminArea.flows.risk.violation")} value={number(counts.violation)} icon="shield-alert" {...(counts.violation > 0 ? { tone: "danger" as const } : {})} />
        <Stat label={t("adminArea.flows.risk.risky")} value={number(counts.risky)} icon="triangle-alert" {...(counts.risky > 0 ? { tone: "warning" as const } : {})} />
        <Stat label={t("adminArea.flows.risk.blocked")} value={number(counts.blocked)} icon="ban" />
      </Grid>
      {warnings.length === 0 ? null : (
        <Alert tone="danger" title={t("adminArea.flows.warningsTitle")}>
          <ul>
            {warnings.slice(0, 10).map(({ app, warning }) => (
              <li key={`${app.app_id}-${warning}`}>
                <Link to={`/admin/data-paths?app=${encodeURIComponent(app.app_id)}`}>{app.name}</Link>: <code>{warning}</code>
              </li>
            ))}
          </ul>
        </Alert>
      )}
      <Tabs
        variant="segmented"
        label={t("adminArea.flows.groupBy")}
        items={[
          { id: "class", label: t("adminArea.flows.byClass"), icon: "shield", content: view("class") },
          { id: "source", label: t("adminArea.flows.bySource"), icon: "database", content: view("source") },
        ]}
        selected={grouping}
        onSelect={(id) => {
          const next = new URLSearchParams(params);
          if (id === "source") next.set("group", "source");
          else next.delete("group");
          setParams(next, { replace: true });
          setPick(null);
        }}
      />
      <div className="row row--between">
        <Switch
          label={t("adminArea.flows.issuesOnly")}
          checked={issuesOnly}
          onChange={(v) => {
            const next = new URLSearchParams(params);
            if (v) next.set("issues", "1");
            else next.delete("issues");
            setParams(next, { replace: true });
          }}
        />
        {pick === null ? null : (
          <Button small variant="ghost" icon="x" onClick={() => { setPick(null); }}>
            {t("adminArea.flows.clearPick", { cls: pickName, sink: sinkLabel(pick.sink) })}
          </Button>
        )}
      </div>
      <FlowList edges={edges} selected={selected} onSelect={(e) => { setSelected(e.id); }} />
      <FlowDetail edge={all.find((e) => e.id === selected) ?? null} onClose={() => { setSelected(null); }} />
    </div>
  );
}

function FlowLegend(): ReactNode {
  const { t } = useI18n();
  return (
    <ul className="flow-legend">
      {(["violation", "risky", "blocked", "ok"] as const).map((r) => (
        <li key={r}>
          <span className={`flow-legend__swatch flow-legend__swatch--${r}`} aria-hidden="true" />
          {t(`adminArea.flows.risk.${r}`)}
        </li>
      ))}
    </ul>
  );
}

function SingleApp({ appId }: { readonly appId: string }): ReactNode {
  const { t, label } = useI18n();
  const classLabel = useDataClassLabel();
  const flows = useRead("appDataFlows", [appId]);
  const [selected, setSelected] = useState<string | null>(null);
  return (
    <QueryView query={flows}>
      {(app) => {
        const edges = flowEdges([app]);
        const graph = appGraph(app, (c) => classLabel(asDataClass(c)), (s) => label("adminArea.sinks", s), edges);
        return (
          <div className="stack-lg">
            <div className="row">
              <Link to="/admin/data-paths" className="btn btn--ghost btn--sm">{t("adminArea.flows.backToAll")}</Link>
              <span className="meta">{t("adminArea.flows.appCeiling")}</span>
              <ClassPill value={app.label_ceiling} />
            </div>
            <Card title={t("adminArea.flows.appDiagram", { app: app.name })} level={2}>
              {app.sources.length === 0 && edges.length === 0 ? (
                <EmptyState>{t("adminArea.flows.appEmpty")}</EmptyState>
              ) : (
                <div className="flow-layout">
                  <FlowGraph columns={graph.columns} links={graph.links} selected={selected} onSelect={(l) => { if (edges.some((e) => e.id === l.id)) setSelected(l.id); }} />
                  <FlowLegend />
                </div>
              )}
            </Card>
            <DataTable
              caption={t("adminArea.flows.sourcesCaption")}
              showCaption
              columns={[
                { id: "scope", header: t("adminArea.flows.scope"), rowHeader: true, cell: (s) => <code>{s.scope}</code> },
                { id: "kind", header: t("adminArea.access.kind"), cell: (s) => label("adminArea.scopeKinds", s.kind) },
                { id: "class", header: t("adminArea.access.class"), cell: (s) => <ClassPill value={s.data_class} /> },
                {
                  id: "identity",
                  header: t("adminArea.flows.identity"),
                  cell: (s) => (s.downstream_identity === "service" ? <strong>{t("adminArea.flows.identities.service")}</strong> : t(`adminArea.flows.identities.${s.downstream_identity ?? (s.kind === "store" ? "none" : "unknown")}`)),
                },
              ]}
              rows={app.sources}
              getRowId={(s) => s.scope}
              density="compact"
              emptyText={t("adminArea.flows.noSources")}
            />
            <FlowList edges={edges} selected={selected} onSelect={(e) => { setSelected(e.id); }} />
            <FlowDetail edge={edges.find((e) => e.id === selected) ?? null} onClose={() => { setSelected(null); }} />
          </div>
        );
      }}
    </QueryView>
  );
}

function DataFlows(): ReactNode {
  const { t } = useI18n();
  const [params] = useSearchParams();
  const appId = params.get("app");
  const flows = useRead("dataFlows", [], { enabled: appId === null });
  return (
    <>
      <PageHeader eyebrow={t("nav.sections.admin")} title={t("adminArea.flows.title")} intro={t("adminArea.flows.intro")} />
      {appId === null ? <QueryView query={flows} loadingLines={8}>{(apps) => <Global apps={apps} />}</QueryView> : <SingleApp appId={appId} />}
    </>
  );
}

export function DataFlowsPage(): ReactNode {
  const { t } = useI18n();
  return (
    <RequireCapability capability="adminRead" title={t("adminArea.flows.title")}>
      <DataFlows />
    </RequireCapability>
  );
}
