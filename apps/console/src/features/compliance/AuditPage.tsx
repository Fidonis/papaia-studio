/**
 * Audit: governance trail viewer with hash-chain verification status.
 * Actors are pseudonyms (spec §7); the chain is verified server-side with
 * `papaia_studio_core.trail.verify_chain` against the last anchor.
 *
 * The screen is written for compliance and business readers: event types
 * appear as labels (the technical code stays in the tooltip and in the
 * export), the event filter offers the known types instead of free text, and
 * pseudonyms and checksums are shortened with a copy button so they never
 * wrap mid-string.
 *
 * Newest events come first (chain order on request). Each row names the app
 * it concerns (linked for roles that can open the app record), can narrow the
 * trail to that app or that pseudonym, and opens a detail with the event's
 * subject and details; filters live in the URL (F11).
 */
import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { type SubmitEvent, type ReactNode, useState } from "react";
import { Link, useSearchParams } from "react-router";

import { useApi } from "../../api/context";
import { uiProfileOf } from "../../api/contract02";
import { useRead } from "../../api/queries";
import type { TrailFilters } from "../../api/endpoints";
import { Button } from "../../components/Button";
import type { Schemas } from "../../api/types";
import { DescriptionList } from "../../components/Card";
import { type Column, DataTable } from "../../components/DataTable";
import { Drawer } from "../../components/Dialog";
import { Alert, ErrorState, Loading } from "../../components/Feedback";
import { SelectField, TextField } from "../../components/Form";
import { PageHeader } from "../../components/PageHeader";
import { ShortId } from "../../components/ShortId";
import { useI18n } from "../../i18n";
import { useCan } from "../admin/permissions";
import { RequireCapability } from "../admin/shared/ui";
import { TRAIL_EVENT_GROUPS, type TrailEventGroup, trailEventLabel } from "./trailEvents";

function ChainStatus(): ReactNode {
  const { t, date, dateTime, number } = useI18n();
  const api = useApi();
  const verify = useQuery({ queryKey: ["trail-verify"], queryFn: () => api.verifyTrail(), staleTime: 60_000 });
  if (verify.isPending) return <Loading label={t("audit.verifying")} />;
  if (verify.isError) return <ErrorState error={verify.error} onRetry={() => void verify.refetch()} />;
  const v = verify.data;
  return v.ok ? (
    <Alert tone="success" title={t("audit.chainOk")}>
      <p>
        {t("audit.chainOkText", {
          count: number(v.checked),
          anchor: v.anchor_day === null ? t("audit.noAnchor") : date(v.anchor_day),
          at: dateTime(verify.dataUpdatedAt === 0 ? new Date() : new Date(verify.dataUpdatedAt)),
        })}
      </p>
    </Alert>
  ) : (
    <Alert tone="danger" title={t("audit.chainBroken")} live="assertive">
      <p>{t("audit.chainBrokenText", { seq: v.first_invalid_seq ?? "–" })}</p>
    </Alert>
  );
}

type TrailEntry = Schemas["TrailEventOut"];

function record(value: unknown): Readonly<Record<string, unknown>> {
  return typeof value === "object" && value !== null && !Array.isArray(value) ? (value as Record<string, unknown>) : {};
}

/**
 * The object an event is about, from its `subject` (ids only; bodies carry no
 * personal data). Older readers looked at the top level of the body, where
 * nothing is, so "Concerns" was almost always empty.
 */
export function trailTarget(body: Readonly<Record<string, unknown>>): string | null {
  const subject = record(body["subject"]);
  for (const key of ["app_id", "release_id", "review_id", "target", "change_id", "request_id", "security_event_id", "kill_switch_id"]) {
    const value = subject[key] ?? body[key];
    if (typeof value === "string" && value !== "") return value;
  }
  return null;
}

const isScalar = (v: unknown): v is string | number | boolean => ["string", "number", "boolean"].includes(typeof v);

/**
 * Entries of a body section for the detail view: scalars as they are, and each
 * item of a list on a line of its own (the declarations that data is not
 * personal, ADR-0061, are such a list), its scalar values joined.
 */
function entries(section: unknown): { readonly term: string; readonly value: string }[] {
  return Object.entries(record(section)).flatMap(([k, v]) => {
    if (isScalar(v)) return [{ term: k, value: String(v) }];
    if (!Array.isArray(v)) return [];
    return v.flatMap((item: unknown, i) => {
      const value = isScalar(item) ? String(item) : Object.values(record(item)).filter(isScalar).map(String).join(" · ");
      return value === "" ? [] : [{ term: `${k} ${String(i + 1)}`, value }];
    });
  });
}

/**
 * Route component: people without a trail-reading role get one clear notice instead of two failed requests.
 * In the papaia stack audit is read in papaia-audit only (GV-01): the page says where, and asks nothing.
 */
export function AuditPage(): ReactNode {
  const { t } = useI18n();
  const me = useRead("me", []);
  // Ask the trail only once the profile says the module reads its own audit.
  if (me.isPending) return <Loading label={t("audit.title")} />;
  if (uiProfileOf(me.data)?.module_audit_view === false) {
    return (
      <>
        <PageHeader title={t("audit.title")} />
        <Alert tone="info" title={t("audit.centralTitle")}>
          <p>{t("audit.centralText")}</p>
        </Alert>
      </>
    );
  }
  return (
    <RequireCapability capability="trailRead" title={t("audit.title")}>
      <AuditTrail />
    </RequireCapability>
  );
}

function EventDrawer({ event, onClose }: { readonly event: TrailEntry | null; readonly onClose: () => void }): ReactNode {
  const tr = useI18n();
  const { t, dateTime } = tr;
  if (event === null) return <Drawer open={false} title="" onClose={onClose}>{null}</Drawer>;
  return (
    <Drawer open title={t("audit.detail", { seq: event.seq })} onClose={onClose} size="md">
      <div className="stack">
        <DescriptionList
          items={[
            { term: t("audit.type"), value: <>{trailEventLabel(tr, event.event_type)} <code>{event.event_type}</code></> },
            { term: t("audit.at"), value: dateTime(event.occurred_at) },
            { term: t("audit.actor"), value: <ShortId value={event.actor} length={16} copyLabel={t("audit.actor")} /> },
            { term: t("audit.app"), value: event.app_name ?? <ShortId value={event.app_id ?? null} length={16} copyLabel={t("audit.app")} /> },
            ...entries(event.body["subject"]).map((e) => ({ term: `${t("audit.subject")}: ${e.term}`, value: <code>{e.value}</code> })),
            ...entries(event.body["data"]).map((e) => ({ term: `${t("audit.data")}: ${e.term}`, value: <code>{e.value}</code> })),
            { term: t("audit.prevHash"), value: <ShortId value={event.prev_hash} length={16} copyLabel={t("audit.prevHash")} /> },
            { term: t("audit.hash"), value: <ShortId value={event.hash} length={16} copyLabel={t("audit.hash")} /> },
          ]}
        />
      </div>
    </Drawer>
  );
}

/** Trail filters from the URL, so a filtered trail can be bookmarked. */
export function trailFiltersFrom(params: URLSearchParams): { readonly filters: TrailFilters; readonly order: "asc" | "desc" } {
  const get = (key: string): string => (params.get(key) ?? "").slice(0, 64);
  const from = get("from");
  const to = get("to");
  const order = get("order") === "asc" ? "asc" : "desc";
  const app = get("app");
  return {
    order,
    filters: {
      order,
      ...(get("type") === "" ? {} : { event_type: get("type") }),
      ...(/^[0-9a-f-]{36}$/u.test(app) ? { app_id: app } : {}),
      ...(get("actor") === "" ? {} : { actor: get("actor") }),
      // Dates are whole days in the browser's time zone; the API takes instants.
      ...(/^\d{4}-\d{2}-\d{2}$/u.test(from) ? { since: new Date(`${from}T00:00:00`).toISOString() } : {}),
      ...(/^\d{4}-\d{2}-\d{2}$/u.test(to) ? { until: new Date(`${to}T23:59:59.999`).toISOString() } : {}),
    },
  };
}

function AuditTrail(): ReactNode {
  const tr = useI18n();
  const { t, dateTime } = tr;
  const api = useApi();
  const can = useCan();
  const [params, setParams] = useSearchParams();
  const [draft, setDraft] = useState({ type: params.get("type") ?? "", from: params.get("from") ?? "", to: params.get("to") ?? "" });
  const [selected, setSelected] = useState<TrailEntry | null>(null);
  const { filters, order } = trailFiltersFrom(params);
  const query = useInfiniteQuery({
    queryKey: ["trail", filters],
    queryFn: ({ pageParam }) =>
      api.trail(order === "desc" ? { ...filters, ...(pageParam === 0 ? {} : { before_seq: pageParam }) } : { ...filters, after_seq: pageParam }),
    initialPageParam: 0,
    getNextPageParam: (last) => (order === "desc" ? last.next_before_seq : last.next_after_seq) ?? undefined,
  });
  const events = query.data?.pages.flatMap((p) => p.items) ?? [];
  const linkApps = can("appRecordRead");

  const setParam = (key: string, value: string): void => {
    setParams(
      (prev) => {
        const next = new URLSearchParams(prev);
        if (value === "") next.delete(key);
        else next.set(key, value);
        return next;
      },
      { replace: true },
    );
  };

  const submit = (event: SubmitEvent): void => {
    event.preventDefault();
    setParams(
      (prev) => {
        const next = new URLSearchParams(prev);
        for (const [key, value] of Object.entries(draft)) {
          if (value === "") next.delete(key);
          else next.set(key, value);
        }
        return next;
      },
      { replace: true },
    );
  };

  const appFilter = params.get("app") ?? "";
  const actorFilter = params.get("actor") ?? "";
  const appFilterName = events.find((e) => e.app_id === appFilter)?.app_name ?? appFilter;

  const columns: Column<TrailEntry>[] = [
    { id: "at", header: t("audit.at"), cell: (e) => <time dateTime={e.occurred_at}>{dateTime(e.occurred_at)}</time> },
    {
      id: "type",
      header: t("audit.type"),
      rowHeader: true,
      cell: (e) => (
        <button type="button" className="link-button" title={t("audit.eventCode", { code: e.event_type })} onClick={() => { setSelected(e); }}>
          {trailEventLabel(tr, e.event_type)}
        </button>
      ),
    },
    {
      id: "app",
      header: t("audit.target"),
      cell: (e) =>
        e.app_id === null || e.app_id === undefined ? (
          <ShortId value={trailTarget(e.body)} length={12} copyLabel={t("audit.target")} />
        ) : (
          <span className="row">
            {linkApps ? <Link to={`/inventory/${encodeURIComponent(e.app_id)}`}>{e.app_name ?? e.app_id.slice(0, 8)}</Link> : (e.app_name ?? <ShortId value={e.app_id} length={8} />)}
            <Button small variant="ghost" icon="filter" aria-label={t("audit.filterApp", { name: e.app_name ?? e.app_id.slice(0, 8) })} onClick={() => { setParam("app", e.app_id ?? ""); }} />
          </span>
        ),
    },
    {
      id: "actor",
      header: t("audit.actor"),
      cell: (e) =>
        e.actor === null ? "–" : (
          <span className="row">
            <ShortId value={e.actor} length={10} copyLabel={t("audit.actor")} />
            <Button small variant="ghost" icon="filter" aria-label={t("audit.filterActor")} onClick={() => { setParam("actor", e.actor ?? ""); }} />
          </span>
        ),
    },
    { id: "seq", header: t("audit.seq"), numeric: true, align: "end", hideable: true, defaultHidden: true, cell: (e) => e.seq },
    { id: "hash", header: t("audit.hash"), hideable: true, defaultHidden: true, cell: (e) => <ShortId value={e.hash} length={12} copyLabel={t("audit.hash")} /> },
  ];

  return (
    <>
      <PageHeader
        title={t("audit.title")}
        intro={t("audit.intro")}
        actions={
          <a className="btn" href={api.trailExportUrl()} download>
            {t("audit.export")}
          </a>
        }
      />
      <ChainStatus />
      <form className="filters" onSubmit={submit} aria-label={t("audit.filters")}>
        <SelectField
          label={t("audit.type")}
          emptyLabel={t("audit.allEvents")}
          options={[]}
          groups={(Object.keys(TRAIL_EVENT_GROUPS) as TrailEventGroup[]).map((group) => ({
            label: t(`audit.eventGroups.${group}`),
            options: TRAIL_EVENT_GROUPS[group].map((code) => ({ value: code, label: trailEventLabel(tr, code) })),
          }))}
          value={draft.type}
          onChange={(type) => {
            setDraft({ ...draft, type });
          }}
        />
        <TextField type="date" label={t("audit.from")} value={draft.from} onChange={(from) => {
          setDraft({ ...draft, from });
        }} />
        <TextField type="date" label={t("audit.to")} value={draft.to} onChange={(to) => {
          setDraft({ ...draft, to });
        }} />
        <SelectField
          label={t("audit.order")}
          options={[{ value: "desc", label: t("audit.newestFirst") }, { value: "asc", label: t("audit.oldestFirst") }]}
          value={order}
          onChange={(v) => { setParam("order", v === "asc" ? "asc" : ""); }}
        />
        <Button type="submit" variant="primary">
          {t("catalog.apply")}
        </Button>
      </form>
      {appFilter === "" && actorFilter === "" ? null : (
        <div className="row" role="group" aria-label={t("audit.filters")}>
          {appFilter === "" ? null : (
            <Button small icon="x" onClick={() => { setParam("app", ""); }}>
              {t("audit.clearFilter", { name: `${t("audit.appFilter")} ${appFilterName}` })}
            </Button>
          )}
          {actorFilter === "" ? null : (
            <Button small icon="x" onClick={() => { setParam("actor", ""); }}>
              {t("audit.clearFilter", { name: `${t("audit.actorFilter")} ${actorFilter.slice(0, 10)}` })}
            </Button>
          )}
        </div>
      )}
      <DataTable
        caption={t("audit.title")}
        columns={columns}
        rows={query.isSuccess ? events : undefined}
        getRowId={(e) => String(e.seq)}
        loading={query.isPending}
        error={query.isError ? query.error : undefined}
        onRetry={() => void query.refetch()}
        emptyTitle={t("audit.empty")}
        storageKey="audit.trail"
      />
      {query.hasNextPage ? (
        <Button busy={query.isFetchingNextPage} onClick={() => void query.fetchNextPage()}>
          {t("common.loadMore")}
        </Button>
      ) : null}
      <EventDrawer key={selected?.seq ?? "none"} event={selected} onClose={() => { setSelected(null); }} />
    </>
  );
}
