/**
 * Details of a catalog app in a side panel: purpose, accountability, reach,
 * risk tier and data class, each with a one-line explanation of what it
 * means for the person who opens the app. The panel only shows what the
 * catalog card already carries; it makes no extra request, so opening it
 * leaves no trace beyond the catalog read.
 */
import type { ReactNode } from "react";

import { asReleaseStatus } from "../../api/contract02";
import { asDataClass, asRiskTier, type CatalogApp } from "../../api/types";
import { LinkButton } from "../../components/Button";
import { DescriptionList } from "../../components/Card";
import { Drawer } from "../../components/Dialog";
import { AppStatusBadge, DataClassBadge, TierBadge } from "../../components/Governance";
import { useI18n } from "../../i18n";
import { runnerPath } from "./AppCard";
import { AppKindBadge, appKinds } from "./kinds";

export function AppDetailsDrawer({ app, onClose }: { readonly app: CatalogApp | undefined; readonly onClose: () => void }): ReactNode {
  const { t, label, date } = useI18n();
  if (app === undefined) {
    return <Drawer open={false} title="" onClose={onClose}>{null}</Drawer>;
  }
  const tier = asRiskTier(app.tier);
  const dataClass = asDataClass(app.data_class);
  return (
    <Drawer
      open
      title={app.name}
      description={app.description === "" ? t("browse.noDescription") : app.description}
      onClose={onClose}
      size="md"
      footer={
        <LinkButton to={runnerPath(app.slug)} variant="primary" icon="play">
          {t("browse.open")}
        </LinkButton>
      }
    >
      <div className="stack">
        <p className="btn-row">
          <AppStatusBadge status={app.status} />
          <TierBadge tier={app.tier} plain />
          <DataClassBadge value={dataClass} />
          {appKinds(app).map((kind) => (
            <AppKindBadge key={kind} kind={kind} />
          ))}
        </p>
        <DescriptionList
          items={[
            { term: t("browse.purpose"), value: app.purpose ?? t("dataSheet.notSet") },
            { term: t("browse.owner"), value: app.owner?.display_name ?? t("browse.noOwner") },
            { term: t("browse.team"), value: app.team === "" ? t("catalog.noTeam") : app.team },
            { term: t("browse.department"), value: app.department ?? "–" },
            { term: t("browse.reach"), value: label("reach", app.reach) },
            { term: t("browse.criticality"), value: app.criticality === null ? "–" : label("criticality", app.criticality) },
            { term: t("browse.version"), value: t("browse.versionOf", { version: app.release_number, date: date(app.updated_at) }) },
          ]}
        />
        <section aria-labelledby="app-details-meaning" className="stack">
          <h3 id="app-details-meaning">{t("browse.meaningTitle")}</h3>
          <p>{label("browse.statusMeaning", asReleaseStatus(app.status))}</p>
          {tier === null ? null : <p>{t(`browse.tierMeaning.${tier}`)}</p>}
          <p>{t("browse.classMeaning", { cls: t(`dataClass.${dataClass}`) })}</p>
          {appKinds(app).map((kind) => (
            <p key={kind}>{t(`catalogKind.${kind}Meaning`)}</p>
          ))}
          <p className="meta">{t("browse.protection")}</p>
        </section>
      </div>
    </Drawer>
  );
}
