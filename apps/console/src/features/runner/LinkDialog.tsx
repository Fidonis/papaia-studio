/**
 * Confirmation for external links requested by an app (`ui.openLink`, ADR-0010).
 *
 * Apps cannot open windows themselves. The bridge applies the tenant link
 * policy; this dialog shows the user exactly where the link goes before
 * anything is opened, and opens confirmed links in a new tab without opener
 * and without referrer. Blocked links are explained, never opened.
 *
 * The dialog always shows the full address the app asked for next to the
 * address that will actually be opened, so the person sees what is dropped.
 * When the shell's label check (`flowGuard.ts`) narrowed or refused a link,
 * the dialog says why.
 *
 * The app's `reason` is app-controlled text: it is shown as a quote attributed
 * to the app, so it cannot pass as a platform message.
 */
import type { LinkRequest } from "@papaia-studio/sdk/bridge";
import type { ReactNode } from "react";

import { Button } from "../../components/Button";
import { Dialog } from "../../components/Dialog";
import { Alert } from "../../components/Feedback";
import { useI18n } from "../../i18n";
import type { GuardReason } from "./flowGuard";

export interface LinkDialogProps {
  /** The pending request, or `null` when no dialog is shown. */
  readonly request: LinkRequest | null;
  /** Set when the shell's label check narrowed or refused the link. */
  readonly guard?: GuardReason | undefined;
  readonly appName: string;
  /** Called with `true` when the user opened the link, `false` otherwise. */
  readonly onDone: (opened: boolean) => void;
  /** Opens a URL in a new tab; tests inject a fake. */
  readonly openWindow?: (url: string) => void;
}

/** Opens `url` in a new browsing context that cannot reach the shell. */
export function openExternal(url: string): void {
  // `noopener` severs `window.opener`, `noreferrer` drops the Referer header;
  // the shell's own Referrer-Policy is no-referrer as well.
  window.open(url, "_blank", "noopener,noreferrer");
}

export function LinkDialog({ request, guard, appName, onDone, openWindow = openExternal }: LinkDialogProps): ReactNode {
  const { t } = useI18n();
  const decision = request?.decision;
  const open = request !== null;
  const target = decision !== undefined && decision.decision !== "block" ? decision.url : null;
  const host = decision?.host ?? null;

  let title = t("runner.link.titleBlocked");
  if (decision?.decision === "allow") {
    title = t("runner.link.titleAllow");
  } else if (decision?.decision === "origin_only") {
    title = t("runner.link.titleOriginOnly");
  }

  const confirm = (): void => {
    if (target !== null) {
      openWindow(target);
      onDone(true);
    } else {
      onDone(false);
    }
  };

  return (
    <Dialog
      open={open}
      title={title}
      description={t("runner.link.intro", { app: appName })}
      onClose={() => {
        onDone(false);
      }}
      closeLabel={target === null ? t("common.close") : t("runner.link.cancel")}
      footer={
        target === null ? null : (
          <Button type="button" variant="primary" onClick={confirm}>
            {t("runner.link.open")}
          </Button>
        )
      }
    >
      {decision?.decision === "block" ? (
        <Alert tone="warning" title={t("runner.link.blocked")} live="polite">
          <p>
            {guard === "label_host" || guard === "label_wildcard"
              ? t("runner.link.blockedLabel", { host: host ?? "" })
              : host === null
                ? t("runner.link.blockedInvalid")
                : t("runner.link.blockedHost", { host })}
          </p>
        </Alert>
      ) : null}
      {decision?.decision === "origin_only" ? (
        <Alert tone="info" title={t("runner.link.originOnlyTitle")}>
          <p>{guard === "label_host" ? t("runner.link.originOnlyLabel") : t("runner.link.originOnly")}</p>
        </Alert>
      ) : null}
      {request !== null && (target !== null || host !== null) ? (
        <dl className="link-dialog__facts">
          {host === null ? null : (
            <>
              <dt>{t("runner.link.host")}</dt>
              <dd className="link-dialog__host">{host}</dd>
            </>
          )}
          {target === null ? null : (
            <>
              <dt>{t("runner.link.target")}</dt>
              <dd>
                <code className="link-dialog__url">{target}</code>
              </dd>
            </>
          )}
          {target === request.requested ? null : (
            <>
              <dt>{t("runner.link.requested")}</dt>
              <dd>
                <code className="link-dialog__url link-dialog__url--requested">{request.requested}</code>
              </dd>
            </>
          )}
        </dl>
      ) : null}
      {request?.reason !== undefined && request.reason !== "" ? (
        <figure className="link-dialog__reason">
          <blockquote>{request.reason}</blockquote>
          <figcaption>{t("runner.link.reasonBy", { app: appName })}</figcaption>
        </figure>
      ) : null}
    </Dialog>
  );
}
