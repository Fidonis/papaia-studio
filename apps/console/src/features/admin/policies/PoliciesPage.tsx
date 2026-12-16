/**
 * Policies and presets: which rules apply to which data class, which preset
 * is active, which changes wait for a second administrator, and the whole
 * configuration as code.
 *
 * - Presets: the existing preset panel (choose, propose, approve or reject
 *   with four eyes; the server refuses approving one's own proposal).
 * - Pending changes: every power-granting configuration change (role
 *   mappings, clearances, egress targets, builder clients) with its diff;
 *   approve or reject with a reason.
 * - Configuration as code: all collections of the control plane exported as
 *   one YAML stream in the `papaia-studio/v1` format, so the tenant's state can
 *   be reviewed, versioned and reapplied with the CLI.
 */
import { type ReactNode, useState } from "react";
import { useSearchParams } from "react-router";

import { useApi } from "../../../api/context";
import { describeError } from "../../../api/errors";
import { useFourEyesOn } from "../../../api/fourEyes";
import { useRead, useWrite } from "../../../api/queries";
import type { ConfigChange, ConfigDocument } from "../../../api/types";
import { Button } from "../../../components/Button";
import { Card } from "../../../components/Card";
import { CodeBlock } from "../../../components/CodeBlock";
import { type Column, DataTable } from "../../../components/DataTable";
import { ConfirmDialog, Drawer } from "../../../components/Dialog";
import { Alert, Badge, ErrorState } from "../../../components/Feedback";
import { TextArea } from "../../../components/Form";
import { PageHeader } from "../../../components/PageHeader";
import { Tabs } from "../../../components/Tabs";
import { useToast } from "../../../components/Toasts";
import { useI18n } from "../../../i18n";
import { usePageTokens } from "../../../lib/pageTokens";
import { PolicyPanel } from "../AdminPanels";
import { useCan } from "../permissions";
import { saveFile, stamp } from "../shared/download";
import { RequireCapability } from "../shared/ui";
import { toYamlStream } from "../shared/yaml";
import { MutableClaimWarning, NewEndpointWarning } from "../shared/pending";
import { PresetEditorLauncher } from "./PresetEditor";

/** Collections exported as code, in apply order (sources before what uses them). */
export const EXPORT_COLLECTIONS = [
  "tenant-settings",
  "data-sources",
  "connectors",
  "views",
  "llm-models",
  "presets",
  "role-mappings",
  "clearances",
  "egress-targets",
  "builder-clients",
  "qualification-courses",
] as const;

/** Kind names of the `papaia-studio/v1` format (CLI `papaia-studio config apply`). */
export const KIND_OF: Readonly<Record<(typeof EXPORT_COLLECTIONS)[number], string>> = {
  "tenant-settings": "TenantSettings",
  "data-sources": "DataSource",
  connectors: "Connector",
  views: "View",
  "llm-models": "LlmModel",
  presets: "Preset",
  "role-mappings": "RoleMapping",
  clearances: "Clearance",
  "egress-targets": "EgressTarget",
  "builder-clients": "BuilderClient",
  "qualification-courses": "QualificationCourse",
};

/** One YAML document per configuration document; secrets are references only on the server side. */
export function asManifest(collection: (typeof EXPORT_COLLECTIONS)[number], doc: ConfigDocument): Record<string, unknown> {
  return {
    apiVersion: "papaia-studio/v1",
    kind: KIND_OF[collection],
    metadata: { name: doc.name, ...(doc.version === null ? {} : { version: doc.version }), contentHash: doc.content_hash },
    spec: doc.spec,
  };
}

function ConfigExport(): ReactNode {
  const { t, tp } = useI18n();
  const api = useApi();
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<{ readonly yaml: string; readonly count: number; readonly failed: readonly string[] } | null>(null);
  const run = async (): Promise<void> => {
    setBusy(true);
    try {
      const docs: Record<string, unknown>[] = [];
      const failed: string[] = [];
      for (const collection of EXPORT_COLLECTIONS) {
        try {
          const list = await api.configDocuments(collection);
          for (const doc of [...list].sort((a, b) => a.name.localeCompare(b.name))) docs.push(asManifest(collection, doc));
        } catch {
          failed.push(collection);
        }
      }
      setResult({ yaml: toYamlStream(docs), count: docs.length, failed });
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="stack">
      <p>{t("adminArea.policies.exportIntro")}</p>
      <div className="btn-row">
        <Button icon="file-code" busy={busy} onClick={() => void run()}>
          {t("adminArea.policies.exportBuild")}
        </Button>
        {result === null ? null : (
          <Button variant="primary" icon="download" onClick={() => { saveFile(`papaia-studio-config-${stamp()}.yaml`, result.yaml, "application/yaml"); }}>
            {t("adminArea.policies.exportDownload")}
          </Button>
        )}
      </div>
      {result === null ? null : (
        <>
          <p className="meta">{tp("adminArea.policies.exportCount", result.count)}</p>
          {result.failed.length === 0 ? null : (
            <Alert tone="warning" title={t("adminArea.policies.exportPartial")}>
              <p><code>{result.failed.join(", ")}</code></p>
            </Alert>
          )}
          <CodeBlock code={result.yaml} title={t("adminArea.policies.exportPreview")} lineNumbers maxHeight="28rem" />
        </>
      )}
    </div>
  );
}

function ChangeDecision({ change, mode, onClose }: { readonly change: ConfigChange; readonly mode: "approve" | "reject"; readonly onClose: () => void }): ReactNode {
  const tr = useI18n();
  const { t } = tr;
  const toast = useToast();
  const [reason, setReason] = useState("");
  const approve = useWrite("approveConfigChange", { onSuccess: () => { toast.show(t("adminArea.policies.changeApproved"), "success"); onClose(); } });
  const reject = useWrite("rejectConfigChange", { onSuccess: () => { toast.show(t("adminArea.policies.changeRejected"), "success"); onClose(); } });
  const write = mode === "approve" ? approve : reject;
  return (
    <ConfirmDialog
      open
      title={t(mode === "approve" ? "adminArea.policies.approveTitle" : "adminArea.policies.rejectTitle", { name: `${change.collection}/${change.name}` })}
      description={t(mode === "approve" ? "adminArea.policies.approveText" : "adminArea.policies.rejectText")}
      confirmLabel={t(mode === "approve" ? "adminArea.policies.approve" : "adminArea.policies.reject")}
      tone={mode === "approve" ? "primary" : "danger"}
      busy={write.isPending}
      {...(write.isError ? { error: describeError(tr, write.error).text } : {})}
      onCancel={onClose}
      onConfirm={() => {
        if (mode === "reject" && reason.trim().length < 3) return;
        const r = reason.trim() === "" ? undefined : reason.trim();
        if (mode === "approve") approve.mutate([change.id, r]);
        else reject.mutate([change.id, r]);
      }}
    >
      <NewEndpointWarning diff={change.diff} />
      {mode === "approve" ? <MutableClaimWarning diff={change.diff} /> : null}
      <CodeBlock code={change.diff} title={t("adminArea.config.diff")} maxHeight="16rem" />
      <TextArea
        label={t("adminArea.common.reason")}
        hint={mode === "reject" ? t("adminArea.common.reasonRequired") : t("adminArea.policies.reasonOptional")}
        value={reason}
        onChange={setReason}
        rows={2}
        maxLength={500}
        required={mode === "reject"}
      />
    </ConfirmDialog>
  );
}

function Changes(): ReactNode {
  const { t, dateTime, label } = useI18n();
  const can = useCan();
  const fourEyes = useFourEyesOn();
  const [pendingOnly, setPendingOnly] = useState(true);
  const tokens = usePageTokens();
  // `pending` is sent either way: the server defaults to pending only, so
  // leaving it out never listed decided changes. Newest first, as the table
  // sorts, so the first page holds the most recent proposals.
  const changes = useRead("configChanges", [pendingOnly, tokens.token, "desc"], { placeholderData: (prev) => prev });
  const [viewing, setViewing] = useState<ConfigChange | null>(null);
  const [deciding, setDeciding] = useState<{ readonly change: ConfigChange; readonly mode: "approve" | "reject" } | null>(null);
  const columns: Column<ConfigChange>[] = [
    { id: "name", header: t("adminArea.common.name"), rowHeader: true, sortValue: (c) => `${c.collection}/${c.name}`, cell: (c) => <button type="button" className="link-button" onClick={() => { setViewing(c); }}><code>{c.collection}/{c.name}</code></button> },
    { id: "proposed", header: t("adminArea.policies.proposedAt"), sortValue: (c) => c.proposed_at, cell: (c) => dateTime(c.proposed_at) },
    { id: "status", header: t("adminArea.policies.status"), cell: (c) => <Badge tone={c.status === "pending" ? "warning" : c.status === "approved" ? "success" : "neutral"}>{label("adminArea.policies.statuses", c.status)}</Badge> },
    { id: "own", header: t("adminArea.policies.proposer"), cell: (c) => (c.is_own ? t("adminArea.policies.you") : t("adminArea.policies.someoneElse")) },
    ...(can("platformWrite")
      ? [{
          id: "actions",
          header: t("adminArea.common.actions"),
          hideable: false,
          cell: (c: ConfigChange) =>
            c.status === "pending" ? (
              <span className="btn-row">
                <Button small variant="primary" disabled={c.is_own && fourEyes} {...(c.is_own && fourEyes ? { title: t("fourEyes.ownHint") } : {})} onClick={() => { setDeciding({ change: c, mode: "approve" }); }}>
                  {t("adminArea.policies.approve")}
                </Button>
                <Button small variant="ghost" onClick={() => { setDeciding({ change: c, mode: "reject" }); }}>
                  {t("adminArea.policies.reject")}
                </Button>
              </span>
            ) : null,
        }]
      : []),
  ];
  return (
    <div className="stack">
      <Alert tone="info"><p>{t("adminArea.policies.changesIntro")}</p></Alert>
      <label className="row">
        <input type="checkbox" checked={pendingOnly} onChange={(e) => { setPendingOnly(e.target.checked); tokens.reset(); }} />
        {t("adminArea.policies.pendingOnly")}
      </label>
      <DataTable
        caption={t("adminArea.policies.changesCaption")}
        columns={columns}
        rows={changes.data?.items}
        getRowId={(c) => c.id}
        loading={changes.isPending}
        error={changes.error ?? undefined}
        onRetry={() => void changes.refetch()}
        defaultSort={{ column: "proposed", direction: "desc" }}
        pagination={{
          page: tokens.page,
          hasPrevious: tokens.hasPrevious,
          hasNext: changes.data?.next_page_token != null,
          onPrevious: tokens.previous,
          onNext: () => {
            const next = changes.data?.next_page_token;
            if (next != null) tokens.next(next);
          },
          busy: changes.isFetching,
        }}
        emptyTitle={t("adminArea.policies.noChangesTitle")}
        emptyText={t("adminArea.policies.noChanges")}
        emptyIllustration="done"
      />
      <Drawer open={viewing !== null} title={viewing === null ? "" : `${viewing.collection}/${viewing.name}`} onClose={() => { setViewing(null); }} size="lg">
        {viewing === null ? null : (
          <>
            <NewEndpointWarning diff={viewing.diff} />
            <MutableClaimWarning diff={viewing.diff} />
            <CodeBlock code={viewing.diff} title={t("adminArea.config.diff")} />
          </>
        )}
      </Drawer>
      {deciding === null ? null : <ChangeDecision key={`${deciding.change.id}-${deciding.mode}`} change={deciding.change} mode={deciding.mode} onClose={() => { setDeciding(null); }} />}
    </div>
  );
}

function ActivePreset(): ReactNode {
  const { t } = useI18n();
  const settings = useRead("tenantSettings", []);
  if (settings.isError) return <ErrorState error={settings.error} />;
  if (settings.data === undefined) return null;
  return (
    <p className="meta">
      {t("adminArea.policies.activePreset", { preset: settings.data.active_preset, version: settings.data.active_preset_version ?? "–" })}
    </p>
  );
}

function Policies(): ReactNode {
  const { t } = useI18n();
  const can = useCan();
  const [params, setParams] = useSearchParams();
  const tabs = [
    { id: "presets", label: t("adminArea.policies.tabs.presets"), icon: "scale" as const, content: <div className="stack"><h2>{t("adminArea.policies.presetsTitle")}</h2><ActivePreset /><PolicyPanel />{can("platformWrite") ? <PresetEditorLauncher /> : null}</div> },
    ...(can("platformWrite") ? [{ id: "changes", label: t("adminArea.policies.tabs.changes"), icon: "git-pull-request" as const, content: <Changes /> }] : []),
    ...(can("platformWrite") ? [{ id: "code", label: t("adminArea.policies.tabs.code"), icon: "file-code" as const, content: <Card title={t("adminArea.policies.exportTitle")} level={2}><ConfigExport /></Card> }] : []),
  ];
  const requested = params.get("tab");
  const selected = tabs.some((x) => x.id === requested) ? (requested ?? "") : "presets";
  return (
    <>
      <PageHeader eyebrow={t("nav.sections.admin")} title={t("adminArea.policies.title")} intro={t("adminArea.policies.intro")} />
      <Tabs label={t("adminArea.policies.title")} items={tabs} selected={selected} onSelect={(id) => { setParams({ tab: id }, { replace: true }); }} />
    </>
  );
}

export function PoliciesPage(): ReactNode {
  const { t } = useI18n();
  return (
    <RequireCapability capability="policiesRead" title={t("adminArea.policies.title")}>
      <Policies />
    </RequireCapability>
  );
}
