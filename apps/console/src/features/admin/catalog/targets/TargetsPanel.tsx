/**
 * Administration > Data catalog > Outgoing targets (ADR-0092, ADR-0095).
 *
 * Processes of papaia Flow that apps may start or signal, with their state,
 * and the open requests of authors to enable one. A request opens a form with
 * name and workflow filled in. The proposal goes the way of every outgoing
 * target (configuration as code): it takes effect once a second administrator
 * approved it. It names neither address nor connector, so the gateway uses the
 * platform's Flow. Mail and webhook targets are listed, not edited.
 */
import { type ReactNode, useState } from "react";
import { Link, useSearchParams } from "react-router";

import type { FlowEnableRequest } from "../../../../api/gateway";
import { useRead, useWrite } from "../../../../api/queries";
import { asDataClass, type ConfigChange, type ConfigDocument, DATA_CLASSES, type DataClass } from "../../../../api/types";
import { Button } from "../../../../components/Button";
import { type Column, DataTable } from "../../../../components/DataTable";
import { ConfirmDialog } from "../../../../components/Dialog";
import { Alert, Badge } from "../../../../components/Feedback";
import { SelectField, TextArea, TextField } from "../../../../components/Form";
import { useToast } from "../../../../components/Toasts";
import { describeError } from "../../../../api/errors";
import { useI18n } from "../../../../i18n";
import { targetName } from "../../../builder/processes/api";
import { useCan } from "../../permissions";
import { ConfigApplyDialog } from "../../shared/ConfigApply";
import { ClassPill } from "../../shared/ui";
import { COLLECTION, proposes } from "./proposes";

const NAME = /^[a-z0-9][a-z0-9._-]{0,127}$/u;
const WORKFLOW = /^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$/u;

const text = (doc: ConfigDocument, key: string): string => {
  const value: unknown = doc.spec[key];
  return typeof value === "string" ? value : "";
};

/** `a, b,, c` -> `[a, b, c]` */
export function groupList(value: string): string[] {
  return [...new Set(value.split(/[,;\n]/u).map((g) => g.trim()).filter((g) => g !== ""))];
}

/** The proposal for a start target on the platform's Flow: never an address or a connector. */
export function startTargetSpec(name: string, workflow: string, maxClass: DataClass, groups: string): Readonly<Record<string, unknown>> | null {
  if (!NAME.test(name) || !WORKFLOW.test(workflow)) return null;
  return { channel: "flow", target: name, workflow, mode: "start", max_class: maxClass, audience_groups: groupList(groups) };
}

function ProposeDialog({ request, onClose }: { readonly request: FlowEnableRequest | undefined; readonly onClose: () => void }): ReactNode {
  const { t } = useI18n();
  const [name, setName] = useState(request === undefined ? "" : targetName(request.workflow));
  const [workflow, setWorkflow] = useState(request?.workflow ?? "");
  const [maxClass, setMaxClass] = useState<DataClass>("internal");
  const [groups, setGroups] = useState("");
  const spec = startTargetSpec(name.trim(), workflow.trim(), maxClass, groups);
  return (
    <ConfigApplyDialog
      open
      title={request === undefined ? t("adminArea.targets.formTitle") : t("adminArea.targets.formTitleFor", { title: request.title })}
      description={t("adminArea.targets.formIntro")}
      collection={COLLECTION}
      name={spec === null ? null : name.trim()}
      spec={spec}
      onClose={onClose}
    >
      <TextField
        label={t("adminArea.targets.name")}
        hint={t("adminArea.targets.nameHint")}
        value={name}
        onChange={setName}
        required
        maxLength={128}
        {...(name !== "" && !NAME.test(name.trim()) ? { error: t("adminArea.common.nameInvalid") } : {})}
      />
      <TextField
        label={t("adminArea.targets.workflow")}
        hint={t("adminArea.targets.workflowHint")}
        value={workflow}
        onChange={setWorkflow}
        required
        maxLength={128}
        {...(workflow !== "" && !WORKFLOW.test(workflow.trim()) ? { error: t("adminArea.common.nameInvalid") } : {})}
      />
      <p className="meta">{t("adminArea.targets.modeFixed")}</p>
      <SelectField
        label={t("adminArea.targets.maxClass")}
        hint={t("adminArea.targets.maxClassHint")}
        value={maxClass}
        options={DATA_CLASSES.map((c) => ({ value: c, label: t(`dataClass.${c}`) }))}
        onChange={(v) => {
          setMaxClass(asDataClass(v));
        }}
      />
      <TextField label={t("adminArea.targets.groups")} hint={t("adminArea.targets.groupsHint")} value={groups} onChange={setGroups} maxLength={2000} />
    </ConfigApplyDialog>
  );
}

function Requests({ changes, onPropose }: { readonly changes: readonly ConfigChange[]; readonly onPropose: (request: FlowEnableRequest) => void }): ReactNode {
  const tr = useI18n();
  const { t, dateTime } = tr;
  const can = useCan();
  const toast = useToast();
  const requests = useRead("flowEnableRequests", [], { retry: false });
  const [declining, setDeclining] = useState<FlowEnableRequest | null>(null);
  const [reason, setReason] = useState("");
  const [missing, setMissing] = useState(false);
  // Only who can enable a process decides about the request; others see it.
  const decides = can("platformWrite");
  const decline = useWrite("declineFlowEnabling", {
    onSuccess: () => {
      toast.show(t("adminArea.targets.declined"), "success");
      setDeclining(null);
    },
  });
  const actions: Column<FlowEnableRequest> = {
    id: "actions",
    header: t("adminArea.common.actions"),
    hideable: false,
    cell: (r) => (
      <span className="btn-row">
        {changes.some((c) => proposes(c, r.workflow)) ? null : (
          <Button small variant="primary" aria-label={t("adminArea.targets.proposeFor", { title: r.title })} onClick={() => { onPropose(r); }}>
            {t("adminArea.targets.propose")}
          </Button>
        )}
        <Button small variant="ghost" aria-label={t("adminArea.targets.declineFor", { title: r.title })} onClick={() => { decline.reset(); setReason(""); setMissing(false); setDeclining(r); }}>
          {t("adminArea.targets.decline")}
        </Button>
      </span>
    ),
  };
  const columns: Column<FlowEnableRequest>[] = [
    { id: "title", header: t("adminArea.targets.process"), rowHeader: true, sortValue: (r) => r.title, cell: (r) => <>{r.title} <code className="meta">{r.workflow}</code></> },
    { id: "by", header: t("adminArea.targets.requestedBy"), cell: (r) => r.requested_by ?? t("adminArea.targets.someone") },
    { id: "at", header: t("adminArea.targets.requestedAt"), sortValue: (r) => r.created_at, cell: (r) => dateTime(r.created_at) },
    {
      id: "state",
      header: t("adminArea.targets.state"),
      cell: (r) => (changes.some((c) => proposes(c, r.workflow)) ? <Badge tone="warning">{t("adminArea.targets.waiting")}</Badge> : <Badge tone="info">{t("adminArea.targets.open")}</Badge>),
    },
    ...(decides ? [actions] : []),
  ];
  return (
    <div className="stack">
      <h2>{t("adminArea.targets.requestsTitle")}</h2>
      {requests.isError ? (
        <Alert tone="info">
          <p>{t("adminArea.targets.requestsUnavailable")}</p>
        </Alert>
      ) : (
        <DataTable caption={t("adminArea.targets.requestsTitle")} columns={columns} rows={requests.data?.items} getRowId={(r) => r.id} loading={requests.isPending} emptyText={t("adminArea.targets.noRequests")} />
      )}
      {declining === null ? null : (
        <ConfirmDialog
          open
          title={t("adminArea.targets.declineTitle", { title: declining.title })}
          description={t("adminArea.targets.declineText")}
          confirmLabel={t("adminArea.targets.decline")}
          busy={decline.isPending}
          {...(decline.isError ? { error: describeError(tr, decline.error).text } : {})}
          onCancel={() => { setDeclining(null); }}
          onConfirm={() => {
            setMissing(true);
            if (reason.trim() !== "") decline.mutate([declining.id, reason.trim()]);
          }}
        >
          <TextArea
            label={t("adminArea.targets.declineReason")}
            hint={t("adminArea.targets.declineReasonHint")}
            value={reason}
            onChange={setReason}
            required
            rows={2}
            maxLength={500}
            {...(missing && reason.trim() === "" ? { error: t("adminArea.targets.declineReasonMissing") } : {})}
          />
        </ConfirmDialog>
      )}
    </div>
  );
}

/** A target in force, or one that only waits for approval. */
interface Row {
  readonly name: string;
  readonly doc: ConfigDocument | undefined;
  readonly waiting: boolean;
}

function Targets({ changes, onPropose }: { readonly changes: readonly ConfigChange[]; readonly onPropose: () => void }): ReactNode {
  const { t, label } = useI18n();
  const documents = useRead("configDocuments", [COLLECTION]);
  const flow = useRead("flowProcesses", [], { retry: false });
  const state = flow.data?.state;
  const pending = new Set(changes.map((c) => c.name));
  const docs = documents.data ?? [];
  const known = new Set(docs.map((d) => d.name));
  const flowRows: Row[] = [
    ...docs.filter((d) => text(d, "channel") === "flow").map((doc): Row => ({ name: doc.name, doc, waiting: pending.has(doc.name) })),
    ...changes.filter((c) => !known.has(c.name) && c.diff.includes("flow")).map((c): Row => ({ name: c.name, doc: undefined, waiting: true })),
  ];
  const groups = (doc: ConfigDocument): string => {
    const value: unknown = doc.spec["audience_groups"];
    return Array.isArray(value) && value.length > 0 ? value.map(String).join(", ") : "–";
  };
  const flowColumns: Column<Row>[] = [
    { id: "name", header: t("adminArea.targets.name"), rowHeader: true, sortValue: (r) => r.name, cell: (r) => <code>{r.name}</code> },
    { id: "workflow", header: t("adminArea.targets.workflow"), cell: (r) => (r.doc === undefined ? "–" : <code>{text(r.doc, "workflow")}</code>) },
    { id: "mode", header: t("adminArea.targets.mode"), cell: (r) => (r.doc === undefined ? "–" : label("adminArea.targets.modes", text(r.doc, "mode"))) },
    { id: "class", header: t("adminArea.targets.maxClass"), cell: (r) => (r.doc === undefined ? "–" : <ClassPill value={text(r.doc, "max_class")} />) },
    { id: "groups", header: t("adminArea.targets.groups"), cell: (r) => (r.doc === undefined ? "–" : groups(r.doc)) },
    { id: "address", header: t("adminArea.targets.address"), defaultHidden: true, cell: (r) => (r.doc === undefined ? "–" : t(text(r.doc, "url") === "" ? "adminArea.targets.platformFlow" : "adminArea.targets.ownAddress")) },
    {
      id: "state",
      header: t("adminArea.targets.state"),
      cell: (r) => (
        <>
          {r.doc === undefined ? null : <Badge tone="success">{t("adminArea.targets.inForce")}</Badge>} {r.waiting ? <Badge tone="warning">{t("adminArea.targets.waiting")}</Badge> : null}
        </>
      ),
    },
  ];
  const others = docs.filter((d) => text(d, "channel") !== "flow");
  const otherColumns: Column<ConfigDocument>[] = [
    { id: "name", header: t("adminArea.targets.name"), rowHeader: true, sortValue: (d) => d.name, cell: (d) => <code>{d.name}</code> },
    { id: "kind", header: t("adminArea.catalog.kind"), cell: (d) => label("adminArea.targets.channels", text(d, "channel")) },
    { id: "class", header: t("adminArea.targets.maxClass"), cell: (d) => <ClassPill value={text(d, "max_class")} /> },
    { id: "groups", header: t("adminArea.targets.groups"), cell: groups },
  ];
  return (
    <>
      <div className="stack">
        <h2>{t("adminArea.targets.flowTitle")}</h2>
        {state === "absent" || state === "stopped" || state === "unavailable" ? (
          <Alert tone="info">
            <p>{t(`adminArea.targets.flowStates.${state}`)}</p>
          </Alert>
        ) : null}
        <DataTable
          caption={t("adminArea.targets.flowTitle")}
          columns={flowColumns}
          rows={documents.data === undefined ? undefined : flowRows}
          getRowId={(r) => r.name}
          loading={documents.isPending}
          error={documents.error ?? undefined}
          onRetry={() => void documents.refetch()}
          emptyText={t("adminArea.targets.noTargets")}
        />
        <div className="btn-row">
          <Button icon="plus" onClick={onPropose}>
            {t("adminArea.targets.proposeNew")}
          </Button>
          <Link to="/admin/policies?tab=changes">{t("adminArea.targets.toChanges")}</Link>
        </div>
      </div>
      {others.length === 0 ? null : (
        <div className="stack">
          <h2>{t("adminArea.targets.othersTitle")}</h2>
          <p className="meta">{t("adminArea.targets.othersIntro")}</p>
          <DataTable caption={t("adminArea.targets.othersTitle")} columns={otherColumns} rows={others} getRowId={(d) => d.name} />
        </div>
      )}
    </>
  );
}

export function TargetsPanel(): ReactNode {
  const { t } = useI18n();
  const can = useCan();
  const decides = can("platformWrite");
  const [params, setParams] = useSearchParams();
  const asked = params.get("request");
  const requests = useRead("flowEnableRequests", [], { retry: false, enabled: can("catalogWrite") });
  const pending = useRead("configChanges", [true, undefined, "desc"], { enabled: decides });
  const changes = (pending.data?.items ?? []).filter((c) => c.collection === COLLECTION && c.status === "pending");
  const [blank, setBlank] = useState(false);
  const request = asked === null ? undefined : requests.data?.items.find((r) => r.id === asked);
  const open = (id: string | undefined): void => {
    setParams(id === undefined ? { tab: "targets" } : { tab: "targets", request: id }, { replace: true });
  };
  return (
    <div className="stack">
      <p className="meta">{t("adminArea.targets.intro")}</p>
      {/* The task was answered in the meantime: say so instead of opening nothing. */}
      {asked !== null && requests.isSuccess && request === undefined ? (
        <Alert tone="info" live="polite">
          <p>{t("adminArea.targets.requestGone")}</p>
        </Alert>
      ) : null}
      {can("catalogWrite") ? <Requests changes={changes} onPropose={(r) => { open(r.id); }} /> : null}
      {decides ? (
        <Targets changes={changes} onPropose={() => { setBlank(true); }} />
      ) : (
        <Alert tone="info">
          <p>{t("adminArea.targets.onlyPlatform")}</p>
        </Alert>
      )}
      {decides && request !== undefined ? <ProposeDialog key={request.id} request={request} onClose={() => { open(undefined); }} /> : null}
      {decides && blank ? <ProposeDialog key="blank" request={undefined} onClose={() => { setBlank(false); }} /> : null}
    </div>
  );
}
