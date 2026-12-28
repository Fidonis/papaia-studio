/**
 * Works-council feed with objection period (contract §4 M8, ADR-0040).
 *
 * Every app that touches the categories of the framework agreement appears
 * here with what the works council needs to judge it: purpose, kinds of data
 * as labels, reach, audience size, sources, whether only aggregated figures
 * of at least k people are shown, and the deadline. Members with the role
 * `works_council` may raise an objection before the deadline, withdraw it, or
 * record an agreement; readers (`works_council_reader`) see the same feed
 * without these actions. The server holds or freezes the app; this page only
 * shows the state and sends the decision, each with a fresh sign-in.
 *
 * Names of people who objected are never shown to app owners (the server
 * omits them); the feed shows no personal data of employees at all.
 */
import { type ReactNode, useState } from "react";
import { Link, useSearchParams } from "react-router";

import { useSession } from "../../api/context";
import type { WcFeedItem, WcFeedStatus, WcSource } from "../../api/contract02";
import { useRead, useWrite } from "../../api/queries";
import { asDataClass } from "../../api/types";
import { Button } from "../../components/Button";
import { DescriptionList } from "../../components/Card";
import { type Column, DataTable } from "../../components/DataTable";
import { Dialog, Drawer } from "../../components/Dialog";
import { Alert, Badge, type BadgeTone, ErrorState } from "../../components/Feedback";
import { TextArea, TextField } from "../../components/Form";
import { DataClassBadge } from "../../components/Governance";
import { PageHeader } from "../../components/PageHeader";
import { Tabs } from "../../components/Tabs";
import { useToast } from "../../components/Toasts";
import { RequireCapability } from "../admin/shared/ui";
import { type MessageKey, useI18n } from "../../i18n";
import { purposeLabel } from "../../lib/purpose";
import { PLATFORM_ROLES } from "../admin/permissions";
import { QueryView } from "../admin/shared/ui";
import { DigestSettings } from "../workscouncil/DigestSettings";

const TABS = ["open", "objected", "awaiting_decision", "decided"] as const;
type Tab = (typeof TABS)[number];

/** Feed statuses shown on a tab ("decided" covers deemed consent and agreements). */
export const TAB_STATUSES: Readonly<Record<Tab, readonly WcFeedStatus[]>> = {
  open: ["open"],
  objected: ["objected"],
  awaiting_decision: ["awaiting_decision"],
  decided: ["deemed_consented", "agreed"],
};

const STATUS_TONE: Readonly<Record<WcFeedStatus, BadgeTone>> = {
  open: "info",
  objected: "danger",
  awaiting_decision: "warning",
  deemed_consented: "success",
  agreed: "success",
};

export { purposeLabel };

/** Sources as the server resolved them; older servers only send names. */
function sourcesOf(item: WcFeedItem): readonly WcSource[] {
  return item.sources ?? item.summary.sources.map((name): WcSource => ({ name, kind: "unknown" }));
}

const ENDED_RELEASE: ReadonlySet<string> = new Set(["rejected", "returned", "withdrawn"]);

/** Its version never goes live: nothing to object to and nothing to wait for. */
function isEnded(item: WcFeedItem): boolean {
  return item.status !== "objected" && ENDED_RELEASE.has(item.release_status ?? "");
}

/** What happens next, as the server enforces it. */
function effectOf(item: WcFeedItem): MessageKey {
  if (isEnded(item)) return "worksCouncil.feed.effectEnded";
  if (item.status === "objected") return "worksCouncil.feed.effectObjected";
  if (item.status === "awaiting_decision") return "worksCouncil.feed.effectDecision";
  if (item.status !== "open") return "worksCouncil.feed.effectOther";
  if (item.feed_mode === "live_during_period") return "worksCouncil.feed.effectOpenLive";
  return item.release_status === "pending_review" ? "worksCouncil.feed.effectOpenReview" : "worksCouncil.feed.effectOpen";
}

function StatusBadge({ item }: { readonly item: WcFeedItem }): ReactNode {
  const { t, label } = useI18n();
  const { status } = item;
  if (isEnded(item)) return <Badge tone="neutral" dot>{t("worksCouncil.feed.ended")}</Badge>;
  return <Badge tone={STATUS_TONE[status]} dot>{label("worksCouncil.feed.status", status)}</Badge>;
}

function Deadline({ item }: { readonly item: WcFeedItem }): ReactNode {
  const { t, date } = useI18n();
  if (item.objection_deadline === null) return <>–</>;
  return (
    <span>
      {date(item.objection_deadline)}
      {item.days_left === null || isEnded(item) || item.status !== "open" ? null : (
        <span className="meta"> · {item.days_left <= 0 ? t("worksCouncil.feed.lastDay") : t("worksCouncil.feed.daysLeft", { days: item.days_left })}</span>
      )}
    </span>
  );
}

/**
 * Position in a feed of one or two statuses: the page token per status,
 * `undefined` for its first page and `null` once that status has no more.
 */
export interface FeedPosition {
  readonly primary: string | null | undefined;
  readonly secondary: string | null | undefined;
}

/** The position of the next page, or `null` when neither status has one. */
export function nextFeedPosition(primaryNext: string | null | undefined, secondaryNext: string | null | undefined): FeedPosition | null {
  const primary = primaryNext ?? null;
  const secondary = secondaryNext ?? null;
  return primary === null && secondary === null ? null : { primary, secondary };
}

function FeedTable({ statuses, onOpen }: { readonly statuses: readonly WcFeedStatus[]; readonly onOpen: (id: string) => void }): ReactNode {
  const { t, label } = useI18n();
  const [first = "open", second] = statuses;
  // Both statuses are paged together; a status that ran out shows no rows on
  // later pages (it used to repeat, or for the second status, stop at page 1).
  const [stack, setStack] = useState<readonly FeedPosition[]>([{ primary: undefined, secondary: undefined }]);
  const position = stack[stack.length - 1] ?? { primary: undefined, secondary: undefined };
  const withPrimary = position.primary !== null;
  const withSecondary = second !== undefined && position.secondary !== null;
  const primary = useRead("worksCouncilFeed", [first, position.primary ?? undefined], { enabled: withPrimary });
  const secondary = useRead("worksCouncilFeed", [second ?? first, position.secondary ?? undefined], { enabled: withSecondary });
  const rows = [...(withPrimary ? (primary.data?.items ?? []) : []), ...(withSecondary ? (secondary.data?.items ?? []) : [])];
  const next = nextFeedPosition(withPrimary ? primary.data?.next_page_token : null, withSecondary ? secondary.data?.next_page_token : null);
  const pending = (withPrimary && primary.isPending) || (withSecondary && secondary.isPending);
  const columns: Column<WcFeedItem>[] = [
    {
      id: "app",
      header: t("worksCouncil.app"),
      rowHeader: true,
      sortValue: (i) => i.app.name,
      cell: (i) => (
        <button type="button" className="link-button" onClick={() => { onOpen(i.id); }}>
          {i.app.name}
        </button>
      ),
    },
    { id: "version", header: t("worksCouncil.feed.release"), cell: (i) => t("frameUi.version", { version: i.release_number }) },
    {
      id: "category",
      header: t("worksCouncil.category"),
      cell: (i) => <Badge tone={i.category === "case_by_case" ? "warning" : i.category === "forbidden" ? "danger" : "info"}>{label("worksCouncil.categories", i.category)}</Badge>,
    },
    { id: "purpose", header: t("worksCouncil.feed.purposeCategory"), cell: (i) => purposeLabel(label, i.purpose_category) },
    { id: "deadline", header: t("worksCouncil.deadline"), sortValue: (i) => i.objection_deadline ?? "", cell: (i) => <Deadline item={i} /> },
    { id: "status", header: t("worksCouncil.state"), cell: (i) => <StatusBadge item={i} /> },
  ];
  const error = primary.error ?? secondary.error ?? undefined;
  return (
    <DataTable
      caption={t("worksCouncil.feed.caption")}
      columns={columns}
      rows={pending ? undefined : rows}
      getRowId={(i) => i.id}
      loading={primary.isFetching || secondary.isFetching}
      error={error}
      onRetry={() => {
        void primary.refetch();
        if (second !== undefined) void secondary.refetch();
      }}
      emptyTitle={t("worksCouncil.feed.emptyTitle")}
      emptyText={t("worksCouncil.empty")}
      emptyIllustration="done"
      pagination={{
        page: stack.length,
        hasPrevious: stack.length > 1,
        hasNext: next !== null,
        onPrevious: () => {
          setStack((s) => (s.length > 1 ? s.slice(0, -1) : s));
        },
        onNext: () => {
          if (next !== null) setStack((s) => [...s, next]);
        },
        busy: primary.isFetching || secondary.isFetching,
      }}
    />
  );
}

type Action = "object" | "withdraw" | "withdrawAll" | "agreement";

function ActionDialog({ item, action, count, onClose }: {
  readonly item: WcFeedItem;
  readonly action: Action;
  /** Standing objections (for the body withdrawal). */
  readonly count: number;
  readonly onClose: () => void;
}): ReactNode {
  const { t } = useI18n();
  const toast = useToast();
  const [text, setText] = useState("");
  const [reference, setReference] = useState("");
  const [error, setError] = useState<string | undefined>();
  const done = (key: "worksCouncil.object.raised" | "worksCouncil.object.withdrawn" | "worksCouncil.object.withdrawnAll" | "worksCouncil.object.recorded"): void => {
    toast.show(t(key), "success");
    onClose();
  };
  const raise = useWrite("raiseObjection", { onSuccess: () => { done("worksCouncil.object.raised"); } });
  const withdraw = useWrite("withdrawObjection", {
    onSuccess: () => { done(action === "withdrawAll" ? "worksCouncil.object.withdrawnAll" : "worksCouncil.object.withdrawn"); },
  });
  const record = useWrite("recordAgreement", { onSuccess: () => { done("worksCouncil.object.recorded"); } });
  const write = action === "object" ? raise : action === "agreement" ? record : withdraw;
  const submit = (): void => {
    if (action === "object") {
      if (text.trim().length < 10) {
        setError(t("worksCouncil.object.reasonTooShort"));
        return;
      }
      raise.mutate([item.id, text.trim()]);
    } else if (action === "withdraw") {
      withdraw.mutate([item.id, text.trim()]);
    } else if (action === "withdrawAll") {
      // A decision of the whole body: every standing objection, with the resolution in the trail (RT-16, UI-11).
      if (reference.trim().length < 3) {
        setError(t("worksCouncil.object.resolutionRequired"));
        return;
      }
      withdraw.mutate([item.id, text.trim(), reference.trim()]);
    } else {
      if (reference.trim().length < 3) {
        setError(t("worksCouncil.object.referenceRequired"));
        return;
      }
      record.mutate([item.id, reference.trim(), text.trim()]);
    }
    setError(undefined);
  };
  return (
    <Dialog
      open
      title={t(`worksCouncil.object.${action}Title`, { app: item.app.name })}
      description={t(`worksCouncil.object.${action}Intro`, { count })}
      onClose={onClose}
      dismissible={false}
      footer={
        <Button variant={action === "object" ? "danger" : "primary"} busy={write.isPending} onClick={submit}>
          {t(`worksCouncil.object.${action}Confirm`)}
        </Button>
      }
    >
      <form
        className="stack"
        onSubmit={(e) => {
          e.preventDefault();
          submit();
        }}
      >
        {action === "agreement" ? (
          <TextField label={t("worksCouncil.object.reference")} hint={t("worksCouncil.object.referenceHint")} value={reference} onChange={setReference} required maxLength={200} {...(error === undefined ? {} : { error })} />
        ) : null}
        {action === "withdrawAll" ? (
          <TextField label={t("worksCouncil.object.resolution")} hint={t("worksCouncil.object.resolutionHint")} value={reference} onChange={setReference} required maxLength={200} {...(error === undefined ? {} : { error })} />
        ) : null}
        <TextArea
          label={action === "object" ? t("worksCouncil.object.reason") : t("worksCouncil.object.note")}
          {...(action === "object" ? { hint: t("worksCouncil.object.reasonHint") } : {})}
          value={text}
          onChange={setText}
          required={action === "object"}
          rows={4}
          maxLength={action === "object" ? 4000 : 1000}
          showCount
          {...(action === "object" && error !== undefined ? { error } : {})}
        />
        <p className="meta">{t("worksCouncil.object.stepUp")}</p>
        {write.isError ? <ErrorState error={write.error} triggered /> : null}
      </form>
    </Dialog>
  );
}

function ItemDetail({ item, canDecide }: { readonly item: WcFeedItem; readonly canDecide: boolean }): ReactNode {
  const { t, label, number, dateTime } = useI18n();
  const [action, setAction] = useState<Action | null>(null);
  const s = item.summary;
  const open = item.objections?.filter((o) => o.withdrawn_at === null) ?? [];
  const sources = sourcesOf(item);
  const purpose = item.purpose ?? "";
  return (
    <div className="stack">
      <DescriptionList
        columns={2}
        items={[
          { term: t("worksCouncil.state"), value: <StatusBadge item={item} /> },
          { term: t("worksCouncil.deadline"), value: <Deadline item={item} /> },
          { term: t("worksCouncil.feed.purposeCategory"), value: purposeLabel(label, item.purpose_category) },
          { term: t("worksCouncil.category"), value: label("worksCouncil.categories", item.category) },
          { term: t("dataSheet.reach"), value: label("reach", s.reach) },
          {
            term: t("worksCouncil.feed.audience"),
            value: (
              <>
                {s.audience_size === null ? t("worksCouncil.feed.audienceUnknown") : number(s.audience_size)}
                <span className="meta"> · {t("worksCouncil.feed.audienceHint")}</span>
              </>
            ),
          },
          ...(s.k_min === null ? [] : [{ term: t("worksCouncil.feed.kMin"), value: t("worksCouncil.feed.kMinValue", { k: s.k_min }) }]),
          { term: t("worksCouncil.feed.release"), value: t("frameUi.version", { version: item.release_number }) },
          { term: t("worksCouncil.feed.published"), value: dateTime(item.published_at) },
        ]}
      />
      <section aria-labelledby="wc-purpose" className="stack-sm">
        <h3 id="wc-purpose">{t("worksCouncil.feed.purpose")}</h3>
        {purpose === "" ? <p className="meta">{t("worksCouncil.feed.noPurpose")}</p> : <p>{purpose}</p>}
      </section>
      <section aria-labelledby="wc-classes" className="stack-sm">
        <h3 id="wc-classes">{t("worksCouncil.classes")}</h3>
        <ul className="chip-list">
          {s.classes.map((c) => (
            <li key={c}>
              <DataClassBadge value={asDataClass(c)} />
            </li>
          ))}
        </ul>
        {s.aggregating_only ? (
          <Alert tone="info">
            <p>{t("worksCouncil.feed.aggregatedOnly", { k: s.k_min ?? 5 })}</p>
          </Alert>
        ) : null}
      </section>
      <section aria-labelledby="wc-sources" className="stack-sm">
        <h3 id="wc-sources">{t("worksCouncil.feed.sources")}</h3>
        {sources.length === 0 ? (
          <p className="meta">{t("worksCouncil.feed.noSources")}</p>
        ) : (
          <ul className="stack-sm">
            {sources.map((x) => (
              <li key={x.name}>
                <strong>{x.purpose ?? x.name}</strong>
                <span className="meta">
                  {" "}· {t(x.kind === "view" ? "worksCouncil.feed.sourceView" : x.kind === "connector" ? "worksCouncil.feed.sourceConnector" : "worksCouncil.feed.sourceUnknown")}
                  {x.purpose === undefined || x.purpose === null ? null : <> ({x.name})</>}
                  {x.aggregating === true && x.k_min !== undefined && x.k_min !== null ? <> · {t("worksCouncil.feed.sourceAggregated", { k: x.k_min })}</> : null}
                </span>
              </li>
            ))}
          </ul>
        )}
      </section>
      {item.agreement_ref === null ? null : (
        <p>
          <strong>{t("worksCouncil.object.reference")}:</strong> {item.agreement_ref}
        </p>
      )}
      {open.length === 0 ? null : (
        <section aria-labelledby="wc-objections" className="stack-sm">
          <h3 id="wc-objections">{t("worksCouncil.feed.objections")}</h3>
          <ul className="stack-sm">
            {open.map((o) => (
              <li key={o.id}>
                <p className="meta">{dateTime(o.raised_at)}</p>
                <p>{o.reason}</p>
              </li>
            ))}
          </ul>
        </section>
      )}
      <Alert tone="info">
        <p>{t(effectOf(item))}</p>
      </Alert>
      {item.review_waiting === undefined || item.review_waiting === null ? null : (
        <Alert
          tone="warning"
          actions={
            <Link className="btn btn--secondary btn--sm" to={`/reviews/${encodeURIComponent(item.review_waiting)}`}>
              {t("worksCouncil.feed.toReview")}
            </Link>
          }
        >
          <p>{t("worksCouncil.feed.reviewWaiting")}</p>
        </Alert>
      )}
      {canDecide ? (
        <div className="btn-row">
          {item.can_object ? (
            <Button variant="danger" icon="ban" onClick={() => { setAction("object"); }}>
              {t("worksCouncil.object.objectButton")}
            </Button>
          ) : null}
          {/* A member withdraws only their own objection (RT-16); the server refuses others. */}
          {item.status === "objected" && open.some((o) => o.is_own === true) ? (
            <Button icon="refresh-cw" onClick={() => { setAction("withdraw"); }}>
              {t("worksCouncil.object.withdrawButton")}
            </Button>
          ) : null}
          {/* Other members' objections only go by a resolution of the body (UI-11). */}
          {item.status === "objected" && open.some((o) => o.is_own !== true) ? (
            <Button icon="users" onClick={() => { setAction("withdrawAll"); }}>
              {t("worksCouncil.object.withdrawAllButton", { count: open.length })}
            </Button>
          ) : null}
          {!isEnded(item) && (item.status === "objected" || item.status === "awaiting_decision" || item.status === "open") ? (
            <Button variant="primary" icon="file-text" onClick={() => { setAction("agreement"); }}>
              {t("worksCouncil.object.agreementButton")}
            </Button>
          ) : null}
        </div>
      ) : (
        <p className="meta">{t("worksCouncil.feed.readOnly")}</p>
      )}
      {action === null ? null : <ActionDialog item={item} action={action} count={open.length} onClose={() => { setAction(null); }} />}
    </div>
  );
}

function ItemDrawer({ id, onClose }: { readonly id: string | null; readonly onClose: () => void }): ReactNode {
  const { t } = useI18n();
  const roles = useSession().user.roles;
  const item = useRead("worksCouncilItem", [id ?? ""], { enabled: id !== null });
  return (
    <Drawer open={id !== null} title={item.data?.app.name ?? t("worksCouncil.feed.itemTitle")} onClose={onClose} size="lg">
      {id === null ? null : <QueryView query={item}>{(data) => <ItemDetail item={data} canDecide={roles.includes(PLATFORM_ROLES.worksCouncil)} />}</QueryView>}
    </Drawer>
  );
}

/** Only roles that may read the feed see the page (F14), not a form that then fails. */
export function WorksCouncilPage(): ReactNode {
  const { t } = useI18n();
  return (
    <RequireCapability capability="worksCouncilRead" title={t("worksCouncil.title")}>
      <WorksCouncil />
    </RequireCapability>
  );
}

function WorksCouncil(): ReactNode {
  const { t } = useI18n();
  const roles = useSession().user.roles;
  // The mail reminder is for members only (ADR-0056), not for other readers of the feed.
  const member = roles.includes(PLATFORM_ROLES.worksCouncil) || roles.includes(PLATFORM_ROLES.worksCouncilReader);
  const [params, setParams] = useSearchParams();
  const requested = params.get("tab");
  const tab: Tab = (TABS as readonly (string | null)[]).includes(requested) ? (requested as Tab) : "open";
  const selectedItem = params.get("item");
  const select = (next: Record<string, string>): void => {
    setParams(next, { replace: true });
  };
  return (
    <>
      <PageHeader eyebrow={t("nav.sections.compliance")} title={t("worksCouncil.title")} intro={t("worksCouncil.feed.intro")} />
      <div data-tour="wc-feed">
        <Tabs
          label={t("worksCouncil.title")}
          selected={tab}
          onSelect={(id) => { select({ tab: id }); }}
          items={TABS.map((id) => ({
            id,
            label: t(`worksCouncil.feed.tabs.${id}`),
            content: <FeedTable key={id} statuses={TAB_STATUSES[id]} onOpen={(item) => { select({ tab: id, item }); }} />,
          }))}
        />
      </div>
      {member ? (
        <div data-tour="wc-digest">
          <DigestSettings />
        </div>
      ) : null}
      <ItemDrawer id={selectedItem} onClose={() => { select({ tab }); }} />
    </>
  );
}
