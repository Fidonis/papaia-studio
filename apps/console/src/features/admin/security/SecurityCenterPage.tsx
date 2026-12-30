/**
 * Security center: what the sandbox, the bridge and the gateway refused or
 * noticed, and what the administrator does about it.
 *
 * - Events: exfiltration attempts reported by the bridge and the in-frame
 *   prelude, information-flow refusals, anomalies, authentication failures,
 *   with filters (server-side where the API offers them, category in the
 *   browser) and acknowledgement with a note.
 * - Anomalies: volume spikes with the observed value against the baseline
 *   and the app's earlier anomalies.
 * - Decisions: the gateway's pseudonymous decision log, filtered to denials
 *   by default (who was refused what, never with payloads).
 * - Freezes: apps the gateway froze automatically; lifting needs a recent
 *   sign-in (step-up).
 *
 * Every event links to its app and to the kill switch, so containment is one
 * step away.
 *
 * Repeated events (the same kind for the same app) can be shown as groups, and
 * several events can be acknowledged at once with one required note (F10);
 * the server records each acknowledgement on its own.
 */
import { type ReactNode, useState } from "react";
import { Link, useSearchParams } from "react-router";

import { uiProfileOf } from "../../../api/contract02";
import { useRead, useWrite } from "../../../api/queries";
import type { AppFreeze, DecisionRecord, SecurityEvent } from "../../../api/types";
import { Button } from "../../../components/Button";
import { DescriptionList, Grid } from "../../../components/Card";
import { Sparkline } from "../../../components/Charts";
import { type Column, DataTable } from "../../../components/DataTable";
import { ConfirmDialog, Drawer } from "../../../components/Dialog";
import { Alert, Badge, type BadgeTone, EmptyState, ErrorState } from "../../../components/Feedback";
import { SelectField, TextArea, TextField } from "../../../components/Form";
import { PageHeader } from "../../../components/PageHeader";
import { Stat } from "../../../components/Stat";
import { Tabs } from "../../../components/Tabs";
import { useToast } from "../../../components/Toasts";
import { useI18n } from "../../../i18n";
import { usePageTokens } from "../../../lib/pageTokens";
import { useCan } from "../permissions";
import { BaselineBars } from "../shared/charts";
import { type CsvColumn, saveFile, stamp, toCsv } from "../shared/download";
import { ClassPill, QueryView, RequireCapability, ShortId, useReasonText } from "../shared/ui";
import { categoryOf, detailNumber, detailText, EVENT_CATEGORIES, type EventCategory, isUrgent, SEVERITIES, severityOf } from "./events";

const SEVERITY_TONE: Readonly<Record<string, BadgeTone>> = { info: "neutral", warn: "warning", high: "danger", critical: "danger" };


/** The app's record for roles that can open it; the plain text for the others (usability review). */
function AppRecordLink({ appId, children }: { readonly appId: string; readonly children: ReactNode }): ReactNode {
  const can = useCan();
  return can("appRecordRead") ? <Link to={`/inventory/${encodeURIComponent(appId)}`}>{children}</Link> : children;
}

export function SeverityBadge({ severity }: { readonly severity: string }): ReactNode {
  const { label } = useI18n();
  const s = severityOf(severity);
  return (
    <Badge tone={SEVERITY_TONE[s] ?? "neutral"} dot icon={s === "critical" ? "siren" : undefined}>
      {label("adminArea.security.severities", s)}
    </Badge>
  );
}

/** Detail keys shown in the event drawer (closed set; the gateway sends no payloads). */
const SAFE_DETAILS = ["method", "api", "host", "channel", "reason", "window_s", "last_reason", "rows_today", "baseline", "decision_id", "category"] as const;

/** How many of an app's most recent anomalies the detail's sparkline shows. */
const ANOMALY_HISTORY = 30;

function EventDetail({ event, onClose }: { readonly event: SecurityEvent | null; readonly onClose: () => void }): ReactNode {
  const { t, dateTime, label, number } = useI18n();
  const can = useCan();
  const toast = useToast();
  const reasonText = useReasonText();
  const [note, setNote] = useState("");
  const ack = useWrite("acknowledgeSecurityEvent", {
    onSuccess: () => {
      toast.show(t("adminArea.security.acknowledged"), "success");
      setNote("");
      onClose();
    },
  });
  // The app's most recent anomalies, filtered by the server: the first page of
  // all anomalies (oldest first) used to miss the recent history of this app.
  const historyApp = event !== null && categoryOf(event.kind) === "anomaly" ? event.app_id : null;
  const anomalies = useRead("securityEvents", [{ kind: "anomaly.*", app_id: historyApp ?? "", order: "desc", limit: ANOMALY_HISTORY }], { enabled: historyApp !== null });
  if (event === null) return <Drawer open={false} title="" onClose={onClose}>{null}</Drawer>;
  const rowsToday = detailNumber(event, "rows_today");
  const baseline = detailNumber(event, "baseline");
  const history = (historyApp === null ? [] : (anomalies.data?.items ?? []))
    .slice()
    .sort((a, b) => a.occurred_at.localeCompare(b.occurred_at));
  const historyValues = history.map((a) => detailNumber(a, "rows_today")).filter((v): v is number => v !== null);
  return (
    <Drawer open title={label("adminArea.security.kinds", event.kind)} onClose={onClose} size="md">
      <div className="stack">
        <div className="row">
          <SeverityBadge severity={event.severity} />
          <Badge tone="neutral">{label("adminArea.security.categories", categoryOf(event.kind))}</Badge>
          {event.acknowledged_at === null ? <Badge tone="warning">{t("adminArea.security.open")}</Badge> : <Badge tone="success">{t("adminArea.security.acknowledgedOn", { time: dateTime(event.acknowledged_at) })}</Badge>}
        </div>
        <p>{label("adminArea.security.explain", categoryOf(event.kind))}</p>
        <DescriptionList
          items={[
            { term: t("adminArea.security.when"), value: dateTime(event.occurred_at) },
            { term: t("adminArea.security.kind"), value: <code>{event.kind}</code> },
            { term: t("adminArea.security.source"), value: label("adminArea.security.sources", event.source) },
            { term: t("adminArea.security.count"), value: number(event.count) },
            { term: t("adminArea.security.app"), value: event.app_id === null ? "–" : <AppRecordLink appId={event.app_id}>{t("adminArea.security.openApp")}</AppRecordLink> },
            { term: t("adminArea.security.release"), value: <ShortId value={event.release_id} /> },
            { term: t("adminArea.security.scope"), value: event.scope === null ? "–" : <code>{event.scope}</code> },
            { term: t("adminArea.security.sink"), value: event.sink === null ? "–" : label("adminArea.sinks", event.sink) },
            { term: t("adminArea.security.class"), value: <ClassPill value={event.data_class} /> },
            { term: t("adminArea.security.reason"), value: event.reason_code === null ? "–" : reasonText(event.reason_code) },
            { term: t("adminArea.security.actor"), value: event.actor_pseudonym === null ? "–" : <code>{event.actor_pseudonym}</code> },
            { term: t("adminArea.security.response"), value: event.response === null ? "–" : label("adminArea.security.responses", event.response) },
            ...SAFE_DETAILS.flatMap((key) => {
              const text = detailText(event, key) ?? (detailNumber(event, key) === null ? null : number(detailNumber(event, key) ?? 0));
              return text === null || key === "rows_today" || key === "baseline" ? [] : [{ term: label("adminArea.security.details", key), value: <code>{text}</code> }];
            }),
          ]}
        />
        {rowsToday === null || baseline === null ? null : (
          <section className="stack-sm" aria-labelledby="anomaly-baseline">
            <h3 id="anomaly-baseline">{t("adminArea.security.baselineTitle")}</h3>
            <BaselineBars observed={rowsToday} baseline={baseline} observedLabel={t("adminArea.security.observedToday")} baselineLabel={t("adminArea.security.baseline")} />
            {historyValues.length >= 2 ? (
              <div className="row">
                <span className="meta">{t("adminArea.security.history", { count: historyValues.length })}</span>
                <Sparkline values={historyValues} labels={history.map((h) => dateTime(h.occurred_at))} label={t("adminArea.security.historyLabel")} width={180} height={36} />
              </div>
            ) : null}
          </section>
        )}
        <div className="btn-row">
          {event.app_id !== null && can("killWrite") ? (
            <Link className="btn btn--danger btn--sm" to={`/admin/emergency-stop?level=app&target=${encodeURIComponent(event.app_id)}`}>
              {t("adminArea.security.killApp")}
            </Link>
          ) : null}
          {event.app_id !== null && can("adminRead") ? (
            <Link className="btn btn--secondary btn--sm" to={`/admin/data-paths?app=${encodeURIComponent(event.app_id)}`}>
              {t("adminArea.security.flows")}
            </Link>
          ) : null}
        </div>
        {event.acknowledged_at === null && can("securityAcknowledge") ? (
          <form
            className="stack-sm card card--pad-sm"
            onSubmit={(e) => {
              e.preventDefault();
              ack.mutate([event.id, note.trim() === "" ? undefined : note.trim()]);
            }}
          >
            <TextArea label={t("adminArea.security.ackNote")} hint={t("adminArea.security.ackNoteHint")} value={note} onChange={setNote} rows={2} maxLength={500} />
            {ack.isError ? <ErrorState error={ack.error} triggered /> : null}
            <Button type="submit" variant="primary" icon="check" busy={ack.isPending}>
              {t("adminArea.security.acknowledge")}
            </Button>
          </form>
        ) : event.ack_note === null ? null : (
          <p className="meta">{t("adminArea.security.ackNoteWas", { note: event.ack_note })}</p>
        )}
      </div>
    </Drawer>
  );
}

const EVENT_CSV: CsvColumn<SecurityEvent>[] = [
  { header: "occurred_at", value: (e) => e.occurred_at },
  { header: "severity", value: (e) => e.severity },
  { header: "category", value: (e) => categoryOf(e.kind) },
  { header: "kind", value: (e) => e.kind },
  { header: "source", value: (e) => e.source },
  { header: "app_id", value: (e) => e.app_id },
  { header: "scope", value: (e) => e.scope },
  { header: "sink", value: (e) => e.sink },
  { header: "data_class", value: (e) => e.data_class },
  { header: "reason_code", value: (e) => e.reason_code },
  { header: "count", value: (e) => e.count },
  { header: "acknowledged_at", value: (e) => e.acknowledged_at },
];

export interface EventGroup {
  readonly key: string;
  readonly kind: string;
  readonly appId: string | null;
  readonly severity: string;
  readonly events: readonly SecurityEvent[];
  readonly open: readonly SecurityEvent[];
  readonly latest: string;
}

/** Loaded events grouped by kind and app, the most severe and most recent first. Exported for tests. */
export function groupEvents(rows: readonly SecurityEvent[]): EventGroup[] {
  const groups = new Map<string, SecurityEvent[]>();
  for (const e of rows) {
    const key = `${e.kind}|${e.app_id ?? ""}`;
    const list = groups.get(key);
    if (list === undefined) groups.set(key, [e]);
    else list.push(e);
  }
  return [...groups.entries()]
    .map(([key, events]) => {
      const severity = events.map((e) => severityOf(e.severity)).sort((a, b) => SEVERITIES.indexOf(b) - SEVERITIES.indexOf(a))[0] ?? "info";
      const first = events[0];
      return {
        key,
        kind: first?.kind ?? "",
        appId: first?.app_id ?? null,
        severity,
        events,
        open: events.filter((e) => e.acknowledged_at === null),
        latest: events.map((e) => e.occurred_at).sort().at(-1) ?? "",
      };
    })
    .sort((a, b) => SEVERITIES.indexOf(severityOf(b.severity)) - SEVERITIES.indexOf(severityOf(a.severity)) || b.latest.localeCompare(a.latest));
}

/** Acknowledges several events with one note (required: a bulk acknowledgement must say why). */
function BulkAcknowledge({ ids, onClose }: { readonly ids: readonly string[]; readonly onClose: () => void }): ReactNode {
  const { t, tp } = useI18n();
  const toast = useToast();
  const [note, setNote] = useState("");
  const [invalid, setInvalid] = useState(false);
  const ack = useWrite("acknowledgeSecurityEvents", {
    onSuccess: (result) => {
      toast.show(t("adminArea.security.bulkDone", { done: result.acknowledged.length, skipped: result.skipped }), "success");
      onClose();
    },
  });
  return (
    <ConfirmDialog
      open={ids.length > 0}
      title={tp("adminArea.security.bulkTitle", ids.length)}
      description={t("adminArea.security.bulkText")}
      confirmLabel={t("adminArea.security.acknowledge")}
      tone="primary"
      busy={ack.isPending}
      {...(invalid ? { error: t("adminArea.security.bulkNoteRequired") } : ack.isError ? { failure: ack.error } : {})}
      onCancel={onClose}
      onConfirm={() => {
        if (note.trim().length < 3) {
          setInvalid(true);
          return;
        }
        setInvalid(false);
        ack.mutate([ids, note.trim()]);
      }}
    >
      <TextArea label={t("adminArea.security.ackNote")} hint={t("adminArea.security.bulkNoteHint")} required value={note} onChange={setNote} rows={3} maxLength={2000} />
    </ConfirmDialog>
  );
}

function Events(): ReactNode {
  const { t, tp, dateTime, label, number } = useI18n();
  const can = useCan();
  const [bulk, setBulk] = useState<readonly string[]>([]);
  const [picked, setPicked] = useState<ReadonlySet<string>>(new Set());
  const [params, setParams] = useSearchParams();
  const tokens = usePageTokens();
  const [category, setCategory] = useState<EventCategory | "">("");
  const [selected, setSelected] = useState<SecurityEvent | null>(null);
  const severity = params.get("severity") ?? "";
  const acknowledged = params.get("acknowledged") ?? "";
  const appId = params.get("app_id") ?? "";
  const grouped = params.get("view") === "grouped";
  const days = params.get("days") ?? "14";
  // Fixed per mount (hour precision) so the query key stays stable between renders.
  const [now] = useState(() => Date.now());
  const since = days === "" ? undefined : new Date(now - Number(days) * 86_400_000).toISOString().slice(0, 13);
  const filters = {
    ...(severity === "" ? {} : { severity }),
    ...(acknowledged === "" ? {} : { acknowledged: acknowledged === "true" }),
    ...(appId === "" ? {} : { app_id: appId }),
    ...(since === undefined ? {} : { since: `${since}:00:00Z` }),
    ...(tokens.token === undefined ? {} : { page_token: tokens.token }),
    limit: 100,
    order: "desc" as const,
  };
  const events = useRead("securityEvents", [filters], { placeholderData: (prev) => prev, refetchInterval: 30_000 });
  const rows = (events.data?.items ?? []).filter((e) => category === "" || categoryOf(e.kind) === category);
  const setParam = (key: string, value: string): void => {
    const next = new URLSearchParams(params);
    if (value === "") next.delete(key);
    else next.set(key, value);
    setParams(next, { replace: true });
    tokens.reset();
  };
  const all = events.data?.items ?? [];
  const columns: Column<SecurityEvent>[] = [
    { id: "when", header: t("adminArea.security.when"), sortValue: (e) => e.occurred_at, cell: (e) => <time dateTime={e.occurred_at}>{dateTime(e.occurred_at)}</time> },
    { id: "severity", header: t("adminArea.security.severity"), sortValue: (e) => SEVERITIES.indexOf(severityOf(e.severity)), cell: (e) => <SeverityBadge severity={e.severity} /> },
    {
      id: "kind",
      header: t("adminArea.security.kind"),
      rowHeader: true,
      filterValue: (e) => `${e.kind} ${e.scope ?? ""} ${e.reason_code ?? ""}`,
      cell: (e) => (
        <button type="button" className="link-button" onClick={() => { setSelected(e); }}>
          {label("adminArea.security.kinds", e.kind)}
        </button>
      ),
    },
    { id: "category", header: t("adminArea.security.category"), cell: (e) => label("adminArea.security.categories", categoryOf(e.kind)) },
    { id: "class", header: t("adminArea.security.class"), cell: (e) => <ClassPill value={e.data_class} /> },
    { id: "app", header: t("adminArea.security.app"), cell: (e) => (e.app_id === null ? "–" : <AppRecordLink appId={e.app_id}><ShortId value={e.app_id} length={8} /></AppRecordLink>) },
    { id: "count", header: t("adminArea.security.count"), numeric: true, align: "end", sortValue: (e) => e.count, cell: (e) => number(e.count) },
    { id: "state", header: t("adminArea.security.state"), cell: (e) => (e.acknowledged_at === null ? <Badge tone={isUrgent(e) ? "danger" : "warning"}>{t("adminArea.security.open")}</Badge> : <Badge tone="success">{t("adminArea.security.done")}</Badge>) },
  ];
  return (
    <div className="stack">
      <Grid min="11rem">
        <Stat label={t("adminArea.security.kpi.shown")} value={number(all.length)} icon="siren" />
        <Stat label={t("adminArea.security.kpi.urgent")} value={number(all.filter((e) => isUrgent(e) && e.acknowledged_at === null).length)} icon="shield-alert" tone={all.some((e) => isUrgent(e) && e.acknowledged_at === null) ? "danger" : "default"} />
        <Stat label={t("adminArea.security.kpi.exfil")} value={number(all.filter((e) => categoryOf(e.kind) === "exfiltration").length)} icon="shield-off" />
        <Stat label={t("adminArea.security.kpi.flow")} value={number(all.filter((e) => categoryOf(e.kind) === "flow").length)} icon="workflow" />
      </Grid>
      <div className="filters" role="group" aria-label={t("adminArea.common.filters")}>
        <SelectField label={t("adminArea.security.category")} value={category} onChange={(v) => { setCategory((EVENT_CATEGORIES as readonly string[]).includes(v) ? (v as EventCategory) : ""); }} options={EVENT_CATEGORIES.map((c) => ({ value: c, label: label("adminArea.security.categories", c) }))} emptyLabel={t("adminArea.common.all")} />
        <SelectField label={t("adminArea.security.severity")} value={severity} onChange={(v) => { setParam("severity", v); }} options={SEVERITIES.map((s) => ({ value: s, label: label("adminArea.security.severities", s) }))} emptyLabel={t("adminArea.common.all")} />
        <SelectField label={t("adminArea.security.state")} value={acknowledged} onChange={(v) => { setParam("acknowledged", v); }} options={[{ value: "false", label: t("adminArea.security.open") }, { value: "true", label: t("adminArea.security.done") }]} emptyLabel={t("adminArea.common.all")} />
        <SelectField label={t("adminArea.security.period")} value={days} onChange={(v) => { setParam("days", v); }} options={[{ value: "1", label: t("adminArea.common.lastDays", { days: 1 }) }, { value: "7", label: t("adminArea.common.lastDays", { days: 7 }) }, { value: "14", label: t("adminArea.common.lastDays", { days: 14 }) }, { value: "30", label: t("adminArea.common.lastDays", { days: 30 }) }, { value: "90", label: t("adminArea.common.lastDays", { days: 90 }) }]} emptyLabel={t("adminArea.common.allTime")} />
        <TextField label={t("adminArea.security.appId")} value={appId} onChange={(v) => { setParam("app_id", v.trim()); }} />
        <SelectField label={t("adminArea.security.view")} value={grouped ? "grouped" : ""} onChange={(v) => { setParam("view", v); }} options={[{ value: "grouped", label: t("adminArea.security.viewGrouped") }]} emptyLabel={t("adminArea.security.viewSingle")} />
      </div>
      {grouped ? (
        <DataTable
          caption={t("adminArea.security.groupsCaption")}
          columns={[
            { id: "kind", header: t("adminArea.security.kind"), rowHeader: true, sortValue: (g) => label("adminArea.security.kinds", g.kind), cell: (g) => label("adminArea.security.kinds", g.kind) },
            { id: "severity", header: t("adminArea.security.severity"), sortValue: (g) => SEVERITIES.indexOf(severityOf(g.severity)), cell: (g) => <SeverityBadge severity={g.severity} /> },
            { id: "app", header: t("adminArea.security.app"), cell: (g) => (g.appId === null ? t("adminArea.security.noApp") : <AppRecordLink appId={g.appId}><ShortId value={g.appId} length={8} /></AppRecordLink>) },
            { id: "events", header: t("adminArea.security.groupEvents"), numeric: true, align: "end", sortValue: (g) => g.events.length, cell: (g) => number(g.events.length) },
            { id: "open", header: t("adminArea.security.open"), numeric: true, align: "end", sortValue: (g) => g.open.length, cell: (g) => number(g.open.length) },
            { id: "latest", header: t("adminArea.security.latest"), sortValue: (g) => g.latest, cell: (g) => <time dateTime={g.latest}>{dateTime(g.latest)}</time> },
            {
              id: "actions",
              header: t("adminArea.common.actions"),
              cell: (g) =>
                g.open.length > 0 && can("securityAcknowledge") ? (
                  <Button small icon="check" onClick={() => { setBulk(g.open.map((e) => e.id)); }}>
                    {tp("adminArea.security.ackGroup", g.open.length)}
                  </Button>
                ) : null,
            },
          ]}
          rows={groupEvents(rows)}
          getRowId={(g) => g.key}
          loading={events.isFetching && events.data === undefined}
          error={events.error ?? undefined}
          onRetry={() => void events.refetch()}
          emptyTitle={t("adminArea.security.emptyTitle")}
          emptyText={t("adminArea.security.empty")}
          emptyIllustration="shield"
        />
      ) : null}
      {grouped ? null : <DataTable
        caption={t("adminArea.security.eventsCaption")}
        columns={columns}
        rows={rows}
        getRowId={(e) => e.id}
        loading={events.isFetching && events.data === undefined}
        error={events.error ?? undefined}
        onRetry={() => void events.refetch()}
        filterable
        defaultSort={{ column: "when", direction: "desc" }}
        rowClassName={(e) => (isUrgent(e) && e.acknowledged_at === null ? "is-denied" : undefined)}
        storageKey="admin.security.events"
        selectable={can("securityAcknowledge")}
        selected={picked}
        onSelectedChange={setPicked}
        getRowLabel={(e) => `${label("adminArea.security.kinds", e.kind)}, ${dateTime(e.occurred_at)}`}
        bulkActions={(ids) => (
          <Button small icon="check" onClick={() => { setBulk(rows.filter((e) => ids.has(e.id) && e.acknowledged_at === null).map((e) => e.id)); }} disabled={!rows.some((e) => ids.has(e.id) && e.acknowledged_at === null)}>
            {t("adminArea.security.ackSelected")}
          </Button>
        )}
        emptyTitle={t("adminArea.security.emptyTitle")}
        emptyText={t("adminArea.security.empty")}
        emptyIllustration="shield"
        toolbar={
          <Button small icon="download" disabled={rows.length === 0} onClick={() => { saveFile(`security-events-${stamp()}.csv`, toCsv(rows, EVENT_CSV), "text/csv"); }}>
            {t("adminArea.common.exportCsv")}
          </Button>
        }
        pagination={{
          page: tokens.page,
          hasPrevious: tokens.hasPrevious,
          hasNext: events.data?.next_page_token !== null && events.data?.next_page_token !== undefined,
          onPrevious: tokens.previous,
          onNext: () => {
            const next = events.data?.next_page_token;
            if (next !== null && next !== undefined) tokens.next(next);
          },
          busy: events.isFetching,
        }}
      />}
      <BulkAcknowledge
        key={bulk.join(",")}
        ids={bulk}
        onClose={() => {
          setBulk([]);
          setPicked(new Set());
        }}
      />
      <EventDetail key={selected?.id ?? "none"} event={selected} onClose={() => { setSelected(null); }} />
    </div>
  );
}

function Anomalies(): ReactNode {
  const { t, dateTime, number } = useI18n();
  const tokens = usePageTokens();
  const anomalies = useRead("anomalies", [tokens.token, "desc"], { placeholderData: (prev) => prev });
  const [selected, setSelected] = useState<SecurityEvent | null>(null);
  return (
    <QueryView query={anomalies}>
      {(page) => (
        <>
          <DataTable
            caption={t("adminArea.security.anomaliesCaption")}
            columns={[
              { id: "when", header: t("adminArea.security.when"), sortValue: (e) => e.occurred_at, cell: (e) => dateTime(e.occurred_at) },
              { id: "kind", header: t("adminArea.security.kind"), rowHeader: true, cell: (e) => <button type="button" className="link-button" onClick={() => { setSelected(e); }}>{e.kind}</button> },
              { id: "app", header: t("adminArea.security.app"), cell: (e) => (e.app_id === null ? "–" : <AppRecordLink appId={e.app_id}><ShortId value={e.app_id} length={8} /></AppRecordLink>) },
              { id: "observed", header: t("adminArea.security.observedToday"), numeric: true, align: "end", cell: (e) => { const v = detailNumber(e, "rows_today"); return v === null ? "–" : number(v); } },
              { id: "baseline", header: t("adminArea.security.baseline"), numeric: true, align: "end", cell: (e) => { const v = detailNumber(e, "baseline"); return v === null ? "–" : number(v); } },
              { id: "severity", header: t("adminArea.security.severity"), cell: (e) => <SeverityBadge severity={e.severity} /> },
              { id: "state", header: t("adminArea.security.state"), cell: (e) => (e.acknowledged_at === null ? <Badge tone="warning">{t("adminArea.security.open")}</Badge> : <Badge tone="success">{t("adminArea.security.done")}</Badge>) },
            ]}
            rows={page.items}
            getRowId={(e) => e.id}
            defaultSort={{ column: "when", direction: "desc" }}
            pagination={{
              page: tokens.page,
              hasPrevious: tokens.hasPrevious,
              hasNext: page.next_page_token != null,
              onPrevious: tokens.previous,
              onNext: () => {
                const next = page.next_page_token;
                if (next != null) tokens.next(next);
              },
              busy: anomalies.isFetching,
            }}
            emptyTitle={t("adminArea.security.noAnomaliesTitle")}
            emptyText={t("adminArea.security.noAnomalies")}
            emptyIllustration="done"
          />
          <EventDetail key={selected?.id ?? "none"} event={selected} onClose={() => { setSelected(null); }} />
        </>
      )}
    </QueryView>
  );
}

function Decisions(): ReactNode {
  const { t, dateTime } = useI18n();
  const reasonText = useReasonText();
  const tokens = usePageTokens();
  const can = useCan();
  const me = useRead("me", []);
  // In the papaia stack only the auditor may look for one person (PLT-64-A1);
  // the gateway refuses it to everyone else, the field is a hint only. It
  // appears once the profile is known.
  const personFilter = can("decisionPersonFilter") || (me.data !== undefined && uiProfileOf(me.data)?.module_audit_view !== false);
  const [decision, setDecision] = useState<"deny" | "allow" | "">("deny");
  const [subject, setSubject] = useState("");
  const [appId, setAppId] = useState("");
  const filters = {
    limit: 100,
    ...(decision === "" ? {} : { decision }),
    ...(!personFilter || subject.trim() === "" ? {} : { user_sub: subject.trim() }),
    ...(appId.trim() === "" ? {} : { app_id: appId.trim() }),
    ...(tokens.token === undefined ? {} : { page_token: tokens.token }),
  };
  const log = useRead("decisions", [filters], { placeholderData: (prev) => prev });
  const columns: Column<DecisionRecord>[] = [
    { id: "at", header: t("adminArea.security.when"), cell: (d) => dateTime(d.at) },
    { id: "decision", header: t("adminArea.access.decision"), rowHeader: true, cell: (d) => <Badge tone={d.decision === "deny" ? "danger" : "success"}>{d.decision === "deny" ? t("adminArea.common.denied") : t("adminArea.common.allowed")}</Badge> },
    { id: "method", header: t("adminArea.security.method"), cell: (d) => <code>{d.method}</code> },
    { id: "scope", header: t("adminArea.security.scope"), cell: (d) => (d.scope === null ? "–" : <code>{d.scope}</code>) },
    { id: "reasons", header: t("adminArea.security.reason"), cell: (d) => (d.reason_codes.length === 0 ? "–" : d.reason_codes.map(reasonText).join(" · ")) },
    { id: "label", header: t("adminArea.security.class"), cell: (d) => <ClassPill value={d.label} /> },
    { id: "user", header: t("adminArea.security.actor"), cell: (d) => <ShortId value={d.user} length={12} copyLabel={t("adminArea.security.actor")} /> },
    { id: "channel", header: t("adminArea.security.channel"), defaultHidden: true, cell: (d) => d.channel },
    { id: "id", header: t("adminArea.security.decisionId"), defaultHidden: true, cell: (d) => <ShortId value={d.id} copyLabel={t("adminArea.security.decisionId")} /> },
  ];
  return (
    <div className="stack">
      <Alert tone="info"><p>{t("adminArea.security.decisionsIntro")}</p></Alert>
      <div className="filters" role="group" aria-label={t("adminArea.common.filters")}>
        <SelectField label={t("adminArea.access.decision")} value={decision} onChange={(v) => { setDecision(v === "allow" || v === "deny" ? v : ""); tokens.reset(); }} options={[{ value: "deny", label: t("adminArea.common.denied") }, { value: "allow", label: t("adminArea.common.allowed") }]} emptyLabel={t("adminArea.common.all")} />
        {personFilter && <TextField label={t("adminArea.security.subjectFilter")} hint={t("adminArea.security.subjectFilterHint")} value={subject} onChange={(v) => { setSubject(v); tokens.reset(); }} />}
        <TextField label={t("adminArea.security.appId")} value={appId} onChange={(v) => { setAppId(v); tokens.reset(); }} />
      </div>
      <DataTable
        caption={t("adminArea.security.decisionsCaption")}
        columns={columns}
        rows={log.data?.items}
        getRowId={(d) => d.id}
        loading={log.isFetching && log.data === undefined}
        error={log.error ?? undefined}
        onRetry={() => void log.refetch()}
        density="compact"
        storageKey="admin.security.decisions"
        emptyText={t("adminArea.security.noDecisions")}
        pagination={{
          page: tokens.page,
          hasPrevious: tokens.hasPrevious,
          hasNext: log.data?.next_page_token !== null && log.data?.next_page_token !== undefined,
          onPrevious: tokens.previous,
          onNext: () => {
            const next = log.data?.next_page_token;
            if (next !== null && next !== undefined) tokens.next(next);
          },
          busy: log.isFetching,
        }}
      />
    </div>
  );
}

function Freezes(): ReactNode {
  const tr = useI18n();
  const { t, dateTime, number } = tr;
  const can = useCan();
  const toast = useToast();
  const freezes = useRead("freezes", []);
  const [lifting, setLifting] = useState<AppFreeze | null>(null);
  const lift = useWrite("liftFreeze", {
    onSuccess: () => {
      toast.show(t("adminArea.security.freezeLifted"), "success");
      setLifting(null);
    },
  });
  return (
    <QueryView query={freezes}>
      {(list) => (
        <>
          {list.items.length === 0 ? (
            <EmptyState title={t("adminArea.security.noFreezesTitle")} illustration="done">{t("adminArea.security.noFreezes")}</EmptyState>
          ) : (
            <DataTable
              caption={t("adminArea.security.freezesCaption")}
              columns={[
                { id: "app", header: t("adminArea.security.app"), rowHeader: true, cell: (f) => <AppRecordLink appId={f.app_id}><ShortId value={f.app_id} length={12} /></AppRecordLink> },
                { id: "reason", header: t("adminArea.security.reason"), cell: (f) => tr.label("adminArea.security.kinds", f.reason) },
                { id: "since", header: t("adminArea.security.since"), cell: (f) => dateTime(f.since) },
                { id: "rows", header: t("adminArea.security.observedToday"), numeric: true, align: "end", cell: (f) => number(f.rows_today) },
                { id: "baseline", header: t("adminArea.security.baseline"), numeric: true, align: "end", cell: (f) => number(f.baseline) },
                ...(can("liftFreeze") ? [{ id: "actions", header: t("adminArea.common.actions"), hideable: false, cell: (f: AppFreeze) => <Button small onClick={() => { setLifting(f); }}>{t("adminArea.security.liftFreeze")}</Button> }] : []),
              ]}
              rows={list.items}
              getRowId={(f) => f.app_id}
            />
          )}
          <ConfirmDialog
            open={lifting !== null}
            title={t("adminArea.security.liftTitle")}
            description={t("adminArea.security.liftIntro")}
            confirmLabel={t("adminArea.security.liftFreeze")}
            tone="primary"
            busy={lift.isPending}
            {...(lift.isError ? { failure: lift.error } : {})}
            onCancel={() => { setLifting(null); lift.reset(); }}
            onConfirm={() => { if (lifting !== null) lift.mutate([lifting.app_id]); }}
          />
        </>
      )}
    </QueryView>
  );
}

function SecurityCenter(): ReactNode {
  const { t } = useI18n();
  const can = useCan();
  const [params, setParams] = useSearchParams();
  const tabs = [
    ...(can("securityRead") ? [{ id: "events", label: t("adminArea.security.tabs.events"), icon: "siren" as const, content: <Events /> }] : []),
    ...(can("securityRead") ? [{ id: "anomalies", label: t("adminArea.security.tabs.anomalies"), icon: "activity" as const, content: <Anomalies /> }] : []),
    ...(can("gatewayRead") ? [{ id: "decisions", label: t("adminArea.security.tabs.decisions"), icon: "list-filter" as const, content: <Decisions /> }] : []),
    ...(can("gatewayRead") ? [{ id: "freezes", label: t("adminArea.security.tabs.freezes"), icon: "lock" as const, content: <Freezes /> }] : []),
  ];
  const requested = params.get("tab");
  const selected = tabs.some((x) => x.id === requested) ? (requested ?? "") : (tabs[0]?.id ?? "");
  return (
    <>
      <PageHeader eyebrow={t("nav.sections.admin")} title={t("adminArea.security.title")} intro={t("adminArea.security.intro")} />
      <Tabs
        label={t("adminArea.security.title")}
        items={tabs}
        selected={selected}
        onSelect={(id) => {
          setParams({ tab: id }, { replace: true });
        }}
      />
    </>
  );
}

export function SecurityCenterPage(): ReactNode {
  const { t } = useI18n();
  return (
    <RequireCapability capability={["securityRead", "gatewayRead"]} title={t("adminArea.security.title")}>
      <SecurityCenter />
    </RequireCapability>
  );
}
