/**
 * Tool changes waiting for a data owner (F2).
 *
 * When an administrator loosens a tool's protection (a lower data class, fewer
 * required groups, broader access), the stricter values stay in force until a
 * data owner approves. This page lists those changes with the current and the
 * proposed values side by side and who proposed them (display name only).
 * Data owners approve here, never their own proposal; catalog readers see the
 * list without the button. The server enforces the same rules.
 */
import { type ReactNode, useState } from "react";

import { useRead, useWrite } from "../../../api/queries";
import type { Schemas } from "../../../api/types";
import { describeError } from "../../../api/errors";
import { useFourEyesOn } from "../../../api/fourEyes";
import { Button } from "../../../components/Button";
import { type Column, DataTable } from "../../../components/DataTable";
import { ConfirmDialog } from "../../../components/Dialog";
import { Alert, Badge } from "../../../components/Feedback";
import { PageHeader } from "../../../components/PageHeader";
import { useToast } from "../../../components/Toasts";
import { useI18n } from "../../../i18n";
import { useCan } from "../permissions";
import { ClassPill, RequireCapability } from "../shared/ui";

type ToolChange = Schemas["ToolChangeOut"];

/** Fields whose value differs between the current and the proposed protection. */
export function changedFields(change: ToolChange): ("access" | "data_class" | "required_groups")[] {
  const groups = (g: readonly string[]): string => [...g].sort().join(",");
  return [
    ...(change.current.access === change.proposed.access ? [] : (["access"] as const)),
    ...(change.current.data_class === change.proposed.data_class ? [] : (["data_class"] as const)),
    ...(groups(change.current.required_groups) === groups(change.proposed.required_groups) ? [] : (["required_groups"] as const)),
  ];
}

function Diff({ change }: { readonly change: ToolChange }): ReactNode {
  const { t, label } = useI18n();
  const changed = new Set(changedFields(change));
  const groups = (g: readonly string[]): string => (g.length === 0 ? t("adminArea.toolChanges.noGroups") : g.join(", "));
  const rows = [
    { key: "access", term: t("adminArea.toolChanges.access"), from: label("access", change.current.access), to: label("access", change.proposed.access) },
    { key: "data_class", term: t("adminArea.toolChanges.dataClass"), from: <ClassPill value={change.current.data_class} />, to: <ClassPill value={change.proposed.data_class} /> },
    { key: "required_groups", term: t("adminArea.toolChanges.groups"), from: groups(change.current.required_groups), to: groups(change.proposed.required_groups) },
  ] as const;
  return (
    <dl className="dl">
      {rows.map((r) => (
        <div key={r.key}>
          <dt>{r.term}</dt>
          <dd>
            {changed.has(r.key) ? (
              <>
                <del>{r.from}</del> → <strong>{r.to}</strong>
              </>
            ) : (
              <>
                {r.from} <span className="meta">({t("adminArea.toolChanges.unchanged")})</span>
              </>
            )}
          </dd>
        </div>
      ))}
    </dl>
  );
}

function ToolChanges(): ReactNode {
  const tr = useI18n();
  const { t, dateTime } = tr;
  const can = useCan();
  const toast = useToast();
  const query = useRead("toolChanges", []);
  const [pending, setPending] = useState<ToolChange | null>(null);
  const approve = useWrite("approveToolChange", {
    onSuccess: () => {
      toast.show(t("adminArea.toolChanges.approved"), "success");
      setPending(null);
    },
  });
  const decides = can("toolChangeApprove");
  // The proposer approves her own change only while four eyes are off (Fidonis/papaia#808).
  const fourEyes = useFourEyesOn();
  const columns: Column<ToolChange>[] = [
    { id: "tool", header: t("adminArea.toolChanges.tool"), rowHeader: true, sortValue: (c) => `${c.connector}/${c.tool}`, cell: (c) => <code>{`${c.connector}/${c.tool}`}</code> },
    { id: "change", header: t("adminArea.toolChanges.change"), cell: (c) => <Diff change={c} /> },
    { id: "by", header: t("adminArea.toolChanges.proposedBy"), cell: (c) => c.proposed_by_name ?? t("adminArea.toolChanges.unknownPerson") },
    { id: "since", header: t("adminArea.toolChanges.since"), sortValue: (c) => c.proposed_at, cell: (c) => (c.proposed_at === null ? "–" : dateTime(c.proposed_at)) },
    ...(decides
      ? [
          {
            id: "action",
            header: t("adminArea.common.actions"),
            cell: (c: ToolChange) =>
              c.mine && fourEyes ? (
                <Badge tone="neutral">{t("adminArea.toolChanges.yours")}</Badge>
              ) : (
                <Button small variant="primary" icon="check" aria-label={`${t("adminArea.toolChanges.approve")}: ${c.connector}/${c.tool}`} onClick={() => { approve.reset(); setPending(c); }}>
                  {t("adminArea.toolChanges.approve")}
                </Button>
              ),
          },
        ]
      : []),
  ];
  return (
    <>
      <PageHeader eyebrow={t("nav.sections.admin")} title={t("adminArea.toolChanges.title")} intro={t("adminArea.toolChanges.intro")} />
      {decides ? null : <Alert tone="info">{t("adminArea.toolChanges.readOnly")}</Alert>}
      <DataTable
        caption={t("adminArea.toolChanges.caption")}
        columns={columns}
        rows={query.data}
        getRowId={(c) => `${c.connector}/${c.tool}`}
        loading={query.isPending}
        error={query.isError ? query.error : undefined}
        onRetry={() => void query.refetch()}
        emptyTitle={t("adminArea.toolChanges.emptyTitle")}
        emptyText={t("adminArea.toolChanges.empty")}
      />
      <ConfirmDialog
        open={pending !== null}
        title={t("adminArea.toolChanges.approveTitle")}
        description={t("adminArea.toolChanges.approveText", { function: pending === null ? "" : `${pending.connector}/${pending.tool}` })}
        confirmLabel={t("adminArea.toolChanges.approve")}
        tone="primary"
        busy={approve.isPending}
        {...(approve.isError ? { error: describeError(tr, approve.error).text } : {})}
        onCancel={() => { setPending(null); }}
        onConfirm={() => {
          if (pending !== null) approve.mutate([pending.connector, pending.tool]);
        }}
      >
        {pending === null ? null : <Diff change={pending} />}
      </ConfirmDialog>
    </>
  );
}

export function ToolChangesPage(): ReactNode {
  const { t } = useI18n();
  return (
    <RequireCapability capability="toolChangesRead" title={t("adminArea.toolChanges.title")}>
      <ToolChanges />
    </RequireCapability>
  );
}
