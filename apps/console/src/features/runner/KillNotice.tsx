/**
 * Plain-language notice shown instead of an app that a kill switch covers
 * (spec §6.5). It never names the switched-off resource (spec §5.3); the
 * support code lets the helpdesk find the switch.
 */
import { type ReactNode, useEffect, useRef } from "react";

import { LinkButton } from "../../components/Button";
import { useI18n } from "../../i18n";
import { whyPath } from "../explainer/reasons";

export interface KillNoticeProps {
  readonly appName: string;
  readonly supportCode: string | null;
  readonly onReportProblem: () => void;
}

export function KillNotice({ appName, supportCode, onReportProblem }: KillNoticeProps): ReactNode {
  const tr = useI18n();
  const heading = useRef<HTMLHeadingElement>(null);

  // The notice may replace a running app; move focus so keyboard and screen
  // reader users notice the change (WCAG 4.1.3 / 3.2).
  useEffect(() => {
    heading.current?.focus();
  }, []);

  return (
    <div className="runner__notice" role="alert">
      <h2 ref={heading} tabIndex={-1}>
        {tr.t("runner.killed.title", { app: appName })}
      </h2>
      <p>{tr.core("policy.killed")}</p>
      <p>{tr.t("runner.killed.dataSafe")}</p>
      {supportCode === null ? null : <p className="meta">{tr.t("errors.supportCode", { code: supportCode })}</p>}
      <div className="btn-row">
        <LinkButton to="/catalog" variant="primary">
          {tr.t("runner.backToCatalog")}
        </LinkButton>
        <button type="button" className="btn" onClick={onReportProblem}>
          {tr.t("runner.reportProblem")}
        </button>
        <LinkButton to={whyPath("killed")} variant="ghost">
          {tr.t("frameUi.whyLink")}
        </LinkButton>
      </div>
    </div>
  );
}
