/**
 * Administration > App catalog sources: the https catalogs people may take
 * apps over from, besides the catalog that ships with Studio (ADR-0116).
 *
 * Sources are configuration documents (collection `app-catalogs`, ADR-0023),
 * proposed, removed and decided with the platform's four-eyes setting exactly
 * like clearances: a source decides which code can enter the installation as a
 * draft. Nothing of a catalog runs before the normal checks and review.
 */
import { type ReactNode, useState } from "react";

import { useFourEyesOn } from "../../../api/fourEyes";
import { useRead, useWrite } from "../../../api/queries";
import type { ConfigChange, ConfigDocument } from "../../../api/types";
import { Button } from "../../../components/Button";
import { CodeBlock } from "../../../components/CodeBlock";
import { type Column, DataTable } from "../../../components/DataTable";
import { ConfirmDialog, Drawer } from "../../../components/Dialog";
import { Alert, Badge, ErrorState } from "../../../components/Feedback";
import { TextField } from "../../../components/Form";
import { PageHeader } from "../../../components/PageHeader";
import { useToast } from "../../../components/Toasts";
import { useI18n } from "../../../i18n";
import { ChangeDecision } from "../shared/ChangeDecision";
import { ConfigApplyDialog } from "../shared/ConfigApply";
import { RequireCapability } from "../shared/ui";

export const COLLECTION = "app-catalogs";

const NAME = /^[a-z0-9][a-z0-9._-]{0,127}$/u;

/** A text field of a stored source. */
function field(doc: ConfigDocument, key: "url" | "title"): string {
  const value: unknown = doc.spec[key];
  return typeof value === "string" ? value : "";
}

/** The address of a stored source. */
export function urlOf(doc: ConfigDocument): string {
  return field(doc, "url");
}

/** The title of a stored source. */
export function titleOf(doc: ConfigDocument): string {
  return field(doc, "title");
}

/** Whether an address is one the server accepts: https, no credentials, naming its index.json. */
export function validUrl(url: string): boolean {
  try {
    const parsed = new URL(url);
    return parsed.protocol === "https:" && parsed.username === "" && parsed.password === "" && parsed.hash === "" && parsed.pathname.endsWith("/index.json");
  } catch {
    return false;
  }
}

/** The document a form describes, or `null` while it is incomplete. */
export function sourceSpec(name: string, url: string, title: string): Readonly<Record<string, unknown>> | null {
  if (!NAME.test(name) || !validUrl(url.trim()) || title.trim() === "") return null;
  return { url: url.trim(), title: title.trim() };
}

/** Whether a waiting change removes its document (older servers do not say: never). */
export function isRemoval(change: ConfigChange): boolean {
  return change.removal === true;
}

function SourceDialog({ doc, onClose }: { readonly doc: ConfigDocument | undefined; readonly onClose: () => void }): ReactNode {
  const { t } = useI18n();
  const [name, setName] = useState(doc?.name ?? "");
  const [url, setUrl] = useState(doc === undefined ? "" : urlOf(doc));
  const [title, setTitle] = useState(doc === undefined ? "" : titleOf(doc));
  const typedName = name.trim();
  const spec = sourceSpec(typedName, url, title);
  return (
    <ConfigApplyDialog
      open
      title={doc === undefined ? t("adminArea.catalogSources.addTitle") : t("adminArea.catalogSources.editTitle", { name: doc.name })}
      description={t("adminArea.catalogSources.formIntro")}
      collection={COLLECTION}
      name={spec === null ? null : typedName}
      spec={spec}
      onClose={onClose}
    >
      {doc === undefined ? (
        <TextField
          label={t("adminArea.catalogSources.name")}
          hint={t("adminArea.common.nameHint")}
          value={name}
          onChange={setName}
          required
          maxLength={128}
          {...(typedName !== "" && !NAME.test(typedName) ? { error: t("adminArea.common.nameInvalid") } : {})}
        />
      ) : null}
      <TextField label={t("adminArea.catalogSources.sourceTitle")} value={title} onChange={setTitle} required maxLength={120} />
      <TextField
        label={t("adminArea.catalogSources.url")}
        hint={t("adminArea.catalogSources.urlHint")}
        type="url"
        value={url}
        onChange={setUrl}
        required
        maxLength={500}
        {...(url.trim() !== "" && !validUrl(url.trim()) ? { error: t("adminArea.catalogSources.urlInvalid") } : {})}
      />
    </ConfigApplyDialog>
  );
}

function RemoveDialog({ doc, onClose }: { readonly doc: ConfigDocument; readonly onClose: () => void }): ReactNode {
  const { t } = useI18n();
  const toast = useToast();
  const remove = useWrite("removeConfig", {
    onSuccess: () => {
      toast.show(t("adminArea.catalogSources.removeProposed"), "info");
      onClose();
    },
  });
  return (
    <ConfirmDialog
      open
      title={t("adminArea.catalogSources.removeTitle", { name: doc.name })}
      description={t("adminArea.catalogSources.removeText")}
      confirmLabel={t("adminArea.catalogSources.remove")}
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

/** A source in force, or one that only waits for its approval. */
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
    { id: "name", header: t("adminArea.catalogSources.name"), rowHeader: true, sortValue: (c) => c.name, cell: (c) => <code>{c.name}</code> },
    { id: "kind", header: t("adminArea.catalogSources.kind"), cell: (c) => t(isRemoval(c) ? "adminArea.catalogSources.kinds.removal" : known.has(c.name) ? "adminArea.catalogSources.kinds.change" : "adminArea.catalogSources.kinds.added") },
    { id: "proposed", header: t("adminArea.catalogSources.proposedAt"), sortValue: (c) => c.proposed_at, cell: (c) => dateTime(c.proposed_at) },
    { id: "own", header: t("adminArea.catalogSources.proposer"), cell: (c) => (c.is_own ? t("adminArea.catalogSources.you") : (c.proposed_by_name ?? t("adminArea.catalogSources.someoneElse"))) },
    {
      id: "actions",
      header: t("adminArea.common.actions"),
      hideable: false,
      cell: (c) => {
        const blocked = c.is_own && fourEyes;
        return (
          <span className="btn-row">
            <Button small variant="ghost" aria-label={t("adminArea.catalogSources.showFor", { name: c.name })} onClick={() => { setViewing(c); }}>
              {t("adminArea.catalogSources.show")}
            </Button>
            <Button small variant="primary" disabled={blocked} {...(blocked ? { title: t("fourEyes.ownHint") } : {})} aria-label={t("adminArea.catalogSources.approveFor", { name: c.name })} onClick={() => { setDeciding({ change: c, mode: "approve" }); }}>
              {t("adminArea.policies.approve")}
            </Button>
            <Button small variant="ghost" aria-label={t("adminArea.catalogSources.rejectFor", { name: c.name })} onClick={() => { setDeciding({ change: c, mode: "reject" }); }}>
              {t("adminArea.policies.reject")}
            </Button>
          </span>
        );
      },
    },
  ];
  return (
    <section className="stack" aria-labelledby="catalog-sources-pending">
      <h2 id="catalog-sources-pending">{t("adminArea.catalogSources.pendingTitle")}</h2>
      {changes.some((c) => c.is_own) && fourEyes ? <p className="meta">{t("fourEyes.ownHint")}</p> : null}
      <DataTable caption={t("adminArea.catalogSources.pendingCaption")} columns={columns} rows={changes} getRowId={(c) => c.id} defaultSort={{ column: "proposed", direction: "asc" }} emptyText={t("adminArea.catalogSources.pendingEmpty")} />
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
    <Alert tone="warning" title={t("adminArea.catalogSources.rejectedTitle")}>
      <ul>
        {rejected.map((c) => (
          <li key={c.id}>
            {t("adminArea.catalogSources.rejectedBy", { name: c.name, by: c.decided_by_name ?? t("adminArea.catalogSources.someoneElse"), when: dateTime(c.decided_at ?? "") })}
            {c.decision_reason == null ? null : <> {t("adminArea.catalogSources.rejectedReason", { reason: c.decision_reason })}</>}
          </li>
        ))}
      </ul>
    </Alert>
  );
}

function CatalogSources(): ReactNode {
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
    { id: "name", header: t("adminArea.catalogSources.name"), rowHeader: true, sortValue: (r) => r.name, cell: (r) => <code>{r.name}</code> },
    { id: "title", header: t("adminArea.catalogSources.sourceTitle"), cell: (r) => (r.doc === undefined ? "–" : titleOf(r.doc)) },
    { id: "url", header: t("adminArea.catalogSources.url"), cell: (r) => (r.doc === undefined ? "–" : <code>{urlOf(r.doc)}</code>) },
    {
      id: "state",
      header: t("adminArea.catalogSources.state"),
      cell: (r) => (
        <span className="btn-row">
          {r.doc === undefined ? null : <Badge tone="success">{t("adminArea.catalogSources.inForce")}</Badge>}
          {r.change === undefined ? null : <Badge tone="warning" icon="clock">{t(isRemoval(r.change) ? "adminArea.catalogSources.removalWaiting" : "adminArea.catalogSources.waiting")}</Badge>}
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
            <Button small variant="ghost" aria-label={t("adminArea.catalogSources.editFor", { name: doc.name })} onClick={() => { setEditing({ doc }); }}>
              {t("adminArea.catalogSources.edit")}
            </Button>
            <Button small variant="ghost" aria-label={t("adminArea.catalogSources.removeFor", { name: doc.name })} onClick={() => { setRemoving(doc); }}>
              {t("adminArea.catalogSources.remove")}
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
        title={t("adminArea.catalogSources.title")}
        intro={t("adminArea.catalogSources.intro")}
        actions={
          <Button variant="primary" icon="plus" onClick={() => { setEditing({ doc: undefined }); }}>
            {t("adminArea.catalogSources.add")}
          </Button>
        }
      />
      <div className="stack">
        <details className="clearances-help">
          <summary>{t("adminArea.catalogSources.helpToggle")}</summary>
          <div className="stack-sm">
            <p>{t("adminArea.catalogSources.helpBuiltin")}</p>
            <p>{t("adminArea.catalogSources.helpChecks")}</p>
            <p>{t("adminArea.catalogSources.helpFourEyes")}</p>
          </div>
        </details>
        <DataTable
          caption={t("adminArea.catalogSources.caption")}
          columns={columns}
          rows={documents.data === undefined ? undefined : rows}
          getRowId={(r) => r.name}
          loading={documents.isPending}
          error={documents.error ?? undefined}
          onRetry={() => void documents.refetch()}
          defaultSort={{ column: "name", direction: "asc" }}
          emptyTitle={t("adminArea.catalogSources.emptyTitle")}
          emptyText={t("adminArea.catalogSources.empty")}
        />
        <OwnRejections />
        {pending.isError ? <ErrorState error={pending.error} onRetry={() => void pending.refetch()} /> : <Pending changes={changes} known={known} />}
      </div>
      {editing === null ? null : <SourceDialog key={editing.doc?.name ?? "new"} doc={editing.doc} onClose={() => { setEditing(null); }} />}
      {removing === null ? null : <RemoveDialog key={removing.name} doc={removing} onClose={() => { setRemoving(null); }} />}
    </>
  );
}

export function CatalogSourcesPage(): ReactNode {
  const { t } = useI18n();
  return (
    <RequireCapability capability="platformWrite" title={t("adminArea.catalogSources.title")}>
      <CatalogSources />
    </RequireCapability>
  );
}
