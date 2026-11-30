/**
 * Where a draft from papaia Data came from (S-15, STU-16-A2/A3).
 *
 * The banner names the dataset, its version and the number of metrics and
 * leads back to Data. A block bound to a metric version shows the binding
 * read-only; it is changed in Data ("In Data ändern"), never in Studio, so
 * the figures stay Data's.
 */
import { classes } from "@papaia/kit";
import type { ReactNode } from "react";

import type { HandoverOrigin } from "../../api/gateway";
import { useRead } from "../../api/queries";
import { Alert } from "../../components/Feedback";
import { Icon } from "../../components/Icon";
import { useI18n } from "../../i18n";

/** Only `https:` addresses are offered as the way back (Data's schema requires it). */
export function safeReturnUrl(value: string | undefined): string | undefined {
  if (value === undefined) return undefined;
  try {
    return new URL(value).protocol === "https:" ? value : undefined;
  } catch {
    return undefined;
  }
}

/** The origin of an owner's draft; asked only when the draft binds metrics from Data. */
export function useHandoverOrigin(appId: string, enabled: boolean): HandoverOrigin | undefined {
  const query = useRead("handoverOrigin", [appId], { enabled: enabled && appId !== "", retry: false });
  return query.data;
}

/** Link back to Data (a new tab keeps the draft open). */
export function BackToData({ href, children }: { readonly href: string | undefined; readonly children: ReactNode }): ReactNode {
  const { t } = useI18n();
  const safe = safeReturnUrl(href);
  if (safe === undefined) return null;
  return (
    <a href={safe} target="_blank" rel="noopener noreferrer" className="btn btn--secondary btn--sm">
      {children} <Icon name="external-link" size={14} /> <span className={classes.srOnly}>{t("handover.binding.opensNewTab")}</span>
    </a>
  );
}

export function HandoverBanner({ origin }: { readonly origin: HandoverOrigin }): ReactNode {
  const { t, tp } = useI18n();
  return (
    <section aria-label={t("handover.banner.label")}>
      <Alert
        tone="info"
        title={tp("handover.banner.title", origin.metrics, { dataset: origin.dataset.id, version: origin.dataset.version })}
        actions={<BackToData href={origin.return_url}>{t("handover.back")}</BackToData>}
      >
        <p>{t("handover.banner.text")}</p>
      </Alert>
    </section>
  );
}

/** A block's binding to a metric version, read-only (STU-16-A3). */
export function DataBinding({ metric, origin }: { readonly metric: { readonly id: string; readonly version: number }; readonly origin: HandoverOrigin | undefined }): ReactNode {
  const { t } = useI18n();
  return (
    <div className="field stack-xs" data-testid="data-binding">
      <p className="field__label">{t("handover.binding.label")}</p>
      <p>{t("handover.binding.value", { metric: metric.id, version: metric.version })}</p>
      <p className="meta">{t("handover.binding.note")}</p>
      <div className="btn-row">
        <BackToData href={origin?.return_url}>{t("handover.binding.change")}</BackToData>
      </div>
    </div>
  );
}
