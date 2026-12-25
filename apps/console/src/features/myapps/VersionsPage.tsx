/**
 * Version history of one app, in the style of document libraries: date, who,
 * note, the before/after comparison and "restore".
 *
 * Restoring never rewrites history (spec principle 8): it creates a new commit
 * with the old content, authored by the person who clicked "restore". If the
 * restored content changes capabilities, the next publish request goes
 * through review like any other change.
 *
 * Released versions (spec S-12, STU-10) are listed below the history: a
 * released version can be compared with the running one, downloaded as a ZIP
 * archive and restored as a new release. A restored version that needs more
 * rights than the running one waits for a review; the page says so.
 *
 * Download and restore are owner actions (the server refuses everyone else);
 * compliance readers and inventory admins, who may read the history, see a
 * note instead of buttons that would fail.
 */
import { classes } from "@papaia/kit";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { type ReactNode, useEffect, useState } from "react";
import { useParams } from "react-router";

import { useApi } from "../../api/context";
import { invalidate, queryKey, useRead } from "../../api/queries";
import type { Commit, Release } from "../../api/types";
import { Button, LinkButton } from "../../components/Button";
import { Dialog } from "../../components/Dialog";
import { DiffView } from "../../components/DiffView";
import { Alert, Badge, EmptyState, EmptyView, ErrorState, Loading } from "../../components/Feedback";
import { TextField } from "../../components/Form";
import { CapabilityDiffList, LifecycleBadge } from "../../components/Governance";
import { LoadMore } from "../../components/LoadMore";
import { PageHeader } from "../../components/PageHeader";
import { useToast } from "../../components/Toasts";
import { useI18n } from "../../i18n";
import { usePagedQuery } from "../../lib/pagedQuery";
import { TableWrap } from "../../components/TableWrap";
import { ReleaseProgress } from "./ReleaseProgress";
import "./myapps.css";

function CompareDialog({ appId, commit, onClose }: { readonly appId: string; readonly commit: Commit | undefined; readonly onClose: () => void }): ReactNode {
  const { t, dateTime, label } = useI18n();
  const api = useApi();
  const diff = useQuery({
    queryKey: queryKey("commitDiff", appId, commit?.sha ?? ""),
    queryFn: () => api.commitDiff(appId, commit?.sha ?? ""),
    enabled: commit !== undefined,
  });
  return (
    <Dialog
      open={commit !== undefined}
      onClose={onClose}
      title={t("versions.compareTitle")}
      {...(commit === undefined ? {} : { description: t("versions.compareIntro", { date: dateTime(commit.created_at), who: label("versions.via", commit.via) }) })}
    >
      {diff.isPending ? <Loading /> : null}
      {diff.isError ? <ErrorState error={diff.error} /> : null}
      {diff.isSuccess ? <DiffView files={diff.data.files} /> : null}
    </Dialog>
  );
}

function RestoreDialog({ appId, commit, onClose }: { readonly appId: string; readonly commit: Commit | undefined; readonly onClose: () => void }): ReactNode {
  const { t, dateTime } = useI18n();
  const api = useApi();
  const toast = useToast();
  const client = useQueryClient();
  const [note, setNote] = useState("");
  const restore = useMutation({
    mutationFn: () => api.restoreCommit(appId, commit?.sha ?? "", note.trim()),
    onSuccess: async () => {
      toast.show(t("versions.restored"), "success");
      setNote("");
      onClose();
      await invalidate(client, "restoreCommit");
    },
  });
  return (
    <Dialog
      open={commit !== undefined}
      onClose={onClose}
      title={t("versions.restoreTitle")}
      {...(commit === undefined ? {} : { description: t("versions.restoreIntro", { date: dateTime(commit.created_at) }) })}
      footer={
        <Button
          variant="primary"
          busy={restore.isPending}
          onClick={() => {
            restore.mutate();
          }}
        >
          {t("versions.restore")}
        </Button>
      }
    >
      <p>{t("versions.restoreExplain")}</p>
      <TextField label={t("versions.note")} hint={t("versions.noteHint")} value={note} onChange={setNote} />
      {restore.isError ? <ErrorState error={restore.error} triggered /> : null}
    </Dialog>
  );
}

function ReleaseCell({ release }: { readonly release: Release | undefined }): ReactNode {
  if (release === undefined) return "–";
  return (
    <>
      v{release.number} <LifecycleBadge state={release.status === "approved" && release.promoted_at !== null ? "released" : release.status} />
    </>
  );
}

function ReleaseCompareDialog({ appId, base, current, onClose }: { readonly appId: string; readonly base: Release | undefined; readonly current: string | null; readonly onClose: () => void }): ReactNode {
  const { t } = useI18n();
  const api = useApi();
  const otherId = current ?? "";
  const compared = useQuery({
    queryKey: queryKey("compareReleases", appId, base?.id ?? "", otherId),
    queryFn: () => api.compareReleases(appId, base?.id ?? "", otherId),
    enabled: base !== undefined && otherId !== "",
  });
  const title = compared.isSuccess
    ? t("versions.compareReleaseTitle", { from: String(compared.data.from_number), to: String(compared.data.to_number) })
    : t("versions.compareTitle");
  return (
    <Dialog open={base !== undefined} onClose={onClose} title={title}>
      {compared.isPending ? <Loading /> : null}
      {compared.isError ? <ErrorState error={compared.error} /> : null}
      {compared.isSuccess ? (
        <>
          <h3>{t("versions.changesLabel")}</h3>
          <CapabilityDiffList changes={compared.data.changes} label={t("versions.changesLabel")} />
          <h3>{t("versions.filesLabel")}</h3>
          {compared.data.files.length === 0 ? (
            <EmptyState>{t("codeDiff.empty")}</EmptyState>
          ) : (
            <ul className="change-list" aria-label={t("versions.filesLabel")}>
              {compared.data.files.map((file) => (
                <li key={file.path}>
                  <Badge tone={file.op === "added" ? "warning" : file.op === "removed" ? "neutral" : "info"}>{t(`diff.op.${file.op}`)}</Badge>
                  <code>{file.path}</code>
                </li>
              ))}
            </ul>
          )}
        </>
      ) : null}
    </Dialog>
  );
}

function ReleaseRestoreDialog({ appId, release, onClose, onRestored }: { readonly appId: string; readonly release: Release | undefined; readonly onClose: () => void; readonly onRestored: (from: Release, restored: Release) => void }): ReactNode {
  const { t } = useI18n();
  const api = useApi();
  const client = useQueryClient();
  const number = String(release?.number ?? "");
  const restore = useMutation({
    mutationFn: () => api.restoreRelease(appId, release?.id ?? ""),
    onSuccess: async (restored) => {
      if (release !== undefined) onRestored(release, restored);
      onClose();
      await invalidate(client, "restoreRelease");
    },
  });
  return (
    <Dialog
      open={release !== undefined}
      onClose={onClose}
      title={t("versions.restoreReleaseTitle", { number })}
      footer={
        <Button
          variant="primary"
          busy={restore.isPending}
          onClick={() => {
            restore.mutate();
          }}
        >
          {t("versions.restore")}
        </Button>
      }
    >
      <p>{t("versions.restoreReleaseExplain", { number })}</p>
      {restore.isError ? <ErrorState error={restore.error} triggered /> : null}
    </Dialog>
  );
}

interface RestoreOutcome {
  readonly from: number;
  readonly to: number;
  readonly waits: boolean;
}

function ReleasedVersions({ appId, current, releases, owner }: { readonly appId: string; readonly current: string | null; readonly releases: readonly Release[]; readonly owner: boolean }): ReactNode {
  const { t, dateTime } = useI18n();
  const api = useApi();
  const [compare, setCompare] = useState<Release | undefined>();
  const [restore, setRestore] = useState<Release | undefined>();
  const [outcome, setOutcome] = useState<RestoreOutcome | undefined>();
  const numberOf = new Map(releases.map((r) => [r.id, r.number]));
  if (releases.length === 0) return null;
  return (
    <section className="stack">
      <h2>{t("versions.releasedTitle")}</h2>
      <p className="meta">{t("versions.releasedIntro")}</p>
      {owner ? null : <p className="meta">{t("versions.ownersOnly")}</p>}
      {outcome === undefined ? null : outcome.waits ? (
        <Alert tone="warning" live="polite">
          {t("versions.restoredNeedsReview")}
        </Alert>
      ) : (
        <Alert tone="success" live="polite">
          {t("versions.restoredRunning", { from: String(outcome.from), to: String(outcome.to) })}
        </Alert>
      )}
      <TableWrap label={t("versions.releasedTitle")}>
        <table className="table">
          <caption className={classes.srOnly}>{t("versions.releasedTitle")}</caption>
          <thead>
            <tr>
              <th scope="col">{t("versions.version")}</th>
              <th scope="col">{t("versions.date")}</th>
              <th scope="col">{t("versions.state")}</th>
              <th scope="col">{t("myApps.actions")}</th>
            </tr>
          </thead>
          <tbody>
            {releases.map((release) => {
              const number = String(release.number);
              const running = release.id === current;
              const origin = release.restored_from_release_id == null ? undefined : numberOf.get(release.restored_from_release_id);
              return (
                <tr key={release.id}>
                  <th scope="row">
                    {t("versions.versionNumber", { number })}
                    {origin === undefined ? null : <span className="meta"> {t("versions.restoredFrom", { number: String(origin) })}</span>}
                  </th>
                  <td>{dateTime(release.created_at)}</td>
                  <td>
                    {running ? (
                      <Badge tone="success" dot>
                        {t("versions.running")}
                      </Badge>
                    ) : (
                      <LifecycleBadge state={release.status === "approved" && release.promoted_at !== null ? "released" : release.status} />
                    )}
                    <span className="stack-xs">
                      <ReleaseProgress release={release} />
                    </span>
                  </td>
                  <td>
                    <span className="btn-row">
                      {running || current === null ? null : (
                        <Button
                          small
                          onClick={() => {
                            setCompare(release);
                          }}
                          aria-label={t("versions.compareRelease", { number })}
                        >
                          {t("versions.compareShort")}
                        </Button>
                      )}
                      {owner ? (
                        <a className="btn btn--secondary btn--sm" href={api.releaseArchiveUrl(appId, release.id)} download title={t("versions.downloadHint")} aria-label={t("versions.downloadAt", { number })}>
                          {t("versions.download")}
                        </a>
                      ) : null}
                      {!owner || running || release.status !== "approved" ? null : (
                        <Button
                          small
                          onClick={() => {
                            setRestore(release);
                          }}
                          aria-label={t("versions.restoreRelease", { number })}
                        >
                          {t("versions.restore")}
                        </Button>
                      )}
                    </span>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </TableWrap>
      <ReleaseCompareDialog
        appId={appId}
        base={compare}
        current={current}
        onClose={() => {
          setCompare(undefined);
        }}
      />
      <ReleaseRestoreDialog
        appId={appId}
        release={restore}
        onClose={() => {
          setRestore(undefined);
        }}
        onRestored={(from, restored) => {
          setOutcome({ from: from.number, to: restored.number, waits: restored.status === "pending_review" });
        }}
      />
    </section>
  );
}

export function VersionsPage(): ReactNode {
  const { appId = "" } = useParams();
  const { t, dateTime, label } = useI18n();
  const api = useApi();
  const app = useRead("app", [appId]);
  const me = useRead("me", []);
  const owners = useRead("owners", [appId]);
  // Owner actions appear once both reads confirm the viewer is an owner.
  const owner = me.data !== undefined && owners.data !== undefined && [owners.data.accountable, owners.data.deputy].includes(me.data.sub);
  // Newest first: the first row is the current version.
  const query = usePagedQuery(["commits", appId, "history"], (pageToken) => api.commits(appId, pageToken, "desc"));
  const commits = query.items;
  // Which commits became releases. Releases are read newest first as well and
  // followed page by page until they reach back to the oldest loaded commit.
  const releases = usePagedQuery(["releases", appId, "history"], (pageToken) => api.releases(appId, pageToken, "desc"));
  const releaseOf = new Map(releases.items.map((r) => [r.commit_sha, r]));
  const oldestCommit = commits.at(-1)?.created_at;
  const oldestRelease = releases.items.at(-1)?.created_at;
  const releasesBehind = oldestCommit !== undefined && oldestRelease !== undefined && Date.parse(oldestRelease) > Date.parse(oldestCommit);
  const { hasNextPage: moreReleases, isFetching: fetchingReleases, fetchNextPage: nextReleases } = releases;
  useEffect(() => {
    if (releasesBehind && moreReleases && !fetchingReleases) void nextReleases();
  }, [releasesBehind, moreReleases, fetchingReleases, nextReleases]);
  const [compare, setCompare] = useState<Commit | undefined>();
  const [restore, setRestore] = useState<Commit | undefined>();

  return (
    <>
      <PageHeader
        title={t("versions.title")}
        intro={t("versions.intro")}
        breadcrumbs={[
          { label: t("myApps.title"), to: "/apps" },
          { label: app.data?.name ?? "…", to: `/apps/${encodeURIComponent(appId)}` },
          { label: t("versions.title") },
        ]}
      />
      {query.isPending ? <Loading /> : null}
      {query.isError ? <ErrorState error={query.error} onRetry={() => void query.refetch()} /> : null}
      {query.isSuccess && commits.length === 0 ? (
        <EmptyView
          sentence={t("empty.versions")}
          icon="history"
          action={
            <LinkButton to={`/build/${encodeURIComponent(appId)}`} variant="secondary">
              {t("empty.versionsAction")}
            </LinkButton>
          }
        />
      ) : null}
      {commits.length > 0 ? (
        <TableWrap label={t("versions.title")}>
          <table className="table">
            <caption className={classes.srOnly}>{t("versions.title")}</caption>
            <thead>
              <tr>
                <th scope="col">{t("versions.date")}</th>
                <th scope="col">{t("versions.who")}</th>
                <th scope="col">{t("versions.note")}</th>
                <th scope="col">{t("versions.release")}</th>
                <th scope="col">{t("myApps.actions")}</th>
              </tr>
            </thead>
            <tbody>
              {commits.map((commit, index) => (
                <tr key={commit.sha}>
                  <th scope="row">{dateTime(commit.created_at)}</th>
                  <td>
                    <span className="meta">{label("versions.via", commit.via)}</span>
                  </td>
                  <td>{commit.message === "" ? <span className="meta">{t("versions.noNote")}</span> : commit.message}</td>
                  <td>
                    <ReleaseCell release={releaseOf.get(commit.sha)} />
                  </td>
                  <td>
                    <span className="btn-row">
                      <Button
                        small
                        onClick={() => {
                          setCompare(commit);
                        }}
                        aria-label={t("versions.compareAt", { date: dateTime(commit.created_at) })}
                      >
                        {t("versions.compare")}
                      </Button>
                      {index === 0 ? (
                        <span className="meta">{t("versions.current")}</span>
                      ) : !owner ? null : (
                        <Button
                          small
                          onClick={() => {
                            setRestore(commit);
                          }}
                          aria-label={t("versions.restoreAt", { date: dateTime(commit.created_at) })}
                        >
                          {t("versions.restore")}
                        </Button>
                      )}
                    </span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </TableWrap>
      ) : null}
      <LoadMore query={query} />
      <ReleasedVersions appId={appId} current={app.data?.current_release_id ?? null} releases={releases.items} owner={owner} />
      <CompareDialog
        appId={appId}
        commit={compare}
        onClose={() => {
          setCompare(undefined);
        }}
      />
      <RestoreDialog
        appId={appId}
        commit={restore}
        onClose={() => {
          setRestore(undefined);
        }}
      />
    </>
  );
}
