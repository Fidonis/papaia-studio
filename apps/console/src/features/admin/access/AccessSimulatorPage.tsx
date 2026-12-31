/**
 * Access simulator: "what would happen if this person (or a member of this
 * group) used this app release?" for every scope the release declares, with
 * the reason chain of spec §5.3 (user rights ∩ app permissions ∩ data-class
 * policy ∩ author ceiling, first deny wins) and the checks of every sink the
 * data could flow to.
 *
 * Two engines, both the enforced ones, never a re-implementation:
 * - person: `POST /admin/access-simulations` evaluates the person's cached,
 *   signature-checked principal with `papaia_studio_core.policy.evaluate` in the
 *   control plane (and records `admin.access_simulated` in the trail, because
 *   it reveals another person's rights);
 * - group: `POST /admin/group-simulations` evaluates a synthetic member of
 *   the given groups and roles with the same engine across every live app
 *   (or the chosen one) and lists per app what the group may do and why
 *   (usability review). Administrators without the person mode keep the
 *   earlier route, `POST /gw/v1/admin/simulate`, which asks the gateway for a
 *   synthetic subject with the given groups and roles, scope by scope, with
 *   the information-flow clearance applied.
 * Neither makes a call to a connector or reads data.
 */
import { type ReactNode, useState } from "react";
import { useSearchParams } from "react-router";

import { useApi } from "../../../api/context";
import { ApiError } from "../../../api/http";
import { useRead, useWrite } from "../../../api/queries";
import type { AccessSimulation, GatewaySimulationResult, GroupSimulation, RbacOverview } from "../../../api/types";
import { Button } from "../../../components/Button";
import { Card } from "../../../components/Card";
import { Combobox } from "../../../components/Combobox";
import { type Column, DataTable } from "../../../components/DataTable";
import { Alert, Badge, EmptyState, ErrorState, LoadingBlock } from "../../../components/Feedback";
import { RadioGroup, SelectField, TextField } from "../../../components/Form";
import { LoadMore } from "../../../components/LoadMore";
import { PageHeader } from "../../../components/PageHeader";
import { Tabs } from "../../../components/Tabs";
import { useI18n } from "../../../i18n";
import { usePagedQuery } from "../../../lib/pagedQuery";
import { useCan } from "../permissions";
import { type CsvColumn, saveFile, saveJson, stamp, toCsv } from "../shared/download";
import { classRank } from "../shared/classes";
import { ClassPill, DecisionBadge, Obligations, QueryView, ReasonChain, RequireCapability, useReasonText } from "../shared/ui";
import { parseList } from "../shared/people";
import { PersonPicker } from "../shared/PersonPicker";
import { reachRows, ReachTable } from "./ReachTable";

type Mode = "person" | "group";
type Decision = AccessSimulation["decisions"][number];
type Sink = AccessSimulation["sinks"][number];

/** Why the gateway gave no answer for a scope (N3). */
export type GroupFailure = "hidden" | "invalid" | "unavailable" | "other";

/** One row of a group simulation (gateway answer for one scope). */
export interface GroupDecision {
  readonly scope: string;
  readonly result: GatewaySimulationResult | null;
  readonly error: boolean;
  readonly failure?: GroupFailure | undefined;
  /** HTTP status of the failed call, for "other". */
  readonly status?: number | undefined;
}

/**
 * The reason a scope could not be simulated, from the gateway's answer. The
 * gateway looks the version up with the administrator's own account: an app
 * that is not shared with them answers 404, and only the person mode (control
 * plane) can check it.
 */
export function groupFailure(error: unknown): { readonly failure: GroupFailure; readonly status?: number } {
  if (!(error instanceof ApiError)) return { failure: "other" };
  if (error.status === 404) return { failure: "hidden" };
  if (error.status === 400) return { failure: "invalid" };
  if (error.status === 0 || error.status === 503) return { failure: "unavailable" };
  return { failure: "other", status: error.status };
}

/**
 * Declared scopes of an app's current release, from the RBAC overview: every
 * scope (models, storage and exports too); an older control plane names only
 * those with a group requirement (keys of `required_groups`).
 */
export function declaredScopes(app: RbacOverview["apps"][number] | undefined): string[] {
  if (app === undefined) return [];
  return [...(app.scopes ?? Object.keys(app.required_groups))].sort();
}

/**
 * Apps a group could open and the scopes whose group requirement it meets,
 * from visibility and connector requirements only. A first answer for
 * "where could members of this group get to"; the simulator gives the full
 * chain per app.
 */
export function groupReach(rbac: RbacOverview, groups: readonly string[]): { readonly app: RbacOverview["apps"][number]; readonly scopes: number; readonly met: number }[] {
  const has = new Set(groups);
  return rbac.apps
    .filter((app) => app.reach === "org" || app.groups.some((g) => has.has(g)) || has.has(app.team))
    .map((app) => {
      const entries = Object.values(app.required_groups);
      return { app, scopes: entries.length, met: entries.filter((req) => req.every((g) => has.has(g))).length };
    });
}

function DecisionMatrix({ result }: { readonly result: AccessSimulation }): ReactNode {
  const { t, label } = useI18n();
  const [open, setOpen] = useState<string | null>(null);
  const columns: Column<Decision>[] = [
    { id: "scope", header: t("adminArea.access.scope"), rowHeader: true, sortValue: (d) => d.scope, cell: (d) => <code>{d.scope}</code> },
    { id: "kind", header: t("adminArea.access.kind"), sortValue: (d) => d.kind, cell: (d) => label("adminArea.scopeKinds", d.kind) },
    { id: "class", header: t("adminArea.access.class"), sortValue: (d) => classRank(d.data_class), cell: (d) => <ClassPill value={d.data_class} /> },
    { id: "decision", header: t("adminArea.access.decision"), sortValue: (d) => (d.allow ? 1 : 0), cell: (d) => <DecisionBadge allow={d.allow} reason={d.reason_code} constrained={d.outcome === "granted_with_constraints"} /> },
    { id: "obligations", header: t("adminArea.access.obligations"), cell: (d) => (d.obligations.length === 0 ? "–" : <Obligations items={d.obligations} />) },
    {
      id: "chain",
      header: t("adminArea.access.chain"),
      hideable: false,
      cell: (d) => (
        <Button small variant="ghost" aria-expanded={open === d.scope} icon={open === d.scope ? "chevron-up" : "chevron-down"} onClick={() => { setOpen(open === d.scope ? null : d.scope); }}>
          {t("adminArea.access.showChain")}
        </Button>
      ),
    },
  ];
  const selected = result.decisions.find((d) => d.scope === open);
  return (
    <div className="stack">
      <DataTable caption={t("adminArea.access.matrixCaption")} showCaption columns={columns} rows={result.decisions} getRowId={(d) => d.scope} defaultSort={{ column: "decision", direction: "asc" }} rowClassName={(d) => (d.allow ? undefined : "is-denied")} emptyText={t("adminArea.access.noScopes")} />
      {selected === undefined ? null : (
        <Card title={t("adminArea.access.chainFor", { scope: selected.scope })} level={3}>
          <ReasonChain trace={selected.trace} label={t("adminArea.access.chainFor", { scope: selected.scope })} />
        </Card>
      )}
    </div>
  );
}

function SinkChecks({ sinks }: { readonly sinks: readonly Sink[] }): ReactNode {
  const { t, label } = useI18n();
  return (
    <DataTable
      caption={t("adminArea.access.sinksCaption")}
      showCaption
      columns={[
        { id: "sink", header: t("adminArea.flows.sink"), rowHeader: true, cell: (s) => label("adminArea.sinks", s.sink) },
        { id: "target", header: t("adminArea.flows.target"), cell: (s) => (s.target === "" ? "–" : <code>{s.target}</code>) },
        { id: "label", header: t("adminArea.access.label"), cell: (s) => <ClassPill value={s.label} /> },
        { id: "decision", header: t("adminArea.access.decision"), cell: (s) => <DecisionBadge allow={s.allowed} reason={s.reason_code} constrained={s.obligations.length > 0} /> },
        { id: "obligations", header: t("adminArea.access.obligations"), cell: (s) => (s.obligations.length === 0 ? "–" : <Obligations items={s.obligations} />) },
      ]}
      rows={sinks}
      getRowId={(s) => `${s.sink}:${s.target}`}
      density="compact"
      emptyText={t("adminArea.access.noSinks")}
    />
  );
}

const DECISION_CSV: CsvColumn<Decision>[] = [
  { header: "scope", value: (d) => d.scope },
  { header: "kind", value: (d) => d.kind },
  { header: "data_class", value: (d) => d.data_class },
  { header: "outcome", value: (d) => d.outcome },
  { header: "reason_code", value: (d) => d.reason_code },
  { header: "obligations", value: (d) => d.obligations.join(" ") },
  { header: "trace", value: (d) => d.trace.map((s) => `${s["rule"] ?? ""}:${s["result"] ?? ""}`).join(" > ") },
];

function PersonResult({ result, appName }: { readonly result: AccessSimulation; readonly appName: string }): ReactNode {
  const { t, label, tp } = useI18n();
  const denied = result.decisions.filter((d) => !d.allow).length;
  return (
    <section className="stack" aria-labelledby="sim-result">
      <div className="row row--between">
        <h2 id="sim-result">{t("adminArea.access.resultTitle", { name: result.display_name ?? result.sub, app: appName })}</h2>
        <div className="btn-row">
          <Button small icon="download" onClick={() => { saveFile(`access-${result.sub}-${result.app_id}-${stamp()}.csv`, toCsv(result.decisions, DECISION_CSV), "text/csv"); }}>
            {t("adminArea.common.exportCsv")}
          </Button>
          <Button small icon="file-code" onClick={() => { saveJson(`access-${result.sub}-${result.app_id}-${stamp()}.json`, { generated_at: new Date().toISOString(), ...result }); }}>
            {t("adminArea.common.exportJson")}
          </Button>
        </div>
      </div>
      {result.visible ? (
        <Alert tone="success" title={t("adminArea.access.visible")}>
          <p>{label("adminArea.visibility", result.visibility_reason)}</p>
        </Alert>
      ) : (
        <Alert tone="warning" title={t("adminArea.access.notVisible")}>
          <p>{label("adminArea.visibility", result.visibility_reason)}</p>
        </Alert>
      )}
      <dl className="dl dl--2">
        <div className="dl__row"><dt>{t("adminArea.access.qualification")}</dt><dd>{result.qualification}</dd></div>
        <div className="dl__row"><dt>{t("adminArea.access.labelCeiling")}</dt><dd><ClassPill value={result.session_label_ceiling} /></dd></div>
        <div className="dl__row"><dt>{t("adminArea.access.roles")}</dt><dd>{result.roles.length === 0 ? "–" : result.roles.map((r) => label("adminArea.roles", r)).join(", ")}</dd></div>
        <div className="dl__row"><dt>{t("adminArea.access.groups")}</dt><dd>{result.groups.length === 0 ? "–" : result.groups.join(", ")}</dd></div>
      </dl>
      <p>{tp("adminArea.access.summary", result.decisions.length, { denied })}</p>
      <DecisionMatrix result={result} />
      <SinkChecks sinks={result.sinks} />
      {result.notes.length === 0 ? null : (
        <ul className="meta">
          {result.notes.map((n) => <li key={n}>{label("adminArea.access.notes", n)}</li>)}
        </ul>
      )}
      <p className="meta">{t("adminArea.access.trailed")}</p>
    </section>
  );
}

function GroupResult({ rows, groups, onPerson }: { readonly rows: readonly GroupDecision[]; readonly groups: readonly string[]; readonly onPerson?: (() => void) | undefined }): ReactNode {
  const { t } = useI18n();
  const reasonText = useReasonText();
  const failureText = (r: GroupDecision): string => (r.failure === undefined ? "–" : t(`adminArea.access.failure.${r.failure}`, { status: r.status ?? "–" }));
  const allHidden = rows.length > 0 && rows.every((r) => r.failure === "hidden");
  const csv: CsvColumn<GroupDecision>[] = [
    { header: "scope", value: (r) => r.scope },
    { header: "allow", value: (r) => (r.result === null ? "error" : r.result.allow) },
    { header: "reason_codes", value: (r) => r.result?.reason_codes.join(" ") ?? r.failure ?? "" },
    { header: "clearance", value: (r) => r.result?.clearance ?? "" },
    { header: "source_class", value: (r) => r.result?.source_class ?? "" },
    { header: "obligations", value: (r) => r.result?.obligations.join(" ") ?? "" },
  ];
  return (
    <section className="stack" aria-labelledby="group-result">
      <div className="row row--between">
        <h2 id="group-result">{t("adminArea.access.groupResultTitle", { groups: groups.join(", ") })}</h2>
        <Button small icon="download" onClick={() => { saveFile(`access-groups-${stamp()}.csv`, toCsv(rows, csv), "text/csv"); }}>
          {t("adminArea.common.exportCsv")}
        </Button>
      </div>
      {allHidden ? (
        <Alert tone="info" actions={onPerson === undefined ? undefined : <Button size="sm" onClick={onPerson}>{t("adminArea.access.checkPerson")}</Button>}>
          <p>{t("adminArea.access.hiddenAll")}</p>
        </Alert>
      ) : null}
      <DataTable
        caption={t("adminArea.access.matrixCaption")}
        columns={[
          { id: "scope", header: t("adminArea.access.scope"), rowHeader: true, cell: (r) => <code>{r.scope}</code> },
          {
            id: "decision",
            header: t("adminArea.access.decision"),
            cell: (r) =>
              r.result === null ? (
                <Badge tone="neutral">{t("adminArea.access.simulationFailed")}</Badge>
              ) : (
                <DecisionBadge allow={r.result.allow} reason={r.result.reason_codes[0] ?? "ok"} constrained={r.result.obligations.length > 0} />
              ),
          },
          // A failed call says why, row by row (N3).
          { id: "codes", header: t("adminArea.access.chain"), cell: (r) => (r.result === null ? failureText(r) : r.result.reason_codes.length <= 1 ? "–" : r.result.reason_codes.map(reasonText).join(" → ")) },
          { id: "source", header: t("adminArea.access.sourceClass"), cell: (r) => <ClassPill value={r.result?.source_class} /> },
          { id: "clearance", header: t("adminArea.access.clearance"), cell: (r) => <ClassPill value={r.result?.clearance} /> },
          { id: "obligations", header: t("adminArea.access.obligations"), cell: (r) => (r.result === null || r.result.obligations.length === 0 ? "–" : <Obligations items={r.result.obligations} />) },
        ]}
        rows={rows}
        getRowId={(r) => r.scope}
        rowClassName={(r) => (r.result?.allow === false ? "is-denied" : undefined)}
        emptyText={t("adminArea.access.noScopes")}
      />
      <p className="meta">{t("adminArea.access.groupNote")}</p>
    </section>
  );
}

type GroupApp = GroupSimulation["apps"][number];

/** Per app: may a member open it, how many scopes are granted, and why each one is denied. */
export function GroupAppsResult({ result }: { readonly result: GroupSimulation }): ReactNode {
  const { t, tp, label } = useI18n();
  const [open, setOpen] = useState<string | null>(null);
  const who = [...result.groups, ...result.roles.map((r) => label("adminArea.roles", r))].join(", ");
  const selected = result.apps.find((a) => a.app_id === open);
  const csv: CsvColumn<GroupApp>[] = [
    { header: "app", value: (a) => a.slug },
    { header: "visible", value: (a) => a.visible },
    { header: "visibility_reason", value: (a) => a.visibility_reason },
    { header: "granted", value: (a) => a.granted },
    { header: "denied", value: (a) => a.denied },
    { header: "denied_scopes", value: (a) => a.decisions.filter((d) => !d.allow).map((d) => `${d.scope}:${d.reason_code}`).join(" ") },
  ];
  return (
    <section className="stack" aria-labelledby="group-apps-result">
      <div className="row row--between">
        <h2 id="group-apps-result">{t("adminArea.access.groupResultTitle", { groups: who })}</h2>
        <Button small icon="download" onClick={() => { saveFile(`access-groups-${stamp()}.csv`, toCsv(result.apps, csv), "text/csv"); }}>
          {t("adminArea.common.exportCsv")}
        </Button>
      </div>
      <p>{tp("adminArea.access.groupAppsSummary", result.apps.filter((a) => a.visible).length, { total: result.apps.length })}</p>
      <DataTable
        caption={t("adminArea.access.groupAppsCaption")}
        showCaption
        columns={[
          { id: "app", header: t("adminArea.access.app"), rowHeader: true, sortValue: (a) => a.name, cell: (a) => a.name },
          { id: "visible", header: t("adminArea.access.opens"), sortValue: (a) => (a.visible ? 1 : 0), cell: (a) => <Badge tone={a.visible ? "success" : "danger"}>{t(a.visible ? "adminArea.access.opensYes" : "adminArea.access.opensNo")}</Badge> },
          { id: "why", header: t("adminArea.access.why"), cell: (a) => label("adminArea.visibility", a.visibility_reason) },
          { id: "scopes", header: t("adminArea.access.grantedScopes"), numeric: true, align: "end", sortValue: (a) => a.granted, cell: (a) => `${String(a.granted)} / ${String(a.granted + a.denied)}` },
          { id: "ceiling", header: t("adminArea.access.labelCeiling"), sortValue: (a) => classRank(a.session_label_ceiling), cell: (a) => <ClassPill value={a.session_label_ceiling} /> },
          {
            id: "detail",
            header: t("adminArea.access.chain"),
            hideable: false,
            cell: (a) => (
              <Button small variant="ghost" aria-expanded={open === a.app_id} icon={open === a.app_id ? "chevron-up" : "chevron-down"} onClick={() => { setOpen(open === a.app_id ? null : a.app_id); }}>
                {t("adminArea.access.showScopes")}
              </Button>
            ),
          },
        ]}
        rows={result.apps}
        getRowId={(a) => a.app_id}
        defaultSort={{ column: "visible", direction: "desc" }}
        rowClassName={(a) => (a.visible ? undefined : "is-denied")}
        emptyText={t("adminArea.access.groupAppsEmpty")}
      />
      {selected === undefined ? null : (
        <Card title={t("adminArea.access.scopesOf", { app: selected.name })} level={3}>
          <ul className="stack-sm">
            {selected.decisions.map((d) => (
              <li key={d.scope}>
                <code>{d.scope}</code> <DecisionBadge allow={d.allow} reason={d.reason_code} constrained={d.outcome === "granted_with_constraints"} />
              </li>
            ))}
          </ul>
        </Card>
      )}
      <ul className="meta">
        {result.notes.map((n) => <li key={n}>{label("adminArea.access.notes", n)}</li>)}
      </ul>
    </section>
  );
}

function Simulator({ rbac }: { readonly rbac: RbacOverview }): ReactNode {
  const { t, tp } = useI18n();
  const api = useApi();
  const can = useCan();
  const [params, setParams] = useSearchParams();
  const modes: Mode[] = [...(can("simulateAccess") ? (["person"] as const) : []), ...(can("simulateAccess") || can("gatewayRead") ? (["group"] as const) : [])];
  const [mode, setMode] = useState<Mode>(modes[0] ?? "person");
  const [sub, setSub] = useState(params.get("sub") ?? "");
  const [groupText, setGroupText] = useState("");
  const [roleText, setRoleText] = useState("");
  const [appId, setAppId] = useState<string | null>(params.get("app"));
  const [releaseId, setReleaseId] = useState("");
  const [groupRows, setGroupRows] = useState<{ readonly rows: GroupDecision[]; readonly groups: string[] } | null>(null);
  const [groupBusy, setGroupBusy] = useState(false);
  const [error, setError] = useState<string | undefined>();
  const app = rbac.apps.find((a) => a.app_id === appId);
  // Newest first, so the default is the latest promoted release, and older
  // releases stay reachable through "Load more".
  const releases = usePagedQuery(["releases", appId ?? "", "history"], (pageToken) => api.releases(appId ?? "", pageToken, "desc"), { enabled: appId !== null });
  const simulate = useWrite("simulateAccess");
  const simulateGroup = useWrite("simulateGroup");
  // The control plane evaluates groups across apps; the gateway route stays for whoever lacks it.
  const groupInControlPlane = can("simulateAccess");
  const promoted = releases.items.filter((r) => r.promoted_at !== null);
  const release = releaseId !== "" ? releaseId : (promoted[0]?.id ?? releases.items[0]?.id ?? "");

  const runGroup = async (): Promise<void> => {
    if (app === undefined) return;
    if (release === "") {
      // Without a version there is nothing to ask the gateway; say why instead of doing nothing.
      setError(t(releases.isError ? "adminArea.access.releasesFailed" : releases.isPending ? "adminArea.access.releasesLoading" : "adminArea.access.noRelease"));
      return;
    }
    const groups = parseList(groupText);
    const roles = parseList(roleText);
    setGroupBusy(true);
    try {
      const rows: GroupDecision[] = [];
      // Sequential on purpose: the gateway rate-limits administrative calls,
      // and a release declares a handful of scopes, not hundreds.
      for (const scope of declaredScopes(app)) {
        try {
          const result = await api.simulateGateway({ app_slug: app.slug, version: release, scope, subject: { groups, roles } });
          rows.push({ scope, result, error: false });
        } catch (failed) {
          rows.push({ scope, result: null, error: true, ...groupFailure(failed) });
        }
      }
      setGroupRows({ rows, groups });
    } finally {
      setGroupBusy(false);
    }
  };

  const run = (): void => {
    if (mode === "group" && groupInControlPlane) {
      const groups = parseList(groupText);
      const roles = parseList(roleText);
      if (groups.length === 0 && roles.length === 0) {
        setError(t("adminArea.access.groupRequired"));
        return;
      }
      setError(undefined);
      simulateGroup.mutate([{ groups, roles, ...(appId === null ? {} : { app_ids: [appId] }) }]);
      return;
    }
    if (appId === null) {
      setError(t("adminArea.access.appRequired"));
      return;
    }
    if (mode === "person" && sub.trim() === "") {
      setError(t("adminArea.access.personRequired"));
      return;
    }
    if (mode === "group" && parseList(groupText).length === 0) {
      setError(t("adminArea.access.groupRequired"));
      return;
    }
    setError(undefined);
    const params: Record<string, string> = { ...(mode === "person" ? { sub: sub.trim() } : {}), app: appId };
    setParams(params, { replace: true });
    if (mode === "person") simulate.mutate([{ sub: sub.trim(), app_id: appId, ...(release === "" ? {} : { release_id: release }) }]);
    else void runGroup();
  };

  return (
    <div className="stack-lg">
      <Card title={t("adminArea.access.formTitle")} description={t("adminArea.access.formIntro")} icon="scan-eye">
        <form
          className="stack"
          onSubmit={(e) => {
            e.preventDefault();
            run();
          }}
        >
          {modes.length > 1 ? (
            <RadioGroup
              label={t("adminArea.access.mode")}
              variant="inline"
              value={mode}
              onChange={(v) => { setMode(v === "group" ? "group" : "person"); }}
              options={modes.map((m) => ({ value: m, label: t(`adminArea.access.modes.${m}`) }))}
            />
          ) : null}
          <div className="form-grid form-grid--2">
            <div>
              {mode === "person" ? (
                <PersonPicker value={sub} onChange={setSub} />
              ) : (
                <div className="stack-sm">
                  <TextField label={t("adminArea.access.groups")} hint={t("adminArea.access.groupsHint")} value={groupText} onChange={setGroupText} required={!groupInControlPlane} />
                  <TextField label={t("adminArea.access.roles")} hint={t("adminArea.access.rolesHint")} value={roleText} onChange={setRoleText} />
                </div>
              )}
            </div>
            <div className="stack-sm">
              <Combobox
                label={t("adminArea.access.app")}
                options={rbac.apps.map((a) => ({ value: a.app_id, label: a.name, description: a.slug }))}
                value={appId}
                onChange={(v) => {
                  setAppId(v);
                  setReleaseId("");
                }}
                required={!(mode === "group" && groupInControlPlane)}
                {...(mode === "group" && groupInControlPlane ? { hint: t("adminArea.access.appOptional") } : {})}
              />
              {appId === null || (mode === "group" && groupInControlPlane) ? null : (
                <SelectField
                  label={t("adminArea.access.release")}
                  hint={t("adminArea.access.releaseHint")}
                  options={releases.items.map((r) => ({ value: r.id, label: t("adminArea.access.releaseOption", { number: r.number, status: r.status }) }))}
                  value={release}
                  onChange={setReleaseId}
                  disabled={releases.isPending}
                />
              )}
              {appId === null ? null : <LoadMore query={releases} label={t("adminArea.access.release")} />}
              {app === undefined ? null : <p className="meta">{tp("adminArea.access.declared", declaredScopes(app).length)}</p>}
            </div>
          </div>
          {error === undefined ? null : <p className="field__error" role="alert">{error}</p>}
          <div className="btn-row">
            <Button type="submit" variant="primary" icon="play" busy={simulate.isPending || groupBusy || simulateGroup.isPending}>
              {t("adminArea.access.run")}
            </Button>
          </div>
        </form>
      </Card>
      {mode === "person" && simulate.isError ? <ErrorState error={simulate.error} triggered /> : null}
      {mode === "person" && simulate.isPending ? <LoadingBlock lines={6} /> : null}
      {mode === "person" && simulate.data !== undefined ? <PersonResult result={simulate.data} appName={app?.name ?? simulate.data.app_id} /> : null}
      {mode === "group" && groupInControlPlane && simulateGroup.isError ? <ErrorState error={simulateGroup.error} triggered /> : null}
      {mode === "group" && groupInControlPlane && simulateGroup.isPending ? <LoadingBlock lines={6} /> : null}
      {mode === "group" && groupInControlPlane && simulateGroup.data !== undefined ? <GroupAppsResult result={simulateGroup.data} /> : null}
      {mode === "group" && !groupInControlPlane && groupRows !== null ? <GroupResult rows={groupRows.rows} groups={groupRows.groups} onPerson={modes.includes("person") ? () => { setMode("person"); setGroupRows(null); } : undefined} /> : null}
    </div>
  );
}

function PersonReach(): ReactNode {
  const { t } = useI18n();
  const [params, setParams] = useSearchParams();
  const sub = params.get("sub") ?? "";
  const [draft, setDraft] = useState(sub);
  const detail = useRead("user", [sub], { enabled: sub !== "" });
  return (
    <div className="stack">
      <form
        className="filters"
        onSubmit={(e) => {
          e.preventDefault();
          const params: Record<string, string> = { tab: "reach", sub: draft.trim() };
          setParams(params, { replace: true });
        }}
      >
        <TextField label={t("adminArea.access.subject")} hint={t("adminArea.access.subjectHint")} value={draft} onChange={setDraft} />
        <Button type="submit" variant="primary">{t("adminArea.access.showReach")}</Button>
      </form>
      {sub === "" ? <EmptyState title={t("adminArea.access.reachStartTitle")} illustration="search">{t("adminArea.access.reachStart")}</EmptyState> : (
        <QueryView query={detail}>
          {(user) => (
            <div className="stack-sm">
              <h2>{t("adminArea.access.reachOf", { name: user.display_name ?? user.sub })}</h2>
              <ReachTable sub={user.sub} rows={reachRows(user.apps)} />
            </div>
          )}
        </QueryView>
      )}
    </div>
  );
}

function GroupReachView({ rbac }: { readonly rbac: RbacOverview }): ReactNode {
  const { t, label } = useI18n();
  const [text, setText] = useState("");
  const groups = parseList(text);
  const rows = groups.length === 0 ? [] : groupReach(rbac, groups);
  return (
    <div className="stack">
      <TextField label={t("adminArea.access.groups")} hint={t("adminArea.access.groupsHint")} value={text} onChange={setText} />
      <Alert tone="info"><p>{t("adminArea.access.groupReachNote")}</p></Alert>
      <DataTable
        caption={t("adminArea.access.groupReachCaption")}
        columns={[
          { id: "app", header: t("adminArea.access.app"), rowHeader: true, sortValue: (r) => r.app.name, cell: (r) => r.app.name },
          { id: "reach", header: t("adminArea.access.reach"), cell: (r) => label("reach", r.app.reach) },
          { id: "met", header: t("adminArea.access.requirementsMet"), numeric: true, align: "end", sortValue: (r) => r.met, cell: (r) => `${String(r.met)} / ${String(r.scopes)}` },
          { id: "class", header: t("adminArea.access.class"), sortValue: (r) => classRank(r.app.data_class), cell: (r) => <ClassPill value={r.app.data_class} /> },
          { id: "ceiling", header: t("adminArea.access.labelCeiling"), sortValue: (r) => classRank(r.app.label_ceiling), cell: (r) => <ClassPill value={r.app.label_ceiling} /> },
        ]}
        rows={rows}
        getRowId={(r) => r.app.app_id}
        defaultSort={{ column: "ceiling", direction: "desc" }}
        emptyText={groups.length === 0 ? t("adminArea.access.enterGroups") : t("adminArea.access.groupReachEmpty")}
      />
    </div>
  );
}

function AccessSimulator(): ReactNode {
  const { t } = useI18n();
  const can = useCan();
  const [params, setParams] = useSearchParams();
  const rbac = useRead("rbacOverview", []);
  const tabs = [
    { id: "simulate", label: t("adminArea.access.tabs.simulate"), icon: "scan-eye" as const, content: <QueryView query={rbac}>{(r) => <Simulator rbac={r} />}</QueryView> },
    ...(can("usersRead") ? [{ id: "reach", label: t("adminArea.access.tabs.reach"), icon: "user" as const, content: <PersonReach /> }] : []),
    { id: "groups", label: t("adminArea.access.tabs.groupReach"), icon: "users" as const, content: <QueryView query={rbac}>{(r) => <GroupReachView rbac={r} />}</QueryView> },
  ];
  const requested = params.get("tab");
  const selected = tabs.some((x) => x.id === requested) ? (requested ?? "") : "simulate";
  return (
    <>
      <PageHeader eyebrow={t("nav.sections.admin")} title={t("adminArea.access.title")} intro={t("adminArea.access.intro")} />
      <Tabs
        label={t("adminArea.access.title")}
        items={tabs}
        selected={selected}
        onSelect={(id) => {
          const next = new URLSearchParams(params);
          next.set("tab", id);
          setParams(next, { replace: true });
        }}
      />
    </>
  );
}

export function AccessSimulatorPage(): ReactNode {
  const { t } = useI18n();
  return (
    <RequireCapability capability={["simulateAccess", "gatewayRead"]} title={t("adminArea.access.title")}>
      <AccessSimulator />
    </RequireCapability>
  );
}
