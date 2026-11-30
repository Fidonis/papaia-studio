/**
 * Catalog filters and their URL form.
 *
 * Filters live in the query string so that a search can be bookmarked,
 * shared in a chat and restored with the browser's back button. Only the
 * facets the server understands are read; anything else in the URL is
 * ignored, so a crafted link cannot smuggle parameters into the API call.
 */
import type { CatalogFilters } from "../../api/types";

/**
 * Facets of `GET /apps/catalog` the catalog offers, in display order. The
 * purpose is free text (whole sentences, in any language), so it is found by
 * the search instead of offered as a filter list (ADR-0063).
 */
export const FACETS = ["department", "team", "data_source", "data_class", "tier"] as const;
export type Facet = (typeof FACETS)[number];

export type CatalogQuery = Readonly<Record<"q" | Facet, string>>;

export const EMPTY_QUERY: CatalogQuery = { q: "", department: "", team: "", data_source: "", data_class: "", tier: "" };

/** Upper bound for the free-text search; longer input is cut, never sent. */
export const MAX_QUERY_LENGTH = 200;

/** Reads the filters from a query string. */
export function queryFrom(params: URLSearchParams): CatalogQuery {
  const read = (key: string): string => (params.get(key) ?? "").trim().slice(0, MAX_QUERY_LENGTH);
  return {
    q: read("q"),
    department: read("department"),
    team: read("team"),
    data_source: read("data_source"),
    data_class: read("data_class"),
    tier: read("tier"),
  };
}

/** Query string for `query`; empty values are omitted so URLs stay short. */
export function paramsFrom(query: CatalogQuery): URLSearchParams {
  const params = new URLSearchParams();
  for (const key of ["q", ...FACETS] as const) {
    if (query[key] !== "") params.set(key, query[key]);
  }
  return params;
}

/** API filters for `query` (without paging). */
export function apiFilters(query: CatalogQuery): CatalogFilters {
  const out: Record<string, string> = {};
  for (const key of ["q", ...FACETS] as const) {
    if (query[key] !== "") out[key] = query[key];
  }
  return out;
}

/** Facets that are set, in display order. */
export function activeFacets(query: CatalogQuery): readonly Facet[] {
  return FACETS.filter((f) => query[f] !== "");
}

/** Whether anything narrows the result. */
export function isFiltered(query: CatalogQuery): boolean {
  return query.q !== "" || activeFacets(query).length > 0;
}

export type SortOrder = "relevance" | "name" | "updated";

/** Debounce of search-as-you-type, in milliseconds. */
export const SEARCH_DEBOUNCE_MS = 300;

/**
 * Client-side order of the loaded cards. The server pages by search rank and
 * name, so `relevance` keeps the server's order.
 */
export function sortApps<T extends { readonly name: string; readonly updated_at: string }>(apps: readonly T[], order: SortOrder, locale: string): T[] {
  const copy = [...apps];
  if (order === "relevance") return copy;
  if (order === "updated") {
    return copy.sort((a, b) => b.updated_at.localeCompare(a.updated_at));
  }
  const collator = new Intl.Collator(locale, { sensitivity: "base" });
  return copy.sort((a, b) => collator.compare(a.name, b.name));
}
