/**
 * Administration > Clearances: up to which data class members of a group
 * may see data, whatever an app asks for (ADR-0020, information-flow
 * labels).
 *
 * The clearances are configuration documents (collection `clearances`,
 * ADR-0023). Adding or changing one goes the way of every power-granting
 * document: a dry run with its diff, then a proposal that takes effect once an
 * administrator approves it. Removing one is proposed the same way
 * (`DELETE /config/clearances/{name}`): without any clearance the gateway
 * derives clearances from the catalog, so a removal can let more people see
 * more. The changes waiting for this collection are listed below the table
 * and decided here as under Policies -> Pending changes, with the platform's
 * four-eyes setting.
 */
import { type ReactNode, useState } from "react";

import { useFourEyesOn } from "../../../api/fourEyes";
import { useRead, useWrite } from "../../../api/queries";
import { asDataClass, type ConfigChange, type ConfigDocument, DATA_CLASSES, type DataClass } from "../../../api/types";
import { Button } from "../../../components/Button";
import { CodeBlock } from "../../../components/CodeBlock";
import { type Column, DataTable } from "../../../components/DataTable";
import { ConfirmDialog, Drawer } from "../../../components/Dialog";
import { Alert, Badge, ErrorState } from "../../../components/Feedback";
import { SelectField, TextField } from "../../../components/Form";
import { PageHeader } from "../../../components/PageHeader";
import { useToast } from "../../../components/Toasts";
import { useI18n } from "../../../i18n";
import { groupList } from "../catalog/targets/TargetsPanel";
import { ChangeDecision } from "../shared/ChangeDecision";
import { ConfigApplyDialog } from "../shared/ConfigApply";
import { ClassPill, RequireCapability } from "../shared/ui";

export const COLLECTION = "clearances";

const NAME = /^[a-z0-9][a-z0-9._-]{0,127}$/u;

/** The groups of a stored clearance. */
export function groupsOf(doc: ConfigDocument): readonly string[] {
  const value: unknown = doc.spec["groups"];
  return Array.isArray(value) ? value.map(String) : [];
}

/** The highest class of a stored clearance. */
export function maxClassOf(doc: ConfigDocument): string {
  const value: unknown = doc.spec["max_class"];
  return typeof value === "string" ? value : "";
}

/** The document a form describes, or `null` while it is incomplete. */
export function clearanceSpec(name: string, groups: string, maxClass: DataClass): Readonly<Record<string, unknown>> | null {
  const list = groupList(groups);
  if (!NAME.test(name) || list.length === 0) return null;
  return { groups: list, max_class: maxClass };
}

/** Whether a waiting change removes its document (older servers do not say: never). */
export function isRemoval(change: ConfigChange): boolean {
  return change.removal === true;
}

function ClearanceDialog({ doc, onClose }: { readonly doc: ConfigDocument | undefined; readonly onClose: () => void }): ReactNode {
  const { t } = useI18n();
  const [name, setName] = useState(doc?.name ?? "");
  const [groups, setGroups] = useState(doc === undefined ? "" : groupsOf(doc).join(", "));
  const [maxClass, setMaxClass] = useState<DataClass>(doc === undefined ? "internal" : asDataClass(maxClassOf(doc)));
  const spec = clearanceSpec(name.trim(), groups, maxClass);
  const typedName = name.trim();
  return (
    <ConfigApplyDialog
      open
      title={doc === undefined ? t("adminArea.clearances.addTitle") : t("adminArea.clearances.editTitle", { name: doc.name })}
      description={t("adminArea.clearances.formIntro")}
      collection={COLLECTION}
      name={spec === null ? null : typedName}
      spec={spec}
      onClose={onClose}
    >
      {doc === undefined ? (
        <TextField
          label={t("adminArea.clearances.name")}
          hint={t("adminArea.common.nameHint")}
          value={name}
          onChange={setName}
          required
          maxLength={128}
          {...(typedName !== "" && !NAME.test(typedName) ? { error: t("adminArea.common.nameInvalid") } : {})}
        />
      ) : null}
      <TextField
        label={t("adminArea.clearances.groups")}
        hint={t("adminArea.clearances.groupsHint")}
        value={groups}
        onChange={setGroups}
        required
        maxLength={4000}
        {...(groups !== "" && groupList(groups).length === 0 ? { error: t("adminArea.clearances.groupsRequired") } : {})}
      />
      <SelectField
        label={t("adminArea.clearances.maxClass")}
        hint={t("adminArea.clearances.maxClassHint")}
        value={maxClass}
        options={DATA_CLASSES.map((c) => ({ value: c, label: t(`dataClass.${c}`) }))}
        onChange={(v) => {
          setMaxClass(asDataClass(v));
        }}
      />
    </ConfigApplyDialog>
  );
}

function RemoveDialog({ doc, onClose }: { readonly doc: ConfigDocument; readonly onClose: () => void }): ReactNode {
  const { t } = useI18n();
  const toast = useToast();
  const remove = useWrite("removeConfig", {
    onSuccess: () => {
      toast.show(t("adminArea.clearances.removeProposed"), "info");
      onClose();
    },
  });
  return (
    <ConfirmDialog
      open
      title={t("adminArea.clearances.removeTitle", { name: doc.name })}
      description={t("adminArea.clearances.removeText")}
      confirmLabel={t("adminArea.clearances.remove")}
      tone="danger"
      busy={remove.isPending}
      {...(remove.isError ? { failure: remove.error } : {})}
      onCancel={onClose}
      onConfirm={() => {
        remove.mutate([COLLECTION, doc.name]);
      }}
    />
  );
}

/** A clearance in force, or one that only waits for its approval. */
interface Row {
  readonly name: string;
  readonly doc: ConfigDocument | undefined;
  readonly change: ConfigChange | undefined;
}

function Pending({ changes, known }: { readonly changes: readonly ConfigChange[]; readonly known: ReadonlySet<string> }): ReactNode {
  const { t, dateTime } = useI18n();
  const fourEyes = useFourEyesOn();
  const [viewing, setViewing] = useState<ConfigChange | null>(null);
  const [deciding, setDeciding] = useState<{ readonly change: ConfigChange; readonly mode: "approve" | "reject" } | null>(null);
  const columns: Column<ConfigChange>[] = [
    { id: "name", header: t("adminArea.clearances.name"), rowHeader: true, sortValue: (c) => c.name, cell: (c) => <code>{c.name}</code> },
    { id: "kind", header: t("adminArea.clearances.kind"), cell: (c) => t(isRemoval(c) ? "adminArea.clearances.kinds.removal" : known.has(c.name) ? "adminArea.clearances.kinds.change" : "adminArea.clearances.kinds.added") },
    { id: "proposed", header: t("adminArea.clearances.proposedAt"), sortValue: (c) => c.proposed_at, cell: (c) => dateTime(c.proposed_at) },
    { id: "own", header: t("adminArea.clearances.proposer"), cell: (c) => (c.is_own ? t("adminArea.clearances.you") : (c.proposed_by_name ?? t("adminArea.clearances.someoneElse"))) },
    {
      id: "actions",
      header: t("adminArea.common.actions"),
      hideable: false,
      cell: (c) => {
        const blocked = c.is_own && fourEyes;
        return (
          <span className="btn-row">
            <Button small variant="ghost" aria-label={t("adminArea.clearances.showFor", { name: c.name })} onClick={() => { setViewing(c); }}>
              {t("adminArea.clearances.show")}
            </Button>
            <Button small variant="primary" disabled={blocked} {...(blocked ? { title: t("fourEyes.ownHint") } : {})} aria-label={t("adminArea.clearances.approveFor", { name: c.name })} onClick={() => { setDeciding({ change: c, mode: "approve" }); }}>
              {t("adminArea.policies.approve")}
            </Button>
            <Button small variant="ghost" aria-label={t("adminArea.clearances.rejectFor", { name: c.name })} onClick={() => { setDeciding({ change: c, mode: "reject" }); }}>
              {t("adminArea.policies.reject")}
            </Button>
          </span>
        );
      },
    },
  ];
  return (
    <section className="stack" aria-labelledby="clearances-pending">
      <h2 id="clearances-pending">{t("adminArea.clearances.pendingTitle")}</h2>
      {changes.some((c) => c.is_own) && fourEyes ? <p className="meta">{t("fourEyes.ownHint")}</p> : null}
      <DataTable caption={t("adminArea.clearances.pendingCaption")} columns={columns} rows={changes} getRowId={(c) => c.id} defaultSort={{ column: "proposed", direction: "asc" }} emptyText={t("adminArea.clearances.pendingEmpty")} />
      <Drawer open={viewing !== null} title={viewing === null ? "" : `${COLLECTION}/${viewing.name}`} onClose={() => { setViewing(null); }} size="lg">
        {viewing === null ? null : <CodeBlock code={viewing.diff} title={t("adminArea.config.diff")} />}
      </Drawer>
      {deciding === null ? null : <ChangeDecision key={`${deciding.change.id}-${deciding.mode}`} change={deciding.change} mode={deciding.mode} onClose={() => { setDeciding(null); }} />}
    </section>
  );
}

/** Days a rejection of one's own proposal stays on the page. */
const REJECTION_DAYS = 30;

/**
 * Own proposals a second person rejected lately, with who decided and why
 * (usability review): without it a rejected proposal just vanished.
 */
function OwnRejections(): ReactNode {
  const { t, dateTime } = useI18n();
  const decided = useRead("configChanges", [false, undefined, "desc", COLLECTION]);
  // Taken once per mount: the window need not move while the page is open.
  const [since] = useState(() => Date.now() - REJECTION_DAYS * 86_400_000);
  const rejected = (decided.data?.items ?? []).filter(
    (c) => c.collection === COLLECTION && c.is_own && c.status === "rejected" && c.decided_at != null && new Date(c.decided_at).getTime() >= since,
  );
  if (rejected.length === 0) return null;
  return (
    <Alert tone="warning" title={t("adminArea.clearances.rejectedTitle")}>
      <ul>
        {rejected.map((c) => (
          <li key={c.id}>
            {t("adminArea.clearances.rejectedBy", { name: c.name, by: c.decided_by_name ?? t("adminArea.clearances.someoneElse"), when: dateTime(c.decided_at ?? "") })}
            {c.decision_reason == null ? null : <> {t("adminArea.clearances.rejectedReason", { reason: c.decision_reason })}</>}
          </li>
        ))}
      </ul>
    </Alert>
  );
}

function Clearances(): ReactNode {
  const { t } = useI18n();
  const documents = useRead("configDocuments", [COLLECTION]);
  const pending = useRead("configChanges", [true, undefined, "asc", COLLECTION]);
  const [editing, setEditing] = useState<{ readonly doc: ConfigDocument | undefined } | null>(null);
  const [removing, setRemoving] = useState<ConfigDocument | null>(null);
  const changes = (pending.data?.items ?? []).filter((c) => c.collection === COLLECTION && c.status === "pending");
  const docs = documents.data ?? [];
  const known = new Set(docs.map((d) => d.name));
  const rows: Row[] = [
    ...docs.map((doc): Row => ({ name: doc.name, doc, change: changes.find((c) => c.name === doc.name) })),
    ...changes.filter((c) => !known.has(c.name) && !isRemoval(c)).map((c): Row => ({ name: c.name, doc: undefined, change: c })),
  ];
  const columns: Column<Row>[] = [
    { id: "name", header: t("adminArea.clearances.name"), rowHeader: true, sortValue: (r) => r.name, cell: (r) => <code>{r.name}</code> },
    { id: "groups", header: t("adminArea.clearances.groups"), cell: (r) => (r.doc === undefined ? "–" : groupsOf(r.doc).join(", ")) },
    { id: "class", header: t("adminArea.clearances.maxClass"), cell: (r) => (r.doc === undefined ? "–" : <ClassPill value={maxClassOf(r.doc)} />) },
    {
      id: "state",
      header: t("adminArea.clearances.state"),
      cell: (r) => (
        <span className="btn-row">
          {r.doc === undefined ? null : <Badge tone="success">{t("adminArea.clearances.inForce")}</Badge>}
          {r.change === undefined ? null : <Badge tone="warning" icon="clock">{t(isRemoval(r.change) ? "adminArea.clearances.removalWaiting" : "adminArea.clearances.waiting")}</Badge>}
        </span>
      ),
    },
    {
      id: "actions",
      header: t("adminArea.common.actions"),
      hideable: false,
      cell: (r) => {
        const { doc } = r;
        if (doc === undefined) return null;
        return (
          <span className="btn-row">
            <Button small variant="ghost" aria-label={t("adminArea.clearances.editFor", { name: doc.name })} onClick={() => { setEditing({ doc }); }}>
              {t("adminArea.clearances.edit")}
            </Button>
            <Button small variant="ghost" aria-label={t("adminArea.clearances.removeFor", { name: doc.name })} onClick={() => { setRemoving(doc); }}>
              {t("adminArea.clearances.remove")}
            </Button>
          </span>
        );
      },
    },
  ];
  return (
    <>
      <PageHeader
        eyebrow={t("nav.sections.admin")}
        title={t("adminArea.clearances.title")}
        intro={t("adminArea.clearances.intro")}
        actions={
          <Button variant="primary" icon="plus" onClick={() => { setEditing({ doc: undefined }); }}>
            {t("adminArea.clearances.add")}
          </Button>
        }
      />
      <div className="stack">
        <details className="clearances-help">
          <summary>{t("adminArea.clearances.helpToggle")}</summary>
          <div className="stack-sm">
            <p>{t("adminArea.clearances.helpDerived")}</p>
            <p>{t("adminArea.clearances.helpRules")}</p>
            <p>{t("adminArea.clearances.helpFourEyes")}</p>
          </div>
        </details>
        <DataTable
          caption={t("adminArea.clearances.caption")}
          columns={columns}
          rows={documents.data === undefined ? undefined : rows}
          getRowId={(r) => r.name}
          loading={documents.isPending}
          error={documents.error ?? undefined}
          onRetry={() => void documents.refetch()}
          defaultSort={{ column: "name", direction: "asc" }}
          emptyTitle={t("adminArea.clearances.emptyTitle")}
          emptyText={t("adminArea.clearances.empty")}
        />
        <OwnRejections />
        {pending.isError ? <ErrorState error={pending.error} onRetry={() => void pending.refetch()} /> : <Pending changes={changes} known={known} />}
      </div>
      {editing === null ? null : <ClearanceDialog key={editing.doc?.name ?? "new"} doc={editing.doc} onClose={() => { setEditing(null); }} />}
      {removing === null ? null : <RemoveDialog key={removing.name} doc={removing} onClose={() => { setRemoving(null); }} />}
    </>
  );
}

export function ClearancesPage(): ReactNode {
  const { t } = useI18n();
  return (
    <RequireCapability capability="platformWrite" title={t("adminArea.clearances.title")}>
      <Clearances />
    </RequireCapability>
  );
}
