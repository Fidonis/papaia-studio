/**
 * Catalog: find released apps by text and facets (department, team, data
 * source, data class, risk tier).
 *
 * - The search runs while the person types (debounced) and is word-based on
 *   the server (ADR-0063): any word order, umlauts and hyphens folded, typos
 *   tolerated, name hits first. When nothing is found, the page offers a
 *   "did you mean …" built from the visible apps' own words, and tips.
 * - Filters live in the URL (see `filters.ts`), so a search can be shared.
 * - The server answers only apps the caller may open; facet values are
 *   computed over those apps, so the filter lists cannot reveal other apps.
 * - When a person who may build searches and finds apps, a duplicate hint
 *   points out that one of them may already do the job before they start a
 *   new one (avoids shadow copies). The "new app" flow repeats the check
 *   against the purpose they type (`/apps/similar`).
 */
import { classes } from "@papaia/kit";
import { useInfiniteQuery } from "@tanstack/react-query";
import { type SubmitEvent, type ReactNode, useEffect, useId, useRef, useState } from "react";
import { useSearchParams } from "react-router";

import { useApi, useSession } from "../../api/context";
import { staleTimeOf, useRead } from "../../api/queries";
import { type CatalogApp, DATA_CLASSES, RISK_TIERS } from "../../api/types";
import { Button, LinkButton } from "../../components/Button";
import { Drawer } from "../../components/Dialog";
import { Alert, EmptyState, EmptyView, ErrorState, LoadTimeout, useLoadStages } from "../../components/Feedback";
import { Input, SelectField } from "../../components/Form";
import { Icon } from "../../components/Icon";
import { PageHeader } from "../../components/PageHeader";
import { useI18n } from "../../i18n";
import { kitPattern } from "../../i18n/kit";
import { useMediaQuery } from "../../lib/hooks";
import { readableKey } from "../../lib/purpose";
import { AppCard, AppCardSkeleton } from "./AppCard";
import { AppDetailsDrawer } from "./AppDetailsDrawer";
import { OwnDrafts } from "./OwnDrafts";
import { PersonalStrips, useFavourites } from "./favourites";
import { activeFacets, apiFilters, type CatalogQuery, EMPTY_QUERY, type Facet, isFiltered, MAX_QUERY_LENGTH, paramsFrom, queryFrom, SEARCH_DEBOUNCE_MS, type SortOrder, sortApps } from "./filters";
import "./catalog.css";

const SKELETONS = ["s1", "s2", "s3", "s4", "s5", "s6"];

function FacetFields({ query, onChange }: { readonly query: CatalogQuery; readonly onChange: (facet: Facet, value: string) => void }): ReactNode {
  const { t } = useI18n();
  const facets = useRead("catalogFacets", []);
  const plain = (values: readonly string[] | undefined): { value: string; label: string }[] => (values ?? []).map((v) => ({ value: v, label: v }));
  // Data sources are technical names ("invoice-kpis"); show them readable.
  const readable = (values: readonly string[] | undefined): { value: string; label: string }[] => (values ?? []).map((v) => ({ value: v, label: readableKey(v) }));
  // Known vocabularies are shown in their natural order with plain-language labels.
  const classes = DATA_CLASSES.filter((c) => facets.data?.data_classes.includes(c) ?? false).map((c) => ({ value: c, label: t(`dataClass.${c}`) }));
  const tiers = RISK_TIERS.filter((tier) => facets.data?.tiers.includes(tier) ?? false).map((tier) => ({ value: tier, label: t(`tierPlain.${tier}`) }));
  const field = (facet: Facet, label: string, options: readonly { value: string; label: string }[], hint?: string): ReactNode => (
    <SelectField
      label={label}
      {...(hint === undefined ? {} : { hint })}
      emptyLabel={t("catalog.all")}
      options={query[facet] === "" || options.some((o) => o.value === query[facet]) ? options : [...options, { value: query[facet], label: query[facet] }]}
      value={query[facet]}
      onChange={(value) => {
        onChange(facet, value);
      }}
    />
  );
  return (
    <div className="catalog__facets">
      {facets.isError ? <p className="meta">{t("browse.facetsUnavailable")}</p> : null}
      {field("department", t("catalog.department"), plain(facets.data?.departments))}
      {field("team", t("browse.team"), plain(facets.data?.teams))}
      {field("data_source", t("catalog.dataSource"), readable(facets.data?.data_sources))}
      {/* Plain-language help for the two governance terms (UX-16). */}
      {field("data_class", t("browse.dataClass"), classes, t("browse.dataClassHint"))}
      {field("tier", t("browse.tier"), tiers, t("browse.tierHint"))}
    </div>
  );
}

function ActiveFilters({ query, onRemove, onClear }: { readonly query: CatalogQuery; readonly onRemove: (key: Facet | "q") => void; readonly onClear: () => void }): ReactNode {
  const { t } = useI18n();
  const facets = activeFacets(query);
  if (query.q === "" && facets.length === 0) return null;
  const valueLabel = (facet: Facet, value: string): string =>
    facet === "data_class"
      ? t(`dataClass.${value as (typeof DATA_CLASSES)[number]}`)
      : facet === "tier"
        ? t(`tierPlain.${value as (typeof RISK_TIERS)[number]}`)
        : facet === "data_source"
          ? readableKey(value)
          : value;
  return (
    <div className="catalog__chips" role="group" aria-label={t("browse.activeFilters")}>
      {query.q === "" ? null : (
        <button type="button" className="chip" onClick={() => {
          onRemove("q");
        }} aria-label={t("browse.removeFilter", { filter: t("catalog.search"), value: query.q })}>
          <span>“{query.q}”</span>
          <Icon name="x" size={14} />
        </button>
      )}
      {facets.map((facet) => (
        <button
          key={facet}
          type="button"
          className="chip"
          onClick={() => {
            onRemove(facet);
          }}
          aria-label={t("browse.removeFilter", { filter: t(`browse.facet.${facet}`), value: valueLabel(facet, query[facet]) })}
        >
          <span className="chip__key">{t(`browse.facet.${facet}`)}:</span>
          <span>{valueLabel(facet, query[facet])}</span>
          <Icon name="x" size={14} />
        </button>
      ))}
      <Button variant="link" size="sm" onClick={onClear}>
        {t("browse.clearAll")}
      </Button>
    </div>
  );
}

export function CatalogPage(): ReactNode {
  const { t, tp, locale } = useI18n();
  const api = useApi();
  const session = useSession();
  const [params, setParams] = useSearchParams();
  const query = queryFrom(params);
  const [text, setText] = useState(query.q);
  const [chosenOrder, setOrder] = useState<SortOrder | undefined>();
  const [details, setDetails] = useState<CatalogApp | undefined>();
  const [filtersOpen, setFiltersOpen] = useState(false);
  const wide = useMediaQuery("(min-width: 64rem)");
  const searchId = useId();
  const canBuild = session.user.qualification >= 1;
  const favourites = useFavourites();

  // Keep the search box in step with back/forward navigation (state derived during render).
  const [syncedQ, setSyncedQ] = useState(query.q);
  if (syncedQ !== query.q) {
    setSyncedQ(query.q);
    setText(query.q);
  }
  // With a search the server's ranking is the natural order; without one, the name.
  const order: SortOrder = chosenOrder ?? (query.q === "" ? "name" : "relevance");

  // Search as you type: the URL follows the box after a short pause. Typing
  // replaces the history entry, so Back leaves the search instead of undoing
  // it letter by letter.
  const latest = useRef({ query, setParams });
  useEffect(() => {
    latest.current = { query, setParams };
  });
  useEffect(() => {
    const wanted = text.trim().slice(0, MAX_QUERY_LENGTH);
    if (wanted === latest.current.query.q) return undefined;
    const timer = window.setTimeout(() => {
      latest.current.setParams(paramsFrom({ ...latest.current.query, q: wanted }), { replace: true });
    }, SEARCH_DEBOUNCE_MS);
    return () => {
      window.clearTimeout(timer);
    };
  }, [text]);

  // The key's "pages" part keeps this paged cache entry apart from plain
  // reads of the catalog (the overview's `useRead("catalog", [{}])` holds a
  // single page under `["catalog", {}]`); sharing it crashed the page when the
  // tour came here from the overview (SK-1). The leading "catalog" keeps the
  // entry under the invalidations of `queries.ts`.
  const results = useInfiniteQuery({
    queryKey: ["catalog", "pages", apiFilters(query)],
    queryFn: ({ pageParam }) => api.catalog({ ...apiFilters(query), ...(pageParam === "" ? {} : { page_token: pageParam }) }),
    initialPageParam: "",
    getNextPageParam: (last) => last.next_page_token ?? undefined,
    staleTime: staleTimeOf("catalog"),
  });
  // Pattern 7: nothing for 0.3 s, then the cards' skeletons, after 10 s the
  // kit's "slow" sentence, after 30 s a pattern 8 message with retry.
  const load = useLoadStages(results.isPending, results.refetch);
  const loadingShown = results.isPending && (load.stage === "loading" || load.stage === "slow");

  const apply = (next: CatalogQuery): void => {
    setParams(paramsFrom(next));
  };
  const setFacet = (facet: Facet | "q", value: string): void => {
    apply({ ...query, [facet]: value });
  };
  const submitSearch = (event: SubmitEvent): void => {
    event.preventDefault();
    setFacet("q", text.trim().slice(0, MAX_QUERY_LENGTH));
  };

  const sortField = (
    <SelectField
      className="catalog__order"
      label={t("browse.sort")}
      value={order}
      options={[
        ...(query.q === "" ? [] : [{ value: "relevance", label: t("browse.sortRelevance") }]),
        { value: "name", label: t("browse.sortName") },
        { value: "updated", label: t("browse.sortUpdated") },
      ]}
      onChange={(v) => {
        setOrder(v === "updated" || v === "relevance" ? v : "name");
      }}
    />
  );
  const apps = sortApps(results.data?.pages.flatMap((p) => p.items) ?? [], order, locale);
  const nothingFound = results.isSuccess && apps.length === 0 && query.q !== "";
  const suggestion = useRead("catalogSuggestion", [query.q], { enabled: nothingFound });
  const suggested = nothingFound ? (suggestion.data?.suggestion ?? null) : null;
  const filtered = isFiltered(query);
  const facetCount = activeFacets(query).length;
  // One way in: the builder start page, with the search words as a first description.
  const newAppTarget = `/build/new${query.q === "" ? "" : `?describe=${encodeURIComponent(query.q)}`}`;

  return (
    <>
      <PageHeader
        title={t("catalog.title")}
        intro={t("catalog.intro")}
        actions={
          canBuild ? (
            <LinkButton to={newAppTarget} variant="primary" icon="plus">
              {t("catalog.buildNew")}
            </LinkButton>
          ) : undefined
        }
      />
      <div role="search" className="catalog__search" data-tour="catalog-search">
        <form onSubmit={submitSearch} className="catalog__search-form">
          <label htmlFor={searchId} className={classes.srOnly}>
            {t("catalog.search")}
          </label>
          <Input
            id={searchId}
            type="search"
            icon="search"
            value={text}
            maxLength={MAX_QUERY_LENGTH}
            placeholder={t("browse.searchPlaceholder")}
            onChange={(e) => {
              setText(e.target.value);
            }}
          />
          <Button type="submit" variant="secondary" className="catalog__search-submit">
            {t("browse.search")}
          </Button>
          {wide ? null : (
            <Button
              icon="list-filter"
              onClick={() => {
                setFiltersOpen(true);
              }}
            >
              {facetCount === 0 ? t("browse.filters") : t("browse.filtersCount", { count: facetCount })}
            </Button>
          )}
        </form>
      </div>

      {/* The person's own shortcuts, above everything else, while nothing narrows the list (ADR-0063). */}
      {isFiltered(query) ? null : <PersonalStrips />}
      {/* The person's own drafts, which the catalog promises; they have no facets to filter by (SK-9). */}
      {activeFacets(query).length === 0 ? <OwnDrafts query={query.q} /> : null}

      <div className="catalog">
        {wide ? (
          <aside className="catalog__sidebar" aria-labelledby="catalog-filters-title">
            <h2 id="catalog-filters-title" className="catalog__sidebar-title">
              {t("catalog.filters")}
            </h2>
            <FacetFields query={query} onChange={setFacet} />
          </aside>
        ) : (
          <Drawer
            open={filtersOpen}
            title={t("catalog.filters")}
            onClose={() => {
              setFiltersOpen(false);
            }}
            closeLabel={t("browse.showResults")}
          >
            {/* On phones the order sits with the filters, so the results start right below the search (F8). */}
            <div className="catalog__facets">
              {sortField}
              <FacetFields query={query} onChange={setFacet} />
            </div>
          </Drawer>
        )}

        <section className="catalog__results" aria-labelledby="catalog-results" data-tour="catalog-results">
          <div className="catalog__results-head">
            <h2 id="catalog-results" className="catalog__results-title">
              {t("catalog.results")}
            </h2>
            <p role="status" className="meta">
              {results.isPending ? (loadingShown ? kitPattern(locale, "loading") : "") : results.isSuccess ? tp("catalog.count", apps.length) : ""}
            </p>
            {wide ? sortField : null}
          </div>
          <ActiveFilters
            query={query}
            onRemove={(key) => {
              setFacet(key, "");
            }}
            onClear={() => {
              apply(EMPTY_QUERY);
            }}
          />

          {filtered && canBuild && apps.length > 0 ? (
            <Alert tone="info" title={t("catalog.duplicateHintTitle")}>
              <p>{t("catalog.duplicateHint")}</p>
            </Alert>
          ) : null}

          {results.isError ? <ErrorState error={results.error} onRetry={() => void results.refetch()} /> : null}
          {results.isPending && load.stage === "failed" ? <LoadTimeout {...(load.retry === undefined ? {} : { onRetry: load.retry })} /> : null}
          {loadingShown ? (
            <ul className="catalog__grid" aria-hidden="true">
              {SKELETONS.map((k) => (
                <li key={k}>
                  <AppCardSkeleton />
                </li>
              ))}
            </ul>
          ) : null}
          {results.isPending && load.stage === "slow" ? <p className="meta">{kitPattern(locale, "loading_slow")}</p> : null}
          {results.isSuccess && apps.length === 0 && !filtered ? (
            <EmptyView
              sentence={t("empty.catalog")}
              icon="layout-grid"
              action={
                canBuild ? (
                  <LinkButton to="/build/new" variant="secondary" icon="plus">
                    {t("empty.catalogAction")}
                  </LinkButton>
                ) : (
                  <LinkButton to="/tasks" variant="secondary" icon="list-checks">
                    {t("empty.catalogTasksAction")}
                  </LinkButton>
                )
              }
            />
          ) : null}
          {results.isSuccess && apps.length === 0 && filtered ? (
            <EmptyState
              title={t("browse.emptyFilteredTitle")}
              illustration="search"
              action={
                <Button
                  onClick={() => {
                    apply(EMPTY_QUERY);
                  }}
                >
                  {t("browse.clearAll")}
                </Button>
              }
            >
              {t("browse.emptyFiltered")}
              {suggested === null ? null : (
                <p className="catalog__suggestion">
                  {t("browse.didYouMean")}{" "}
                  <Button
                    variant="link"
                    onClick={() => {
                      setText(suggested);
                      apply({ ...query, q: suggested });
                    }}
                  >
                    {suggested}
                  </Button>
                  ?
                </p>
              )}
              {query.q === "" ? null : (
                <div className="catalog__tips">
                  <h3 className="catalog__tips-title">{t("browse.searchTipsTitle")}</h3>
                  <ul>
                    <li>{t("browse.searchTips.spelling")}</li>
                    <li>{t("browse.searchTips.fewer")}</li>
                  </ul>
                </div>
              )}
            </EmptyState>
          ) : null}
          {apps.length > 0 ? (
            <ul className="catalog__grid">
              {apps.map((app) => (
                <li key={app.id}>
                  <AppCard app={app} onDetails={setDetails} favourites={favourites} />
                </li>
              ))}
            </ul>
          ) : null}
          {results.hasNextPage ? (
            <p className="catalog__more">
              <Button busy={results.isFetchingNextPage} onClick={() => void results.fetchNextPage()}>
                {t("common.loadMore")}
              </Button>
            </p>
          ) : null}
        </section>
      </div>
      <AppDetailsDrawer
        app={details}
        onClose={() => {
          setDetails(undefined);
        }}
      />
    </>
  );
}
