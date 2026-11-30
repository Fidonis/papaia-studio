/**
 * The author's view of the works-council state of a release or app (contract
 * §4 M8): "Waiting for the works council until <date>" or "Objection raised
 * by the works council". Never names who objected; the server does not send it.
 */
import type { ReactNode } from "react";

import { releaseWorksCouncilOf } from "../../api/contract02";
import { Badge } from "../../components/Feedback";
import { useI18n } from "../../i18n";

export function WorksCouncilReleaseNote({ subject }: { readonly subject: unknown }): ReactNode {
  const { t, date } = useI18n();
  const wc = releaseWorksCouncilOf(subject);
  if (wc === null) return null;
  if (wc.status === "objected") {
    return <Badge tone="danger" icon="landmark">{t("myApps.release.wcObjection")}</Badge>;
  }
  if (wc.status === "open" || wc.status === "awaiting_decision") {
    return (
      <Badge tone="warning" icon="landmark">
        {wc.objection_deadline === null || wc.status === "awaiting_decision" ? t("myApps.release.wcPendingNoDate") : t("myApps.release.wcPending", { date: date(wc.objection_deadline) })}
      </Badge>
    );
  }
  return null;
}
