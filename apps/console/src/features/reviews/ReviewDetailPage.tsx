/**
 * One review: what changes in plain language, the check ampel, the findings
 * and the code diff, then approve or reject under one approver role.
 *
 * The page never decides who may approve: separation of duties, qualification
 * and four-eyes are enforced by the control plane, and a refusal is shown in
 * plain language through the error mapping. The role picker only offers the
 * roles that are still open on this review and that the server says the
 * caller may act under (`my_roles`: held roles, delegation, Q4 team member),
 * so nobody writes a reason only to be refused for a role they do not hold.
 *
 * The risk assessment is the one the platform stored with the release
 * (`release.risk`: tier triggers, required roles, SLA, works-council route,
 * audience size). It is parsed defensively: unknown or missing fields are
 * skipped rather than guessed, because the reviewer must see exactly what
 * the platform decided, not a console interpretation of it.
 */
import { classes } from "@papaia/kit";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { type ReactNode, useState } from "react";
import { Link, useParams } from "react-router";

import { useApi, useSession } from "../../api/context";
import { ApiError } from "../../api/http";
import { invalidate, useRead } from "../../api/queries";
import { type EntryKey, type ReviewDetail, ROLES, severityCounts, slaStateOf } from "../../api/types";

type ReviewModel = NonNullable<ReviewDetail["diff"]["models"]>[number];
import { Button } from "../../components/Button";
import { DiffView, vendoredLast } from "../../components/DiffView";
import { approverText } from "../../components/Approval";
import { Alert, Badge, ErrorState, Loading } from "../../components/Feedback";
import { SelectField } from "../../components/Form";
import { Ampel, CapabilityDiffList, CheckFindings, SlaBadge, TierBadge } from "../../components/Governance";
import { PageHeader } from "../../components/PageHeader";
import { useI18n } from "../../i18n";
import "./reviews.css";
import { ReassignReview } from "./ReassignReview";
import { ProcessesSection } from "../processes/ProcessesSection";
import { rightsWords } from "../builder/shareText";
import { type Decision, ReviewDecisionDialog } from "./ReviewDecisionDialog";
import { CatalogOriginBlock } from "../appcatalog/CatalogOrigin";

export interface RiskTriggerView {
  readonly tier: string;
  readonly code: string;
  readonly detail: string | null;
}

export interface RiskView {
  readonly triggers: readonly RiskTriggerView[];
  readonly slaDays: number | undefined;
  readonly worksCouncil: string | undefined;
  readonly audience: number | undefined;
  readonly postReviewAllowed: boolean | undefined;
}

/** Reads the stored risk assessment; tolerant of older or partial records. */
export function riskView(risk: Readonly<Record<string, unknown>>): RiskView {
  const raw = Array.isArray(risk["triggers"]) ? (risk["triggers"] as unknown[]) : [];
  const triggers = raw.flatMap((entry): RiskTriggerView[] => {
    if (typeof entry !== "object" || entry === null) return [];
    const e = entry as Record<string, unknown>;
    if (typeof e["code"] !== "string") return [];
    return [{ code: e["code"], tier: typeof e["tier"] === "string" ? e["tier"] : "", detail: typeof e["detail"] === "string" ? e["detail"] : null }];
  });
  return {
    triggers,
    slaDays: typeof risk["sla_working_days"] === "number" ? risk["sla_working_days"] : undefined,
    worksCouncil: typeof risk["works_council"] === "string" ? risk["works_council"] : undefined,
    audience: typeof risk["audience_size"] === "number" ? risk["audience_size"] : undefined,
    postReviewAllowed: typeof risk["post_review_allowed"] === "boolean" ? risk["post_review_allowed"] : undefined,
  };
}

function RiskAssessment({ detail }: { readonly detail: ReviewDetail }): ReactNode {
  const tr = useI18n();
  const { t, tp, label, number } = tr;
  const risk = riskView(detail.diff.risk);
  return (
    <section aria-labelledby="review-risk" className="stack-sm">
      <h2 id="review-risk">{t("desk.riskTitle")}</h2>
      <p className="meta">{t("desk.riskIntro")}</p>
      <dl className="desk-facts">
        <div>
          <dt>{t("reviews.tier")}</dt>
          <dd>
            <TierBadge tier={detail.diff.tier} />
          </dd>
        </div>
        <div>
          <dt>{t("reviews.roles")}</dt>
          <dd>{detail.review.required_roles.map((r) => approverText(tr, detail.review.entries, r)).join(", ") || "–"}</dd>
        </div>
        {risk.slaDays === undefined ? null : (
          <div>
            <dt>{t("reviews.sla")}</dt>
            <dd>{tp("publish.workingDays", risk.slaDays)}</dd>
          </div>
        )}
        {risk.audience === undefined ? null : (
          <div>
            <dt>{t("desk.audience")}</dt>
            <dd>{number(risk.audience)}</dd>
          </div>
        )}
        {risk.worksCouncil === undefined ? null : (
          <div>
            <dt>{t("submit.worksCouncilTitle")}</dt>
            <dd>{label("submit.worksCouncil", risk.worksCouncil)}</dd>
          </div>
        )}
      </dl>
      {risk.triggers.length === 0 ? (
        <p className="meta">{t("desk.noTriggers")}</p>
      ) : (
        <ul className="desk-triggers" aria-label={t("submit.triggers")}>
          {risk.triggers.map((trigger) => (
            <li key={`${trigger.code}-${trigger.detail ?? ""}`}>
              {trigger.tier === "" ? null : <TierBadge tier={trigger.tier} />} <span>{label("submit.trigger", trigger.code)}</span>
              {trigger.detail === null ? null : <code className="meta">{trigger.detail}</code>}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

/** Queries the release offers to assistants (`assistant:<name>` scopes), in plain words (ADR-0072). */
export function assistantQueries(detail: ReviewDetail): readonly string[] {
  const scopes = [...detail.diff.approved_scopes, ...detail.diff.changes.filter((c) => c.kind === "permission" && c.op !== "removed").map((c) => c.subject)];
  return [...new Set(scopes.filter((s) => s.startsWith("assistant:")).map((s) => s.slice("assistant:".length)))].sort();
}

function AssistantExposure({ detail }: { readonly detail: ReviewDetail }): ReactNode {
  const { t } = useI18n();
  const names = assistantQueries(detail);
  if (names.length === 0) return null;
  return (
    <section aria-labelledby="review-assistant" className="card stack-sm">
      <h2 id="review-assistant">{t("review.assistantTitle")}</h2>
      <p>{t("review.assistantIntro")}</p>
      <ul>
        {names.map((name) => (
          <li key={name}>{t("review.assistantQuery", { name: name.replace(/_/gu, " ") })}</li>
        ))}
      </ul>
      <p className="meta">{t("review.assistantRules")}</p>
    </section>
  );
}

/** Entries without a decision yet, in the order the server lists them. */
export function openRoles(detail: ReviewDetail): readonly EntryKey[] {
  const decided = new Set(detail.review.decisions.map((d) => d.role));
  return detail.review.required_roles.filter((key) => !decided.has(key));
}

/** Open entries the caller may decide (server hint `my_roles`; absent = none, fail closed). */
export function myOpenRoles(detail: ReviewDetail): readonly EntryKey[] {
  const mine = new Set(detail.review.my_roles ?? []);
  return openRoles(detail).filter((role) => mine.has(role));
}

/** True for a refusal that means "you may not read this" (the server answers 404 for both). */
function isUnavailable(error: unknown): boolean {
  return error instanceof ApiError && (error.status === 404 || error.status === 403);
}

function CodeChanges({ reviewId }: { readonly reviewId: string }): ReactNode {
  const { t } = useI18n();
  const diff = useRead("reviewCodeDiff", [reviewId]);
  if (diff.isError) return isUnavailable(diff.error) ? <p className="meta">{t("review.codeDiffUnavailable")}</p> : <ErrorState error={diff.error} onRetry={() => void diff.refetch()} />;
  if (!diff.isSuccess) return <Loading label={t("review.codeDiffLoading")} />;
  const { base_release_number: base, files } = diff.data;
  return (
    <>
      <p className="meta">{base === null ? t("review.codeDiffFirst") : t("review.codeDiffSince", { base })}</p>
      <DiffView files={vendoredLast(files)} />
    </>
  );
}

type ReviewGrant = NonNullable<ReviewDetail["diff"]["data_sheet"]>["tables"][number]["grants"][number];

/**
 * The release's tables in words: class, personal columns, who may do what and
 * how long entries are kept (usability review). The identifiers stay in the
 * change list and the code.
 */
function DataSheetCard({ detail }: { readonly detail: ReviewDetail }): ReactNode {
  const tr = useI18n();
  const { t, tp, label } = tr;
  const sheet = detail.diff.data_sheet;
  if (sheet == null) return null;
  const who = (g: ReviewGrant): string =>
    g.who === "owner" ? t("manifestForm.storage.grants.owner") : g.who === "audience" ? t("manifestForm.storage.grants.audience") : (g.label ?? t("review.sheet.group", { group: g.group ?? "" }));
  return (
    <section aria-labelledby="review-sheet" className="card stack-sm">
      <h2 id="review-sheet">{t("review.sheet.title")}</h2>
      <dl className="dl">
        <div className="dl__row">
          <dt>{t("review.sheet.retention")}</dt>
          <dd>{sheet.retention_days == null ? t("dataSheet.notSet") : tp("dataSheet.days", sheet.retention_days)}</dd>
        </div>
      </dl>
      {sheet.tables.length === 0 ? (
        <p className="meta">{t("review.sheet.noTables")}</p>
      ) : (
        sheet.tables.map((table) => (
          <div key={table.name} className="stack-sm">
            <h3>
              {t("review.sheet.table", { name: table.name })} <span className="meta">{tp("review.sheet.tableFacts", table.columns, { class: label("dataClass", table.data_class) })}</span>
            </h3>
            <dl className="dl">
              <div className="dl__row">
                <dt>{t("review.sheet.personal")}</dt>
                <dd>{table.personal_columns.length === 0 ? t("dataSheet.none") : table.personal_columns.join(", ")}</dd>
              </div>
              {/* The author's word that data is not about people: the reviewer judges it (N1, ADR-0061). */}
              {(table.not_personal ?? []).length === 0 ? null : (
                <div className="dl__row">
                  <dt>{t("review.sheet.notPersonal")}</dt>
                  <dd>
                    <ul className="desk-models">
                      {(table.not_personal ?? []).map((d) => (
                        <li key={d.column ?? ""}>{d.column == null ? t("review.sheet.notPersonalTable", { reason: d.reason }) : t("review.sheet.notPersonalColumn", { column: d.column, reason: d.reason })}</li>
                      ))}
                    </ul>
                  </dd>
                </div>
              )}
              <div className="dl__row">
                <dt>{t("review.sheet.rights")}</dt>
                <dd>
                  <ul className="desk-models">
                    {table.grants.map((g) => (
                      <li key={`${g.who}-${g.group ?? ""}`}>
                        {who(g)}: {rightsWords(tr, g.operations, g.rows, g.assign ?? false)}
                      </li>
                    ))}
                  </ul>
                </dd>
              </div>
            </dl>
          </div>
        ))
      )}
    </section>
  );
}

/** Who asked, for what, with which data and for whom: what a reviewer judges first (ADR-0065). */
/** Where the reviewed version came from, when the app was taken over from a catalog (ADR-0116). */
function ReviewCatalogOrigin({ appId, releaseId }: { readonly appId: string; readonly releaseId: string }): ReactNode {
  const release = useRead("release", [appId, releaseId]);
  if (release.isError) return <CatalogOriginBlock appId={appId} />;
  if (release.data === undefined) return null;
  return <CatalogOriginBlock appId={appId} commit={release.data.commit_sha} />;
}

function ReviewSummaryCard({ detail }: { readonly detail: ReviewDetail }): ReactNode {
  const { t, tp, label } = useI18n();
  const { review } = detail;
  const audience = riskView(detail.diff.risk).audience;
  const memory = detail.diff.company_memory_models;
  const models = detail.diff.models ?? [];
  const modelText = (m: ReviewModel): string => {
    if (m.locations === undefined || m.locations.length === 0 || m.max_class == null) return t("review.modelUnknown", { alias: m.alias });
    // The first backend serves; the others stand in, in this order.
    const where = m.locations
      .map((location, i) => {
        const host = m.hosts?.[i];
        return host === undefined || host === "" ? label("llmLocation", location) : t("review.modelWhere", { location: label("llmLocation", location), host });
      })
      .join(" / ");
    return t("review.modelLine", { alias: m.alias, where, class: label("dataClass", m.max_class) });
  };
  const live = review.kind !== "pre" && review.app_slug !== null;
  return (
    <section aria-labelledby="review-summary" className="card stack-sm">
      <h2 id="review-summary">{t("review.summaryTitle")}</h2>
      <dl className="dl">
        <div className="dl__row">
          <dt>{t("review.summary.requester")}</dt>
          <dd>{review.requested_by_name ?? t("review.unknownPerson")}</dd>
        </div>
        {review.team == null ? null : (
          <div className="dl__row">
            <dt>{t("review.summary.team")}</dt>
            <dd>{review.team}</dd>
          </div>
        )}
        {review.release_number == null ? null : (
          <div className="dl__row">
            <dt>{t("review.summary.version")}</dt>
            <dd>{review.release_number}</dd>
          </div>
        )}
        <div className="dl__row">
          <dt>{t("review.summary.purpose")}</dt>
          <dd>{review.purpose ?? t("dataSheet.notSet")}</dd>
        </div>
        {review.data_class == null ? null : (
          <div className="dl__row">
            <dt>{t("review.summary.data")}</dt>
            <dd>{label("dataClass", review.data_class)}</dd>
          </div>
        )}
        {review.reach == null ? null : (
          <div className="dl__row">
            <dt>{t("review.summary.reach")}</dt>
            <dd>
              {review.reach === "private" ? t("review.reachPrivate") : label("reach", review.reach)}
              {audience === undefined ? null : <span className="meta"> ({tp("review.audienceCount", audience)})</span>}
            </dd>
          </div>
        )}
        {models.length === 0 ? null : (
          <div className="dl__row">
            <dt>{t("review.summary.models")}</dt>
            <dd>
              <ul className="desk-models">
                {models.map((m) => (
                  <li key={m.alias}>
                    {modelText(m)} <span className="meta">({t(m.with_data ? "review.modelWithData" : "review.modelWithoutData")})</span>
                  </li>
                ))}
              </ul>
            </dd>
          </div>
        )}
        {memory.length === 0 ? null : (
          <div className="dl__row">
            <dt>{t("review.summary.companyMemory")}</dt>
            <dd>{tp("review.companyMemoryModels", memory.length, { models: memory.join(", ") })}</dd>
          </div>
        )}
      </dl>
      {live ? (
        <p className="row">
          <span className="meta">{t("review.previewLive")}</span>
          <Link className="btn btn--secondary btn--sm" to={`/a/${encodeURIComponent(review.app_slug)}`}>
            {t("review.preview")}
          </Link>
        </p>
      ) : review.status === "approved" ? (
        // After the decision there is nothing to preview any more: say where the version stands (N4).
        <p className="meta">{t(review.waits_for_owner ? "review.previewApprovedWaits" : "review.previewApproved")}</p>
      ) : review.status === "open" ? (
        <p className="meta">{t("review.previewPending")}</p>
      ) : null}
    </section>
  );
}

export function ReviewDetailView({ detail }: { readonly detail: ReviewDetail }): ReactNode {
  const tr = useI18n();
  const { t, dateTime, label } = tr;
  const api = useApi();
  const client = useQueryClient();
  const { user } = useSession();
  const { review, diff } = detail;
  const approver = (key: string): string => approverText(tr, review.entries, key);
  const pending = openRoles(detail);
  const roles = myOpenRoles(detail);
  const [role, setRole] = useState<EntryKey | undefined>(roles[0]);
  const chosen = role !== undefined && roles.includes(role) ? role : roles[0];
  const [decision, setDecision] = useState<Decision | undefined>();
  const appName = review.app_name ?? t("reviews.app");
  const claim = useMutation({
    mutationFn: (as: EntryKey) => api.claimReview(review.id, as),
    onSuccess: () => invalidate(client, "claimReview"),
  });
  const isOpen = review.status === "open";

  return (
    <>
      <PageHeader
        title={t("review.title", { app: appName })}
        intro={t("review.requestedAt", { date: dateTime(review.created_at) })}
        breadcrumbs={[{ label: t("reviews.title"), to: "/reviews" }, { label: appName }]}
        actions={
          isOpen && review.claimed_by === null && chosen !== undefined ? (
            <Button busy={claim.isPending} onClick={() => {
              claim.mutate(chosen);
            }}>
              {t("review.claim")}
              <span className={classes.srOnly}> ({t("review.claimRole", { role: approver(chosen) })})</span>
            </Button>
          ) : undefined
        }
      />
      <p className="btn-row">
        <TierBadge tier={review.tier} />
        {isOpen ? <SlaBadge state={slaStateOf(review.due_at)} due={review.due_at} /> : null}
        <Ampel counts={severityCounts(diff.counts)} blocked={diff.blocked} />
        {review.claimed_by === null ? null : (
          <Badge tone="neutral">{review.claimed_by_me ? t("review.claimedByMe") : t("review.claimedByOther")}</Badge>
        )}
      </p>
      {claim.isError ? <ErrorState error={claim.error} triggered /> : null}

      <ReviewSummaryCard detail={detail} />
      <ReviewCatalogOrigin appId={detail.review.app_id} releaseId={detail.review.release_id} />
      <DataSheetCard detail={detail} />
      <section aria-labelledby="review-decide" className="card">
        <h2 id="review-decide">{t("review.decide")}</h2>
        {!isOpen ? (
          <Alert tone="info">
            <p>{t("review.closed", { status: label("reviews.tabs", review.status) })}</p>
          </Alert>
        ) : pending.length === 0 ? (
          <Alert tone="info">
            <p>{t("review.noOpenRole")}</p>
          </Alert>
        ) : chosen === undefined ? (
          <Alert tone="info">
            <p>{t("review.notYourRole", { roles: pending.map((r) => approver(r)).join(", ") })}</p>
          </Alert>
        ) : (
          <>
            {roles.length > 1 ? (
              <SelectField
                label={t("review.role")}
                hint={t("review.roleHint")}
                options={roles.map((r) => ({ value: r, label: approver(r) }))}
                value={chosen}
                onChange={(v) => {
                  setRole(roles.find((r) => r === v));
                }}
              />
            ) : (
              <p className="meta">
                {t("review.role")}: {approver(chosen)}
              </p>
            )}
            {diff.blocked ? (
              <Alert tone="danger">
                <p>{t("review.blockedChecks")}</p>
              </Alert>
            ) : null}
            <p className="meta">{t("desk.stepUpNote")}</p>
            <div className="btn-row">
              <Button variant="primary" disabled={diff.blocked} onClick={() => {
                setDecision("approve");
              }}>
                {t("review.approve")}
              </Button>
              {review.kind === "pre" ? (
                <Button variant="secondary" onClick={() => {
                  setDecision("changes");
                }}>
                  {t("review.requestChanges")}
                </Button>
              ) : null}
              <Button variant="danger" onClick={() => {
                setDecision("reject");
              }}>
                {t("review.reject")}
              </Button>
            </div>
            {review.kind === "pre" ? null : <p className="meta">{t("review.changesOnlyPre")}</p>}
          </>
        )}
      </section>
      <Alert tone="info" title={t("desk.sodTitle")}>
        <p>{t("desk.sodText")}</p>
      </Alert>
      <RiskAssessment detail={detail} />
      <AssistantExposure detail={detail} />
      <section aria-labelledby="review-diff">
        <h2 id="review-diff">{t("review.whatChanges")}</h2>
        <CapabilityDiffList changes={diff.changes} />
      </section>
      <ProcessesSection appId={review.app_id} releaseId={review.release_id} />
      <section aria-labelledby="review-checks">
        <h2 id="review-checks">{t("publish.checks")}</h2>
        <CheckFindings report={diff} collapseInfo />
      </section>
      <section aria-labelledby="review-approvals">
        <h2 id="review-approvals">{t("review.approvals")}</h2>
        {review.decisions.length === 0 ? (
          <p className="meta">{t("review.noApprovals")}</p>
        ) : (
          <ul>
            {review.decisions.map((d) => (
              <li key={`${d.role}-${d.created_at}`}>
                {d.decided_by_name == null
                  ? t("review.decisionLine", { role: approver(d.role), outcome: label("review.outcome", d.decision), date: dateTime(d.created_at) })
                  : t("review.decisionLineBy", { role: approver(d.role), outcome: label("review.outcome", d.decision), who: d.decided_by_name, date: dateTime(d.created_at) })}
                {d.self_approval === true ? <> <Badge tone="warning">{t("approval.selfApproved")}</Badge></> : null}
                {d.reason == null || d.reason === "" ? null : <blockquote className="review-reason">{d.reason}</blockquote>}
              </li>
            ))}
          </ul>
        )}
      </section>
      <section aria-labelledby="review-code">
        <h2 id="review-code">{t("review.codeDiff")}</h2>
        {/* Closed: on a phone the code runs to many screens (usability review). */}
        <details className="review-code">
          <summary>{t("review.codeShow")}</summary>
          <CodeChanges reviewId={review.id} />
        </details>
      </section>

      {isOpen && user.roles.includes(ROLES.admin) ? <ReassignReview reviewId={review.id} /> : null}
      {chosen === undefined ? null : (
        <ReviewDecisionDialog
          reviewId={review.id}
          appName={appName}
          approverRole={chosen}
          live={review.kind !== "pre" && review.app_slug !== null}
          decision={decision}
          onClose={() => {
            setDecision(undefined);
          }}
        />
      )}
    </>
  );
}

export function ReviewDetailPage(): ReactNode {
  const { reviewId = "" } = useParams();
  const api = useApi();
  const query = useQuery({ queryKey: ["review", reviewId], queryFn: () => api.review(reviewId) });
  if (query.isPending) return <Loading />;
  if (query.isError) return <ErrorState error={query.error} onRetry={() => void query.refetch()} />;
  return <ReviewDetailView detail={query.data} />;
}
