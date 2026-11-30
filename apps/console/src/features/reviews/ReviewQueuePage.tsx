/**
 * Review queue: tabs per status, filters for tier, review kind and deadline,
 * a search over app names, and the deadline and approval progress per entry.
 *
 * The server decides which reviews a person sees (their approver roles,
 * qualification and team). The filters only narrow the loaded pages in the
 * browser, so they can never widen what the server returned; "claimed by
 * me" uses the server's `claimed_by_me` flag. Tab and filters live in the
 * URL so a filtered queue can be bookmarked and shared between reviewers.
 *
 * Each row names the version, the team, the data class and the requester
 * (display name from the server), so apps with equal names can be told apart.
 * Open tabs sort by deadline, overdue first. Several reviews can be claimed at
 * once; deciding stays one by one, because every decision needs its own reason.
 */
import { useInfiniteQuery, useQueryClient } from "@tanstack/react-query";
import { type ReactNode, useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router";

import { useApi, useSession } from "../../api/context";
import { invalidate, staleTimeOf } from "../../api/queries";
import { type ApproverRole, type ReviewStatusFilter, type ReviewSummary, type SlaState, slaStateOf } from "../../api/types";
import { Button } from "../../components/Button";
import { type Column, DataTable } from "../../components/DataTable";
import { Badge } from "../../components/Feedback";
import { Input, SelectField } from "../../components/Form";
import { SlaBadge, TierBadge } from "../../components/Governance";
import { PageHeader } from "../../components/PageHeader";
import { Tabs } from "../../components/Tabs";
import { useToast } from "../../components/Toasts";
import { useI18n } from "../../i18n";
import { delegableRoles, DEPUTIES_PATH } from "../deputies/Deputies";
import "./reviews.css";

export const QUEUE_TABS = ["open", "mine", "approved", "rejected", "returned"] as const;
export type QueueTab = (typeof QUEUE_TABS)[number];

/** Server filter behind a tab. */
export function statusOfTab(tab: QueueTab): ReviewStatusFilter {
  return tab === "mine" ? "open" : tab;
}

export interface QueueFilters {
  readonly q: string;
  readonly tier: string;
  readonly kind: string;
  readonly sla: "" | SlaState;
}

/** Applies the browser-side filters to loaded reviews. Exported for tests. */
export function filterReviews(rows: readonly ReviewSummary[], tab: QueueTab, filters: QueueFilters, now: Date = new Date()): ReviewSummary[] {
  const needle = filters.q.trim().toLocaleLowerCase();
  return rows.filter(
    (r) =>
      (tab !== "mine" || r.claimed_by_me) &&
      (filters.tier === "" || r.tier === filters.tier) &&
      (filters.kind === "" || r.kind === filters.kind) &&
      (filters.sla === "" || (r.status === "open" && slaStateOf(r.due_at, now) === filters.sla)) &&
      (needle === "" ||
        [r.app_name, r.app_slug, r.team, r.requested_by_name].some((v) => (v ?? "").toLocaleLowerCase().includes(needle))),
  );
}

/** Reviews among `rows` the caller can claim now, each with the first role they may act under. */
export function claimable(rows: readonly ReviewSummary[]): { readonly id: string; readonly role: ApproverRole }[] {
  return rows.flatMap((r) => {
    const role = (r.my_roles ?? []).find((x): x is ApproverRole => (APPROVER_ROLES as readonly string[]).includes(x));
    return r.status === "open" && r.claimed_by === null && role !== undefined ? [{ id: r.id, role }] : [];
  });
}

const APPROVER_ROLES: readonly ApproverRole[] = ["team_reviewer", "data_owner", "iso", "dpo", "works_council"];

function isTab(value: string | null): value is QueueTab {
  return (QUEUE_TABS as readonly (string | null)[]).includes(value);
}

function filtersFrom(params: URLSearchParams): QueueFilters {
  const sla = params.get("sla");
  return {
    q: (params.get("q") ?? "").slice(0, 200),
    tier: params.get("tier") ?? "",
    kind: params.get("kind") ?? "",
    sla: sla === "ok" || sla === "due_soon" || sla === "overdue" ? sla : "",
  };
}

function ReviewTable({ tab, filters }: { readonly tab: QueueTab; readonly filters: QueueFilters }): ReactNode {
  const { t, tp, dateTime, label } = useI18n();
  const api = useApi();
  const client = useQueryClient();
  const toast = useToast();
  const status = statusOfTab(tab);
  const open = status === "open";
  const [selected, setSelected] = useState<ReadonlySet<string>>(new Set());
  const [claiming, setClaiming] = useState(false);
  const query = useInfiniteQuery({
    queryKey: ["reviews", status],
    queryFn: ({ pageParam }) => api.reviews(status, pageParam === "" ? undefined : pageParam),
    initialPageParam: "",
    getNextPageParam: (last) => last.next_page_token ?? undefined,
    staleTime: staleTimeOf("reviews"),
  });
  const all = useMemo(() => query.data?.pages.flatMap((p) => p.items) ?? [], [query.data]);
  const rows = useMemo(() => filterReviews(all, tab, filters), [all, tab, filters]);
  const filtered = rows.length !== (tab === "mine" ? all.filter((r) => r.claimed_by_me).length : all.length);

  const claimSelected = async (ids: ReadonlySet<string>): Promise<void> => {
    const todo = claimable(rows.filter((r) => ids.has(r.id)));
    setClaiming(true);
    let done = 0;
    for (const item of todo) {
      try {
        await api.claimReview(item.id, item.role);
        done += 1;
      } catch {
        // counted as skipped below; the detail page explains a refusal
      }
    }
    setClaiming(false);
    setSelected(new Set());
    await invalidate(client, "claimReview");
    toast.show(t("desk.bulkClaimed", { done, skipped: ids.size - done }), done > 0 ? "success" : "info");
  };

  const versionLine = (r: ReviewSummary): string =>
    [r.release_number == null ? null : t("desk.version", { n: r.release_number }), r.team, label("reviews.kind", r.kind)].filter((v): v is string => v != null && v !== "").join(" · ");

  const columns: Column<ReviewSummary>[] = [
    {
      id: "app",
      header: t("reviews.app"),
      rowHeader: true,
      sortValue: (r) => r.app_name ?? r.app_slug ?? "",
      cell: (r) => (
        <div className="desk-app">
          <Link to={`/reviews/${encodeURIComponent(r.id)}`}>{r.app_name ?? r.app_slug ?? t("reviews.app")}</Link>
          <span className="meta">{versionLine(r)}</span>
        </div>
      ),
    },
    { id: "requester", header: t("desk.requester"), sortValue: (r) => r.requested_by_name ?? "", cell: (r) => r.requested_by_name ?? <span className="meta">–</span> },
    { id: "team", header: t("desk.team"), sortValue: (r) => r.team ?? "", cell: (r) => r.team ?? "–", defaultHidden: true },
    { id: "class", header: t("desk.dataClass"), sortValue: (r) => r.data_class ?? "", cell: (r) => (r.data_class == null ? "–" : label("dataClass", r.data_class)) },
    { id: "tier", header: t("reviews.tier"), cell: (r) => <TierBadge tier={r.tier} />, sortValue: (r) => r.tier },
    { id: "requested", header: t("reviews.requested"), cell: (r) => dateTime(r.created_at), sortValue: (r) => r.created_at },
    open
      ? { id: "sla", header: t("reviews.sla"), sortValue: (r) => r.due_at, cell: (r) => <SlaBadge state={slaStateOf(r.due_at)} due={r.due_at} /> }
      : { id: "closed", header: t("desk.closedAt"), sortValue: (r) => r.closed_at ?? "", cell: (r) => (r.closed_at === null ? "–" : dateTime(r.closed_at)) },
    {
      id: "progress",
      header: t("reviews.roles"),
      cell: (r) => (
        <div className="desk-progress">
          <span>{t("reviews.progress", { done: r.decisions.length, total: r.required_roles.length })}</span>
          <progress max={Math.max(1, r.required_roles.length)} value={r.decisions.length} aria-hidden="true" />
        </div>
      ),
    },
    ...(open
      ? [
          {
            id: "claim",
            header: t("desk.claim"),
            cell: (r: ReviewSummary) =>
              r.claimed_by_me ? <Badge tone="info">{t("review.claimedByMe")}</Badge> : r.claimed_by === null ? <span className="meta">{t("desk.unclaimed")}</span> : <Badge tone="neutral">{t("desk.claimedOther")}</Badge>,
          },
        ]
      : []),
  ];

  return (
    <div className="stack-sm">
      <DataTable
        caption={label("reviews.tabs", tab)}
        columns={columns}
        rows={query.isSuccess ? rows : undefined}
        getRowId={(r) => r.id}
        getRowLabel={(r) => [r.app_name ?? r.app_slug ?? r.id, versionLine(r)].join(", ")}
        loading={query.isPending}
        error={query.isError ? query.error : undefined}
        onRetry={() => void query.refetch()}
        storageKey="reviews"
        defaultSort={open ? { column: "sla", direction: "asc" } : { column: "closed", direction: "desc" }}
        {...(open
          ? {
              selectable: true,
              selected,
              onSelectedChange: setSelected,
              bulkActions: (ids: ReadonlySet<string>) => {
                const n = claimable(rows.filter((r) => ids.has(r.id))).length;
                return (
                  <Button small icon="clipboard-check" busy={claiming} disabled={n === 0} onClick={() => void claimSelected(ids)}>
                    {tp("desk.bulkClaim", n)}
                  </Button>
                );
              },
            }
          : {})}
        emptyTitle={filtered ? t("desk.noMatchTitle") : t(`desk.emptyTitles.${tab}`)}
        emptyText={filtered ? t("desk.noMatch") : t(`desk.emptyTexts.${tab}`)}
        emptyIllustration={filtered ? "search" : "done"}
      />
      {query.hasNextPage ? (
        <Button busy={query.isFetchingNextPage} onClick={() => void query.fetchNextPage()}>
          {t("common.loadMore")}
        </Button>
      ) : null}
    </div>
  );
}

export function ReviewQueuePage(): ReactNode {
  const { t, label } = useI18n();
  const session = useSession();
  const [params, setParams] = useSearchParams();
  const raw = params.get("tab");
  const tab: QueueTab = isTab(raw) ? raw : "open";
  const filters = useMemo(() => filtersFrom(params), [params]);

  const update = (key: string, value: string): void => {
    const next = new URLSearchParams(params);
    if (value === "") next.delete(key);
    else next.set(key, value);
    setParams(next, { replace: true });
  };
  const anyFilter = filters.q !== "" || filters.tier !== "" || filters.kind !== "" || filters.sla !== "";

  return (
    <>
      <PageHeader title={t("reviews.title")} intro={t("reviews.intro")} />
      {delegableRoles(session.user.roles).length > 0 ? (
        <p className="meta">
          <Link to={DEPUTIES_PATH}>{t("deputies.reviewsLink")}</Link>
        </p>
      ) : null}
      <form
        className="desk-filters"
        role="search"
        aria-label={t("desk.filters")}
        onSubmit={(e) => {
          e.preventDefault();
        }}
      >
        <Input
          aria-label={t("desk.search")}
          placeholder={t("desk.searchHint")}
          icon="search"
          type="search"
          value={filters.q}
          maxLength={200}
          onChange={(e) => {
            update("q", e.target.value);
          }}
        />
        <SelectField
          label={t("reviews.tier")}
          value={filters.tier}
          onChange={(v) => {
            update("tier", v);
          }}
          emptyLabel={t("desk.any")}
          options={(["G", "T", "H", "K"] as const).map((v) => ({ value: v, label: t(`tier.${v}`) }))}
        />
        <SelectField
          label={t("desk.kind")}
          value={filters.kind}
          onChange={(v) => {
            update("kind", v);
          }}
          emptyLabel={t("desk.any")}
          options={(["pre", "post", "sample"] as const).map((v) => ({ value: v, label: t(`reviews.kind.${v}`) }))}
        />
        <SelectField
          label={t("reviews.sla")}
          value={filters.sla}
          onChange={(v) => {
            update("sla", v);
          }}
          emptyLabel={t("desk.any")}
          options={(["overdue", "due_soon", "ok"] as const).map((v) => ({ value: v, label: t(`desk.sla.${v}`) }))}
        />
        {anyFilter ? (
          <Button
            variant="ghost"
            icon="x"
            onClick={() => {
              const next = new URLSearchParams();
              if (tab !== "open") next.set("tab", tab);
              setParams(next, { replace: true });
            }}
          >
            {t("desk.reset")}
          </Button>
        ) : null}
      </form>
      <div data-tour="review-queue">
        <Tabs
          label={t("reviews.title")}
          selected={tab}
          onSelect={(id) => {
            update("tab", id === "open" ? "" : id);
          }}
          items={QUEUE_TABS.map((s) => ({ id: s, label: label("reviews.tabs", s), content: <ReviewTable tab={s} filters={filters} /> }))}
        />
      </div>
    </>
  );
}
