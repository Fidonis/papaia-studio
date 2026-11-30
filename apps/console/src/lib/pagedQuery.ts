/**
 * "Load more" lists over page-token endpoints (spec §8).
 *
 * Control-plane lists return one page (50 rows by default) and a
 * `next_page_token`. A screen that reads only the first page silently drops
 * everything after it; this hook keeps every loaded page and says whether
 * more exist, so the screen can offer "Load more" (see `LoadMore`). Tables
 * that page back and forth use `usePageTokens` with `DataTable` instead.
 *
 * The query key must differ from the key of a plain read of the same
 * endpoint (an infinite query caches pages, not one page); start it with the
 * endpoint name so that mutations invalidate it together with the plain read.
 */
import { type InfiniteData, type QueryKey, useInfiniteQuery, type UseInfiniteQueryResult } from "@tanstack/react-query";

/** One page of a list endpoint. */
export interface TokenPage {
  readonly items: readonly unknown[];
  readonly next_page_token?: string | null;
}

/** Row type of a page type. */
export type RowOf<P extends TokenPage> = P["items"][number];

export type PagedQuery<P extends TokenPage> = UseInfiniteQueryResult<InfiniteData<P, string>> & {
  /** Rows of every page loaded so far, in server order. */
  readonly items: readonly RowOf<P>[];
};

export interface PagedQueryOptions {
  readonly enabled?: boolean;
  readonly staleTime?: number;
  readonly refetchInterval?: number;
}

export function usePagedQuery<P extends TokenPage>(
  queryKey: QueryKey,
  fetchPage: (pageToken: string | undefined) => Promise<P>,
  options: PagedQueryOptions = {},
): PagedQuery<P> {
  const query = useInfiniteQuery({
    queryKey,
    queryFn: ({ pageParam }) => fetchPage(pageParam === "" ? undefined : pageParam),
    initialPageParam: "",
    getNextPageParam: (last: P) => last.next_page_token ?? undefined,
    ...options,
  });
  const items: RowOf<P>[] = query.data?.pages.flatMap((p) => p.items) ?? [];
  return { ...query, items } as PagedQuery<P>;
}
