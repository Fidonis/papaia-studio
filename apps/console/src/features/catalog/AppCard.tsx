/**
 * Catalog card: what an app does, who is accountable, how far it has been
 * reviewed (risk tier and status) and how sensitive its data is.
 *
 * Every value is computed by the server for the caller: the catalog only
 * lists apps the caller may open (spec §5.3), so a card never reveals an app
 * or a data source the person cannot use. That is also why the catalog has
 * no "request access" button: offering it for invisible apps would disclose
 * that they exist. Missing data access inside an app the person can open is
 * requested from the app's info panel in the runner.
 */
import { classes } from "@papaia/kit";
import type { ReactNode } from "react";
import { Link } from "react-router";

import { asDataClass, type CatalogApp } from "../../api/types";
import { Avatar } from "../../components/Avatar";
import { Button, LinkButton } from "../../components/Button";
import { Badge, Skeleton } from "../../components/Feedback";
import { AppStatusBadge, DataClassBadge, TierBadge } from "../../components/Governance";
import { useI18n } from "../../i18n";
import { useOnline } from "../../lib/hooks";
import { FavouriteButton, type Favourites } from "./favourites";
import { AppKindBadge, appKinds } from "./kinds";

export interface AppCardProps {
  readonly app: CatalogApp;
  readonly onDetails: (app: CatalogApp) => void;
  /** Star toggle (ADR-0063); without it the card has no star. */
  readonly favourites?: Favourites;
}

/** Deep link of an app in the runner. */
export function runnerPath(slug: string): string {
  return `/a/${encodeURIComponent(slug)}`;
}

export function AppCard({ app, onDetails, favourites }: AppCardProps): ReactNode {
  const { t, relativeTime } = useI18n();
  const online = useOnline();
  const owner = app.owner?.display_name ?? null;
  const headingId = `app-card-${app.id}`;
  return (
    <article className="app-card" aria-labelledby={headingId}>
      <div className="app-card__head">
        <span className="app-card__mark" aria-hidden="true">
          {app.name.trim().slice(0, 1).toUpperCase() || "?"}
        </span>
        <div className="app-card__titles">
          <h3 className="app-card__title" id={headingId}>
            <Link to={runnerPath(app.slug)}>{app.name}</Link>
          </h3>
          <p className="app-card__team">
            {app.department === null || app.department === app.team
              ? app.team === "" ? t("catalog.noTeam") : app.team
              : t("browse.teamDepartment", { team: app.team === "" ? t("catalog.noTeam") : app.team, department: app.department })}
          </p>
        </div>
        <AppStatusBadge status={app.status} />
      </div>
      <p className="app-card__description">{app.description === "" ? t("browse.noDescription") : app.description}</p>
      <ul className="app-card__facts" aria-label={t("browse.factsLabel", { app: app.name })}>
        {online ? null : (
          // App bundles are never cached: no app opens without a connection (ADR-0063).
          <li>
            <Badge tone="warning" icon="wifi-off">
              {t("device.offline.needsConnection")}
            </Badge>
          </li>
        )}
        <li>
          <TierBadge tier={app.tier} plain />
        </li>
        <li>
          <DataClassBadge value={asDataClass(app.data_class)} />
        </li>
        {appKinds(app).map((kind) => (
          <li key={kind}>
            <AppKindBadge kind={kind} />
          </li>
        ))}
      </ul>
      <div className="app-card__foot">
        <span className="app-card__owner">
          {owner === null ? (
            <span className="meta">{t("browse.noOwner")}</span>
          ) : (
            <>
              <Avatar name={owner} size="sm" decorative />
              <span>
                <span className={classes.srOnly}>{t("browse.ownerLabel")} </span>
                {owner}
              </span>
            </>
          )}
        </span>
        <span className="meta">{t("browse.versionUpdated", { version: app.release_number, when: relativeTime(app.updated_at) })}</span>
      </div>
      <div className="app-card__actions" data-tour="app-actions">
        <LinkButton to={runnerPath(app.slug)} variant="primary" size="sm" icon="play" aria-label={t("browse.openApp", { app: app.name })}>
          {t("browse.open")}
        </LinkButton>
        <Button
          size="sm"
          variant="ghost"
          icon="info"
          aria-label={t("browse.detailsOf", { app: app.name })}
          onClick={() => {
            onDetails(app);
          }}
        >
          {t("browse.details")}
        </Button>
        {favourites === undefined ? null : <FavouriteButton appId={app.id} appName={app.name} favourites={favourites} className="app-card__star" />}
      </div>
    </article>
  );
}

/** Placeholder card while the catalog loads (decorative; the page announces loading). */
export function AppCardSkeleton(): ReactNode {
  return (
    <div className="app-card app-card--skeleton" aria-hidden="true">
      <div className="app-card__head">
        <Skeleton circle width="2.5rem" height="2.5rem" />
        <div className="app-card__titles">
          <Skeleton width="60%" height="1rem" />
          <Skeleton width="40%" height="0.75rem" />
        </div>
      </div>
      <Skeleton width="100%" height="2.5rem" />
      <Skeleton width="50%" height="1.25rem" />
    </div>
  );
}
