/**
 * Tab "Chat-Programme" / "External programs" of the settings (ADR-0099): which programs outside papaia
 * Studio may build apps, each with a switch and a ceiling.
 *
 * Switching off, lowering and renaming apply at once; adding, switching on and
 * raising wait for a second platform administrator. The server decides which of
 * the two it is, so the page says what the answer says. The switch for all
 * programs together stays in the preset (`builder_clients_enabled`).
 */
import { type ReactNode, useState } from "react";
import { Link } from "react-router";

import { useRead, useWrite } from "../../../api/queries";
import { Button } from "../../../components/Button";
import { type Column, DataTable } from "../../../components/DataTable";
import { ConfirmDialog, Dialog } from "../../../components/Dialog";
import { Alert, Badge, errorMessage, ErrorState } from "../../../components/Feedback";
import { SelectField, TextField } from "../../../components/Form";
import { useToast } from "../../../components/Toasts";
import { useI18n } from "../../../i18n";
import { outcomeKey } from "../shared/ConfigApply";
import { ClassPill } from "../shared/ui";
import { type Ceiling, CEILINGS, type ChatClient, chatClients, COLLECTION, idProblem } from "./clients";

/** Sends one registration and says whether it applies now or waits. */
function useApplyClient(onDone: () => void) {
  const { t } = useI18n();
  const toast = useToast();
  return useWrite("applyConfig", {
    onSuccess: (result) => {
      toast.show(t(outcomeKey(result)), result.status === "pending_confirmation" ? "info" : "success");
      onDone();
    },
  });
}

function ClientDialog({ client, known, onClose }: { readonly client: ChatClient | undefined; readonly known: readonly string[]; readonly onClose: () => void }): ReactNode {
  const { t } = useI18n();
  const [id, setId] = useState(client?.id ?? "");
  const [name, setName] = useState(client?.spec?.name ?? "");
  const [ceiling, setCeiling] = useState<Ceiling>(client?.spec?.class_ceiling ?? "internal");
  const [tried, setTried] = useState(false);
  const apply = useApplyClient(onClose);
  const problem = client === undefined ? idProblem(id.trim(), known) : undefined;
  const nameMissing = name.trim() === "";
  const submit = (): void => {
    setTried(true);
    if (problem !== undefined || nameMissing) return;
    apply.mutate([COLLECTION, id.trim(), { spec: { name: name.trim(), class_ceiling: ceiling, enabled: client?.spec?.enabled ?? true } }, false]);
  };
  return (
    <Dialog
      open
      title={client === undefined ? t("adminArea.clients.addTitle") : t("adminArea.clients.editTitle", { name: client.spec?.name ?? client.id })}
      description={t(client === undefined ? "adminArea.clients.addIntro" : "adminArea.clients.editIntro")}
      onClose={onClose}
      dismissible={!apply.isPending}
      footer={
        <Button variant="primary" busy={apply.isPending} onClick={submit}>
          {t(client === undefined ? "adminArea.clients.add" : "adminArea.clients.save")}
        </Button>
      }
    >
      <form
        className="stack"
        noValidate
        onSubmit={(e) => {
          e.preventDefault();
          submit();
        }}
      >
        {client?.waiting === true ? (
          <Alert tone="info">
            <p>{t("adminArea.clients.replacesWaiting")}</p>
          </Alert>
        ) : null}
        <TextField
          label={t("adminArea.clients.id")}
          hint={t("adminArea.clients.idHint")}
          value={id}
          onChange={setId}
          required
          readOnly={client !== undefined}
          maxLength={128}
          {...(problem !== undefined && (tried || id !== "") ? { error: t(`adminArea.clients.idProblems.${problem}`) } : {})}
        />
        <TextField
          label={t("adminArea.clients.name")}
          hint={t("adminArea.clients.nameHint")}
          value={name}
          onChange={setName}
          required
          maxLength={120}
          {...(tried && nameMissing ? { error: t("adminArea.clients.nameMissing") } : {})}
        />
        <SelectField
          label={t("adminArea.clients.ceiling")}
          hint={t("adminArea.clients.ceilingHint")}
          value={ceiling}
          options={CEILINGS.map((c) => ({ value: c, label: t(`dataClass.${c}`) }))}
          onChange={(v) => { setCeiling(v === "public" ? "public" : "internal"); }}
        />
      </form>
      {apply.isError ? <ErrorState error={apply.error} triggered /> : null}
    </Dialog>
  );
}

export function ChatClientsPanel(): ReactNode {
  const tr = useI18n();
  const { t } = tr;
  const documents = useRead("configDocuments", [COLLECTION]);
  const changes = useRead("configChanges", [true, undefined, "desc"]);
  const presets = useRead("presets", []);
  const [editing, setEditing] = useState<ChatClient | "new" | null>(null);
  const [stopping, setStopping] = useState<ChatClient | null>(null);
  const start = useApplyClient(() => undefined);
  const stop = useApplyClient(() => { setStopping(null); });
  const rows = documents.data === undefined ? undefined : chatClients(documents.data, changes.data?.items ?? [], t("adminArea.clients.builtinName"));
  const nameOf = (c: ChatClient): string => c.spec?.name ?? c.id;

  const columns: Column<ChatClient>[] = [
    {
      id: "name",
      header: t("adminArea.clients.program"),
      rowHeader: true,
      cell: (c) => (
        <>
          {nameOf(c)} {c.spec === undefined ? null : <code className="meta">{c.id}</code>} {c.builtin ? <Badge tone="neutral">{t("adminArea.clients.builtin")}</Badge> : null}
        </>
      ),
    },
    { id: "ceiling", header: t("adminArea.clients.ceiling"), cell: (c) => <ClassPill value={c.spec?.class_ceiling} /> },
    {
      id: "state",
      header: t("adminArea.clients.state"),
      cell: (c) => (
        <>
          {c.spec === undefined ? null : c.spec.enabled ? <Badge tone="success" icon="circle-check">{t("adminArea.clients.on")}</Badge> : <Badge tone="neutral" icon="ban">{t("adminArea.clients.off")}</Badge>}{" "}
          {c.waiting ? <Badge tone="warning" icon="clock">{t("adminArea.clients.waiting")}</Badge> : null}
        </>
      ),
    },
    {
      id: "actions",
      header: t("adminArea.common.actions"),
      hideable: false,
      cell: (c) => {
        const spec = c.spec;
        if (spec === undefined) return <Link to="/admin/policies?tab=changes">{t("adminArea.clients.toChanges")}</Link>;
        return (
          <span className="btn-row">
            {spec.enabled ? (
              <Button small aria-label={t("adminArea.clients.switchOffFor", { name: spec.name })} onClick={() => { stop.reset(); setStopping(c); }}>
                {t("adminArea.clients.switchOff")}
              </Button>
            ) : (
              <Button small disabled={c.waiting} busy={start.isPending} aria-label={t("adminArea.clients.switchOnFor", { name: spec.name })} onClick={() => { start.mutate([COLLECTION, c.id, { spec: { ...spec, enabled: true } }, false]); }}>
                {t("adminArea.clients.switchOn")}
              </Button>
            )}
            <Button small variant="ghost" aria-label={t("adminArea.clients.editFor", { name: spec.name })} onClick={() => { setEditing(c); }}>
              {t("adminArea.common.edit")}
            </Button>
          </span>
        );
      },
    },
  ];

  return (
    <div className="stack">
      <h2>{t("adminArea.clients.title")}</h2>
      <p className="meta">{t("adminArea.clients.intro")}</p>
      {presets.data?.active["builder_clients_enabled"] === false ? (
        <Alert tone="warning">
          <p>{t("adminArea.clients.allOff")}</p>
        </Alert>
      ) : null}
      {changes.isError ? <ErrorState error={changes.error} onRetry={() => void changes.refetch()} /> : null}
      <DataTable
        caption={t("adminArea.clients.title")}
        columns={columns}
        rows={rows}
        getRowId={(c) => c.id}
        loading={documents.isPending}
        error={documents.error ?? undefined}
        onRetry={() => void documents.refetch()}
      />
      {start.isError ? <ErrorState error={start.error} triggered /> : null}
      <div className="btn-row">
        <Button icon="plus" disabled={rows === undefined} onClick={() => { setEditing("new"); }}>
          {t("adminArea.clients.addTitle")}
        </Button>
        <Link to="/admin/policies?tab=changes">{t("adminArea.clients.toChanges")}</Link>
      </div>
      <p className="meta">{t("adminArea.clients.fourEyes")}</p>
      {editing === null ? null : <ClientDialog client={editing === "new" ? undefined : editing} known={(rows ?? []).map((c) => c.id)} onClose={() => { setEditing(null); }} />}
      {stopping?.spec === undefined ? null : (
        <ConfirmDialog
          open
          title={t("adminArea.clients.switchOffTitle", { name: stopping.spec.name })}
          description={t(stopping.waiting ? "adminArea.clients.switchOffTextWaiting" : "adminArea.clients.switchOffText")}
          confirmLabel={t("adminArea.clients.switchOff")}
          busy={stop.isPending}
          {...(stop.isError ? { error: errorMessage(tr, stop.error) } : {})}
          onCancel={() => { setStopping(null); }}
          onConfirm={() => {
            if (stopping.spec !== undefined) stop.mutate([COLLECTION, stopping.id, { spec: { ...stopping.spec, enabled: false } }, false]);
          }}
        />
      )}
    </div>
  );
}
