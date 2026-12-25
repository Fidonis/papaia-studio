/**
 * Administration panels: connectors with tool pinning and drift, data views,
 * presets/policy with four-eyes, the LLM catalog and quotas.
 */
import { classes } from "@papaia/kit";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { type SubmitEvent, type ReactNode, useState } from "react";

import { useApi } from "../../api/context";
import { useFourEyesOn } from "../../api/fourEyes";
import { asDataClass, type Connector, type Quota } from "../../api/types";
import { Button } from "../../components/Button";
import { Drawer } from "../../components/Dialog";
import { Alert, Badge, EmptyState, ErrorState, Loading } from "../../components/Feedback";
import { SelectField, TextField } from "../../components/Form";
import { DataClassBadge } from "../../components/Governance";
import { LoadMore } from "../../components/LoadMore";
import { useToast } from "../../components/Toasts";
import { useI18n } from "../../i18n";
import { usePagedQuery } from "../../lib/pagedQuery";
import { PresetDiffView } from "./policies/PresetEditor";
import { parseDataOwner, parseOrigin } from "./catalog/sourceLabels";
import { PendingCreationBadge } from "./shared/pending";
import { TableWrap } from "../../components/TableWrap";

function shortHash(hash: string | null): string {
  return hash === null ? "–" : hash.slice(0, 12);
}

function ConnectorTools({ connector }: { readonly connector: Connector }): ReactNode {
  const { t, date, label } = useI18n();
  const api = useApi();
  const client = useQueryClient();
  const toast = useToast();
  const tools = useQuery({ queryKey: ["connectorTools", connector.name], queryFn: () => api.connectorTools(connector.name) });
  const pin = useMutation({
    mutationFn: (tool: string) => api.pinTool(connector.name, tool),
    onSuccess: async () => {
      toast.show(t("admin.connectors.pinned"), "success");
      await client.invalidateQueries({ queryKey: ["connectorTools", connector.name] });
      await client.invalidateQueries({ queryKey: ["connectors"] });
    },
  });
  if (tools.isPending) return <Loading />;
  if (tools.isError) return <ErrorState error={tools.error} onRetry={() => void tools.refetch()} />;
  return (
    <>
      {connector.auth_mode === "legacy_passthrough" ? (
        <Alert tone="danger">
          <p>{t("admin.connectors.legacyWarning")}</p>
        </Alert>
      ) : null}
      <TableWrap label={t("admin.connectors.toolsOf", { name: connector.name })}>
        <table className="table">
          <caption>{t("admin.connectors.toolsOf", { name: connector.name })}</caption>
          <thead>
            <tr>
              <th scope="col">{t("admin.connectors.tool")}</th>
              <th scope="col">{t("inventory.class")}</th>
              <th scope="col">{t("admin.connectors.access")}</th>
              <th scope="col">{t("admin.connectors.pinnedHash")}</th>
              <th scope="col">{t("admin.connectors.currentHash")}</th>
              <th scope="col">{t("admin.connectors.drift")}</th>
            </tr>
          </thead>
          <tbody>
            {tools.data.map((tool) => (
              <tr key={tool.name}>
                <th scope="row">
                  <code>{tool.name}</code>
                </th>
                <td>
                  <DataClassBadge value={asDataClass(tool.data_class)} />
                </td>
                <td>{label("access", tool.access)}</td>
                <td>
                  <code>{shortHash(tool.schema_hash)}</code>
                  <div className="meta">{date(tool.pinned_at)}</div>
                </td>
                <td>
                  <code>{shortHash(tool.observed_schema_hash)}</code>
                </td>
                <td>
                  {tool.drift ? (
                    <span className="btn-row">
                      <Badge tone="danger">{t("admin.connectors.driftYes")}</Badge>
                      <Button
                        small
                        busy={pin.isPending && pin.variables === tool.name}
                        onClick={() => {
                          if (window.confirm(t("admin.connectors.pinConfirm"))) pin.mutate(tool.name);
                        }}
                      >
                        {t("admin.connectors.pin")}
                      </Button>
                    </span>
                  ) : (
                    <Badge tone="success">{t("admin.connectors.driftNo")}</Badge>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </TableWrap>
      {pin.isError ? <ErrorState error={pin.error} triggered /> : null}
    </>
  );
}

type Translate = ReturnType<typeof useI18n>["t"];

/** "Registered by hand" or the platform entry a connector was connected from (ADR-0070). */
export function originText(t: Translate, origin: string | null | undefined): string {
  const parsed = parseOrigin(origin);
  if (parsed === null) return t("admin.connectors.originManual");
  return parsed.version === null
    ? t("admin.connectors.originPlatform", { addon: parsed.addon, id: parsed.id })
    : t("admin.connectors.originPlatformVersion", { addon: parsed.addon, id: parsed.id, version: parsed.version });
}

function DataOwnerCell({ owner }: { readonly owner: string | null | undefined }): ReactNode {
  const { t } = useI18n();
  const parsed = parseDataOwner(owner);
  if (parsed === null) return <Badge tone="warning">{t("admin.connectors.dataOwnerMissing")}</Badge>;
  return parsed.kind === "group"
    ? t("admin.connectors.dataOwnerGroup", { name: parsed.name })
    : t("admin.connectors.dataOwnerPerson", { name: parsed.name });
}

export function ConnectorsPanel(): ReactNode {
  const { t, label } = useI18n();
  const api = useApi();
  const [selected, setSelected] = useState("");
  const list = useQuery({ queryKey: ["connectors"], queryFn: () => api.connectors() });
  if (list.isPending) return <Loading />;
  if (list.isError) return <ErrorState error={list.error} onRetry={() => void list.refetch()} />;
  if (list.data.length === 0) return <EmptyState>{t("admin.connectors.empty")}</EmptyState>;
  const connector = list.data.find((c) => c.id === selected);
  return (
    <div className="stack">
      <p>{t("admin.connectors.intro")}</p>
      <TableWrap label={t("admin.tabs.connectors")}>
        <table className="table">
          <caption className={classes.srOnly}>{t("admin.tabs.connectors")}</caption>
          <thead>
            <tr>
              <th scope="col">{t("admin.connectors.name")}</th>
              <th scope="col">{t("admin.connectors.authMode")}</th>
              <th scope="col">{t("admin.llm.location")}</th>
              <th scope="col">{t("admin.connectors.origin")}</th>
              <th scope="col">{t("admin.connectors.dataOwner")}</th>
              <th scope="col">{t("admin.llm.enabled")}</th>
              <th scope="col">{t("myApps.actions")}</th>
            </tr>
          </thead>
          <tbody>
            {list.data.map((c) => (
              <tr key={c.id}>
                <th scope="row">{c.name}<PendingCreationBadge entry={c} /></th>
                <td>
                  {c.auth_mode === "legacy_passthrough" ? (
                    <Badge tone="danger">{label("authMode", c.auth_mode)}</Badge>
                  ) : (
                    label("authMode", c.auth_mode)
                  )}
                </td>
                <td>{label("llmLocation", c.location)}</td>
                <td>{originText(t, c.origin)}</td>
                <td>
                  <DataOwnerCell owner={c.data_owner} />
                </td>
                <td>{c.enabled ? t("common.yes") : t("common.no")}</td>
                <td>
                  <Button
                    small
                    aria-pressed={selected === c.id}
                    onClick={() => {
                      setSelected(selected === c.id ? "" : c.id);
                    }}
                  >
                    {t("admin.connectors.showTools")}
                  </Button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </TableWrap>
      {connector === undefined ? null : <ConnectorTools connector={connector} />}
    </div>
  );
}

export function ViewsPanel(): ReactNode {
  const { t } = useI18n();
  const api = useApi();
  const list = useQuery({ queryKey: ["views"], queryFn: () => api.views() });
  if (list.isPending) return <Loading />;
  if (list.isError) return <ErrorState error={list.error} onRetry={() => void list.refetch()} />;
  if (list.data.length === 0) return <EmptyState>{t("admin.views.empty")}</EmptyState>;
  return (
    <TableWrap label={t("admin.views.intro")}>
      <table className="table">
        <caption>{t("admin.views.intro")}</caption>
        <thead>
          <tr>
            <th scope="col">{t("admin.views.name")}</th>
            <th scope="col">{t("inventory.class")}</th>
            <th scope="col">{t("admin.views.k")}</th>
            <th scope="col">{t("admin.views.params")}</th>
            <th scope="col">{t("dataSheet.purpose")}</th>
          </tr>
        </thead>
        <tbody>
          {list.data.map((v) => (
            <tr key={v.id}>
              <th scope="row">{v.name}<PendingCreationBadge entry={v} /></th>
              <td>
                <DataClassBadge value={asDataClass(v.data_class)} />
              </td>
              <td>{v.k_min === null ? "–" : `k ≥ ${String(v.k_min)}`}</td>
              <td>{Object.keys(v.params).length === 0 ? "–" : Object.keys(v.params).join(", ")}</td>
              <td>{v.purpose === "" ? "–" : v.purpose}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </TableWrap>
  );
}

/** Policy status on the server -> four-eyes state shown in the console. */
const POLICY_STATE: Readonly<Record<string, string>> = { proposed: "pending", active: "applied", rejected: "rejected" };

/** A proposal against the active preset (C6), weakening changes marked. */
function ProposalDiff({ policyId }: { readonly policyId: string }): ReactNode {
  const api = useApi();
  const diff = useQuery({ queryKey: ["policyDiff", policyId], queryFn: () => api.policyDiff(policyId) });
  if (diff.isPending) return <Loading />;
  if (diff.isError) return <ErrorState error={diff.error} onRetry={() => void diff.refetch()} />;
  return <PresetDiffView diff={diff.data} />;
}

export function PolicyPanel(): ReactNode {
  const { t, dateTime, label } = useI18n();
  const api = useApi();
  const client = useQueryClient();
  const toast = useToast();
  const fourEyes = useFourEyesOn();
  const presets = useQuery({ queryKey: ["presets"], queryFn: () => api.presets() });
  // The history is newest first and paged: the list grows with every
  // proposal, and its first page used to show only the oldest versions.
  const policies = usePagedQuery(["policies", "history"], (pageToken) => api.policies(pageToken, undefined, "desc"));
  // Open proposals are asked for by state (oldest first, the order they wait
  // in), so a new proposal is never hidden behind decided versions.
  const proposals = usePagedQuery(["policies", "proposed"], (pageToken) => api.policies(pageToken, "proposed"));
  const [preset, setPreset] = useState("");
  const [errors, setErrors] = useState<{ preset?: string }>({});
  const [showing, setShowing] = useState<{ readonly id: string; readonly name: string; readonly version: number } | null>(null);
  const refresh = async (): Promise<void> => {
    await Promise.all([
      client.invalidateQueries({ queryKey: ["policies"] }),
      client.invalidateQueries({ queryKey: ["presets"] }),
    ]);
  };
  const propose = useMutation({
    mutationFn: () => api.selectPreset(preset),
    onSuccess: async () => {
      toast.show(t("admin.policy.proposed"), "success");
      await refresh();
    },
  });
  const approve = useMutation({ mutationFn: (id: string) => api.approvePolicy(id), onSuccess: refresh });
  const reject = useMutation({
    mutationFn: ({ id, reason }: { readonly id: string; readonly reason: string }) => api.rejectPolicy(id, reason),
    onSuccess: refresh,
  });

  if (presets.isPending || policies.isPending) return <Loading />;
  if (presets.isError) return <ErrorState error={presets.error} onRetry={() => void presets.refetch()} />;
  if (policies.isError) return <ErrorState error={policies.error} onRetry={() => void policies.refetch()} />;
  if (proposals.isPending) return <Loading />;
  if (proposals.isError) return <ErrorState error={proposals.error} onRetry={() => void proposals.refetch()} />;

  const submit = (event: SubmitEvent): void => {
    event.preventDefault();
    const next: { preset?: string } = {};
    if (preset === "") next.preset = t("admin.policy.presetRequired");
    setErrors(next);
    if (Object.keys(next).length === 0) propose.mutate();
  };

  const pending = proposals.items.filter((c) => c.status === "proposed");
  const history = policies.items.filter((c) => c.status !== "proposed");

  return (
    <div className="stack">
      <p>{t("admin.policy.active", { preset: presets.data.active_name, version: presets.data.active_version ?? "–" })}</p>
      <Alert tone="info">
        <p>{t("admin.policy.fourEyes")}</p>
      </Alert>
      <form className="card" onSubmit={submit} noValidate>
        <h3>{t("admin.policy.proposeTitle")}</h3>
        <SelectField
          label={t("admin.policy.preset")}
          emptyLabel={t("inventory.form.choose")}
          options={presets.data.builtin.map((p) => ({ value: p, label: p }))}
          value={preset}
          onChange={setPreset}
          required
          error={errors.preset}
        />
        {propose.isError ? <ErrorState error={propose.error} triggered /> : null}
        <Button type="submit" variant="primary" busy={propose.isPending}>
          {t("admin.policy.propose")}
        </Button>
      </form>
      <section aria-labelledby="policy-pending">
        <h3 id="policy-pending">{t("admin.policy.pending")}</h3>
        {pending.length === 0 ? <EmptyState>{t("admin.policy.nonePending")}</EmptyState> : null}
        {pending.map((c) => (
          <article key={c.id} className="card">
            <h4>
              {c.name} <span className="meta">v{c.version}</span>
            </h4>
            <p className="meta">{dateTime(c.created_at)}</p>
            {c.is_own !== false && fourEyes ? <p className="meta">{t("fourEyes.ownHint")}</p> : null}
            <div className="btn-row">
              <Button
                variant="primary"
                disabled={c.is_own !== false && fourEyes}
                busy={approve.isPending && approve.variables === c.id}
                onClick={() => {
                  approve.mutate(c.id);
                }}
              >
                {t("fourEyes.approve")}
              </Button>
              <Button
                icon="git-compare"
                onClick={() => {
                  setShowing(c);
                }}
              >
                {t("adminArea.policies.editor.showChanges")}
              </Button>
              <Button
                busy={reject.isPending && reject.variables.id === c.id}
                onClick={() => {
                  const reason = window.prompt(t("admin.policy.note"))?.trim() ?? "";
                  if (reason.length >= 3) reject.mutate({ id: c.id, reason });
                }}
              >
                {t("fourEyes.reject")}
              </Button>
            </div>
          </article>
        ))}
        <LoadMore query={proposals} label={t("admin.policy.pending")} />
        {approve.isError ? <ErrorState error={approve.error} triggered /> : null}
        {reject.isError ? <ErrorState error={reject.error} triggered /> : null}
      </section>
      <Drawer
        open={showing !== null}
        title={showing === null ? "" : t("adminArea.policies.editor.changesOf", { name: showing.name, version: showing.version })}
        onClose={() => {
          setShowing(null);
        }}
        size="lg"
      >
        {showing === null ? null : <ProposalDiff policyId={showing.id} />}
      </Drawer>
      {history.length === 0 && !policies.hasNextPage ? null : (
        <section aria-labelledby="policy-history">
          <h3 id="policy-history">{t("admin.policy.history")}</h3>
          <ul>
            {history.map((c) => (
              <li key={c.id}>
                {c.name} v{c.version} – {label("fourEyes.states", POLICY_STATE[c.status] ?? c.status)} ({dateTime(c.decided_at ?? c.created_at)})
              </li>
            ))}
          </ul>
          <LoadMore query={policies} label={t("admin.policy.history")} />
        </section>
      )}
    </div>
  );
}

export function LlmPanel(): ReactNode {
  const { t, label } = useI18n();
  const api = useApi();
  const list = useQuery({ queryKey: ["llm-models"], queryFn: () => api.llmModels() });
  if (list.isPending) return <Loading />;
  if (list.isError) return <ErrorState error={list.error} onRetry={() => void list.refetch()} />;
  if (list.data.length === 0) return <EmptyState>{t("admin.llm.empty")}</EmptyState>;
  return (
    <TableWrap label={t("admin.llm.intro")}>
      <table className="table">
        <caption>{t("admin.llm.intro")}</caption>
        <thead>
          <tr>
            <th scope="col">{t("admin.llm.alias")}</th>
            <th scope="col">{t("admin.llm.backend")}</th>
            <th scope="col">{t("admin.llm.location")}</th>
            <th scope="col">{t("admin.llm.maxClass")}</th>
            <th scope="col">{t("admin.llm.enabled")}</th>
          </tr>
        </thead>
        <tbody>
          {list.data.map((m) => (
            <tr key={m.alias}>
              <th scope="row">
                <code>{m.alias}</code>
              </th>
              <td>
                {m.backends.length}
                {m.backends.some((b) => b["images"] === true) ? <p className="muted">{t("admin.llm.images")}</p> : null}
              </td>
              <td>
                <Badge tone={m.location === "third_country" ? "warning" : "neutral"}>{label("llmLocation", m.location)}</Badge>
              </td>
              <td>
                <DataClassBadge value={asDataClass(m.max_class)} />
                {m.platform_bound === "bounded" && m.platform_max_class ? (
                  <p className="muted">
                    {t("admin.llm.bounded")} <DataClassBadge value={asDataClass(m.platform_max_class)} />
                  </p>
                ) : null}
                {m.platform_bound === "closed" ? <p className="muted">{t("admin.llm.closed")}</p> : null}
              </td>
              <td>{m.enabled ? t("common.yes") : t("common.no")}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </TableWrap>
  );
}

function QuotaRow({ quota }: { readonly quota: Quota }): ReactNode {
  const { t, number, label } = useI18n();
  const api = useApi();
  const client = useQueryClient();
  const [limit, setLimit] = useState(quota.limit === null ? "" : String(quota.limit));
  const [error, setError] = useState<string | undefined>();
  const save = useMutation({
    mutationFn: (value: number | null) => api.updateQuota(quota.id, value),
    onSuccess: async () => {
      await client.invalidateQueries({ queryKey: ["quotas"] });
    },
  });
  const percent = quota.limit === null ? 0 : quota.limit === 0 ? 100 : Math.min(100, Math.round((quota.used / quota.limit) * 100));
  return (
    <tr>
      <th scope="row">
        {label("admin.quotas.scopes", quota.scope)}: {quota.target}
      </th>
      <td>{label("admin.quotas.kinds", quota.kind)}</td>
      <td>
        {quota.limit === null
          ? `${number(quota.used)} / ${t("qualification.unlimited")}`
          : t("admin.quotas.usage", { used: number(quota.used), limit: number(quota.limit), percent })}
        <div className="meta">{label("admin.quotas.periods", quota.period)}</div>
      </td>
      <td>
        <form
          className="btn-row"
          onSubmit={(e) => {
            e.preventDefault();
            // An empty field means "no limit" (the server stores null).
            const value = limit.trim() === "" ? null : Number(limit);
            if (value !== null && (!Number.isInteger(value) || value < 0)) {
              setError(t("admin.quotas.invalid"));
              return;
            }
            setError(undefined);
            save.mutate(value);
          }}
        >
          <TextField
            type="number"
            min={0}
            label={t("admin.quotas.limitFor", { target: quota.target })}
            value={limit}
            onChange={setLimit}
            error={error}
          />
          <Button type="submit" small busy={save.isPending}>
            {t("common.save")}
          </Button>
        </form>
        {save.isError ? <ErrorState error={save.error} triggered /> : null}
      </td>
    </tr>
  );
}

export function QuotasPanel(): ReactNode {
  const { t } = useI18n();
  const api = useApi();
  const list = useQuery({ queryKey: ["quotas"], queryFn: () => api.quotas() });
  if (list.isPending) return <Loading />;
  if (list.isError) return <ErrorState error={list.error} onRetry={() => void list.refetch()} />;
  if (list.data.length === 0) return <EmptyState>{t("admin.quotas.empty")}</EmptyState>;
  return (
    <TableWrap label={t("admin.quotas.intro")}>
      <table className="table">
        <caption>{t("admin.quotas.intro")}</caption>
        <thead>
          <tr>
            <th scope="col">{t("admin.quotas.target")}</th>
            <th scope="col">{t("admin.quotas.kind")}</th>
            <th scope="col">{t("admin.quotas.used")}</th>
            <th scope="col">{t("admin.quotas.limit")}</th>
          </tr>
        </thead>
        <tbody>
          {list.data.map((q) => (
            <QuotaRow key={q.id} quota={q} />
          ))}
        </tbody>
      </table>
    </TableWrap>
  );
}
