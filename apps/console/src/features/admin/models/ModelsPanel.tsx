/**
 * Tab "Modelle" / "Language models" of the data catalog (ADR-0106): add, edit
 * and switch off a model, and test one that is in force.
 *
 * Adding and changing send the same document as `papaia-studio admin apply`
 * and wait for a second person; the server decides that, and the page says
 * what the answer says. The key of a model never passes through here: the form
 * holds only the name of the place where the gateway finds it, and drops
 * anything that is no such name before it is kept or shown.
 */
import { type ReactNode, useState } from "react";
import { Link } from "react-router";

import type { ModelTestResult } from "../../../api/gateway";
import type { ApiError } from "../../../api/http";
import { useRead, useWrite } from "../../../api/queries";
import { asDataClass, DATA_CLASSES, type LlmModel } from "../../../api/types";
import { Button } from "../../../components/Button";
import { type Column, DataTable } from "../../../components/DataTable";
import { ConfirmDialog, Dialog } from "../../../components/Dialog";
import { Alert, Badge, errorMessage, ErrorState } from "../../../components/Feedback";
import { Checkbox, SelectField, TextField } from "../../../components/Form";
import { DataClassBadge } from "../../../components/Governance";
import { useToast } from "../../../components/Toasts";
import { useI18n } from "../../../i18n";
import { useCan } from "../permissions";
import { outcomeKey } from "../shared/ConfigApply";
import { PendingCreationBadge } from "../shared/pending";
import { aliasProblem, type BackendForm, backendForms, backendProblems, COLLECTION, inPlatform, type KeyKind, keyName, LOCATIONS, modelSpec, newModel } from "./models";

/** Sends one model document and says whether it applies now or waits. */
function useApplyModel(onDone: () => void) {
  const { t } = useI18n();
  const toast = useToast();
  return useWrite("applyConfig", {
    onSuccess: (result) => {
      toast.show(t(outcomeKey(result)), result.status === "pending_confirmation" ? "info" : "success");
      onDone();
    },
  });
}

/** Where the key is. What is typed or pasted and is no name is dropped at once. */
function KeyFields({ form, onChange, tried }: { readonly form: BackendForm; readonly onChange: (change: Partial<BackendForm>) => void; readonly tried: boolean }): ReactNode {
  const { t } = useI18n();
  const [dropped, setDropped] = useState(false);
  const kind = form.keyKind;
  const missing = tried && backendProblems(form).keyName !== undefined;
  const error = dropped ? t("adminArea.models.keyDropped") : missing ? t("adminArea.models.keyMissing") : undefined;
  return (
    <>
      <SelectField
        label={t("adminArea.models.keyKind")}
        hint={t("adminArea.models.keyKindHint")}
        value={kind}
        options={(["env", "file", "none"] as const).map((k) => ({ value: k, label: t(`adminArea.models.keyKinds.${k}`) }))}
        onChange={(v) => {
          setDropped(false);
          onChange({ keyKind: v as KeyKind, keyName: "" });
        }}
      />
      {kind === "none" ? null : (
        <TextField
          label={t(kind === "env" ? "adminArea.models.keyEnv" : "adminArea.models.keyFile")}
          hint={t(kind === "env" ? "adminArea.models.keyEnvHint" : "adminArea.models.keyFileHint")}
          value={form.keyName}
          required
          onChange={(raw) => {
            const name = keyName(kind, raw);
            setDropped(name === null);
            if (name !== null) onChange({ keyName: name });
          }}
          {...(error === undefined ? {} : { error })}
        />
      )}
    </>
  );
}

function BackendFields({ form, onChange, tried }: { readonly form: BackendForm; readonly onChange: (change: Partial<BackendForm>) => void; readonly tried: boolean }): ReactNode {
  const { t } = useI18n();
  const problems = backendProblems(form);
  // An address with a password in it is named at once, everything else after the first try.
  const url = problems.baseUrl === "parts" || tried ? problems.baseUrl : undefined;
  const model = problems.model === "key" || tried ? problems.model : undefined;
  return (
    <>
      <TextField type="url" label={t("adminArea.models.address")} hint={t("adminArea.models.addressHint")} value={form.baseUrl} required maxLength={2048} onChange={(baseUrl) => { onChange({ baseUrl }); }} {...(url === undefined ? {} : { error: t(`adminArea.models.addressProblems.${url}`) })} />
      <TextField label={t("adminArea.models.modelName")} hint={t("adminArea.models.modelHint")} value={form.model} required maxLength={256} onChange={(value) => { onChange({ model: value }); }} {...(model === undefined ? {} : { error: t(`adminArea.models.modelProblems.${model}`) })} />
      <KeyFields form={form} onChange={onChange} tried={tried} />
      <SelectField label={t("admin.llm.location")} hint={t("adminArea.models.locationHint")} value={form.location} options={LOCATIONS.map((l) => ({ value: l, label: t(`llmLocation.${l}`) }))} onChange={(v) => { onChange({ location: LOCATIONS.find((l) => l === v) ?? form.location }); }} />
      <SelectField
        label={t("admin.llm.maxClass")}
        hint={t("adminArea.models.classHint")}
        value={form.maxClass}
        options={DATA_CLASSES.map((c) => ({ value: c, label: t(`dataClass.${c}`) }))}
        onChange={(v) => { onChange({ maxClass: asDataClass(v) }); }}
        {...(problems.maxClass === undefined ? {} : { error: t("adminArea.models.classLocation") })}
      />
      <Checkbox label={t("adminArea.models.images")} description={t("adminArea.models.imagesHint")} checked={form.images} onChange={(images) => { onChange({ images }); }} />
    </>
  );
}

function ModelDialog({ model, models, waiting, onClose }: { readonly model: LlmModel | undefined; readonly models: readonly LlmModel[]; readonly waiting: boolean; readonly onClose: () => void }): ReactNode {
  const { t } = useI18n();
  const [start] = useState(() => (model === undefined ? newModel(models) : { alias: model.alias, backends: backendForms(model) }));
  const [alias, setAlias] = useState(start.alias);
  const [backends, setBackends] = useState<readonly BackendForm[]>(start.backends);
  const [tried, setTried] = useState(false);
  const apply = useApplyModel(onClose);
  const problem = model === undefined ? aliasProblem(alias.trim(), models.map((m) => m.alias)) : undefined;
  const submit = (): void => {
    setTried(true);
    if (problem !== undefined || backends.some((b) => Object.keys(backendProblems(b)).length > 0)) return;
    apply.mutate([COLLECTION, alias.trim(), { spec: modelSpec(backends, model) }, false]);
  };
  const change = (index: number) => (part: Partial<BackendForm>): void => {
    setBackends((all) => all.map((b, i) => (i === index ? { ...b, ...part } : b)));
  };
  return (
    <Dialog
      open
      size="lg"
      title={model === undefined ? t("adminArea.models.addTitle") : t("adminArea.models.editTitle", { name: model.alias })}
      description={t(model === undefined ? "adminArea.models.addIntro" : "adminArea.models.editIntro")}
      onClose={onClose}
      dismissible={!apply.isPending}
      footer={
        <Button variant="primary" busy={apply.isPending} onClick={submit}>
          {t("adminArea.models.add")}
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
        {waiting ? (
          <Alert tone="info">
            <p>{t("adminArea.models.replacesWaiting")}</p>
          </Alert>
        ) : null}
        <TextField
          label={t("adminArea.models.alias")}
          hint={t("adminArea.models.aliasHint")}
          value={alias}
          onChange={setAlias}
          required
          readOnly={model !== undefined}
          maxLength={64}
          {...(problem !== undefined && (tried || alias !== "") ? { error: t(`adminArea.models.aliasProblems.${problem}`) } : {})}
        />
        {backends.map((b, i) =>
          backends.length === 1 ? (
            <BackendFields key={b.id} form={b} onChange={change(i)} tried={tried} />
          ) : (
            <fieldset key={b.id} className="stack">
              <legend>{t("adminArea.models.addressNumber", { number: i + 1, name: b.id })}</legend>
              <BackendFields form={b} onChange={change(i)} tried={tried} />
            </fieldset>
          ),
        )}
      </form>
      {apply.isError ? <ErrorState error={apply.error} triggered /> : null}
    </Dialog>
  );
}

const TEST_REFUSALS = { model_not_in_force: "adminArea.models.testNotInForce", model_stopped: "adminArea.models.testStopped" } as const;

function TestError({ error }: { readonly error: ApiError }): ReactNode {
  const { t } = useI18n();
  const code = error.problem.code;
  const key = code === "model_not_in_force" || code === "model_stopped" ? TEST_REFUSALS[code] : error.status === 429 ? "adminArea.models.testTooMany" : undefined;
  if (key === undefined) return <ErrorState error={error} triggered />;
  return (
    <Alert tone="warning" live="polite">
      <p>{t(key)}</p>
    </Alert>
  );
}

function TestOutcome({ result }: { readonly result: ModelTestResult }): ReactNode {
  const { t, number } = useI18n();
  const works = result.outcome === "works";
  return (
    <Alert tone={works ? "success" : "warning"} live="polite">
      <p>{t(`adminArea.models.outcomes.${result.outcome}`)}</p>
      {works && result.step === "picture" ? <p>{t("adminArea.models.worksPicture")}</p> : null}
      {result.step === null ? null : <p className="meta">{t("adminArea.models.testSeconds", { seconds: number(result.seconds) })}</p>}
    </Alert>
  );
}

function BackendTest({ alias, backend, several }: { readonly alias: string; readonly backend: BackendForm; readonly several: boolean }): ReactNode {
  const { t } = useI18n();
  const test = useWrite("testModel");
  return (
    <section className="stack-sm">
      <p>
        {several ? <strong>{backend.id}: </strong> : null}
        <code>{backend.baseUrl}</code> · <code>{backend.model}</code>
      </p>
      <div className="btn-row">
        <Button variant="primary" busy={test.isPending} onClick={() => { test.mutate([alias, backend.id]); }}>
          {t("adminArea.models.testStart")}
        </Button>
      </div>
      {test.isPending ? <p className="meta" role="status">{t("adminArea.models.testRunning")}</p> : null}
      {test.isSuccess ? <TestOutcome result={test.data} /> : null}
      {test.isError ? <TestError error={test.error} /> : null}
    </section>
  );
}

function TestDialog({ model, onClose }: { readonly model: LlmModel; readonly onClose: () => void }): ReactNode {
  const { t } = useI18n();
  const backends = backendForms(model);
  return (
    <Dialog open title={t("adminArea.models.testTitle", { name: model.alias })} description={t("adminArea.models.testIntro")} onClose={onClose}>
      <div className="stack">
        {backends.map((b) => (
          <BackendTest key={b.id} alias={model.alias} backend={b} several={backends.length > 1} />
        ))}
      </div>
    </Dialog>
  );
}

/** What the operator of the platform has to do first; shown until a model reads images. */
function PlatformSteps(): ReactNode {
  const { t } = useI18n();
  return (
    <Alert tone="info" title={t("adminArea.models.platformTitle")}>
      <p>{t("adminArea.models.platformIntro")}</p>
      <ol>
        <li>{t("adminArea.models.platformSteps.first")}</li>
        <li>{t("adminArea.models.platformSteps.second")}</li>
        <li>{t("adminArea.models.platformSteps.third")}</li>
      </ol>
    </Alert>
  );
}

function BackendLines({ backends }: { readonly backends: readonly BackendForm[] }): ReactNode {
  const { t } = useI18n();
  return backends.map((b) => (
    <div key={b.id}>
      <code>{b.baseUrl}</code>
      <p className="meta">
        {t("adminArea.models.modelName")}: <code>{b.model}</code> · {t("adminArea.models.key")}: {b.keyKind === "none" ? t("adminArea.models.noKey") : <code>{b.keyName}</code>}
      </p>
      {b.images ? <p className="meta">{t("admin.llm.images")}</p> : null}
    </div>
  ));
}

export function ModelsPanel(): ReactNode {
  const tr = useI18n();
  const { t, label } = tr;
  const canWrite = useCan()("platformWrite");
  const models = useRead("llmModels", []);
  const changes = useRead("configChanges", [true, undefined, "desc"], { enabled: canWrite });
  const [editing, setEditing] = useState<LlmModel | "new" | null>(null);
  const [testing, setTesting] = useState<LlmModel | null>(null);
  const [stopping, setStopping] = useState<LlmModel | null>(null);
  const start = useApplyModel(() => undefined);
  const stop = useApplyModel(() => { setStopping(null); });
  const waiting = new Set((changes.data?.items ?? []).filter((c) => c.collection === COLLECTION && c.status === "pending").map((c) => c.name));
  const rows = models.data;
  /** The entry as it stands, with the switch changed: nothing else, so it applies at once. */
  const switched = (m: LlmModel, enabled: boolean): Record<string, unknown> => ({ backends: m.backends, required_groups: m.required_groups, enabled });

  const edit = (m: LlmModel): ReactNode => (
    <Button small variant="ghost" aria-label={t("adminArea.models.editFor", { name: m.alias })} onClick={() => { setEditing(m); }}>
      {t("adminArea.common.edit")}
    </Button>
  );

  const columns: Column<LlmModel>[] = [
    { id: "alias", header: t("admin.llm.alias"), rowHeader: true, cell: (m) => <code>{m.alias}</code> },
    { id: "backend", header: t("admin.llm.backend"), cell: (m) => <BackendLines backends={backendForms(m)} /> },
    { id: "location", header: t("admin.llm.location"), cell: (m) => <Badge tone={m.location === "third_country" ? "warning" : "neutral"}>{label("llmLocation", m.location)}</Badge> },
    {
      id: "class",
      header: t("admin.llm.maxClass"),
      cell: (m) => (
        <>
          <DataClassBadge value={asDataClass(m.max_class)} />
          {m.platform_bound === "bounded" && m.platform_max_class ? (
            <p className="muted">
              {t("admin.llm.bounded")} <DataClassBadge value={asDataClass(m.platform_max_class)} />
            </p>
          ) : null}
          {m.platform_bound === "closed" ? <p className="muted">{t("admin.llm.closed")}</p> : null}
        </>
      ),
    },
    {
      id: "state",
      header: t("adminArea.models.state"),
      cell: (m) =>
        m.state === "pending_creation" ? (
          <PendingCreationBadge entry={m} />
        ) : (
          <>
            {m.enabled ? <Badge tone="success" icon="circle-check">{t("adminArea.models.on")}</Badge> : <Badge tone="neutral" icon="ban">{t("adminArea.models.off")}</Badge>}{" "}
            {waiting.has(m.alias) ? <Badge tone="warning" icon="clock">{t("adminArea.models.waiting")}</Badge> : null}
          </>
        ),
    },
    ...(canWrite
      ? [
          {
            id: "actions",
            header: t("adminArea.common.actions"),
            hideable: false,
            cell: (m: LlmModel) =>
              m.state === "pending_creation" ? (
                <span className="btn-row">
                  {edit(m)}
                </span>
              ) : (
                <span className="btn-row">
                  {m.enabled ? (
                    <>
                      <Button small aria-label={t("adminArea.models.testFor", { name: m.alias })} onClick={() => { setTesting(m); }}>
                        {t("adminArea.models.test")}
                      </Button>
                      <Button small aria-label={t("adminArea.models.switchOffFor", { name: m.alias })} onClick={() => { stop.reset(); setStopping(m); }}>
                        {t("adminArea.models.switchOff")}
                      </Button>
                    </>
                  ) : (
                    <Button small busy={start.isPending} aria-label={t("adminArea.models.switchOnFor", { name: m.alias })} onClick={() => { start.mutate([COLLECTION, m.alias, { spec: switched(m, true) }, false]); }}>
                      {t("adminArea.models.switchOn")}
                    </Button>
                  )}
                  {edit(m)}
                </span>
              ),
          },
        ]
      : []),
  ];

  return (
    <div className="stack">
      {canWrite && rows !== undefined && inPlatform(rows) && !rows.some((m) => m.backends.some((b) => b["images"] === true)) ? <PlatformSteps /> : null}
      {changes.isError ? <ErrorState error={changes.error} onRetry={() => void changes.refetch()} /> : null}
      <DataTable caption={t("admin.llm.intro")} columns={columns} rows={rows} getRowId={(m) => m.alias} loading={models.isPending} error={models.error ?? undefined} onRetry={() => void models.refetch()} emptyText={t("admin.llm.empty")} />
      {start.isError ? <ErrorState error={start.error} triggered /> : null}
      {canWrite ? (
        <>
          <div className="btn-row">
            <Button icon="plus" disabled={rows === undefined} onClick={() => { setEditing("new"); }}>
              {t("adminArea.models.addTitle")}
            </Button>
            <Link to="/admin/policies?tab=changes">{t("adminArea.models.toChanges")}</Link>
          </div>
          <p className="meta">{t("adminArea.models.fourEyes")}</p>
        </>
      ) : null}
      {editing === null ? null : (
        <ModelDialog model={editing === "new" ? undefined : editing} models={rows ?? []} waiting={editing !== "new" && waiting.has(editing.alias)} onClose={() => { setEditing(null); }} />
      )}
      {testing === null ? null : <TestDialog model={testing} onClose={() => { setTesting(null); }} />}
      {stopping === null ? null : (
        <ConfirmDialog
          open
          title={t("adminArea.models.switchOffTitle", { name: stopping.alias })}
          description={waiting.has(stopping.alias) ? `${t("adminArea.models.switchOffText")} ${t("adminArea.models.switchOffWaiting")}` : t("adminArea.models.switchOffText")}
          confirmLabel={t("adminArea.models.switchOff")}
          busy={stop.isPending}
          {...(stop.isError ? { error: errorMessage(tr, stop.error) } : {})}
          onCancel={() => { setStopping(null); }}
          onConfirm={() => { stop.mutate([COLLECTION, stopping.alias, { spec: switched(stopping, false) }, false]); }}
        />
      )}
    </div>
  );
}
