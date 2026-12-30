/**
 * One app from the governance side: what it is, which release runs with
 * which approved scopes, where its data can flow and what the security
 * center saw for it, with the containment actions one step away.
 *
 * Every link target here is also reachable from the security center, the
 * data-flow view and the kill switch page, so an administrator can move
 * between "what happened" and "what is this app" without losing context.
 */
import type { ReactNode } from "react";
import { Link, useParams } from "react-router";

import { useRead } from "../../api/queries";
import type { Release } from "../../api/types";
import { Card, DescriptionList, Grid } from "../../components/Card";
import { type Column, DataTable } from "../../components/DataTable";
import { Badge } from "../../components/Feedback";
import { TierBadge } from "../../components/Governance";
import { PageHeader } from "../../components/PageHeader";
import { useI18n } from "../../i18n";
import { usePageTokens } from "../../lib/pageTokens";
import { RiskBadge } from "../admin/dataflows/DataFlowsPage";
import { flowEdges } from "../admin/dataflows/flows";
import { useCan } from "../admin/permissions";
import { SeverityBadge } from "../admin/security/SecurityCenterPage";
import { ClassPill, QueryView, RequireCapability } from "../admin/shared/ui";

function Releases({ appId, current }: { readonly appId: string; readonly current: string | null }): ReactNode {
  const { t, dateTime } = useI18n();
  // Newest first and paged: an app with many releases showed only its oldest.
  const pages = usePageTokens();
  const releases = useRead("releases", [appId, pages.token, "desc"]);
  const columns: Column<Release>[] = [
    { id: "number", header: t("inventoryArea.detail.release"), rowHeader: true, sortValue: (r) => r.number, cell: (r) => <>{r.number}{r.id === current ? <> <Badge tone="success">{t("inventoryArea.detail.current")}</Badge></> : null}</> },
    { id: "status", header: t("inventoryArea.detail.status"), cell: (r) => r.status },
    { id: "class", header: t("inventoryArea.detail.class"), cell: (r) => <ClassPill value={r.data_class} /> },
    { id: "scopes", header: t("inventoryArea.detail.approvedScopes"), cell: (r) => (r.approved_scopes.length === 0 ? "–" : <ul className="chip-list">{r.approved_scopes.map((s) => <li key={s} className="chip"><code>{s}</code></li>)}</ul>) },
    { id: "promoted", header: t("inventoryArea.detail.promoted"), sortValue: (r) => r.promoted_at ?? "", cell: (r) => (r.promoted_at === null ? "–" : dateTime(r.promoted_at)) },
  ];
  return (
    <DataTable
      caption={t("inventoryArea.detail.releases")}
      showCaption
      columns={columns}
      rows={releases.data?.items}
      getRowId={(r) => r.id}
      loading={releases.isPending}
      error={releases.isError ? releases.error : undefined}
      onRetry={() => void releases.refetch()}
      defaultSort={{ column: "number", direction: "desc" }}
      emptyText={t("inventoryArea.detail.noReleases")}
      pagination={{
        page: pages.page,
        hasPrevious: pages.hasPrevious,
        hasNext: releases.data?.next_page_token != null,
        onPrevious: pages.previous,
        onNext: () => {
          const next = releases.data?.next_page_token;
          if (next != null) pages.next(next);
        },
        busy: releases.isFetching,
        label: t("inventoryArea.detail.releases"),
      }}
    />
  );
}

function Flows({ appId }: { readonly appId: string }): ReactNode {
  const { t, label } = useI18n();
  const flows = useRead("appDataFlows", [appId]);
  return (
    <QueryView query={flows}>
      {(app) => (
        <DataTable
          caption={t("inventoryArea.detail.flows")}
          showCaption
          columns={[
            { id: "sink", header: t("adminArea.flows.sink"), rowHeader: true, cell: (e) => label("adminArea.sinks", e.sink) },
            { id: "target", header: t("adminArea.flows.target"), cell: (e) => (e.target === "" ? "–" : <code>{e.target}</code>) },
            { id: "class", header: t("adminArea.flows.classIn"), cell: (e) => <ClassPill value={e.classIn} /> },
            { id: "risk", header: t("adminArea.flows.riskHeader"), cell: (e) => <RiskBadge risk={e.risk} /> },
          ]}
          rows={flowEdges([app])}
          getRowId={(e) => e.id}
          density="compact"
          emptyText={t("adminArea.flows.appEmpty")}
        />
      )}
    </QueryView>
  );
}

function Events({ appId }: { readonly appId: string }): ReactNode {
  const { t, dateTime, label } = useI18n();
  // The most recent events, then older ones page by page.
  const pages = usePageTokens();
  const events = useRead("securityEvents", [{ app_id: appId, limit: 20, order: "desc", ...(pages.token === undefined ? {} : { page_token: pages.token }) }], { placeholderData: (prev) => prev });
  return (
    <QueryView query={events}>
      {(list) => (
        <DataTable
          caption={t("inventoryArea.detail.events")}
          showCaption
          columns={[
            { id: "when", header: t("adminArea.security.when"), cell: (e) => dateTime(e.occurred_at) },
            { id: "kind", header: t("adminArea.security.kind"), rowHeader: true, cell: (e) => label("adminArea.security.kinds", e.kind) },
            { id: "severity", header: t("adminArea.security.severity"), cell: (e) => <SeverityBadge severity={e.severity} /> },
            { id: "state", header: t("adminArea.security.state"), cell: (e) => (e.acknowledged_at === null ? t("adminArea.security.open") : t("adminArea.security.done")) },
          ]}
          rows={list.items}
          getRowId={(e) => e.id}
          density="compact"
          emptyText={t("inventoryArea.detail.noEvents")}
          pagination={{
            page: pages.page,
            hasPrevious: pages.hasPrevious,
            hasNext: list.next_page_token != null,
            onPrevious: pages.previous,
            onNext: () => {
              const next = list.next_page_token;
              if (next != null) pages.next(next);
            },
            busy: events.isFetching,
            label: t("inventoryArea.detail.events"),
          }}
        />
      )}
    </QueryView>
  );
}

function AppDetail({ appId }: { readonly appId: string }): ReactNode {
  const { t, date, label } = useI18n();
  const can = useCan();
  const app = useRead("app", [appId]);
  return (
    <QueryView query={app} loadingLines={8}>
      {(a) => (
        <>
          <PageHeader
            eyebrow={t("nav.inventory")}
            title={a.name}
            intro={a.description}
            breadcrumbs={[{ label: t("nav.inventory"), to: "/inventory" }, { label: a.name }]}
            meta={<span className="row">{a.tier === null ? null : <TierBadge tier={a.tier} />}<ClassPill value={a.data_class} /><Badge tone={a.state === "active" ? "success" : "warning"}>{label("lifecycle", a.state)}</Badge></span>}
            actions={
              <div className="btn-row">
                {a.current_release_id === null ? null : <Link className="btn btn--secondary btn--sm" to={`/apps/${encodeURIComponent(a.id)}/security`}>{t("securitySheet.menu")}</Link>}
                {can("adminRead") ? <Link className="btn btn--secondary btn--sm" to={`/admin/data-paths?app=${encodeURIComponent(a.id)}`}>{t("inventoryArea.detail.openFlows")}</Link> : null}
                {can("simulateAccess") ? <Link className="btn btn--secondary btn--sm" to={`/admin/access?app=${encodeURIComponent(a.id)}`}>{t("adminArea.flows.simulate")}</Link> : null}
                {can("killWrite") ? <Link className="btn btn--danger btn--sm" to={`/admin/emergency-stop?level=app&target=${encodeURIComponent(a.id)}`}>{t("adminArea.flows.kill")}</Link> : null}
              </div>
            }
          />
          <div className="stack-lg">
            <Card title={t("inventoryArea.detail.facts")} level={2}>
              <DescriptionList
                items={[
                  { term: t("inventoryArea.detail.team"), value: a.team },
                  { term: t("inventoryArea.detail.reach"), value: label("reach", a.reach) },
                  { term: t("inventoryArea.detail.criticality"), value: label("criticality", a.criticality) },
                  { term: t("inventoryArea.detail.contact"), value: a.emergency_contact ?? "–" },
                  { term: t("inventoryArea.detail.lastUsed"), value: a.last_used_at === null ? "–" : date(a.last_used_at) },
                  { term: t("inventoryArea.detail.recert"), value: a.next_recert_due_at === null ? "–" : date(a.next_recert_due_at) },
                ]}
              />
            </Card>
            <Releases appId={a.id} current={a.current_release_id} />
            <Grid min="24rem">
              {can("adminRead") ? <Flows appId={a.id} /> : null}
              {can("securityRead") ? <Events appId={a.id} /> : null}
            </Grid>
          </div>
        </>
      )}
    </QueryView>
  );
}

export function AppDetailPage(): ReactNode {
  const { t } = useI18n();
  const { appId = "" } = useParams();
  return (
    <RequireCapability capability={["inventoryRead", "adminRead"]} title={t("nav.inventory")}>
      <AppDetail appId={appId} />
    </RequireCapability>
  );
}
