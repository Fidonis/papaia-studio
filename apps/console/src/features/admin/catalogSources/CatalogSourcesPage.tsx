/**
 * Administration > App catalog sources: the https catalogs people may take
 * apps over from, besides the catalog that ships with Studio (ADR-0116).
 *
 * Sources are configuration documents (collection `app-catalogs`, ADR-0023),
 * proposed, removed and decided with the platform's four-eyes setting exactly
 * like clearances: a source decides which code can enter the installation as a
 * draft. Nothing of a catalog runs before the normal checks and review.
 *
 * Every source names its publisher and the publisher's Ed25519 public keys
 * (ADR-0119): a catalog is shown only after its signature verified with one of
 * them. The state table shows the last verified copy and the last problem per
 * source, with "Jetzt abrufen" and the import of a signed catalog file for
 * installations without a route to the catalog's address.
 */
import { classes } from "@papaia/kit";
import { type ReactNode, useRef, useState } from "react";

import { useFourEyesOn } from "../../../api/fourEyes";
import { useRead, useWrite } from "../../../api/queries";
import type { CatalogSourceStatus, ConfigChange, ConfigDocument } from "../../../api/types";
import { Button } from "../../../components/Button";
import { CodeBlock } from "../../../components/CodeBlock";
import { type Column, DataTable } from "../../../components/DataTable";
import { ConfirmDialog, Drawer } from "../../../components/Dialog";
import { Alert, Badge, ErrorState } from "../../../components/Feedback";
import { Checkbox, TextArea, TextField } from "../../../components/Form";
import { PageHeader } from "../../../components/PageHeader";
import { useToast } from "../../../components/Toasts";
import { useI18n } from "../../../i18n";
import { problemKey } from "../../appcatalog/trust";
import { ChangeDecision } from "../shared/ChangeDecision";
import { ConfigApplyDialog } from "../shared/ConfigApply";
import { RequireCapability } from "../shared/ui";

export const COLLECTION = "app-catalogs";

const NAME = /^[a-z0-9][a-z0-9._-]{0,127}$/u;

/** A text field of a stored source. */
function field(doc: ConfigDocument, key: "url" | "title" | "publisher" | "license_key_ref"): string {
  const value: unknown = doc.spec[key];
  return typeof value === "string" ? value : "";
}

const PUBLIC_KEY = /^[A-Za-z0-9+/]{43}=$/u;
const DAY = /^\d{4}-\d{2}-\d{2}$/u;
const SECRET_REF = /^(env:[A-Z][A-Z0-9_]{0,127}|file:\/\S{1,1023})$/u;

/** A trusted key: the base64 public key and, optionally, its last valid day. */
export interface PublisherKey {
  readonly public_key: string;
  readonly not_after?: string;
}

/** Keys from the form: one per line, `<base64 key>` or `<base64 key> <YYYY-MM-DD>`; `null` when a line is invalid. */
export function parseKeys(text: string): PublisherKey[] | null {
  const lines = text.split("\n").map((l) => l.trim()).filter((l) => l !== "");
  const keys: PublisherKey[] = [];
  for (const line of lines) {
    const [key = "", day, ...rest] = line.split(/\s+/u);
    if (!PUBLIC_KEY.test(key) || rest.length > 0 || (day !== undefined && !DAY.test(day))) return null;
    keys.push(day === undefined ? { public_key: key } : { public_key: key, not_after: day });
  }
  return keys.length === 0 || keys.length > 8 ? null : keys;
}

/** The keys of a stored source as form text. */
export function keysText(doc: ConfigDocument): string {
  const raw: unknown = doc.spec["keys"];
  if (!Array.isArray(raw)) return "";
  return raw
    .map((k: unknown) => {
      if (typeof k !== "object" || k === null) return "";
      const entry = k as Record<string, unknown>;
      const key = typeof entry["public_key"] === "string" ? entry["public_key"] : "";
      return typeof entry["not_after"] === "string" ? `${key} ${entry["not_after"]}` : key;
    })
    .filter((l) => l !== "")
    .join("\n");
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

/** What the form of a source holds. */
export interface SourceForm {
  readonly url: string;
  readonly title: string;
  readonly publisher: string;
  readonly keys: string;
  readonly licenseKeyRef: string;
  readonly privateNetwork: boolean;
}

/** The document a form describes, or `null` while it is incomplete. An empty address: a source that is only imported. */
export function sourceSpec(name: string, form: SourceForm): Readonly<Record<string, unknown>> | null {
  const url = form.url.trim();
  const ref = form.licenseKeyRef.trim();
  const keys = parseKeys(form.keys);
  if (!NAME.test(name) || (url !== "" && !validUrl(url)) || form.title.trim() === "" || form.publisher.trim() === "") return null;
  if (keys === null || (ref !== "" && !SECRET_REF.test(ref))) return null;
  return {
    ...(url === "" ? {} : { url }),
    title: form.title.trim(),
    publisher: form.publisher.trim(),
    keys,
    ...(ref === "" ? {} : { license_key_ref: ref }),
    ...(form.privateNetwork ? { private_network: true } : {}),
  };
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
  const [publisher, setPublisher] = useState(doc === undefined ? "" : field(doc, "publisher"));
  const [keys, setKeys] = useState(doc === undefined ? "" : keysText(doc));
  const [licenseKeyRef, setLicenseKeyRef] = useState(doc === undefined ? "" : field(doc, "license_key_ref"));
  const [privateNetwork, setPrivateNetwork] = useState(doc?.spec["private_network"] === true);
  const typedName = name.trim();
  const spec = sourceSpec(typedName, { url, title, publisher, keys, licenseKeyRef, privateNetwork });
  const ref = licenseKeyRef.trim();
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
        maxLength={500}
        {...(url.trim() !== "" && !validUrl(url.trim()) ? { error: t("adminArea.catalogSources.urlInvalid") } : {})}
      />
      <TextField label={t("adminArea.catalogSources.publisher")} hint={t("adminArea.catalogSources.publisherHint")} value={publisher} onChange={setPublisher} required maxLength={120} />
      <TextArea
        label={t("adminArea.catalogSources.keys")}
        hint={t("adminArea.catalogSources.keysHint")}
        value={keys}
        onChange={setKeys}
        required
        mono
        rows={3}
        maxLength={1000}
        {...(keys.trim() !== "" && parseKeys(keys) === null ? { error: t("adminArea.catalogSources.keysInvalid") } : {})}
      />
      <TextField
        label={t("adminArea.catalogSources.licenseKey")}
        hint={t("adminArea.catalogSources.licenseKeyHint")}
        value={licenseKeyRef}
        onChange={setLicenseKeyRef}
        maxLength={1030}
        {...(ref !== "" && !SECRET_REF.test(ref) ? { error: t("adminArea.catalogSources.licenseKeyInvalid") } : {})}
      />
      <Checkbox label={t("adminArea.catalogSources.privateNetwork")} description={t("adminArea.catalogSources.privateNetworkHint")} checked={privateNetwork} onChange={setPrivateNetwork} />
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

/** The trust and fetch state of one source in plain words. */
function StateCell({ status }: { readonly status: CatalogSourceStatus }): ReactNode {
  const { t, dateTime } = useI18n();
  return (
    <div className="stack-sm">
      {status.available ? (
        <Badge tone="success" icon="shield-check">
          {t("adminArea.catalogSources.signedBy", { publisher: status.publisher })}
        </Badge>
      ) : (
        <Badge tone="warning">{t("adminArea.catalogSources.notShown")}</Badge>
      )}
      {status.available ? (
        <span className="meta">
          {t("adminArea.catalogSources.copy", {
            apps: String(status.apps),
            serial: String(status.serial ?? 0),
            when: status.verified_at == null ? "–" : dateTime(status.verified_at),
            via: t(status.received_via === "import" ? "adminArea.catalogSources.viaImport" : "adminArea.catalogSources.viaFetch"),
          })}
        </span>
      ) : (
        <span className="meta">{t(problemKey(status.problem))}</span>
      )}
      {status.fetch_problem == null ? null : (
        <span className="meta" role="status">
          {t("adminArea.catalogSources.lastProblem", { when: status.problem_at == null ? "–" : dateTime(status.problem_at) })} {t(problemKey(status.fetch_problem))}
        </span>
      )}
      {status.requested_at == null ? null : <span className="meta">{t("adminArea.catalogSources.requested")}</span>}
    </div>
  );
}

function StateActions({ status }: { readonly status: CatalogSourceStatus }): ReactNode {
  const { t } = useI18n();
  const toast = useToast();
  const fileInput = useRef<HTMLInputElement>(null);
  const refresh = useWrite("refreshCatalogSource", { onSuccess: () => { toast.show(t("adminArea.catalogSources.refreshRequested"), "info"); } });
  const upload = useWrite("importCatalogFile", { onSuccess: () => { toast.show(t("adminArea.catalogSources.imported"), "success"); } });
  return (
    <div className="stack-sm">
      <span className="btn-row">
        {status.url == null ? null : (
          <Button small variant="ghost" icon="refresh-cw" busy={refresh.isPending} aria-label={t("adminArea.catalogSources.refreshFor", { name: status.key })} onClick={() => { refresh.mutate([status.key]); }}>
            {t("adminArea.catalogSources.refresh")}
          </Button>
        )}
        <Button small variant="ghost" icon="upload" busy={upload.isPending} aria-label={t("adminArea.catalogSources.importFor", { name: status.key })} onClick={() => fileInput.current?.click()}>
          {t("adminArea.catalogSources.import")}
        </Button>
      </span>
      <input
        ref={fileInput}
        type="file"
        className={classes.srOnly}
        tabIndex={-1}
        aria-hidden="true"
        accept=".zip,application/zip"
        onChange={(event) => {
          const file = event.target.files?.[0];
          if (file !== undefined) upload.mutate([status.key, file, file.name]);
          event.target.value = "";
        }}
      />
      {refresh.isError ? <ErrorState error={refresh.error} triggered /> : null}
      {upload.isError ? <ErrorState error={upload.error} triggered /> : null}
    </div>
  );
}

function SourceStates(): ReactNode {
  const { t } = useI18n();
  const states = useRead("appCatalogSources", []);
  const columns: Column<CatalogSourceStatus>[] = [
    { id: "name", header: t("adminArea.catalogSources.name"), rowHeader: true, sortValue: (s) => s.key, cell: (s) => <code>{s.key}</code> },
    { id: "trust", header: t("adminArea.catalogSources.trust"), cell: (s) => <StateCell status={s} /> },
    { id: "keys", header: t("adminArea.catalogSources.keyIds"), cell: (s) => <code>{s.key_ids.join(", ")}</code> },
    { id: "actions", header: t("adminArea.common.actions"), hideable: false, cell: (s) => <StateActions status={s} /> },
  ];
  return (
    <section className="stack" aria-labelledby="catalog-sources-state">
      <h2 id="catalog-sources-state">{t("adminArea.catalogSources.stateTitle")}</h2>
      <p className="meta">{t("adminArea.catalogSources.stateIntro")}</p>
      <DataTable
        caption={t("adminArea.catalogSources.stateCaption")}
        columns={columns}
        rows={states.data}
        getRowId={(s) => s.key}
        loading={states.isPending}
        error={states.error ?? undefined}
        onRetry={() => void states.refetch()}
        defaultSort={{ column: "name", direction: "asc" }}
        emptyText={t("adminArea.catalogSources.stateEmpty")}
      />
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
    { id: "url", header: t("adminArea.catalogSources.url"), cell: (r) => (r.doc === undefined ? "–" : urlOf(r.doc) === "" ? t("adminArea.catalogSources.importOnly") : <code>{urlOf(r.doc)}</code>) },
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
            <p>{t("adminArea.catalogSources.helpSignature")}</p>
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
        {docs.length === 0 ? null : <SourceStates />}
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
