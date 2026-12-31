/**
 * Inventory of hosted apps and registered legacy tools, with export.
 *
 * The inventory is one bounded list (apps and legacy tools of the tenant);
 * search and filters narrow it in the browser and live in the URL, so a
 * filtered list can be bookmarked. Exports are plain links the browser
 * downloads with the session cookie; they carry the same filters, so the file
 * holds what the page shows (the server applies them again). App names link to
 * the governance record for roles that can open it (`appRecordRead`).
 */
import { useQuery } from "@tanstack/react-query";
import { type ReactNode, useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router";

import { auditRelevanceOf } from "../../api/contract02";
import { useApi } from "../../api/context";
import { asDataClass, DATA_CLASSES, type InventoryItem, RISK_TIERS } from "../../api/types";
import { Button } from "../../components/Button";
import { type Column, DataTable } from "../../components/DataTable";
import { Dialog } from "../../components/Dialog";
import { Badge } from "../../components/Feedback";
import { Input, SelectField } from "../../components/Form";
import { DataClassBadge, TierBadge } from "../../components/Governance";
import { PageHeader } from "../../components/PageHeader";
import { useToast } from "../../components/Toasts";
import { useI18n } from "../../i18n";
import { useCan } from "../admin/permissions";
import { LegacyToolForm } from "./LegacyToolForm";
import { OutdatedBlockRuntimes } from "./OutdatedBlockRuntimes";
// Shared filter bar layout of the governance lists.
import "../reviews/reviews.css";

export const INVENTORY_FILTERS = ["q", "kind", "team", "state", "tier", "data_class", "recert_due"] as const;
export type InventoryFilters = Readonly<Record<(typeof INVENTORY_FILTERS)[number], string>>;

const DAY_MS = 24 * 3600 * 1000;

/** Filters from the URL; unknown values are dropped. */
export function inventoryFiltersFrom(params: URLSearchParams): InventoryFilters {
  const get = (key: string): string => (params.get(key) ?? "").slice(0, 200);
  const kind = get("kind");
  const tier = get("tier");
  const dataClass = get("data_class");
  return {
    q: get("q"),
    kind: kind === "app" || kind === "legacy_tool" ? kind : "",
    team: get("team"),
    state: get("state"),
    tier: (RISK_TIERS as readonly string[]).includes(tier) ? tier : "",
    data_class: (DATA_CLASSES as readonly string[]).includes(dataClass) ? dataClass : "",
    recert_due: get("recert_due") === "true" ? "true" : "",
  };
}

/** Applies the filters like the server's export does. Exported for tests. */
export function filterInventory(rows: readonly InventoryItem[], f: InventoryFilters, now: Date = new Date()): InventoryItem[] {
  const needle = f.q.trim().toLocaleLowerCase();
  const before = now.getTime() + 30 * DAY_MS;
  return rows.filter(
    (r) =>
      (f.kind === "" || r.kind === f.kind) &&
      (f.team === "" || r.team === f.team) &&
      (f.state === "" || r.state === f.state) &&
      (f.tier === "" || r.tier === f.tier) &&
      (f.data_class === "" || r.data_class === f.data_class) &&
      (f.recert_due === "" || (r.next_recertification !== null && new Date(r.next_recertification).getTime() < before)) &&
      (needle === "" || [r.name, r.slug, r.team, r.accountable].some((v) => (v ?? "").toLocaleLowerCase().includes(needle))),
  );
}

/** The set filters only, as export query parameters. */
export function exportFilters(f: InventoryFilters): Record<string, string> {
  return Object.fromEntries(Object.entries(f).filter(([, v]) => v !== ""));
}

function distinct(values: readonly (string | null | undefined)[]): string[] {
  return [...new Set(values.filter((v): v is string => typeof v === "string" && v !== ""))].sort((a, b) => a.localeCompare(b));
}

export function InventoryPage(): ReactNode {
  const { t, date, label } = useI18n();
  const api = useApi();
  const toast = useToast();
  const can = useCan();
  const [params, setParams] = useSearchParams();
  const [formOpen, setFormOpen] = useState(false);
  const filters = inventoryFiltersFrom(params);
  const query = useQuery({ queryKey: ["inventory"], queryFn: () => api.inventory() });
  const all = useMemo(() => query.data ?? [], [query.data]);
  const rows = useMemo(() => filterInventory(all, filters), [all, filters]);
  const filtered = Object.values(filters).some((v) => v !== "");
  const linkApps = can("appRecordRead");
  const teams = distinct(all.map((r) => r.team));
  const states = distinct(all.map((r) => r.state));

  const update = (key: keyof InventoryFilters, value: string): void => {
    setParams(
      (prev) => {
        const next = new URLSearchParams(prev);
        if (value === "") next.delete(key);
        else next.set(key, value);
        return next;
      },
      { replace: true },
    );
  };

  const stateLabel = (state: string | null): string =>
    state === null || state === "registered" ? t("inventory.registered") : label("lifecycle", state);

  const columns: Column<InventoryItem>[] = [
    {
      id: "name",
      header: t("inventory.name"),
      rowHeader: true,
      sortValue: (r) => r.name,
      cell: (r) => (
        <>
          {r.kind === "app" && linkApps ? (
            <Link to={`/inventory/${encodeURIComponent(r.id)}`}>{r.name}</Link>
          ) : (
            r.name
          )}
          {r.kind === "legacy_tool" ? (
            <>
              {" "}
              <Badge tone="warning">{t("inventory.kinds.legacy")}</Badge>
            </>
          ) : null}
          {r.slug === null ? null : <div className="meta"><code>{r.slug}</code></div>}
        </>
      ),
    },
    {
      id: "kind",
      header: t("inventory.kind"),
      defaultHidden: true,
      hideable: true,
      sortValue: (r) => r.kind,
      cell: (r) => (r.kind === "app" ? t("inventory.kinds.app") : label("inventory.legacyKind", r.legacy_kind ?? "other")),
    },
    {
      id: "owner",
      header: t("inventory.owner"),
      sortValue: (r) => r.accountable,
      cell: (r) => (
        <>
          {r.accountable ?? "–"}
          {r.team === null ? null : <div className="meta">{r.team}</div>}
        </>
      ),
    },
    { id: "class", header: t("inventory.class"), sortValue: (r) => r.data_class, cell: (r) => (r.data_class === null ? "–" : <DataClassBadge value={asDataClass(r.data_class)} />) },
    { id: "tier", header: t("inventory.tier"), sortValue: (r) => r.tier, cell: (r) => <TierBadge tier={r.tier} /> },
    { id: "state", header: t("inventory.state"), sortValue: (r) => r.state, cell: (r) => stateLabel(r.state) },
    { id: "recert", header: t("inventory.nextRecert"), sortValue: (r) => r.next_recertification, cell: (r) => (r.next_recertification === null ? "–" : date(r.next_recertification)) },
    {
      id: "audit",
      header: t("inventory.auditRelevant"),
      hideable: true,
      cell: (r) => (auditRelevanceOf(r).relevant ? <Badge tone="info" icon="clipboard-check">{t("myApps.auditRelevant.short")}</Badge> : "–"),
    },
  ];

  const exportQuery = exportFilters(filters);

  return (
    <>
      <PageHeader
        title={t("inventory.title")}
        intro={t("inventory.intro")}
        actions={
          <>
            {can("reportsRead") ? (
              <>
                <a className="btn" href={api.inventoryExportUrl("csv", exportQuery)} download title={t("inventory.exportHint")}>
                  {t("inventory.exportCsv")}
                </a>
                <a className="btn" href={api.inventoryExportUrl("json", exportQuery)} download title={t("inventory.exportHint")}>
                  {t("inventory.exportJson")}
                </a>
              </>
            ) : null}
            <Button variant="primary" onClick={() => { setFormOpen(true); }}>
              {t("inventory.register")}
            </Button>
          </>
        }
      />
      <div className="desk-filters">
        <Input
          aria-label={t("inventory.search")}
          placeholder={t("inventory.searchPlaceholder")}
          icon="search"
          type="search"
          value={filters.q}
          maxLength={200}
          onChange={(e) => { update("q", e.target.value); }}
        />
        <SelectField
          label={t("inventory.kind")}
          emptyLabel={t("catalog.all")}
          options={[
            { value: "app", label: t("inventory.kinds.app") },
            { value: "legacy_tool", label: t("inventory.kinds.legacy") },
          ]}
          value={filters.kind}
          onChange={(v) => { update("kind", v); }}
        />
        <SelectField
          label={t("inventory.team")}
          emptyLabel={t("catalog.all")}
          options={teams.map((v) => ({ value: v, label: v }))}
          value={filters.team}
          onChange={(v) => { update("team", v); }}
        />
        <SelectField
          label={t("inventory.state")}
          emptyLabel={t("catalog.all")}
          options={states.map((v) => ({ value: v, label: stateLabel(v) }))}
          value={filters.state}
          onChange={(v) => { update("state", v); }}
        />
        <SelectField
          label={t("inventory.tier")}
          emptyLabel={t("catalog.all")}
          options={RISK_TIERS.map((v) => ({ value: v, label: label("tier", v) }))}
          value={filters.tier}
          onChange={(v) => { update("tier", v); }}
        />
        <SelectField
          label={t("inventory.class")}
          emptyLabel={t("catalog.all")}
          options={DATA_CLASSES.map((v) => ({ value: v, label: label("dataClass", v) }))}
          value={filters.data_class}
          onChange={(v) => { update("data_class", v); }}
        />
        <SelectField
          label={t("inventory.recert")}
          emptyLabel={t("catalog.all")}
          options={[{ value: "true", label: t("inventory.recertDue") }]}
          value={filters.recert_due}
          onChange={(v) => { update("recert_due", v); }}
        />
      </div>
      <DataTable
        caption={t("inventory.title")}
        columns={columns}
        rows={query.isSuccess ? rows : undefined}
        getRowId={(r) => `${r.kind}-${r.id}`}
        loading={query.isPending}
        error={query.isError ? query.error : undefined}
        onRetry={() => void query.refetch()}
        emptyTitle={filtered ? t("inventory.noMatchTitle") : t("inventory.empty")}
        {...(filtered
          ? {
              emptyText: t("inventory.noMatch"),
              emptyAction: <Button onClick={() => { setParams({}, { replace: true }); }}>{t("inventory.reset")}</Button>,
            }
          : {})}
        defaultSort={{ column: "name", direction: "asc" }}
        storageKey="inventory"
        pageSize={50}
      />
      <OutdatedBlockRuntimes />

      <Dialog
        open={formOpen}
        title={t("inventory.form.title")}
        description={t("inventory.form.intro")}
        onClose={() => { setFormOpen(false); }}
      >
        <LegacyToolForm
          onDone={() => {
            setFormOpen(false);
            toast.show(t("inventory.form.done"), "success");
          }}
        />
      </Dialog>
    </>
  );
}
