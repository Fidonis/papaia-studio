/**
 * "What can this person reach across all apps": every app the person can
 * open, why (owner, group member, organisation-wide), how many declared
 * scopes the core evaluation grants and denies, and the highest data class
 * the session can be labelled with in that app (the label ceiling).
 *
 * The rows come from `GET /admin/users/{sub}`, which runs the same
 * `papaia_studio_core.policy.evaluate` the gateway runs, so the table shows the
 * enforced answer, not a second opinion.
 */
import type { ReactNode } from "react";
import { Link } from "react-router";

import { type Column, DataTable } from "../../../components/DataTable";
import { Badge } from "../../../components/Feedback";
import { useI18n } from "../../../i18n";
import { type CsvColumn, saveFile, stamp, toCsv } from "../shared/download";
import { classRank } from "../shared/classes";
import { ClassPill } from "../shared/ui";
import { Button } from "../../../components/Button";

export interface ReachRow {
  readonly appId: string;
  readonly slug: string;
  readonly name: string;
  readonly via: string;
  readonly granted: number;
  readonly denied: number;
  readonly labelCeiling: string;
}

/** Narrows the untyped `apps` entries of `UserDetailOut` (unknown fields are dropped). */
export function reachRows(apps: readonly Readonly<Record<string, unknown>>[]): ReachRow[] {
  const text = (v: unknown, fallback = ""): string => (typeof v === "string" ? v : fallback);
  const count = (v: unknown): number => (typeof v === "number" && Number.isFinite(v) ? v : 0);
  return apps
    .map((a) => ({
      appId: text(a["app_id"]),
      slug: text(a["slug"]),
      name: text(a["name"], text(a["slug"], "–")),
      via: text(a["via"], "unknown"),
      granted: count(a["granted"]),
      denied: count(a["denied"]),
      labelCeiling: text(a["label_ceiling"], "professional_secret"),
    }))
    .filter((r) => r.appId !== "");
}

export function ReachTable({ sub, rows }: { readonly sub: string; readonly rows: readonly ReachRow[] }): ReactNode {
  const { t, label } = useI18n();
  const columns: Column<ReachRow>[] = [
    {
      id: "name",
      header: t("adminArea.access.app"),
      rowHeader: true,
      sortValue: (r) => r.name,
      cell: (r) => (
        <Link to={`/admin/access?sub=${encodeURIComponent(sub)}&app=${encodeURIComponent(r.appId)}`}>{r.name}</Link>
      ),
    },
    { id: "via", header: t("adminArea.access.via"), sortValue: (r) => r.via, cell: (r) => label("adminArea.visibility", r.via) },
    { id: "granted", header: t("adminArea.access.granted"), numeric: true, align: "end", sortValue: (r) => r.granted, cell: (r) => r.granted },
    {
      id: "denied",
      header: t("adminArea.access.denied"),
      numeric: true,
      align: "end",
      sortValue: (r) => r.denied,
      cell: (r) => (r.denied > 0 ? <Badge tone="neutral">{r.denied}</Badge> : r.denied),
    },
    { id: "ceiling", header: t("adminArea.access.labelCeiling"), sortValue: (r) => classRank(r.labelCeiling), cell: (r) => <ClassPill value={r.labelCeiling} /> },
  ];
  const csv: CsvColumn<ReachRow>[] = [
    { header: "app_id", value: (r) => r.appId },
    { header: "slug", value: (r) => r.slug },
    { header: "name", value: (r) => r.name },
    { header: "visible_via", value: (r) => r.via },
    { header: "scopes_granted", value: (r) => r.granted },
    { header: "scopes_denied", value: (r) => r.denied },
    { header: "label_ceiling", value: (r) => r.labelCeiling },
  ];
  return (
    <DataTable
      caption={t("adminArea.access.reachCaption")}
      columns={columns}
      rows={rows}
      getRowId={(r) => r.appId}
      defaultSort={{ column: "ceiling", direction: "desc" }}
      filterable
      density="compact"
      pageSize={25}
      emptyTitle={t("adminArea.access.reachEmptyTitle")}
      emptyText={t("adminArea.access.reachEmpty")}
      toolbar={
        <Button
          small
          icon="download"
          disabled={rows.length === 0}
          onClick={() => {
            saveFile(`reach-${sub}-${stamp()}.csv`, toCsv(rows, csv), "text/csv");
          }}
        >
          {t("adminArea.common.exportCsv")}
        </Button>
      }
    />
  );
}
