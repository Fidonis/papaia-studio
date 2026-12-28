/**
 * The platform's own lists a request covers beside the app stores (ADR-0100):
 * how many started and requested workflows, favourites and recent apps of the
 * person an approval copies or deletes. Numbers only.
 */
import type { ReactNode } from "react";

import type { SubjectRequestDetail } from "../../api/types";
import { Alert } from "../../components/Feedback";
import { useI18n } from "../../i18n";

const LISTS = ["flow_run_starts", "flow_enable_requests", "personal_apps", "approver_names"] as const;

/** Entries per list; an older control plane names none. */
export function listEntries(detail: SubjectRequestDetail): readonly { readonly table: (typeof LISTS)[number]; readonly entries: number }[] {
  const own = detail.own_lists ?? [];
  return LISTS.flatMap((table) => {
    const entries = own.find((list) => list.table === table)?.entries ?? 0;
    return entries > 0 ? [{ table, entries }] : [];
  });
}

export function OwnLists({ detail, erasure, done = false }: { readonly detail: SubjectRequestDetail; readonly erasure: boolean; /** The erasure is done: the numbers say what was deleted. */ readonly done?: boolean }): ReactNode {
  const { t, number } = useI18n();
  const lists = listEntries(detail);
  // The search recognised nobody, so the lists are not covered; an older request does not say.
  if (detail.matched_accounts === 0) {
    return (
      <Alert tone="warning" title={t("subjectLists.unknownTitle")}>
        <p>{t("subjectLists.unknown")}</p>
      </Alert>
    );
  }
  if (lists.length === 0) return null;
  return (
    <>
      <p>{t(done ? "privacy.erasedLists" : "subjectLists.intro")}</p>
      <ul>
        {lists.map(({ table, entries }) => (
          <li key={table}>
            {t(`subjectLists.${table}`)}: {number(entries)}
          </li>
        ))}
      </ul>
      {erasure && !done ? <p className="meta">{t("subjectLists.flowKeeps")}</p> : null}
    </>
  );
}
