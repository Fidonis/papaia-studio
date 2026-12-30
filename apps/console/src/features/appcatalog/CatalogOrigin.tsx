/**
 * Where an app taken over from a catalog came from (ADR-0116): catalog,
 * version, and whether the shown version still has the catalog's files.
 * Self-contained, so the app's page and the review page each use it with
 * one line. Apps that did not come from a catalog show nothing (the server
 * answers 404).
 *
 * On the app's page the owners can bring a newer catalog version in: it
 * becomes one commit on the draft, shown with its diff under "Versions"; the
 * checks run again and nothing goes live on its own.
 */
import type { ReactNode } from "react";
import { Link } from "react-router";

import { useRead, useWrite } from "../../api/queries";
import { Button } from "../../components/Button";
import { Badge, ErrorState } from "../../components/Feedback";
import { useToast } from "../../components/Toasts";
import { useI18n } from "../../i18n";

export interface CatalogOriginProps {
  readonly appId: string;
  /** The version to compare with what came from the catalog; default the draft. */
  readonly commit?: string;
  /** Offer applying an update (the app's page, for its owners). */
  readonly canUpdate?: boolean;
}

export function CatalogOriginBlock({ appId, commit, canUpdate = false }: CatalogOriginProps): ReactNode {
  const { t } = useI18n();
  const toast = useToast();
  const origin = useRead("catalogOrigin", commit === undefined ? [appId] : [appId, commit], { retry: false });
  const update = useWrite("updateFromCatalog", {
    onSuccess: () => {
      toast.show(t("appCatalog.origin.updated"), "info");
    },
  });
  const data = origin.data;
  if (data === undefined) return null;
  return (
    <section className="card stack-sm" aria-labelledby={`catalog-origin-${appId}`}>
      <h2 id={`catalog-origin-${appId}`}>{t("appCatalog.origin.title")}</h2>
      <p>
        {t("appCatalog.origin.from", { catalog: data.catalog_name, version: data.version })}{" "}
        <Badge tone={data.modified ? "warning" : "success"}>{t(data.modified ? "appCatalog.origin.adapted" : "appCatalog.origin.unchanged")}</Badge>
      </p>
      <p className="meta">
        {t("appCatalog.origin.hash")} <code>{data.bundle_sha256.slice(0, 16)}</code>
      </p>
      {data.update_available && data.latest_version != null ? (
        <div className="stack-sm">
          <p>
            <Badge tone="info">{t("appCatalog.updateAvailable")}</Badge> {t("appCatalog.origin.newer", { version: data.latest_version })}
          </p>
          {canUpdate ? (
            <>
              <p className="meta">{t("appCatalog.origin.updateHint")}</p>
              <div className="btn-row">
                <Button
                  busy={update.isPending}
                  onClick={() => {
                    update.mutate([appId]);
                  }}
                >
                  {t("appCatalog.origin.apply", { version: data.latest_version })}
                </Button>
                <Link to={`/apps/${appId}/versions`}>{t("appCatalog.origin.versions")}</Link>
              </div>
            </>
          ) : null}
        </div>
      ) : null}
      {update.isError ? <ErrorState error={update.error} triggered /> : null}
    </section>
  );
}
