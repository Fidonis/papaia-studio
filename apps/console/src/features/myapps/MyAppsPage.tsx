/**
 * "My apps": the apps the person owns or co-owns, with their lifecycle state,
 * risk tier, data class and audience, and entry points to the builder, the
 * version history and the management page. "Drafts" is a filter of this page
 * (`?filter=drafts`: apps without a release yet or waiting for review), not a
 * page of its own.
 *
 * The list comes from `GET /apps?view=mine`; the server decides ownership.
 * Paging uses opaque page tokens (spec §8), so the table pages forward and
 * back without a page count.
 */
import type { ReactNode } from "react";
import { Link, Navigate, useSearchParams } from "react-router";

import { useRead } from "../../api/queries";
import { asDataClass, type AppSummary } from "../../api/types";
import { LinkButton } from "../../components/Button";
import { type Column, DataTable } from "../../components/DataTable";
import { DropdownMenu } from "../../components/DropdownMenu";
import { DataClassBadge, LifecycleBadge, TierBadge } from "../../components/Governance";
import { PageHeader } from "../../components/PageHeader";
import { useI18n } from "../../i18n";
import { usePageTokens } from "../../lib/pageTokens";
import { WorksCouncilReleaseNote } from "../workscouncil/ReleaseNote";
import "./myapps.css";

/** Path of the management page of an app. */
export function managePath(appId: string, tab?: string): string {
  return `/apps/${encodeURIComponent(appId)}${tab === undefined ? "" : `?tab=${encodeURIComponent(tab)}`}`;
}

/** Path of the builder for an app, optionally with a file opened. */
export function builderPath(appId: string, file?: string): string {
  return `/build/${encodeURIComponent(appId)}${file === undefined ? "" : `?file=${encodeURIComponent(file)}`}`;
}

/** "My apps" filtered to drafts and apps in review. */
export const DRAFTS_PATH = "/apps?filter=drafts";

/** The old drafts page (`/drafts`) is a filter of "My apps" now. */
export function DraftsRedirect(): ReactNode {
  return <Navigate to={DRAFTS_PATH} replace />;
}

/** Apps without a release yet or waiting for review. */
export function isDraft(app: Pick<AppSummary, "state">): boolean {
  return app.state === "draft" || app.state === "in_review";
}

/**
 * Live version versus waiting version in one line: an app in review that
 * already has a live release keeps running the live one until approval.
 */
export function versionNote(app: Pick<AppSummary, "state" | "current_release_id">): "myApps.version.liveAndWaiting" | "myApps.version.firstWaiting" | undefined {
  if (app.state !== "in_review") return undefined;
  return app.current_release_id === null ? "myApps.version.firstWaiting" : "myApps.version.liveAndWaiting";
}

function VersionNote({ app }: { readonly app: AppSummary }): ReactNode {
  const { t } = useI18n();
  const note = versionNote(app);
  return note === undefined ? null : <span className="meta">{t(note)}</span>;
}

/** Whether an app has a release people can run. */
export function isRunnable(app: Pick<AppSummary, "state" | "current_release_id">): boolean {
  return app.current_release_id !== null && (app.state === "released" || app.state === "frozen" || app.state === "in_review");
}

function RowActions({ app }: { readonly app: AppSummary }): ReactNode {
  const { t } = useI18n();
  return (
    <DropdownMenu
      label={t("manage.actionsFor", { app: app.name })}
      items={[
        { id: "manage", label: t("manage.manage"), icon: "settings", to: managePath(app.id) },
        { id: "edit", label: t("myApps.edit"), icon: "pencil", to: builderPath(app.id) },
        { id: "versions", label: t("myApps.versions"), icon: "history", to: `/apps/${encodeURIComponent(app.id)}/versions` },
        ...(isRunnable(app) ? [{ id: "open", label: t("browse.open"), icon: "play" as const, to: `/a/${encodeURIComponent(app.slug)}` }] : []),
        { id: "sep", type: "separator" as const },
        { id: "owners", label: t("manage.tabs.owners"), icon: "users", to: managePath(app.id, "owners") },
        { id: "sharing", label: t("manage.tabs.sharing"), icon: "globe", to: managePath(app.id, "sharing") },
      ]}
    />
  );
}

export function MyAppsPage(): ReactNode {
  const { t, label, relativeTime } = useI18n();
  const pages = usePageTokens();
  const query = useRead("myApps", [pages.token]);
  const [search, setSearch] = useSearchParams();
  const drafts = search.get("filter") === "drafts";
  const rows = drafts ? query.data?.items.filter(isDraft) : query.data?.items;

  const columns: Column<AppSummary>[] = [
    {
      id: "name",
      header: t("myApps.name"),
      rowHeader: true,
      cell: (app) => (
        <span className="name-cell">
          <Link to={managePath(app.id)}>{app.name}</Link>
          <span className="meta">{app.slug}</span>
        </span>
      ),
      sortValue: (app) => app.name,
      filterValue: (app) => `${app.name} ${app.slug} ${app.team}`,
    },
    {
      id: "state",
      header: t("myApps.state"),
      cell: (app) => (
        <span className="stack-xs">
          <LifecycleBadge state={app.state} />
          <VersionNote app={app} />
          <WorksCouncilReleaseNote subject={app} />
        </span>
      ),
      sortValue: (app) => app.state,
    },
    { id: "tier", header: t("myApps.tier"), cell: (app) => <TierBadge tier={app.tier} />, sortValue: (app) => "GTHK".indexOf(app.tier ?? "") },
    {
      id: "class",
      header: t("browse.dataClass"),
      cell: (app) => (app.data_class === null ? "–" : <DataClassBadge value={asDataClass(app.data_class)} />),
      sortValue: (app) => app.data_class ?? "",
    },
    { id: "reach", header: t("browse.reach"), cell: (app) => label("reach", app.reach), sortValue: (app) => app.reach },
    {
      id: "used",
      header: t("manage.lastUsed"),
      cell: (app) => (app.last_used_at === null ? <span className="meta">{t("manage.neverUsed")}</span> : relativeTime(app.last_used_at)),
      sortValue: (app) => app.last_used_at ?? "",
    },
    { id: "actions", header: t("myApps.actions"), hideable: false, cell: (app) => <RowActions app={app} /> },
  ];

  return (
    <>
      <PageHeader
        title={t("myApps.title")}
        intro={t("myApps.intro")}
        actions={
          <LinkButton to="/build/new" variant="primary" icon="plus">
            {t("catalog.buildNew")}
          </LinkButton>
        }
      />
      <div className="myapps-filter" role="group" aria-label={t("myApps.filter.label")}>
        {(["all", "drafts"] as const).map((id) => (
          <button
            key={id}
            type="button"
            className="myapps-filter__item"
            aria-pressed={(id === "drafts") === drafts}
            onClick={() => {
              setSearch(id === "drafts" ? { filter: "drafts" } : {}, { replace: true });
            }}
          >
            {t(`myApps.filter.${id}`)}
          </button>
        ))}
      </div>
      <DataTable
        caption={drafts ? t("myApps.filter.draftsCaption") : t("myApps.title")}
        columns={columns}
        rows={rows}
        getRowId={(app) => app.id}
        loading={query.isPending}
        error={query.isError ? query.error : undefined}
        onRetry={() => void query.refetch()}
        filterable
        filterPlaceholder={t("manage.filterPlaceholder")}
        emptyTitle={drafts ? t("gallery.noDraftsTitle") : t("manage.emptyTitle")}
        emptyText={drafts ? t("gallery.noDrafts") : t("myApps.empty")}
        emptyIllustration="apps"
        {...(drafts ? {} : { emptySentence: t("empty.myApps") })}
        emptyAction={
          <LinkButton to="/build/new" variant={drafts ? "primary" : "secondary"} arrow={drafts}>
            {t("manage.startFromTemplate")}
          </LinkButton>
        }
        storageKey="my-apps"
        pagination={{
          page: pages.page,
          hasPrevious: pages.hasPrevious,
          hasNext: query.data?.next_page_token != null,
          onPrevious: pages.previous,
          onNext: () => {
            const next = query.data?.next_page_token;
            if (next != null) pages.next(next);
          },
          busy: query.isFetching,
        }}
      />
    </>
  );
}
