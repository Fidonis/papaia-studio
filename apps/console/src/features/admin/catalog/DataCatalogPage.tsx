/**
 * Data catalog: everything apps can reach data through.
 *
 * - Connectors with their tools: schema pins and drift (a tool whose schema
 *   changed since it was pinned is blocked until a data owner confirms it,
 *   so a changed upstream tool cannot silently widen what apps receive).
 * - Views with their columns and data classes (the class label is what the
 *   gateway uses for information-flow checks).
 * - Data sources (credentials are shown as references only; the secret
 *   itself never reaches the browser).
 * - Outgoing targets: processes of papaia Flow that apps may start, with the
 *   open requests to enable one (ADR-0095).
 * - LLM models with their location (local, EU, third country), which the
 *   per-class LLM routing rules refer to.
 */
import type { ReactNode } from "react";
import { useSearchParams } from "react-router";

import { useRead } from "../../../api/queries";
import type { DataSource } from "../../../api/types";
import { type Column, DataTable } from "../../../components/DataTable";
import { Alert, Badge } from "../../../components/Feedback";
import { PageHeader } from "../../../components/PageHeader";
import { Tabs } from "../../../components/Tabs";
import { useI18n } from "../../../i18n";
import { ConnectorsPanel, ViewsPanel } from "../AdminPanels";
import { ModelsPanel } from "../models/ModelsPanel";
import { QueryView, RequireCapability } from "../shared/ui";
import { useCan } from "../permissions";
import { TargetsPanel } from "./targets/TargetsPanel";
import { mutableUserClaimOf, PendingCreationBadge } from "../shared/pending";

/** Sources that hand the person to row-level security by a changeable name (RT-11). */
function MutableClaimSources({ sources }: { readonly sources: readonly DataSource[] }): ReactNode {
  const { t } = useI18n();
  const risky = sources.flatMap((s) => {
    const claim = mutableUserClaimOf(s);
    return claim === null ? [] : [{ name: s.name, claim }];
  });
  if (risky.length === 0) return null;
  return (
    <Alert tone="warning" title={t("adminArea.catalog.mutableClaimTitle")}>
      <p>{t("adminArea.catalog.mutableClaimText")}</p>
      <ul>
        {risky.map((r) => (
          <li key={r.name}>
            <code>{r.name}</code>: <code>{r.claim}</code>
          </li>
        ))}
      </ul>
    </Alert>
  );
}

function DataSources(): ReactNode {
  const { t, number, label } = useI18n();
  const sources = useRead("dataSources", []);
  const columns: Column<DataSource>[] = [
    { id: "name", header: t("adminArea.common.name"), rowHeader: true, sortValue: (d) => d.name, cell: (d) => <><code>{d.name}</code><PendingCreationBadge entry={d} /></> },
    { id: "kind", header: t("adminArea.catalog.kind"), sortValue: (d) => d.kind, cell: (d) => d.kind },
    { id: "endpoint", header: t("adminArea.catalog.endpoint"), cell: (d) => (d.base_url === null ? "–" : <code>{d.base_url}</code>) },
    {
      id: "identity",
      header: t("adminArea.catalog.identity"),
      sortValue: (d) => d.identity ?? "service",
      cell: (d) => {
        const claim = mutableUserClaimOf(d);
        return (
          <>
            {label("adminArea.catalog.identities", d.identity ?? "service")}
            {claim === null ? null : <> <Badge tone="warning" icon="triangle-alert">{t("adminArea.catalog.mutableClaim")}: <code>{claim}</code></Badge></>}
          </>
        );
      },
    },
    { id: "secret", header: t("adminArea.catalog.secretRef"), cell: (d) => <code>{d.credential_ref ?? d.dsn_ref ?? "–"}</code> },
    { id: "timeout", header: t("adminArea.catalog.timeout"), numeric: true, align: "end", cell: (d) => `${number(d.statement_timeout_ms)} ms` },
    { id: "pool", header: t("adminArea.catalog.pool"), numeric: true, align: "end", defaultHidden: true, cell: (d) => number(d.pool_max_size) },
    { id: "enabled", header: t("adminArea.catalog.state"), cell: (d) => (d.enabled ? <Badge tone="success">{t("adminArea.catalog.enabled")}</Badge> : <Badge tone="neutral">{t("adminArea.catalog.disabled")}</Badge>) },
  ];
  return (
    <QueryView query={sources}>
      {(list) => (
        <div className="stack">
          <p className="meta">{t("adminArea.catalog.sourcesIntro")}</p>
          <MutableClaimSources sources={list} />
          <DataTable caption={t("adminArea.catalog.sourcesCaption")} columns={columns} rows={list} getRowId={(d) => d.id} filterable emptyText={t("adminArea.catalog.noSources")} />
        </div>
      )}
    </QueryView>
  );
}

function DataCatalog(): ReactNode {
  const { t } = useI18n();
  const can = useCan();
  const [params, setParams] = useSearchParams();
  const tabs = [
    { id: "connectors", label: t("adminArea.catalog.tabs.connectors"), icon: "plug" as const, content: <ConnectorsPanel /> },
    { id: "views", label: t("adminArea.catalog.tabs.views"), icon: "table-2" as const, content: <ViewsPanel /> },
    { id: "sources", label: t("adminArea.catalog.tabs.sources"), icon: "database" as const, content: <DataSources /> },
    // Requests to enable a process are for those who act on them; everyone else would meet a refusal.
    ...(can("catalogWrite") ? [{ id: "targets", label: t("adminArea.catalog.tabs.targets"), icon: "send" as const, content: <TargetsPanel /> }] : []),
    { id: "llm", label: t("adminArea.catalog.tabs.llm"), icon: "cpu" as const, content: <ModelsPanel /> },
  ];
  const requested = params.get("tab");
  const selected = tabs.some((x) => x.id === requested) ? (requested ?? "") : "connectors";
  // The sidebar links straight to some tabs; the heading names the tab so it matches the link (UX-12).
  const tabLabel = tabs.find((x) => x.id === selected && x.id !== "connectors")?.label;
  return (
    <>
      <PageHeader eyebrow={t("nav.sections.admin")} title={tabLabel === undefined ? t("adminArea.catalog.title") : `${t("adminArea.catalog.title")} · ${tabLabel}`} intro={t("adminArea.catalog.intro")} />
      <Tabs label={t("adminArea.catalog.title")} items={tabs} selected={selected} onSelect={(id) => { setParams({ tab: id }, { replace: true }); }} />
    </>
  );
}

export function DataCatalogPage(): ReactNode {
  const { t } = useI18n();
  return (
    <RequireCapability capability="catalogRead" title={t("adminArea.catalog.title")}>
      <DataCatalog />
    </RequireCapability>
  );
}
