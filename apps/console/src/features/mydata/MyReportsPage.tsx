/**
 * "My reports" (ADR-0063): the problem reports the signed-in person sent and
 * what happened to them. Only their own; the list shows status, app and
 * support code, never the message, and no app the person can no longer open
 * by name.
 */
import { classes } from "@papaia/kit";
import type { ReactNode } from "react";
import { Link } from "react-router";

import { useRead } from "../../api/queries";
import { Badge, EmptyState } from "../../components/Feedback";
import { PageHeader } from "../../components/PageHeader";
import { TableWrap } from "../../components/TableWrap";
import { useI18n } from "../../i18n";
import { QueryView } from "../admin/shared/ui";

export function MyReportsPage(): ReactNode {
  const { t, label, dateTime } = useI18n();
  const reports = useRead("myProblemReports", []);
  return (
    <>
      <PageHeader title={t("myReports.title")} intro={t("myReports.intro")} />
      <QueryView
        query={reports}
        isEmpty={(items) => items.length === 0}
        empty={<EmptyState title={t("myReports.emptyTitle")} illustration="empty">{t("myReports.empty")}</EmptyState>}
      >
        {(items) => (
          <TableWrap label={t("myReports.title")}>
            <table className="table">
              <caption className={classes.srOnly}>{t("myReports.title")}</caption>
              <thead>
                <tr>
                  <th scope="col">{t("myReports.app")}</th>
                  <th scope="col">{t("myReports.category")}</th>
                  <th scope="col">{t("myReports.sent")}</th>
                  <th scope="col">{t("myReports.status")}</th>
                  <th scope="col">{t("myReports.supportCode")}</th>
                </tr>
              </thead>
              <tbody>
                {items.map((item) => (
                  <tr key={item.id}>
                    <th scope="row">{item.app_name ?? <span className="meta">{t("myReports.appUnavailable")}</span>}</th>
                    <td>{label("report.categories", item.category)}</td>
                    <td>{dateTime(item.created_at)}</td>
                    <td>
                      {item.status === "resolved" ? (
                        <Badge tone="success" icon="check">
                          {t("myReports.resolved")}
                        </Badge>
                      ) : (
                        <Badge tone="info" icon="clock">
                          {t("myReports.open")}
                        </Badge>
                      )}
                    </td>
                    <td>
                      <code>{item.support_code}</code>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </TableWrap>
        )}
      </QueryView>
      <p className="meta">
        <Link to="/me/data">{t("myReports.toMyData")}</Link>
      </p>
    </>
  );
}
