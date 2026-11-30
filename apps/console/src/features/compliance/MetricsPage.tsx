/**
 * Aggregated metrics. Usage figures below the k-anonymity threshold arrive as
 * `null` from the server and are shown as "fewer than k" (spec §7, k ≥ 5).
 */
import { useQuery } from "@tanstack/react-query";
import type { ReactNode } from "react";

import { useApi } from "../../api/context";
import { RISK_TIERS } from "../../api/types";
import { EmptyState, ErrorState, Loading } from "../../components/Feedback";
import { TierBadge } from "../../components/Governance";
import { PageHeader } from "../../components/PageHeader";
import { useI18n } from "../../i18n";
import { TableWrap } from "../../components/TableWrap";

export function MetricsPage(): ReactNode {
  const { t, number, dateTime } = useI18n();
  const api = useApi();
  const query = useQuery({ queryKey: ["metrics"], queryFn: () => api.metrics() });
  return (
    <>
      <PageHeader title={t("metrics.title")} intro={t("metrics.intro")} />
      {query.isPending ? <Loading /> : null}
      {query.isError ? <ErrorState error={query.error} onRetry={() => void query.refetch()} /> : null}
      {query.isSuccess ? (
        <div className="stack">
          <p className="meta">{t("metrics.period", { period: dateTime(query.data.generated_at), k: query.data.k_min })}</p>
          <TableWrap label={t("metrics.byTier")}>
            <table className="table">
              <caption>{t("metrics.byTier")}</caption>
              <thead>
                <tr>
                  {RISK_TIERS.map((tier) => (
                    <th scope="col" key={tier}>
                      <TierBadge tier={tier} />
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                <tr>
                  {RISK_TIERS.map((tier) => (
                    <td key={tier}>{number(query.data.apps.by_tier[tier] ?? 0)}</td>
                  ))}
                </tr>
              </tbody>
            </table>
          </TableWrap>
          <dl className="dl">
            <dt>{t("metrics.openReviews")}</dt>
            <dd>{number(query.data.reviews.open)}</dd>
            <dt>{t("metrics.overdueReviews")}</dt>
            <dd>{number(query.data.reviews.overdue)}</dd>
            <dt>{t("metrics.withinSla")}</dt>
            <dd>{query.data.reviews.closed_within_sla_percent === null ? "–" : `${query.data.reviews.closed_within_sla_percent} %`}</dd>
            <dt>{t("metrics.legacyTools")}</dt>
            <dd>{number(query.data.legacy_tools.total)}</dd>
          </dl>
          {query.data.usage_last_30_days.length === 0 ? (
            <EmptyState>{t("metrics.noUsage")}</EmptyState>
          ) : (
            <TableWrap label={t("metrics.usage")}>
              <table className="table">
                <caption>{t("metrics.usage")}</caption>
                <thead>
                  <tr>
                    <th scope="col">{t("metrics.app")}</th>
                    <th scope="col">{t("metrics.activeUsers")}</th>
                  </tr>
                </thead>
                <tbody>
                  {query.data.usage_last_30_days.map((u, index) => (
                    <tr key={u.app ?? `app-${String(index)}`}>
                      <th scope="row">{u.app ?? "–"}</th>
                      <td>{u.max_daily_users === null ? t("metrics.belowKValue", { k: query.data.k_min }) : number(u.max_daily_users)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </TableWrap>
          )}
        </div>
      ) : null}
    </>
  );
}
