/**
 * Governance trail event types and their plain-language labels.
 *
 * The control plane's `TrailEventType` is the source of truth;
 * `test/trailEvents.test.ts` reads it and fails when this list drifts. The
 * audit screen shows labels for business and compliance readers and keeps
 * the technical code in a tooltip, because auditors correlate with exports
 * and logs by code.
 */
import type { Translator } from "../../i18n";

/** Governance trail event types (control plane `TrailEventType`), grouped for the audit filter. */
export const TRAIL_EVENT_GROUPS = {
  apps: ["app.created", "app.forked", "app.updated", "app.frozen", "app.unfrozen", "app.archived", "app.restored", "app.erased", "draft.committed", "draft.restored", "release.requested", "release.blocked", "release.promoted", "release.rolled_back", "release.withdrawn", "scope.changed", "visibility.changed", "share.created", "share.activated", "share.revoked", "studio.share.notified", "studio.review.notified", "owner.changed", "handover.created", "handover.completed", "recertification.confirmed", "problem.reported", "problem.resolved", "draft.imported", "release.post_review_reverted", "app.audit_relevant_changed", "data_handover.received", "data_handover.checked", "data_handover.refused", "data_handover.drafted", "release.restored", "app.exported", "app.co_author_added", "app.co_author_removed", "release.deputy_missing", "build_request.created", "build_request.closed", "integration_request.created", "flow_enable_request.created", "flow_enable_request.declined", "flow_enable_request.fulfilled"],
  reviews: ["review.created", "review.claimed", "review.delegated", "review.approved", "review.rejected", "review.changes_requested", "review.sod_denied", "review.passed_on", "review.reassigned", "review.escalated", "deputy.added", "deputy.removed"],
  kill: ["kill.triggered", "kill.confirmed", "kill.lift_requested", "kill.lifted", "kill.lift_denied", "kill.escalated"],
  policy: ["policy.proposed", "policy.activated", "policy.rejected", "config.applied", "config.proposed", "config.approved", "config.rejected", "quota.changed", "app_catalog.updated", "profile.proposed", "profile.bootstrap_activated", "branding.changed", "config.approval_recorded"],
  catalog: ["connector.changed", "connector.tool_pinned", "connector.tool_change_proposed", "connector.tool_change_approved", "connector.schema_drift", "view.changed", "data_source.changed", "llm_model.changed", "llm_model.tested", "legacy_tool.changed", "catalog.creation_proposed", "catalog.creation_approved", "catalog.creation_rejected", "catalog.seed_applied", "platform.sources_changed"],
  people: ["principal.deactivated", "principal.moved", "qualification.imported", "qualification.quiz_passed", "qualification.revoked", "admin.access_simulated", "principal.access_revoked"],
  privacy: ["subject.searched", "subject.export_approved", "subject.exported", "subject.erasure_requested", "subject.erased", "subject.journal_reapplied", "subject.request_rejected", "subject.self_requested", "subject.rectified", "me.settings_changed", "me.data_erased", "trail.reidentified", "trail.exported", "security_event.acknowledged"],
  worksCouncil: ["wc.item_published", "wc.objection_raised", "wc.objection_withdrawn", "wc.agreement_recorded", "wc.deemed_consent", "wc.digest_settings_changed", "wc.digest_sent"],
  kiosk: ["kiosk.device_created", "kiosk.device_changed", "kiosk.enrolment_code_issued", "kiosk.device_enrolled", "kiosk.device_revoked"],
} as const;

export type TrailEventGroup = keyof typeof TRAIL_EVENT_GROUPS;
export type TrailEventType = (typeof TRAIL_EVENT_GROUPS)[TrailEventGroup][number];

/** Every known event type, in display order. */
export const TRAIL_EVENT_TYPES: readonly TrailEventType[] = Object.values(TRAIL_EVENT_GROUPS).flat();

/** Whether `code` is a known event type. */
export function isTrailEventType(code: string): code is TrailEventType {
  return (TRAIL_EVENT_TYPES as readonly string[]).includes(code);
}

/**
 * Label of an event type. Unknown codes (a newer control plane) stay
 * readable as "Other event (code)" instead of disappearing.
 */
export function trailEventLabel(tr: Pick<Translator, "label" | "t">, code: string): string {
  return isTrailEventType(code) ? tr.label("audit.events", code) : tr.t("audit.unknownEvent", { code });
}
