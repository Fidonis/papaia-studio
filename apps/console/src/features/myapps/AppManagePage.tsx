/**
 * Management page of one app for its owners: overview and usage, releases,
 * sharing, owners, problem reports and lifecycle.
 *
 * Every action is enforced by the control plane (ownership, qualification,
 * four eyes, step-up for promote and roll back). The page only offers what
 * makes sense for the app's state and explains the consequences before a
 * consequential action:
 *
 * - **Sharing** is kept outside the manifest (spec S-13, `ShareDialog`):
 *   widening waits for the next review, restricting and revoking act at
 *   once. Until the first share takes effect the manifest's reach applies.
 * - **Usage** shows the gateway's aggregated observations per data sink and
 *   the last use. There are no per-person figures (works-council principle,
 *   spec §7).
 */
import { classes } from "@papaia/kit";
import { type ReactNode, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router";

import { releaseWorksCouncilOf } from "../../api/contract02";
import { useRead, useWrite } from "../../api/queries";
import { asDataClass, type AppSummary, type Release } from "../../api/types";
import { Button, LinkButton } from "../../components/Button";
import { Card, DescriptionList, Grid } from "../../components/Card";
import { type Column, DataTable } from "../../components/DataTable";
import { ConfirmDialog } from "../../components/Dialog";
import { Alert, Badge, EmptyState, ErrorState, LoadingBlock } from "../../components/Feedback";
import { TextField } from "../../components/Form";
import { DataClassBadge, LifecycleBadge, TierBadge } from "../../components/Governance";
import { PageHeader } from "../../components/PageHeader";
import { Stat } from "../../components/Stat";
import { Tabs } from "../../components/Tabs";
import { useToast } from "../../components/Toasts";
import { useI18n } from "../../i18n";
import { usePageTokens } from "../../lib/pageTokens";
import { describeScope } from "../runner/dataAccess";
import { DeputyPicker } from "./DeputyPicker";
import { builderPath, isRunnable } from "./MyAppsPage";
import { WorksCouncilReleaseNote } from "../workscouncil/ReleaseNote";
import { CatalogOriginBlock } from "../appcatalog/CatalogOrigin";
import { BlockRuntimeBlock } from "./BlockRuntime";
import { AuditRelevantCard } from "./AuditRelevant";
import { ReleaseProgress } from "./ReleaseProgress";
import { SharingTab } from "./ShareDialog";
import "./myapps.css";
import { TableWrap } from "../../components/TableWrap";
import { ProcessesSection } from "../processes/ProcessesSection";

export const MANAGE_TABS = ["overview", "releases", "sharing", "owners", "reports", "lifecycle"] as const;
export type ManageTab = (typeof MANAGE_TABS)[number];

/** Pattern of an IdP subject as accepted by the control plane (`Sub`). */
const SUB_PATTERN = /^[\x21-\x7e]{1,255}$/u;

function OverviewTab({ app }: { readonly app: AppSummary }): ReactNode {
  const { t, label, date, relativeTime, number } = useI18n();
  const sourceSentence = (scope: string): string => {
    const line = describeScope(scope);
    return t(line.key, line.params);
  };
  const warningText = useWarningText();
  const flows = useRead("appDataFlows", [app.id]);
  const sinks = flows.data?.sinks ?? [];
  // Once a share took effect, the reach of the version says nothing about who may open the app.
  const listDecides = useRead("shares", [app.id]).data?.list_decides === true;
  const allowed = sinks.reduce((sum, s) => sum + s.observed.allowed, 0);
  const denied = sinks.reduce((sum, s) => sum + s.observed.denied, 0);
  const violations = sinks.filter((s) => s.status === "violation").length;
  return (
    <div className="stack">
      <Grid min="12rem">
        <Stat label={t("manage.lastUsed")} value={app.last_used_at === null ? t("manage.neverUsed") : relativeTime(app.last_used_at)} icon="clock" />
        <Stat label={t("manage.allowedCalls")} value={flows.isSuccess ? number(allowed) : "–"} icon="shield-check" hint={t("manage.last30Days")} />
        <Stat label={t("manage.deniedCalls")} value={flows.isSuccess ? number(denied) : "–"} icon="shield-off" hint={t("manage.last30Days")} tone={denied > 0 ? "warning" : "default"} />
        <Stat label={t("manage.flowIssues")} value={flows.isSuccess ? number(violations) : "–"} icon="shield-alert" tone={violations > 0 ? "danger" : "default"} />
      </Grid>
      <Card title={t("manage.factsTitle")} level={2}>
        <DescriptionList
          columns={2}
          items={[
            { term: t("myApps.state"), value: <LifecycleBadge state={app.state} /> },
            { term: t("myApps.tier"), value: <TierBadge tier={app.tier} /> },
            { term: t("browse.dataClass"), value: app.data_class === null ? "–" : <DataClassBadge value={asDataClass(app.data_class)} /> },
            { term: t("browse.reach"), value: listDecides ? <Link to="?tab=sharing">{t("sharing.listDecides")}</Link> : label("reach", app.reach) },
            { term: t("browse.criticality"), value: label("criticality", app.criticality) },
            { term: t("browse.team"), value: app.team },
            { term: t("manage.created"), value: date(app.created_at) },
            { term: t("manage.nextRecert"), value: app.next_recert_due_at === null ? "–" : date(app.next_recert_due_at) },
            { term: t("manage.seasonal"), value: app.seasonal ? t("common.yes") : t("common.no") },
            { term: t("manage.emergencyContact"), value: app.emergency_contact ?? "–" },
          ]}
        />
      </Card>
      <Card title={t("manage.flowsTitle")} description={t("manage.flowsIntro")} level={2}>
        {flows.isPending ? <LoadingBlock lines={3} /> : null}
        {flows.isError ? <ErrorState error={flows.error} onRetry={() => void flows.refetch()} /> : null}
        {flows.isSuccess ? (
          <div className="stack">
            {flows.data.warnings.length > 0 ? (
              <Alert tone="warning" title={t("manage.flowWarnings")}>
                <ul>
                  {flows.data.warnings.map((w) => (
                    <li key={w}>{warningText(w)}</li>
                  ))}
                </ul>
              </Alert>
            ) : null}
            <h3>{t("manage.sources")}</h3>
            {flows.data.sources.length === 0 ? (
              <EmptyState>{t("manage.noSources")}</EmptyState>
            ) : (
              <ul className="flow-list">
                {flows.data.sources.map((s) => (
                  <li key={s.scope}>
                    {/* The sentence for business users; the exact scope stays in the tooltip (UX-16). */}
                    <span title={s.scope}>{sourceSentence(s.scope)}</span> <DataClassBadge value={asDataClass(s.data_class)} />
                  </li>
                ))}
              </ul>
            )}
            <h3>{t("manage.sinks")}</h3>
            {sinks.length === 0 ? (
              <EmptyState>{t("manage.noSinks")}</EmptyState>
            ) : (
              <TableWrap label={t("manage.sinks")}>
                <table className="table">
                  <caption className={classes.srOnly}>{t("manage.sinks")}</caption>
                  <thead>
                    <tr>
                      <th scope="col">{t("manage.sink")}</th>
                      <th scope="col">{t("manage.flowStatus")}</th>
                      <th scope="col">{t("manage.maxClassIn")}</th>
                      <th scope="col" className="num">{t("manage.allowedCalls")}</th>
                      <th scope="col" className="num">{t("manage.deniedCalls")}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {sinks.map((s) => (
                      <tr key={`${s.sink}-${s.target}`}>
                        <th scope="row">
                          {label("manage.sinkKind", s.sink)} <span className="meta">{s.target}</span>
                        </th>
                        <td>
                          <Badge tone={s.status === "ok" ? "success" : s.status === "violation" ? "danger" : "warning"} dot>
                            {t(`manage.flow.${s.status}`)}
                          </Badge>
                        </td>
                        <td>
                          <DataClassBadge value={asDataClass(s.max_class_in)} />
                        </td>
                        <td className="num">{number(s.observed.allowed)}</td>
                        <td className="num">{number(s.observed.denied)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </TableWrap>
            )}
            <p className="meta">{t("manage.usagePrivacy")}</p>
          </div>
        ) : null}
      </Card>
      <AuditRelevantCard app={app} builderHref={builderPath(app.id)} />
      <BlockRuntimeBlock appId={app.id} />
      <CatalogOriginBlock appId={app.id} canUpdate />
      {/* In the overview, not under responsibility: it says what the app does with papaia Flow. */}
      <ProcessesSection appId={app.id} offerRequest />
    </div>
  );
}

/**
 * Flow warnings arrive as `kind:target:code` (services/flows.py). The code
 * picks the sentence; kind and target are shown as given.
 */
function useWarningText(): (warning: string) => string {
  const { label } = useI18n();
  return (warning) => {
    const [kind = "", target = "", code = warning] = warning.split(":");
    return label("manage.warning", code, { sink: label("manage.sinkKind", kind), target });
  };
}

function releaseState(release: Release, currentId: string | null): "live" | "ready" | "held" | "pending" | "rejected" | "returned" | "withdrawn" | "superseded" {
  if (release.id === currentId) return "live";
  if (release.status === "pending_review") return "pending";
  if (release.status === "rejected") return "rejected";
  if (release.status === "returned") return "returned";
  if (release.status === "withdrawn") return "withdrawn";
  if (release.promoted_at !== null) return "superseded";
  return releaseWorksCouncilOf(release)?.holds === true ? "held" : "ready";
}

function ReleasesTab({ app }: { readonly app: AppSummary }): ReactNode {
  const { t, dateTime } = useI18n();
  const toast = useToast();
  const pages = usePageTokens();
  const releases = useRead("releases", [app.id, pages.token, "desc"]);
  const [pending, setPending] = useState<{ readonly release: Release; readonly action: "promote" | "rollback" } | undefined>();
  // Today's rules may ask for an approval the version does not have: then it waits instead.
  const moved = (release: Pick<Release, "status">, done: "manage.promoted" | "manage.rolledBack"): void => {
    if (release.status === "pending_review") toast.show(t("manage.needsReview"), "info");
    else toast.show(t(done), "success");
  };
  const promote = useWrite("promoteRelease", {
    onSuccess: (release) => {
      moved(release, "manage.promoted");
      setPending(undefined);
    },
  });
  const rollback = useWrite("rollbackRelease", {
    onSuccess: (release) => {
      moved(release, "manage.rolledBack");
      setPending(undefined);
    },
  });
  const active = pending?.action === "promote" ? promote : rollback;

  const columns: Column<Release>[] = [
    { id: "number", header: t("manage.release"), rowHeader: true, cell: (r) => `v${String(r.number)}`, sortValue: (r) => r.number },
    {
      id: "state",
      header: t("myApps.state"),
      cell: (r) => {
        const state = releaseState(r, app.current_release_id);
        return (
          <span className="stack-xs">
            <Badge tone={state === "live" ? "success" : state === "rejected" ? "danger" : state === "returned" || state === "held" ? "warning" : state === "pending" || state === "ready" ? "info" : "neutral"} dot>
              {t(`manage.releaseState.${state}`)}
            </Badge>
            <WorksCouncilReleaseNote subject={r} />
            <ReleaseProgress release={r} />
          </span>
        );
      },
    },
    { id: "tier", header: t("myApps.tier"), cell: (r) => <TierBadge tier={r.tier} /> },
    { id: "class", header: t("browse.dataClass"), cell: (r) => <DataClassBadge value={asDataClass(r.data_class)} /> },
    { id: "created", header: t("manage.created"), cell: (r) => dateTime(r.created_at), sortValue: (r) => r.created_at },
    {
      id: "actions",
      header: t("myApps.actions"),
      hideable: false,
      cell: (r) => {
        const state = releaseState(r, app.current_release_id);
        if (state === "ready") {
          return (
            <Button size="sm" variant="primary" icon="rocket" onClick={() => {
              setPending({ release: r, action: "promote" });
            }} aria-label={t("manage.promoteVersion", { version: r.number })}>
              {t("manage.promote")}
            </Button>
          );
        }
        if (state === "live") {
          return (
            <Button size="sm" icon="history" onClick={() => {
              setPending({ release: r, action: "rollback" });
            }} aria-label={t("manage.rollbackVersion", { version: r.number })}>
              {t("manage.rollback")}
            </Button>
          );
        }
        return <span className="meta">–</span>;
      },
    },
  ];

  return (
    <div className="stack">
      <Alert tone="info">
        <p>{t("manage.releasesIntro")}</p>
      </Alert>
      <DataTable
        caption={t("manage.releasesTitle")}
        columns={columns}
        rows={releases.data?.items}
        getRowId={(r) => r.id}
        loading={releases.isPending}
        error={releases.isError ? releases.error : undefined}
        onRetry={() => void releases.refetch()}
        emptyTitle={t("manage.noReleasesTitle")}
        emptyText={t("manage.noReleases")}
        emptyAction={
          <LinkButton to={builderPath(app.id)} variant="primary" icon="send">
            {t("manage.goToBuilder")}
          </LinkButton>
        }
        pagination={{
          page: pages.page,
          hasPrevious: pages.hasPrevious,
          hasNext: releases.data?.next_page_token != null,
          onPrevious: pages.previous,
          onNext: () => {
            const next = releases.data?.next_page_token;
            if (next != null) pages.next(next);
          },
        }}
      />
      <LinkButton to={`/apps/${encodeURIComponent(app.id)}/versions`} variant="link" icon="history">
        {t("manage.fullHistory")}
      </LinkButton>
      <ConfirmDialog
        open={pending !== undefined}
        title={pending?.action === "promote" ? t("manage.promoteTitle", { version: pending.release.number }) : t("manage.rollbackTitle", { version: pending?.release.number ?? 0 })}
        description={pending?.action === "promote" ? t("manage.promoteText") : t("manage.rollbackText")}
        confirmLabel={pending?.action === "promote" ? t("manage.promote") : t("manage.rollback")}
        tone={pending?.action === "promote" ? "primary" : "danger"}
        busy={active.isPending}
        {...(active.isError ? { failure: active.error } : {})}
        onCancel={() => {
          promote.reset();
          rollback.reset();
          setPending(undefined);
        }}
        onConfirm={() => {
          if (pending === undefined) return;
          if (pending.action === "promote") promote.mutate([app.id, pending.release.id]);
          else rollback.mutate([app.id, pending.release.id]);
        }}
      >
        <p className="meta">{t("manage.stepUpNote")}</p>
      </ConfirmDialog>
    </div>
  );
}

/** A person by display name, else by account id (in code type); `undefined` when there is nobody. */
function personOf(name: string | null | undefined, sub: string | null | undefined): ReactNode {
  if (name !== null && name !== undefined && name !== "") return name;
  return sub === null || sub === undefined ? undefined : <code>{sub}</code>;
}

function OwnersTab({ app }: { readonly app: AppSummary }): ReactNode {
  const { t } = useI18n();
  const toast = useToast();
  const owners = useRead("owners", [app.id]);
  const me = useRead("me", []);
  const [accountable, setAccountable] = useState("");
  const [errors, setErrors] = useState<{ accountable?: string }>({});
  const [confirming, setConfirming] = useState(false);
  const save = useWrite("setOwners", {
    onSuccess: () => {
      toast.show(t("manage.ownersSaved"), "success");
      setConfirming(false);
      setAccountable("");
    },
  });

  const validate = (): boolean => {
    const next: { accountable?: string } = {};
    if (!SUB_PATTERN.test(accountable.trim())) next.accountable = t("manage.subInvalid");
    setErrors(next);
    return Object.keys(next).length === 0;
  };
  // A handover keeps the deputy unless the new accountable person is the deputy.
  const keptDeputy = (): string | null => {
    const current = owners.data?.deputy ?? null;
    return current === null || current === accountable.trim() ? null : current;
  };

  return (
    <div className="stack">
      <Card title={t("manage.currentOwners")} level={2}>
        {owners.isPending ? <LoadingBlock lines={2} /> : null}
        {owners.isError ? <ErrorState error={owners.error} onRetry={() => void owners.refetch()} /> : null}
        {owners.isSuccess ? (
          <DescriptionList
            items={[
              // Names, not account ids (SK-6); the id only where the directory knows no name.
              { term: t("manage.accountable"), value: personOf(owners.data.accountable_name, owners.data.accountable) ?? "–" },
              { term: t("manage.deputy"), value: personOf(owners.data.deputy_name, owners.data.deputy) ?? <span className="meta">{t("manage.noDeputy")}</span> },
            ]}
          />
        ) : null}
        {owners.isSuccess && (owners.data.deputy ?? null) === null && app.reach !== "private" ? (
          <Alert tone="warning">
            <p>{t("manage.deputyRecommended")}</p>
          </Alert>
        ) : null}
      </Card>
      <Card title={t("share.deputy.title")} level={2}>
        <DeputyPicker appId={app.id} notNeeded={app.reach === "private"} />
      </Card>
      <Card title={t("manage.transferTitle")} description={t("manage.transferIntro")} level={2}>
        {/* By name from the own team (SK-6); the identifier stays as a way for other cases. */}
        <DeputyPicker appId={app.id} mode="accountable" app={{ name: app.name, slug: app.slug }} />
        <details className="share-details">
          <summary>{t("share.handover.byId")}</summary>
          <form
            noValidate
            onSubmit={(e) => {
              e.preventDefault();
              if (validate()) setConfirming(true);
            }}
            className="stack-sm"
          >
            <TextField label={t("manage.accountable")} hint={t("manage.subHint")} value={accountable} onChange={setAccountable} required error={errors.accountable} maxLength={255} />
            <Button type="submit" variant="primary" icon="user-cog">
              {t("manage.transfer")}
            </Button>
          </form>
          {me.isSuccess ? (
            <p className="meta">
              {t("manage.yourId")} <code>{me.data.sub}</code>
            </p>
          ) : null}
        </details>
      </Card>
      <ConfirmDialog
        open={confirming}
        title={t("manage.transferConfirmTitle", { app: app.name })}
        description={t("manage.transferConfirmText")}
        confirmLabel={t("manage.transfer")}
        confirmPhrase={app.slug}
        busy={save.isPending}
        {...(save.isError ? { failure: save.error } : {})}
        onCancel={() => {
          save.reset();
          setConfirming(false);
        }}
        onConfirm={() => {
          save.mutate([app.id, { accountable: accountable.trim(), deputy: keptDeputy() }]);
        }}
      />
    </div>
  );
}

function ReportsTab({ app }: { readonly app: AppSummary }): ReactNode {
  const { t, dateTime, label } = useI18n();
  const pages = usePageTokens();
  const reports = useRead("problemReports", [app.id, pages.token, "desc"]);
  const resolve = useWrite("resolveProblemReport");
  type Report = NonNullable<typeof reports.data>["items"][number];
  const columns: Column<Report>[] = [
    { id: "code", header: t("manage.supportCode"), rowHeader: true, cell: (r) => <code>{r.support_code}</code> },
    { id: "category", header: t("report.category"), cell: (r) => label("report.categories", r.category) },
    { id: "message", header: t("report.message"), cell: (r) => <span className="report-message">{r.message}</span> },
    { id: "when", header: t("manage.reportedAt"), cell: (r) => dateTime(r.created_at), sortValue: (r) => r.created_at },
    {
      id: "status",
      header: t("myApps.state"),
      cell: (r) =>
        r.status === "resolved" ? (
          <Badge tone="success" dot>{t("manage.resolved")}</Badge>
        ) : (
          <Button size="sm" busy={resolve.isPending && resolve.variables[1] === r.id} onClick={() => {
            resolve.mutate([app.id, r.id]);
          }} aria-label={t("manage.resolveReport", { code: r.support_code })}>
            {t("manage.resolve")}
          </Button>
        ),
    },
  ];
  return (
    <div className="stack">
      <p className="meta">{t("manage.reportsIntro")}</p>
      {resolve.isError ? <ErrorState error={resolve.error} triggered /> : null}
      <DataTable
        caption={t("manage.tabs.reports")}
        columns={columns}
        rows={reports.data?.items}
        getRowId={(r) => r.id}
        loading={reports.isPending}
        error={reports.isError ? reports.error : undefined}
        onRetry={() => void reports.refetch()}
        emptyTitle={t("manage.noReportsTitle")}
        emptyText={t("manage.noReports")}
        emptyIllustration="done"
        pagination={{
          page: pages.page,
          hasPrevious: pages.hasPrevious,
          hasNext: reports.data?.next_page_token != null,
          onPrevious: pages.previous,
          onNext: () => {
            const next = reports.data?.next_page_token;
            if (next != null) pages.next(next);
          },
        }}
      />
    </div>
  );
}

type LifecycleAction = "archive" | "restore" | "seasonal" | "keep";

function LifecycleTab({ app }: { readonly app: AppSummary }): ReactNode {
  const { t } = useI18n();
  const toast = useToast();
  const [pending, setPending] = useState<LifecycleAction | undefined>();
  const action = useWrite("appAction", {
    onSuccess: (_data, [, done]) => {
      toast.show(t(`manage.lifecycleDone.${done as LifecycleAction}`), "success");
      setPending(undefined);
    },
  });
  const archived = app.state === "archived";
  return (
    <div className="stack">
      <Card title={t("manage.inactivityTitle")} description={t("manage.inactivityIntro")} level={2}>
        <div className="btn-row">
          {app.seasonal ? (
            <Button onClick={() => {
              setPending("keep");
            }}>{t("manage.markRegular")}</Button>
          ) : (
            <Button icon="calendar" onClick={() => {
              setPending("seasonal");
            }}>{t("manage.markSeasonal")}</Button>
          )}
        </div>
      </Card>
      <Card title={archived ? t("manage.restoreTitle") : t("manage.archiveTitle")} description={archived ? t("manage.restoreIntro") : t("manage.archiveIntro")} level={2} tone={archived ? "default" : "danger"}>
        <Button variant={archived ? "primary" : "danger"} icon={archived ? "refresh-cw" : "trash-2"} onClick={() => {
          setPending(archived ? "restore" : "archive");
        }}>
          {archived ? t("manage.restore") : t("manage.archive")}
        </Button>
      </Card>
      <ConfirmDialog
        open={pending !== undefined}
        title={pending === undefined ? "" : t(`manage.lifecycleTitle.${pending}`, { app: app.name })}
        description={pending === undefined ? "" : t(`manage.lifecycleText.${pending}`)}
        confirmLabel={pending === undefined ? "" : t(`manage.lifecycleConfirm.${pending}`)}
        tone={pending === "archive" ? "danger" : "primary"}
        {...(pending === "archive" ? { confirmPhrase: app.slug } : {})}
        busy={action.isPending}
        {...(action.isError ? { failure: action.error } : {})}
        onCancel={() => {
          action.reset();
          setPending(undefined);
        }}
        onConfirm={() => {
          if (pending !== undefined) action.mutate([app.id, pending]);
        }}
      />
    </div>
  );
}

function isTab(value: string | null): value is ManageTab {
  return (MANAGE_TABS as readonly (string | null)[]).includes(value);
}

export function AppManageView({ app }: { readonly app: AppSummary }): ReactNode {
  const { t } = useI18n();
  const [params, setParams] = useSearchParams();
  const raw = params.get("tab");
  const tab: ManageTab = isTab(raw) ? raw : "overview";
  const select = (id: string): void => {
    const next = new URLSearchParams(params);
    next.set("tab", id);
    setParams(next, { replace: true });
  };
  const content: Record<ManageTab, ReactNode> = {
    overview: <OverviewTab app={app} />,
    releases: <ReleasesTab app={app} />,
    sharing: <SharingTab app={app} />,
    owners: <OwnersTab app={app} />,
    reports: <ReportsTab app={app} />,
    lifecycle: <LifecycleTab app={app} />,
  };
  return (
    <>
      <PageHeader
        title={app.name}
        {...(app.description === "" ? {} : { intro: app.description })}
        breadcrumbs={[{ label: t("myApps.title"), to: "/apps" }, { label: app.name }]}
        meta={
          <span className="btn-row">
            <LifecycleBadge state={app.state} />
            <TierBadge tier={app.tier} />
            {app.data_class === null ? null : <DataClassBadge value={asDataClass(app.data_class)} />}
          </span>
        }
        actions={
          <>
            {isRunnable(app) ? (
              <LinkButton to={`/a/${encodeURIComponent(app.slug)}`} icon="play">
                {t("browse.open")}
              </LinkButton>
            ) : null}
            <LinkButton to={`/apps/${encodeURIComponent(app.id)}/security`} icon="shield-check">
              {t("securitySheet.menu")}
            </LinkButton>
            <LinkButton to={builderPath(app.id)} variant="primary" icon="pencil">
              {t("myApps.edit")}
            </LinkButton>
          </>
        }
      />
      {app.state === "frozen" ? (
        <Alert tone="warning" title={t("manage.frozenTitle")}>
          <p>{t("manage.frozenText")}</p>
        </Alert>
      ) : null}
      {app.state === "killed" ? (
        <Alert tone="danger" title={t("manage.killedTitle")}>
          <p>{t("manage.killedText")}</p>
        </Alert>
      ) : null}
      <Tabs label={t("manage.tabsLabel")} selected={tab} onSelect={select} items={MANAGE_TABS.map((id) => ({ id, label: t(`manage.tabs.${id}`), content: content[id] }))} />
    </>
  );
}

export function AppManagePage(): ReactNode {
  const { appId = "" } = useParams();
  const { t } = useI18n();
  const app = useRead("app", [appId]);
  if (app.isPending) {
    return (
      <>
        <PageHeader title={t("manage.loadingTitle")} breadcrumbs={[{ label: t("myApps.title"), to: "/apps" }, { label: "…" }]} />
        <LoadingBlock lines={6} label={t("common.loading")} />
      </>
    );
  }
  if (app.isError) {
    return (
      <>
        <PageHeader title={t("manage.unavailableTitle")} breadcrumbs={[{ label: t("myApps.title"), to: "/apps" }]} />
        <ErrorState error={app.error} onRetry={() => void app.refetch()} />
      </>
    );
  }
  return <AppManageView app={app.data} />;
}
