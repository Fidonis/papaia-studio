/**
 * Favourites and recently used apps (ADR-0063).
 *
 * Both lists are kept by the control plane for the signed-in person only
 * (`/me/apps`), so they follow the person to another device. The server
 * answers only apps the person can open now; "recently used" holds which
 * apps were opened last, never when or how often.
 */
import { classes } from "@papaia/kit";
import type { ReactNode } from "react";
import { Link } from "react-router";

import { useRead, useWrite } from "../../api/queries";
import { errorMessage } from "../../components/Feedback";
import { Icon } from "../../components/Icon";
import { useToast } from "../../components/Toasts";
import { useI18n } from "../../i18n";
import { cx } from "../../lib/cx";
import { runnerPath } from "./AppCard";

export interface Favourites {
  readonly isFavourite: (appId: string) => boolean;
  readonly toggle: (appId: string) => void;
  readonly busy: boolean;
}

/** The person's favourites and a toggle that stores the change on the server. */
export function useFavourites(): Favourites {
  const tr = useI18n();
  const toast = useToast();
  const lists = useRead("myAppLists", []);
  const onError = (error: unknown): void => {
    toast.show(errorMessage(tr, error), "danger");
  };
  const add = useWrite("addFavourite", { onError });
  const remove = useWrite("removeFavourite", { onError });
  const ids = new Set((lists.data?.favourites ?? []).map((item) => item.id));
  return {
    isFavourite: (appId) => ids.has(appId),
    toggle: (appId) => {
      if (ids.has(appId)) remove.mutate([appId]);
      else add.mutate([appId]);
    },
    busy: add.isPending || remove.isPending,
  };
}

export interface FavouriteButtonProps {
  readonly appId: string;
  readonly appName: string;
  readonly favourites: Favourites;
  readonly className?: string;
  /** Show the label next to the star (default: icon only, label for screen readers). */
  readonly withLabel?: boolean;
}

/**
 * Star toggle. One stable name ("Favourite: <app>") with `aria-pressed`, so a
 * screen reader announces the state instead of a label that flips. The star
 * is filled while the app is a favourite (not by colour alone).
 */
export function FavouriteButton({ appId, appName, favourites, className, withLabel = false }: FavouriteButtonProps): ReactNode {
  const { t } = useI18n();
  const on = favourites.isFavourite(appId);
  return (
    <button
      type="button"
      className={cx("btn", "btn--ghost", !withLabel && "btn--icon", "favourite-toggle", on && "is-on", className)}
      aria-pressed={on}
      disabled={favourites.busy}
      onClick={() => {
        favourites.toggle(appId);
      }}
    >
      <Icon name="star" />
      {withLabel ? (
        // The visible word starts the accessible name (WCAG 2.5.3 label in name).
        <span>
          {t("favourites.label")}
          <span className={classes.srOnly}>: {appName}</span>
        </span>
      ) : (
        <span className={classes.srOnly}>{t("favourites.toggle", { app: appName })}</span>
      )}
    </button>
  );
}

/** "Favourites" and "Recently used" strips at the top of the catalog; nothing when both are empty. */
export function PersonalStrips(): ReactNode {
  const { t } = useI18n();
  const lists = useRead("myAppLists", []);
  const clear = useWrite("clearRecentApps");
  const favourites = lists.data?.favourites ?? [];
  const recent = lists.data?.recent ?? [];
  if (favourites.length === 0 && recent.length === 0) return null;
  const strip = (id: string, title: string, items: typeof favourites, extra?: ReactNode): ReactNode =>
    items.length === 0 ? null : (
      <section className="personal-strip" aria-labelledby={id}>
        <div className="personal-strip__head">
          <h2 id={id} className="personal-strip__title">
            {title}
          </h2>
          {extra}
        </div>
        <ul className="personal-strip__list">
          {items.map((app) => (
            <li key={app.id}>
              <Link to={runnerPath(app.slug)} className="personal-strip__app">
                <span className="personal-strip__mark" aria-hidden="true">
                  {app.name.trim().slice(0, 1).toUpperCase() || "?"}
                </span>
                <span className="personal-strip__name">{app.name}</span>
              </Link>
            </li>
          ))}
        </ul>
      </section>
    );
  return (
    <div className="personal-strips">
      {strip("catalog-favourites", t("favourites.title"), favourites)}
      {strip(
        "catalog-recent",
        t("favourites.recentTitle"),
        recent,
        <button
          type="button"
          className="btn btn--link btn--sm"
          disabled={clear.isPending}
          onClick={() => {
            clear.mutate([]);
          }}
        >
          {t("favourites.clearRecent")}
        </button>,
      )}
    </div>
  );
}
