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
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { type ReactNode, useState } from "react";
import { Link, useParams } from "react-router";

import { useApi } from "../../api/context";
import { ApiError } from "../../api/http";
import { invalidate } from "../../api/queries";
import { type ApproverRole, type ReviewDetail, severityCounts, slaStateOf } from "../../api/types";
import { Button } from "../../components/Button";
import { DiffView } from "../../components/DiffView";
import { Alert, Badge, ErrorState, Loading } from "../../components/Feedback";
import { SelectField } from "../../components/Form";
import { Ampel, CapabilityDiffList, CheckFindings, SlaBadge, TierBadge } from "../../components/Governance";
import { PageHeader } from "../../components/PageHeader";
import { useI18n } from "../../i18n";
import "./reviews.css";
import { type Decision, ReviewDecisionDialog } from "./ReviewDecisionDialog";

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
  const { t, tp, label, number } = useI18n();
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
          <dd>{detail.review.required_roles.map((r) => label("approver", r)).join(", ") || "–"}</dd>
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

const APPROVER_ROLES: readonly ApproverRole[] = ["team_reviewer", "data_owner", "iso", "dpo", "works_council"];

/** Required roles without a decision yet, in the order the server lists them. */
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

export function openRoles(detail: ReviewDetail): readonly ApproverRole[] {
  const decided = new Set(detail.review.decisions.map((d) => d.role));
  return detail.review.required_roles.filter(
    (role): role is ApproverRole => (APPROVER_ROLES as readonly string[]).includes(role) && !decided.has(role),
  );
}

/** Open roles the caller may decide under (server hint `my_roles`; absent = none, fail closed). */
export function myOpenRoles(detail: ReviewDetail): readonly ApproverRole[] {
  const mine = new Set(detail.review.my_roles ?? []);
  return openRoles(detail).filter((role) => mine.has(role));
}

/** True for a refusal that means "you may not read this" (the server answers 404 for both). */
function isUnavailable(error: unknown): boolean {
  return error instanceof ApiError && (error.status === 404 || error.status === 403);
}

function CodeChanges({ appId, releaseId }: { readonly appId: string; readonly releaseId: string }): ReactNode {
  const { t } = useI18n();
  const api = useApi();
  const release = useQuery({ queryKey: ["release", appId, releaseId], queryFn: () => api.release(appId, releaseId) });
  const sha = release.data?.commit_sha;
  const diff = useQuery({
    queryKey: ["commitDiff", appId, sha],
    queryFn: () => api.commitDiff(appId, sha ?? ""),
    enabled: sha !== undefined,
  });
  const error = release.isError ? release.error : diff.isError ? diff.error : null;
  if (error !== null && isUnavailable(error)) return <p className="meta">{t("review.codeDiffUnavailable")}</p>;
  if (error !== null) return <ErrorState error={error} />;
  if (!diff.isSuccess) return <Loading label={t("review.codeDiffLoading")} />;
  return <DiffView files={diff.data.files} />;
}

/** Who asked, for what, with which data and for whom: what a reviewer judges first (ADR-0065). */
function ReviewSummaryCard({ detail }: { readonly detail: ReviewDetail }): ReactNode {
  const { t, tp, label } = useI18n();
  const { review } = detail;
  const audience = riskView(detail.diff.risk).audience;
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
              {label("reach", review.reach)}
              {audience === undefined ? null : <span className="meta"> ({tp("review.audienceCount", audience)})</span>}
            </dd>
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
      ) : (
        <p className="meta">{t("review.previewPending")}</p>
      )}
    </section>
  );
}

export function ReviewDetailView({ detail }: { readonly detail: ReviewDetail }): ReactNode {
  const { t, dateTime, label } = useI18n();
  const api = useApi();
  const client = useQueryClient();
  const { review, diff } = detail;
  const pending = openRoles(detail);
  const roles = myOpenRoles(detail);
  const [role, setRole] = useState<ApproverRole | undefined>(roles[0]);
  const chosen = role !== undefined && roles.includes(role) ? role : roles[0];
  const [decision, setDecision] = useState<Decision | undefined>();
  const appName = review.app_name ?? t("reviews.app");
  const claim = useMutation({
    mutationFn: (as: ApproverRole) => api.claimReview(review.id, as),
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
              {t("review.claimAs", { role: label("approver", chosen) })}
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
      <Alert tone="info" title={t("desk.sodTitle")}>
        <p>{t("desk.sodText")}</p>
      </Alert>
      <RiskAssessment detail={detail} />
      <AssistantExposure detail={detail} />
      <section aria-labelledby="review-diff">
        <h2 id="review-diff">{t("review.whatChanges")}</h2>
        <CapabilityDiffList changes={diff.changes} />
      </section>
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
                  ? t("review.decisionLine", { role: label("approver", d.role), outcome: label("review.outcome", d.decision), date: dateTime(d.created_at) })
                  : t("review.decisionLineBy", { role: label("approver", d.role), outcome: label("review.outcome", d.decision), who: d.decided_by_name, date: dateTime(d.created_at) })}
              </li>
            ))}
          </ul>
        )}
      </section>
      <section aria-labelledby="review-code">
        <h2 id="review-code">{t("review.codeDiff")}</h2>
        <CodeChanges appId={review.app_id} releaseId={review.release_id} />
      </section>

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
            <p>{t("review.notYourRole", { roles: pending.map((r) => label("approver", r)).join(", ") })}</p>
          </Alert>
        ) : (
          <>
            {roles.length > 1 ? (
              <SelectField
                label={t("review.role")}
                hint={t("review.roleHint")}
                options={roles.map((r) => ({ value: r, label: label("approver", r) }))}
                value={chosen}
                onChange={(v) => {
                  setRole(roles.find((r) => r === v));
                }}
              />
            ) : (
              <p className="meta">
                {t("review.role")}: {label("approver", chosen)}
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
      {chosen === undefined ? null : (
        <ReviewDecisionDialog
          reviewId={review.id}
          appName={appName}
          approverRole={chosen}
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
