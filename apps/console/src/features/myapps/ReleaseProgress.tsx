/**
 * Where a version stands on its way to release: which approvals are missing,
 * which are there, until when, why a reviewer refused it and why the works
 * council holds it. The server names who may approve, never who decided.
 */
import type { ReactNode } from "react";

import { releaseWorksCouncilOf } from "../../api/contract02";
import type { Release } from "../../api/types";
import { approverText } from "../../components/Approval";
import { useI18n } from "../../i18n";

type Review = NonNullable<Release["review"]>;

/** Required roles without an approval, and those that have approved. */
export function approvalsOf(review: Review): { readonly open: readonly string[]; readonly done: readonly string[] } {
  const done = review.decisions.filter((d) => d.decision === "approve").map((d) => d.role);
  return { open: review.required_roles.filter((r) => !done.includes(r)), done };
}

/** "Still needed: … · Approved: … · Target: …" of an open review; `undefined` without one. */
export function useWaitingText(): (release: Release) => string | undefined {
  const tr = useI18n();
  const { t, list, date } = tr;
  return (release) => {
    const review = release.review;
    if (review?.status !== "open") return undefined;
    const names = (roles: readonly string[]): string => list(roles.map((r) => approverText(tr, review.entries, r)));
    const { open, done } = approvalsOf(review);
    return [
      open.length === 0 ? undefined : t("releaseProgress.waiting", { roles: names(open) }),
      done.length === 0 ? undefined : t("releaseProgress.done", { roles: names(done) }),
      t("releaseProgress.due", { date: date(review.due_at) }),
    ]
      .filter((x) => x !== undefined)
      .join(" · ");
  };
}

export function ReleaseProgress({ release }: { readonly release: Release }): ReactNode {
  const tr = useI18n();
  const { t } = tr;
  const waiting = useWaitingText()(release);
  const refusals = (release.review?.decisions ?? []).filter((d) => d.reason != null && d.reason !== "" && (d.decision === "reject" || d.decision === "changes"));
  const council = releaseWorksCouncilOf(release)?.reasons ?? [];
  return (
    <>
      {waiting === undefined ? null : <span className="meta">{waiting}</span>}
      {refusals.map((d) => (
        <span key={`${d.role}-${d.created_at}`} className="release-reason">
          {t(d.decision === "reject" ? "releaseProgress.rejected" : "releaseProgress.changes", { role: approverText(tr, release.review?.entries, d.role), reason: d.reason ?? "" })}
        </span>
      ))}
      {council.map((reason) => (
        <span key={reason} className="release-reason">
          {t("releaseProgress.councilReason", { reason })}
        </span>
      ))}
    </>
  );
}
