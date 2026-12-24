/**
 * Screens shown outside the signed-in console: loading, sign-in, gateway
 * unreachable, invalid configuration and "not found".
 */
import { type ReactNode, useEffect } from "react";

import { Alert, StatePage } from "../../components/Feedback";
import { useI18n } from "../../i18n";
import { inFrame } from "../../lib/frame";
import { useFrameTitle } from "../../lib/frameHeader";
import { useSelfRetry } from "../runner/displayView";
import { readView } from "../runner/frame";

export function LoadingScreen(): ReactNode {
  const { t } = useI18n();
  return (
    <div id="main" className="runner__notice">
      <p role="status">{t("common.loading")}</p>
    </div>
  );
}

export function SignInScreen({ href, reason }: { readonly href: string; readonly reason: "signed_out" | "expired" }): ReactNode {
  const { t } = useI18n();
  // Inside the kit frame (a session that ended in an open tab) the frame's heading carries the title.
  const framed = useFrameTitle(t("auth.title"));
  useEffect(() => {
    if (!framed) document.title = `${t("auth.title")} – ${t("app.name")}`;
  }, [framed, t]);
  return (
    <div id="main" className="runner__notice">
      {framed ? null : <h1>{t("app.name")}</h1>}
      {reason === "expired" ? (
        <Alert tone="warning" live="polite">
          <p>{t("auth.expired")}</p>
        </Alert>
      ) : (
        <p>{t("auth.intro")}</p>
      )}
      {/* A plain link: sign-in is a top-level navigation through the gateway (OIDC + PKCE). */}
      <a className="btn btn--primary" href={href}>
        {t("auth.signIn")}
      </a>
    </div>
  );
}

export function GatewayFailureScreen({ onRetry }: { readonly onRetry: () => void }): ReactNode {
  const { t } = useI18n();
  const framed = useFrameTitle(t("auth.unreachableTitle"));
  useSelfRetry(readView(window.location.search).display, onRetry);
  return (
    <div id="main" className="runner__notice">
      {framed ? null : <h1>{t("app.name")}</h1>}
      <Alert tone="danger" title={t("auth.unreachableTitle")} live="assertive">
        <p>{t("auth.unreachable")}</p>
        <button type="button" className="btn btn--small" onClick={onRetry}>
          {t("common.retry")}
        </button>
      </Alert>
    </div>
  );
}

/**
 * Shown when `/config.json` is invalid. Bilingual and static because the
 * locale configuration itself may be what is broken.
 */
export function ConfigErrorScreen(): ReactNode {
  // Inside the kit frame the frame owns the page's one `h1` (UXB-P11).
  const Heading = inFrame() ? "h2" : "h1";
  return (
    <div id="main" className="runner__notice">
      <Heading lang="de">Konfigurationsfehler</Heading>
      <p lang="de">Die Plattform ist nicht korrekt eingerichtet. Bitte wenden Sie sich an die Verwaltung.</p>
      <h2 lang="en">Configuration error</h2>
      <p lang="en">The platform is not configured correctly. Please contact your administrators.</p>
    </div>
  );
}

/** Unknown console path: the kit's state page "Nicht gefunden oder nicht erlaubt" (pattern 8). */
export function NotFoundPage(): ReactNode {
  return <StatePage kind="not_found" />;
}
