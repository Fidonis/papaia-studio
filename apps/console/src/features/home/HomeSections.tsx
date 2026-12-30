/**
 * The person's day on the overview: open tasks, their apps, newly shared
 * apps. Every section reads for itself and fails for itself with one calm
 * sentence and "Try again"; the others stay as they are.
 *
 * New apps are the "view app" items of the task list: Studio keeps one for
 * 14 days after an app was shared with the person, until they open it. An app
 * released for a team or for everyone makes no such item (ADR-0080), so new
 * and changed apps of the catalog the person has not used yet follow.
 */
import { type ReactNode, useId, useState } from "react";
import { Link } from "react-router";

import type { TaskListItem } from "../../api/contract02";
import { useRead } from "../../api/queries";
import { Button } from "../../components/Button";
import { Loading } from "../../components/Feedback";
import { useI18n } from "../../i18n";
import { runnerPath } from "../catalog/AppCard";
import { OwnDrafts } from "../catalog/OwnDrafts";
import { Due, hintsIn, kindOf, sourceIn, TaskLink, titleIn } from "../inbox/InboxPage";
import { cameFrom } from "../runner/wayBack";
import "../catalog/catalog.css";
import "../inbox/inbox.css";

const TASKS_SHOWN = 3;
const APPS_SHOWN = 8;
const NEW_SHOWN = 4;
/** How long an updated app counts as new in the fallback, like a shared one (14 days). */
const NEW_FOR_MS = 14 * 24 * 60 * 60 * 1000;
const NEW_APP = "app_view";

function Section({ title, more, children }: { readonly title: string; readonly more?: ReactNode; readonly children: ReactNode }): ReactNode {
  const id = useId();
  return (
    <section className="card card--pad-md stack-sm" aria-labelledby={id}>
      <div className="personal-strip__head">
        <h2 id={id} className="card__title">
          {title}
        </h2>
        {more}
      </div>
      {children}
    </section>
  );
}

/** One calm sentence instead of an error page; the rest of the overview goes on working. */
function Unavailable({ onRetry }: { readonly onRetry: () => void }): ReactNode {
  const { t } = useI18n();
  return (
    <p className="meta" role="status">
      {t("home.unavailable")}{" "}
      <Button variant="link" size="sm" onClick={onRetry}>
        {t("home.retry")}
      </Button>
    </p>
  );
}

interface AppTile {
  readonly id: string;
  readonly name: string;
  readonly to: string;
}

function AppTiles({ apps }: { readonly apps: readonly AppTile[] }): ReactNode {
  return (
    <ul className="personal-strip__list">
      {apps.map((app) => (
        <li key={app.id}>
          <Link to={app.to} state={cameFrom("overview")} className="personal-strip__app">
            <span className="personal-strip__mark" aria-hidden="true">
              {app.name.trim().slice(0, 1).toUpperCase() || "?"}
            </span>
            <span className="personal-strip__name">{app.name}</span>
          </Link>
        </li>
      ))}
    </ul>
  );
}

function TaskLine({ item }: { readonly item: TaskListItem }): ReactNode {
  const { t, locale } = useI18n();
  return (
    <li className="inbox-item">
      <div className="inbox-item__main">
        <TaskLink item={item} title={titleIn(item.title, locale)} from="overview" />
        <span className="meta">
          {sourceIn(item, locale)} · {t(`inbox.kinds.${kindOf(item.kind)}`)}
        </span>
      </div>
      <div className="inbox-item__due">
        <Due due={item.due_at} created={item.created_at} />
      </div>
    </li>
  );
}

/** The same count as in the other modules, and the three most urgent items. */
export function MyTasksSection(): ReactNode {
  const { t, tp, locale } = useI18n();
  const tasks = useRead("myTasks", []);
  const listed = tasks.data?.tasks ?? [];
  const urgent = listed.filter((item) => item.kind !== NEW_APP).slice(0, TASKS_SHOWN);
  const count = tasks.data?.count ?? 0;
  let summary = t("inbox.count", { count });
  if (count === 0) {
    // A module that did not answer may hold tasks: nobody may read "nothing" then.
    summary = t((tasks.data?.unavailable.length ?? 0) > 0 ? "home.tasks.noneReached" : "home.tasks.none");
  } else if (urgent.length === 0 && listed.length === count) {
    summary = tp("home.tasks.onlyNew", count);
  }
  return (
    <Section title={t("home.tasks.title")} more={<Link to="/tasks">{t("home.tasks.all")}</Link>}>
      {tasks.isPending ? <Loading /> : null}
      {tasks.isError ? <Unavailable onRetry={() => void tasks.refetch()} /> : null}
      {tasks.isSuccess ? (
        <>
          <p>{summary}</p>
          {urgent.length === 0 ? null : (
            <ul className="inbox-list">
              {urgent.map((item) => (
                <TaskLine key={`${item.source}/${item.id}`} item={item} />
              ))}
            </ul>
          )}
          {hintsIn(tasks.data, locale).map((hint) => (
            <p key={hint} className="meta">
              {hint}
            </p>
          ))}
        </>
      ) : null}
    </Section>
  );
}

/** Favourites first, then what was used last; each app once. */
export function MyAppsSection(): ReactNode {
  const { t } = useI18n();
  const lists = useRead("myAppLists", []);
  const seen = new Map([...(lists.data?.favourites ?? []), ...(lists.data?.recent ?? [])].map((app) => [app.id, app]));
  const apps = [...seen.values()].slice(0, APPS_SHOWN).map((app) => ({ id: app.id, name: app.name, to: runnerPath(app.slug) }));
  return (
    <Section title={t("home.apps.title")} more={<Link to="/catalog">{t("home.apps.all")}</Link>}>
      {lists.isPending ? <Loading /> : null}
      {lists.isError ? <Unavailable onRetry={() => void lists.refetch()} /> : null}
      {lists.isSuccess && apps.length === 0 ? <p>{t("home.apps.none")}</p> : null}
      {apps.length === 0 ? null : <AppTiles apps={apps} />}
      <OwnDrafts level={3} limit={4} />
    </Section>
  );
}

/** New and changed apps of the catalog the person has not used; `listed` are the names already shown above. */
function UpdatedApps({ listed = [] }: { readonly listed?: readonly string[] }): ReactNode {
  const { t } = useI18n();
  const catalog = useRead("catalog", [{}]);
  const lists = useRead("myAppLists", []);
  const [since] = useState(() => Date.now() - NEW_FOR_MS);
  if (catalog.isPending) return <Loading />;
  if (catalog.isError) return <Unavailable onRetry={() => void catalog.refetch()} />;
  const used = new Set([...(lists.data?.favourites ?? []), ...(lists.data?.recent ?? [])].map((app) => app.id));
  const apps = catalog.data.items
    .filter((app) => !used.has(app.id) && !listed.includes(app.name) && new Date(app.updated_at).getTime() >= since)
    .sort((a, b) => b.updated_at.localeCompare(a.updated_at))
    .slice(0, NEW_SHOWN)
    .map((app) => ({ id: app.id, name: app.name, to: runnerPath(app.slug) }));
  if (apps.length === 0) return listed.length === 0 ? <p>{t("home.new.none")}</p> : null;
  return (
    <>
      <p className="meta">{t("home.new.catalog")}</p>
      <AppTiles apps={apps} />
    </>
  );
}

export function NewAppsSection(): ReactNode {
  const { t, locale } = useI18n();
  const tasks = useRead("myTasks", []);
  const apps = (tasks.data?.tasks ?? []).flatMap((item) =>
    item.kind === NEW_APP && item.link?.kind === "studio" ? [{ id: item.id, name: item.subject ?? titleIn(item.title, locale), to: item.link.path }] : [],
  );
  let body: ReactNode = <Loading />;
  if (tasks.isError) body = <UpdatedApps />;
  else if (tasks.isSuccess) {
    body = (
      <>
        {apps.length === 0 ? null : <AppTiles apps={apps.slice(0, NEW_SHOWN)} />}
        <UpdatedApps listed={apps.map((app) => app.name)} />
      </>
    );
  }
  return <Section title={t("home.new.title")}>{body}</Section>;
}
