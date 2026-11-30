/**
 * Pagination controls.
 *
 * `Pagination` numbers pages for client-side lists. `TokenPagination` is for
 * server lists with opaque page tokens (spec §8), which only allow "previous"
 * and "next": the total number of pages is unknown by design.
 */
import type { ReactNode } from "react";

import { useI18n } from "../i18n";
import { cx } from "../lib/cx";
import { Icon } from "./Icon";

/** Page numbers to show: first, last, current ±1, with gaps as `null`. */
export function pageWindow(page: number, pages: number): (number | null)[] {
  const wanted = new Set([1, pages, page - 1, page, page + 1].filter((p) => p >= 1 && p <= pages));
  const sorted = [...wanted].sort((a, b) => a - b);
  const out: (number | null)[] = [];
  sorted.forEach((p, i) => {
    const prev = sorted[i - 1];
    if (prev !== undefined && p - prev > 1) out.push(null);
    out.push(p);
  });
  return out;
}

export function Pagination({ page, pages, onPage, label }: {
  readonly page: number;
  readonly pages: number;
  readonly onPage: (page: number) => void;
  /** Distinct name when several paginations are on one page (landmarks must be unique). */
  readonly label?: string;
}): ReactNode {
  const { t } = useI18n();
  return (
    <nav className="pagination" aria-label={label ?? t("ui.pagination.label")}>
      <button type="button" className="btn btn--ghost btn--sm" disabled={page <= 1} onClick={() => { onPage(page - 1); }}>
        <Icon name="chevron-left" />
        <span>{t("ui.pagination.previous")}</span>
      </button>
      <ul className="pagination__pages">
        {pageWindow(page, pages).map((p, i) =>
          p === null ? (
            <li key={`gap-${String(i)}`} aria-hidden="true" className="pagination__gap">
              …
            </li>
          ) : (
            <li key={p}>
              <button
                type="button"
                className={cx("btn btn--ghost btn--sm pagination__page", p === page && "is-current")}
                aria-current={p === page ? "page" : undefined}
                aria-label={t("ui.pagination.page", { page: p })}
                onClick={() => {
                  onPage(p);
                }}
              >
                {p}
              </button>
            </li>
          ),
        )}
      </ul>
      <button type="button" className="btn btn--ghost btn--sm" disabled={page >= pages} onClick={() => { onPage(page + 1); }}>
        <span>{t("ui.pagination.next")}</span>
        <Icon name="chevron-right" />
      </button>
    </nav>
  );
}

export interface TokenPaginationProps {
  readonly page: number;
  readonly hasPrevious: boolean;
  readonly hasNext: boolean;
  readonly onPrevious: () => void;
  readonly onNext: () => void;
  readonly busy?: boolean;
  readonly label?: string;
}

export function TokenPagination({ page, hasPrevious, hasNext, onPrevious, onNext, busy = false, label }: TokenPaginationProps): ReactNode {
  const { t } = useI18n();
  return (
    <nav className="pagination" aria-label={label ?? t("ui.pagination.label")}>
      <button type="button" className="btn btn--ghost btn--sm" disabled={!hasPrevious || busy} onClick={onPrevious}>
        <Icon name="chevron-left" />
        <span>{t("ui.pagination.previous")}</span>
      </button>
      <span className="pagination__current" aria-live="polite">
        {t("ui.pagination.page", { page })}
      </span>
      <button type="button" className="btn btn--ghost btn--sm" disabled={!hasNext || busy} onClick={onNext} aria-busy={busy || undefined}>
        <span>{t("ui.pagination.next")}</span>
        <Icon name="chevron-right" />
      </button>
    </nav>
  );
}
