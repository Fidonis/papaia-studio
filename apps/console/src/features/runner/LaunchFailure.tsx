/**
 * Shown when an app cannot be launched.
 *
 * The control plane answers 404 for every app the person may not open:
 * unknown slugs, apps not shared with them, apps without an approved
 * release, archived apps (spec §5.3: never reveal resources the person
 * cannot see). The screen therefore lists the possible reasons together and
 * never says which one applies. Other failures (step-up, network, server)
 * use the shared error view with retry.
 */
import { type ReactNode, useEffect, useRef } from "react";

import { ApiError } from "../../api/http";
import { LinkButton } from "../../components/Button";
import { ErrorState } from "../../components/Feedback";
import { Illustration } from "../../components/Illustration";
import { useI18n } from "../../i18n";
import { focusFrameHeading, useFrameTitle } from "../../lib/frameHeader";
import { whyPath } from "../explainer/reasons";

export function LaunchFailure({ error, onRetry }: { readonly error: unknown; readonly onRetry: () => void }): ReactNode {
  const { t } = useI18n();
  const heading = useRef<HTMLHeadingElement>(null);
  const notFound = error instanceof ApiError && (error.status === 404 || error.status === 403);

  // Inside the kit frame the frame's heading carries the title (UXB-P11).
  const framed = useFrameTitle(t("runner.unavailable"));
  useEffect(() => {
    if (framed) {
      focusFrameHeading();
      return;
    }
    document.title = `${t("runner.unavailable")} – ${t("app.name")}`;
    heading.current?.focus();
  }, [framed, t]);

  return (
    <div id="main" className="runner__notice launch-failure">
      <Illustration name={notFound ? "locked" : "error"} />
      {framed ? null : (
        <h1 ref={heading} tabIndex={-1}>
          {t("runner.unavailable")}
        </h1>
      )}
      {notFound ? (
        <>
          <p>{t("frameUi.notFoundIntro")}</p>
          <ul>
            <li>{t("frameUi.notFoundReasons.link")}</li>
            <li>{t("frameUi.notFoundReasons.notShared")}</li>
            <li>{t("frameUi.notFoundReasons.notReleased")}</li>
            <li>{t("frameUi.notFoundReasons.archived")}</li>
          </ul>
          <p>{t("frameUi.notFoundNext")}</p>
        </>
      ) : (
        <ErrorState error={error} onRetry={onRetry} />
      )}
      <div className="btn-row">
        <LinkButton to="/catalog" variant="primary" icon="layout-grid">
          {t("runner.backToCatalog")}
        </LinkButton>
        <LinkButton to={whyPath("app_unavailable")} icon="circle-help">
          {t("frameUi.whyLink")}
        </LinkButton>
      </div>
    </div>
  );
}
