/**
 * "My data" (contract §5 S10, GDPR Art. 15 and 17).
 *
 * Every person can see what the platform stores about them, without asking
 * anyone: profile from the IdP, qualification evidence, apps they are
 * accountable for, and how many rows apps keep under their name. The page
 * also says plainly what the platform does NOT keep (access-log identities
 * of other people, content, keystrokes, screen time), because that is the
 * question works councils and employees actually ask.
 *
 * Copies, corrections and erasure are requests to the privacy coordinator, not instant
 * actions: erasure has to respect retention duties and the trails other
 * people rely on. The request list shows their status.
 */
import { classes } from "@papaia/kit";
import { type ReactNode, useState } from "react";
import { Link } from "react-router";

import type { MyData, MyDigest, MyRequest } from "../../api/contract02";
import { useRead, useWrite } from "../../api/queries";
import { Button } from "../../components/Button";
import { Card, DescriptionList } from "../../components/Card";
import { Dialog } from "../../components/Dialog";
import { Badge, EmptyState, ErrorState } from "../../components/Feedback";
import { TextArea } from "../../components/Form";
import { PageHeader } from "../../components/PageHeader";
import { useToast } from "../../components/Toasts";
import { useI18n } from "../../i18n";
import { PLATFORM_ROLES } from "../admin/permissions";
import { QueryView } from "../admin/shared/ui";
import { departmentLabel } from "../admin/shared/people";
import { CORRECTION, MAX_NOTE } from "../compliance/corrections";
import { DueLine } from "../compliance/DueLine";
import { TableWrap } from "../../components/TableWrap";

function RequestDialog({ kind, onClose }: { readonly kind: "access" | "erasure"; readonly onClose: () => void }): ReactNode {
  const { t } = useI18n();
  const toast = useToast();
  const [note, setNote] = useState("");
  const request = useWrite("requestMyData", {
    onSuccess: () => {
      toast.show(t("myData.requested"), "success");
      onClose();
    },
  });
  return (
    <Dialog
      open
      title={t(`myData.${kind}Title`)}
      description={t(`myData.${kind}Intro`)}
      onClose={onClose}
      footer={
        <Button variant={kind === "erasure" ? "danger" : "primary"} icon="send" busy={request.isPending} onClick={() => { request.mutate([kind, note.trim()]); }}>
          {t("myData.send")}
        </Button>
      }
    >
      <div className="stack">
        <TextArea label={t("myData.note")} value={note} onChange={setNote} rows={3} maxLength={MAX_NOTE} />
        {request.isError ? <ErrorState error={request.error} triggered /> : null}
      </div>
    </Dialog>
  );
}

/** Asks for a correction (Art. 16); the description is what the coordinators work with. */
function CorrectionDialog({ onClose }: { readonly onClose: () => void }): ReactNode {
  const { t } = useI18n();
  const toast = useToast();
  const [note, setNote] = useState("");
  const [missing, setMissing] = useState(false);
  const request = useWrite("requestMyData", {
    onSuccess: () => {
      toast.show(t("myData.requested"), "success");
      onClose();
    },
  });
  return (
    <Dialog
      open
      title={t("corrections.requestTitle")}
      description={t("corrections.requestIntro")}
      onClose={onClose}
      footer={
        <Button
          variant="primary"
          icon="send"
          busy={request.isPending}
          onClick={() => {
            setMissing(note.trim() === "");
            if (note.trim() !== "") request.mutate([CORRECTION, note.trim()]);
          }}
        >
          {t("myData.send")}
        </Button>
      }
    >
      <div className="stack">
        <TextArea
          label={t("corrections.requestNote")}
          value={note}
          onChange={setNote}
          rows={4}
          maxLength={MAX_NOTE}
          required
          error={missing && note.trim() === "" ? t("corrections.requestNoteRequired") : undefined}
        />
        {request.isError ? <ErrorState error={request.error} triggered /> : null}
      </div>
    </Dialog>
  );
}

const PLATFORM_ROLE_NAMES: ReadonlySet<string> = new Set(Object.values(PLATFORM_ROLES));

/**
 * Roles the platform uses, and how many other roles the identity provider
 * sent (such as its default or offline roles). Only the first are named; the
 * rest mean nothing in the platform and would read as jargon (UI-15).
 */
export function splitRoles(roles: readonly string[]): { readonly platform: readonly string[]; readonly other: number } {
  const platform = roles.filter((r) => PLATFORM_ROLE_NAMES.has(r));
  return { platform, other: roles.length - platform.length };
}

function Overview({ data }: { readonly data: MyData }): ReactNode {
  const { t, tp, label, date, number } = useI18n();
  const roles = splitRoles(data.profile.roles);
  return (
    <div className="stack-lg">
      <Card title={t("myData.profileTitle")} description={t("myData.profileIntro")} level={2}>
        <DescriptionList
          columns={2}
          items={[
            { term: t("myData.name"), value: data.profile.display_name ?? "–" },
            { term: t("myData.department"), value: departmentLabel(data.profile.department) },
            { term: t("myData.groups"), value: number(data.profile.groups_count) },
            {
              term: t("myData.roles"),
              value: (
                <>
                  {roles.platform.length === 0 ? t("myData.noPlatformRole") : <ul className="chip-list">{roles.platform.map((r) => <li key={r} className="chip">{label("adminArea.roles", r)}</li>)}</ul>}
                  {roles.other > 0 ? <p className="meta">{tp("myData.otherRoles", roles.other)}</p> : null}
                </>
              ),
            },
          ]}
        />
      </Card>
      <Card title={t("myData.qualificationTitle")} level={2}>
        {data.qualifications.length === 0 ? (
          <EmptyState>{t("myData.noQualification")}</EmptyState>
        ) : (
          <ul className="stack-sm">
            {data.qualifications.map((q) => (
              <li key={`${q.level}-${q.achieved_at}`}>
                <strong>{q.level}</strong> · {label("adminArea.users.sources", q.source)} · {date(q.achieved_at)}
                {q.valid_until === null ? null : <span className="meta"> · {t("myData.validUntil", { date: date(q.valid_until) })}</span>}
              </li>
            ))}
          </ul>
        )}
      </Card>
      <Card title={t("myData.appsTitle")} level={2}>
        {data.apps_owned.length === 0 ? (
          <EmptyState>{t("myData.noApps")}</EmptyState>
        ) : (
          <ul className="stack-sm">
            {data.apps_owned.map((a) => (
              <li key={`${a.name}-${a.role}`}>
                {a.name} <span className="meta">· {label("myData.ownerRoles", a.role)}</span>
              </li>
            ))}
          </ul>
        )}
        {data.legacy_tools_owned > 0 ? <p className="meta">{t("myData.legacyTools", { count: data.legacy_tools_owned })}</p> : null}
      </Card>
      <Card title={t("myData.storeTitle")} description={t("myData.storeIntro")} level={2}>
        {data.store_rows.length === 0 ? (
          <EmptyState>{t("myData.noStore")}</EmptyState>
        ) : (
          <TableWrap label={t("myData.storeTitle")}>
            <table className="table">
              <caption className={classes.srOnly}>{t("myData.storeTitle")}</caption>
              <thead>
                <tr>
                  <th scope="col">{t("myData.app")}</th>
                  <th scope="col">{t("myData.table")}</th>
                  <th scope="col">{t("myData.rows")}</th>
                </tr>
              </thead>
              <tbody>
                {data.store_rows.map((r) => (
                  <tr key={r.other_apps === true ? "other-apps" : `${r.app_name}-${r.table_label}`}>
                    <th scope="row">{r.other_apps === true ? t("myData.otherApps") : r.app_name}</th>
                    <td>{r.other_apps === true ? t("myData.otherAppsArea") : r.table_label}</td>
                    <td>{number(r.rows)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </TableWrap>
        )}
      </Card>
      <PersonalListsCard favourites={data.favourite_apps ?? 0} recent={data.recent_apps ?? 0} />
      <Card title={t("myData.workflowsTitle")} description={t("myData.workflowsIntro")} level={2}>
        <ul className="stack-sm">
          <li>{t("myData.workflowsStarted", { count: data.started_workflows ?? 0 })}</li>
          <li>{t("myData.workflowsRequested", { count: data.workflow_requests ?? 0 })}</li>
        </ul>
      </Card>
      <Card title={t("myReports.title")} description={t("myReports.intro")} level={2}>
        <Link to="/me/reports">{t("reportNext.myReports")}</Link>
      </Card>
      {data.works_council_digest ? <DigestCard digest={data.works_council_digest} /> : null}
      <Card title={t("myData.notHeldTitle")} level={2}>
        <ul className="stack-sm">
          {data.not_held.map((n) => (
            <li key={n}>
              <Badge tone="success" icon="check">{t("myData.notHeldBadge")}</Badge> {label("myData.notHeld", n)}
            </li>
          ))}
        </ul>
      </Card>
    </div>
  );
}

/** Favourites and recently used apps (ADR-0063): what is kept, and a way to clear it. */
function PersonalListsCard({ favourites, recent }: { readonly favourites: number; readonly recent: number }): ReactNode {
  const { t } = useI18n();
  const clear = useWrite("clearRecentApps");
  return (
    <Card title={t("favourites.myDataTitle")} description={t("favourites.myDataIntro")} level={2}>
      <ul className="stack-sm">
        <li>{t("favourites.myDataFavourites", { count: favourites })}</li>
        <li>{t("favourites.myDataRecent", { count: recent })}</li>
      </ul>
      {recent > 0 ? (
        <Button
          size="sm"
          busy={clear.isPending}
          onClick={() => {
            clear.mutate([]);
          }}
        >
          {t("favourites.clearRecent")}
        </Button>
      ) : null}
    </Card>
  );
}

/** The works-council mail digest subscription (M8): Art. 15 completeness. */
function DigestCard({ digest }: { readonly digest: MyDigest }): ReactNode {
  const { t, label, date, dateTime, number } = useI18n();
  return (
    <Card title={t("myData.digestTitle")} description={t("myData.digestIntro")} level={2}>
      <DescriptionList
        columns={2}
        items={[
          { term: t("myData.digestAddress"), value: digest.address_hint ?? t("myData.digestAddressNone") },
          { term: t("myData.digestStatus"), value: digest.enabled ? t("myData.digestOn") : t("myData.digestOff") },
          { term: t("myData.digestCadence"), value: label("myData.digestCadences", digest.cadence) },
          { term: t("myData.digestImmediate"), value: digest.immediate ? t("myData.digestYes") : t("myData.digestNo") },
          { term: t("myData.digestLocale"), value: digest.locale === null ? t("myData.digestLocaleAuto") : label("myData.digestLocales", digest.locale) },
          { term: t("myData.digestSince"), value: date(digest.created_at) },
          { term: t("myData.digestLastSent"), value: digest.last_sent_at === null ? t("myData.digestNever") : dateTime(digest.last_sent_at) },
          { term: t("myData.digestPending"), value: number(digest.pending_mails) },
          { term: t("myData.digestServed"), value: number(digest.served_periods) },
        ]}
      />
      <p>
        <Link to="/compliance/works-council">{t("myData.digestChange")}</Link>
      </p>
    </Card>
  );
}

/** Requests the coordinators still have to answer. */
const OPEN_STATUSES: ReadonlySet<string> = new Set(["searched", "erasure_pending", "rectification_open"]);

function isCorrection(request: { readonly kind: string }): boolean {
  return request.kind === CORRECTION;
}

/** What the coordinators wrote with their decision; absent on an older control plane. */
function answerOf(request: MyRequest): string {
  return request.answer ?? "";
}

function requestTone(status: string): "danger" | "success" | "neutral" {
  if (status === "rejected" || status === "rectification_rejected") return "danger";
  return status === "erased" || status === "export_approved" || status === "rectified" ? "success" : "neutral";
}

function Requests({ requests }: { readonly requests: MyData["requests"] }): ReactNode {
  const { t, label, dateTime } = useI18n();
  const [kind, setKind] = useState<"access" | "erasure" | "correction" | null>(null);
  return (
    <Card title={t("myData.requestsTitle")} description={t("myData.requestsIntro")} level={2}>
      <div className="stack">
        <div className="btn-row">
          <Button icon="download" onClick={() => { setKind("access"); }}>
            {t("myData.requestAccess")}
          </Button>
          <Button icon="pencil" onClick={() => { setKind("correction"); }}>
            {t("corrections.request")}
          </Button>
          <Button variant="danger" icon="trash-2" onClick={() => { setKind("erasure"); }}>
            {t("myData.requestErasure")}
          </Button>
        </div>
        {requests.length === 0 ? null : (
          <ul className="stack-sm">
            {requests.map((r) => (
              <li key={r.id}>
                {isCorrection(r) ? t("corrections.mine") : label("myData.kinds", r.kind)} · {dateTime(r.created_at)} · <Badge tone={requestTone(r.status)}>{label(isCorrection(r) ? "corrections.statuses" : "myData.statuses", r.status)}</Badge>
                {OPEN_STATUSES.has(r.status) ? <DueLine request={r} /> : null}
                {answerOf(r) === "" ? null : (
                  <div className="request-answer">
                    <p className="meta">{t("myData.answer")}</p>
                    <blockquote>{answerOf(r)}</blockquote>
                  </div>
                )}
              </li>
            ))}
          </ul>
        )}
      </div>
      {kind === "correction" ? <CorrectionDialog onClose={() => { setKind(null); }} /> : null}
      {kind === "access" || kind === "erasure" ? <RequestDialog kind={kind} onClose={() => { setKind(null); }} /> : null}
    </Card>
  );
}

export function MyDataPage(): ReactNode {
  const { t } = useI18n();
  const data = useRead("myData", []);
  return (
    <>
      <PageHeader title={t("myData.title")} intro={t("myData.intro")} />
      <QueryView query={data}>
        {(d) => (
          <div className="stack-lg">
            <Overview data={d} />
            <Requests requests={d.requests} />
          </div>
        )}
      </QueryView>
    </>
  );
}
