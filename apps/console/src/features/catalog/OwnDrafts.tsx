/**
 * The person's own drafts in the catalog, the search and the overview (SK-9).
 *
 * The catalog answers released apps only; a draft that never went live is
 * found nowhere else than in "My apps". This list adds them, marked as
 * "Entwurf", from the person's own apps (`GET /apps`, first page), matched by
 * name against the search words. A draft that already has a live version is
 * in the catalog as that version and is not listed twice.
 */
import { type ReactNode, useId } from "react";
import { Link } from "react-router";

import { useSession } from "../../api/context";
import { useRead } from "../../api/queries";
import { LifecycleBadge } from "../../components/Governance";
import { useI18n } from "../../i18n";
import { builderPath, DRAFTS_PATH, isDraft } from "../myapps/MyAppsPage";

/** Lower case without accents, so "Ubergabe" finds "Übergabe". */
function folded(text: string): string {
  return text.normalize("NFD").replace(/\p{M}/gu, "").toLocaleLowerCase();
}

export interface OwnDraftsProps {
  /** Search words; every word must be part of the name. Empty: all drafts. */
  readonly query?: string;
  /** Most drafts shown; a link to all of them follows when there are more. */
  readonly limit?: number;
  /** Level of the list's heading (3 inside a section that has its own). */
  readonly level?: 2 | 3;
}

export function OwnDrafts({ query = "", limit = 6, level = 2 }: OwnDraftsProps): ReactNode {
  const { t } = useI18n();
  const id = useId();
  const session = useSession();
  const canBuild = session.user.qualification >= 1;
  const mine = useRead("myApps", [], { enabled: canBuild });
  if (!canBuild || !mine.isSuccess) return null;
  const words = folded(query).split(/\s+/u).filter((w) => w !== "");
  const drafts = mine.data.items.filter((app) => isDraft(app) && app.current_release_id == null && words.every((w) => folded(app.name).includes(w)));
  if (drafts.length === 0) return null;
  const Heading = level === 2 ? "h2" : "h3";
  return (
    <section className="stack-sm own-drafts" aria-labelledby={id}>
      <Heading id={id} className="catalog__results-title">
        {t("catalog.drafts.title")}
      </Heading>
      <ul className="own-drafts__list">
        {drafts.slice(0, limit).map((app) => (
          <li key={app.id}>
            <Link to={builderPath(app.id)}>{app.name}</Link> <LifecycleBadge state={app.state} />
          </li>
        ))}
      </ul>
      {drafts.length > limit || mine.data.next_page_token != null ? (
        <p>
          <Link to={DRAFTS_PATH}>{t("catalog.drafts.all")}</Link>
        </p>
      ) : null}
    </section>
  );
}
