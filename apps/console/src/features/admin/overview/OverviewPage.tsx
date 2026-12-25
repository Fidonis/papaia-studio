/**
 * Administration overview: the state of the platform at a glance and the
 * list of things that need a person now.
 *
 * Figures come from `GET /admin/dashboard` (one aggregate query on the
 * server). The security trend reads the most recent events (one page of at
 * most 200) and buckets them per day in the browser; the flow check reads
 * only apps with flow issues. Each tile links to the screen where the
 * administrator can act, so the overview never becomes a dead end.
 */
import { type ReactNode, useState } from "react";
import { Link } from "react-router";

import { useRead } from "../../../api/queries";
import { DATA_CLASSES, type Dashboard, RISK_TIERS, type RiskTier } from "../../../api/types";
import { Card, Grid } from "../../../components/Card";
import { BarList, Donut, type Series } from "../../../components/Charts";
import { Badge, EmptyState, ErrorState, LoadingBlock } from "../../../components/Feedback";
import { useDataClassLabel } from "../../../components/Governance";
import { Icon, type IconName } from "../../../components/Icon";
import { PageHeader } from "../../../components/PageHeader";
import { Stat } from "../../../components/Stat";
import { useI18n } from "../../../i18n";
import { leavesConsole, peoplePath } from "../../../lib/documentLinks";
import { useCan } from "../permissions";
import { categoryOf, isUrgent } from "../security/events";
import { ColumnChart, dailyBuckets } from "../shared/charts";
import { EndAccessCard } from "./EndAccessCard";
import { classRank } from "../shared/classes";
import { ReviewCapacityCard } from "../../deputies/Deputies";
import { RequiredRolesTile } from "../profile/ProfilePanel";
import { RequireCapability } from "../shared/ui";

const TREND_DAYS = 14;
const TIER_SERIES: Readonly<Record<RiskTier, Series>> = { G: "c", T: "a", H: "e", K: "h" };

export const ATTENTION_IDS = [
  "unacknowledgedHigh",
  "flowViolations",
  "unconfirmedKillSwitches",
  "overdueReviews",
  "pendingPolicies",
  "pendingConfigChanges",
  "driftedTools",
  "openProblemReports",
  "expiringQualifications",
  "inactiveApps",
] as const;
type AttentionId = (typeof ATTENTION_IDS)[number];

/** One entry of the "needs attention" list. */
export interface AttentionItem {
  readonly id: AttentionId;
  readonly count: number;
  /** Absent where no page of this installation can help. */
  readonly to?: string | undefined;
  readonly icon: IconName;
  readonly tone: "danger" | "warning" | "info";
}

/**
 * What needs a person, most urgent first. Pure, so the ordering rules are
 * tested without rendering: security and kill-switch confirmations first
 * (an incident may be ongoing), then four-eyes decisions, then hygiene.
 */
export function attentionItems(d: Dashboard, flowViolations: number | null): AttentionItem[] {
  const items: AttentionItem[] = [
    { id: "unacknowledgedHigh", count: d.unacknowledged_high, to: "/admin/security-events?acknowledged=false&severity=high", icon: "siren", tone: "danger" },
    { id: "flowViolations", count: flowViolations ?? 0, to: "/admin/data-paths?issues=1", icon: "workflow", tone: "danger" },
    { id: "unconfirmedKillSwitches", count: d.unconfirmed_kill_switches, to: "/admin/emergency-stop", icon: "power", tone: "danger" },
    { id: "overdueReviews", count: d.overdue_reviews, to: "/reviews", icon: "git-pull-request", tone: "warning" },
    { id: "pendingPolicies", count: d.pending_policies, to: "/admin/policies", icon: "scale", tone: "warning" },
    { id: "pendingConfigChanges", count: d.pending_config_changes, to: "/admin/policies?tab=changes", icon: "file-code", tone: "warning" },
    { id: "driftedTools", count: d.drifted_tools, to: "/admin/integrations/catalog", icon: "plug", tone: "warning" },
    { id: "openProblemReports", count: d.open_problem_reports, to: "/inventory", icon: "flag", tone: "info" },
    { id: "expiringQualifications", count: d.expiring_qualifications ?? 0, to: peoplePath(), icon: "graduation-cap", tone: "info" },
    { id: "inactiveApps", count: d.inactive_apps, to: "/inventory?state=inactive", icon: "history", tone: "info" },
  ];
  return items.filter((i) => i.count > 0);
}

function NeedsAttention({ dashboard }: { readonly dashboard: Dashboard }): ReactNode {
  const { t, tp, label } = useI18n();
  const can = useCan();
  const flows = useRead("dataFlows", [true], { enabled: can("adminRead") });
  const violations = flows.data?.reduce((n, app) => n + app.sinks.filter((s) => s.status === "violation").length, 0) ?? null;
  const items = attentionItems(dashboard, violations);
  return (
    <Card title={t("adminArea.overview.attentionTitle")} description={t("adminArea.overview.attentionIntro")} icon="bell" landmark>
      {items.length === 0 ? (
        <EmptyState title={t("adminArea.overview.allClearTitle")} illustration="done">
          {t("adminArea.overview.allClearText")}
        </EmptyState>
      ) : (
        <ul className="attention-list">
          {items.map((item) => (
            <li key={item.id} className={`attention-list__item attention-list__item--${item.tone}`}>
              <Icon name={item.icon} />
              {item.to === undefined ? (
                <span className="attention-list__link">{tp(`adminArea.overview.attention.${item.id}`, item.count)}</span>
              ) : (
                <Link to={item.to} reloadDocument={leavesConsole(item.to)} className="attention-list__link">
                  {tp(`adminArea.overview.attention.${item.id}`, item.count)}
                </Link>
              )}
              <Badge tone={item.tone === "info" ? "neutral" : item.tone}>{label("adminArea.overview.tones", item.tone)}</Badge>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

function SecurityTrend(): ReactNode {
  const { t, number } = useI18n();
  // Fixed per mount: a new timestamp on every render would change the query key and refetch endlessly.
  const [since] = useState(() => new Date(Date.now() - TREND_DAYS * 86_400_000).toISOString());
  // Newest first, so a truncated trend keeps the latest 200 events, as the note says.
  const events = useRead("securityEvents", [{ since, limit: 200, order: "desc" }]);
  if (events.isPending) return <LoadingBlock lines={4} />;
  if (events.isError) return <ErrorState error={events.error} onRetry={() => void events.refetch()} />;
  const items = events.data.items;
  const columns = dailyBuckets(items, (e) => e.occurred_at, TREND_DAYS, isUrgent);
  const exfil = items.filter((e) => categoryOf(e.kind) === "exfiltration").length;
  return (
    <div className="stack-sm">
      <ColumnChart data={columns} label={t("adminArea.overview.trendLabel", { days: TREND_DAYS })} highlightLabel={t("adminArea.overview.trendHigh")} />
      <p className="meta">
        {t("adminArea.overview.trendSummary", { total: number(items.length), high: number(items.filter(isUrgent).length), exfil: number(exfil) })}
        {events.data.next_page_token === null || events.data.next_page_token === undefined ? null : ` ${t("adminArea.overview.trendTruncated")}`}
      </p>
    </div>
  );
}

function Charts({ dashboard }: { readonly dashboard: Dashboard }): ReactNode {
  const { t, label } = useI18n();
  const classLabel = useDataClassLabel();
  const can = useCan();
  const tiers = RISK_TIERS.map((tier) => ({ label: t(`tier.${tier}`), value: dashboard.apps_by_tier[tier] ?? 0, series: TIER_SERIES[tier] }));
  const states = Object.entries(dashboard.apps_by_state)
    .sort(([, a], [, b]) => b - a)
    .map(([state, value]) => ({ label: label("lifecycle", state), value }));
  const classes = [...dashboard.top_data_classes]
    .sort((a, b) => b.apps - a.apps || classRank(b.data_class) - classRank(a.data_class))
    .map((c) => ({ label: classLabel(DATA_CLASSES.find((d) => d === c.data_class) ?? "professional_secret"), value: c.apps }));
  return (
    <Grid min="20rem">
      <Card title={t("adminArea.overview.byTier")} level={2}>
        {dashboard.apps_total === 0 ? <EmptyState>{t("adminArea.overview.noApps")}</EmptyState> : <Donut data={tiers} label={t("adminArea.overview.byTier")} centerValue={String(dashboard.apps_total)} centerLabel={t("adminArea.overview.apps")} />}
      </Card>
      <Card title={t("adminArea.overview.byState")} level={2}>
        {states.length === 0 ? <EmptyState>{t("adminArea.overview.noApps")}</EmptyState> : <BarList data={states} label={t("adminArea.overview.byState")} />}
      </Card>
      <Card title={t("adminArea.overview.topClasses")} description={t("adminArea.overview.topClassesHint")} level={2}>
        {classes.length === 0 ? <EmptyState>{t("adminArea.overview.noApps")}</EmptyState> : <BarList data={classes} label={t("adminArea.overview.topClasses")} />}
      </Card>
      {can("securityRead") ? (
        <Card title={t("adminArea.overview.securityTrend")} description={t("adminArea.overview.securityTrendHint", { days: TREND_DAYS })} level={2} actions={<Link to="/admin/security-events" className="btn btn--ghost btn--sm">{t("adminArea.common.open")}</Link>}>
          <SecurityTrend />
        </Card>
      ) : null}
    </Grid>
  );
}

function Tiles({ dashboard: d }: { readonly dashboard: Dashboard }): ReactNode {
  const { t, number } = useI18n();
  const released = d.apps_by_state["released"] ?? 0;
  const people = peoplePath();
  // Each figure says what it counts, so it can be compared with other screens
  // (the data flows count released apps only): UX-15.
  const security = [t("adminArea.overview.kpi.unacknowledged"), ...(d.unacknowledged_high > 0 ? [t("adminArea.overview.kpi.high", { count: number(d.unacknowledged_high) })] : [])].join(" · ");
  return (
    <Grid min="12rem">
      <Stat label={t("adminArea.overview.kpi.apps")} value={number(d.apps_total)} icon="boxes" to="/inventory" hint={t("adminArea.overview.kpi.appsHint", { released: number(released) })} />
      <Stat label={t("adminArea.overview.kpi.pendingReviews")} value={number(d.pending_reviews)} icon="git-pull-request" to="/reviews" {...(d.overdue_reviews > 0 ? { hint: t("adminArea.overview.kpi.overdue", { count: number(d.overdue_reviews) }), tone: "warning" as const } : {})} />
      <Stat
        label={t("adminArea.overview.kpi.expiring")}
        // `null` means fewer people than the minimum group size (k-anonymity
        // for the works council), including none: say so instead of a dash.
        value={d.expiring_qualifications === null ? t("adminArea.overview.kpi.belowK") : number(d.expiring_qualifications)}
        icon="graduation-cap"
        {...(people === undefined ? {} : { to: people })}
        hint={d.expiring_qualifications === null ? t("adminArea.overview.kpi.belowKHint") : t("adminArea.overview.kpi.expiringHint")}
      />
      <Stat
        label={t("adminArea.overview.kpi.frozenKilled")}
        value={number(d.frozen_apps + d.killed_apps)}
        icon="lock"
        to="/inventory?state=frozen"
        hint={t("adminArea.overview.kpi.frozenKilledHint", { frozen: number(d.frozen_apps), killed: number(d.killed_apps) })}
        {...(d.killed_apps > 0 ? { tone: "danger" as const } : {})}
      />
      <Stat label={t("adminArea.overview.kpi.security")} value={number(d.open_security_events)} icon="siren" to="/admin/security-events" hint={security} {...(d.unacknowledged_high > 0 ? { tone: "danger" as const } : {})} />
      <Stat label={t("adminArea.overview.kpi.killSwitches")} value={number(d.active_kill_switches)} icon="power" to="/admin/emergency-stop" {...(d.unconfirmed_kill_switches > 0 ? { tone: "warning" as const, hint: t("adminArea.overview.kpi.unconfirmed", { count: number(d.unconfirmed_kill_switches) }) } : {})} />
      <Stat label={t("adminArea.overview.kpi.inactive")} value={number(d.inactive_apps)} icon="history" to="/inventory?state=inactive" />
    </Grid>
  );
}

/** Required roles of the size profile (M9); absent until a profile exists on the server. */
function ProfileRolesTile(): ReactNode {
  const profile = useRead("adminProfile", []);
  return profile.data === undefined ? null : <RequiredRolesTile profile={profile.data} />;
}

function Overview(): ReactNode {
  const { t, dateTime } = useI18n();
  const can = useCan();
  const dashboard = useRead("adminDashboard", []);
  return (
    <>
      <PageHeader
        eyebrow={t("nav.sections.admin")}
        title={t("adminArea.overview.title")}
        intro={t("adminArea.overview.intro")}
        {...(dashboard.data === undefined ? {} : { meta: <span className="meta">{t("adminArea.common.asOf", { time: dateTime(dashboard.data.generated_at) })}</span> })}
      />
      {dashboard.isPending ? <LoadingBlock lines={6} /> : null}
      {dashboard.isError ? <ErrorState error={dashboard.error} onRetry={() => void dashboard.refetch()} /> : null}
      {dashboard.isSuccess ? (
        <div className="stack-lg">
          <Tiles dashboard={dashboard.data} />
          <NeedsAttention dashboard={dashboard.data} />
          <Charts dashboard={dashboard.data} />
          <ReviewCapacityCard />
          <ProfileRolesTile />
          {can("platformWrite") ? <EndAccessCard /> : null}
        </div>
      ) : null}
    </>
  );
}

export function OverviewPage(): ReactNode {
  const { t } = useI18n();
  return (
    <RequireCapability capability="adminRead" title={t("adminArea.overview.title")}>
      <Overview />
    </RequireCapability>
  );
}
