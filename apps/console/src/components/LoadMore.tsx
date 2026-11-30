/**
 * "Load more" button for lists read with `usePagedQuery` (lib/pagedQuery);
 * renders nothing when the server has no further page.
 */
import type { ReactNode } from "react";

import { useI18n } from "../i18n";
import { Button } from "./Button";

export interface LoadMoreProps {
  readonly query: {
    readonly hasNextPage: boolean;
    readonly isFetchingNextPage: boolean;
    readonly fetchNextPage: () => Promise<unknown>;
  };
  /** Name of the list, added to the accessible name when several lists on one page can load more. */
  readonly label?: string;
}

export function LoadMore({ query, label }: LoadMoreProps): ReactNode {
  const { t } = useI18n();
  if (!query.hasNextPage) return null;
  return (
    <div className="btn-row">
      <Button busy={query.isFetchingNextPage} onClick={() => void query.fetchNextPage()} aria-label={label === undefined ? undefined : `${t("common.loadMore")}: ${label}`}>
        {t("common.loadMore")}
      </Button>
    </div>
  );
}
