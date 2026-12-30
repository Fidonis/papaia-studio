/**
 * Vocabulary of security events for the security center.
 *
 * Events come from three places: the shell bridge and the in-frame prelude
 * (an app tried a blocked browser API, a foreign message, a link outside the
 * allowlist), the gateway (information-flow refusals, deny bursts, volume
 * anomalies, authentication failures) and the control plane (problem reports
 * marked suspicious). The kinds are open strings on the wire, so the console
 * groups them into categories an administrator acts on; an unknown kind
 * lands in `other` and is still shown verbatim.
 */
import type { SecurityEvent } from "../../../api/types";

export const EVENT_CATEGORIES = ["exfiltration", "flow", "anomaly", "auth", "integrity", "malware", "other"] as const;
export type EventCategory = (typeof EVENT_CATEGORIES)[number];

/** Bridge and prelude observations: an app trying to get data out of the sandbox. */
const EXFILTRATION = new Set([
  "blocked_api",
  "link_blocked",
  "frame_navigation",
  "foreign_source",
  "foreign_origin",
  "duplicate_handshake",
  "handshake_mismatch",
  "malformed_message",
  "unsupported_protocol",
  "method_not_allowed",
  "payload_too_large",
  "invalid_params",
  "too_many_in_flight",
  "request_rate",
  "duplicate_id",
  "replayed_id",
  "csp_violation",
]);

/** Gateway information-flow and channel refusals. */
const FLOW = new Set(["ifc_denied", "ifc_frame_unknown", "ifc_frame_missing", "ifc_frame_replay", "ifc_frame_cross_app", "channel_forbidden", "sink_refused"]);

/** Volume and behaviour anomalies. */
const ANOMALY_PREFIX = "anomaly.";
const ANOMALY = new Set(["deny_burst", "app_auto_frozen", "volume_anomaly"]);

/** Authentication and session failures. */
const AUTH = new Set(["csrf_failure", "bearer_rejected", "oauth_refresh_reuse", "admin_forbidden", "login_failed", "builder_scope_beyond_ceiling", "builder_proposal_foreign"]);

/** Platform integrity (schema drift, proxy path tampering, suspicious reports). */
const INTEGRITY = new Set(["schema_drift", "proxy_path_rejected", "problem_report_suspicious", "decision_log_read"]);

/** A file people picked that the virus scanner refused (ADR-0117). */
const MALWARE = new Set(["file_infected"]);

/** Category of an event kind. */
export function categoryOf(kind: string): EventCategory {
  if (EXFILTRATION.has(kind)) return "exfiltration";
  if (FLOW.has(kind) || kind.startsWith("ifc_")) return "flow";
  if (kind.startsWith(ANOMALY_PREFIX) || ANOMALY.has(kind)) return "anomaly";
  if (AUTH.has(kind)) return "auth";
  if (INTEGRITY.has(kind)) return "integrity";
  if (MALWARE.has(kind)) return "malware";
  return "other";
}

/** Severities in the order the gateway assigns them (unknown = info). */
export const SEVERITIES = ["info", "warn", "high", "critical"] as const;
export type Severity = (typeof SEVERITIES)[number];

export function severityOf(value: string): Severity {
  return (SEVERITIES as readonly string[]).includes(value) ? (value as Severity) : "info";
}

/** High and critical events need an acknowledgement (and may trigger the anomaly response). */
export function isUrgent(event: Pick<SecurityEvent, "severity">): boolean {
  const s = severityOf(event.severity);
  return s === "high" || s === "critical";
}

/** A number from an event's details (`rows_today`, `baseline`, `count`), if present. */
export function detailNumber(event: Pick<SecurityEvent, "details">, key: string): number | null {
  const value = event.details[key];
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

/** Text detail values that are safe to show (closed vocabulary or short identifiers). */
export function detailText(event: Pick<SecurityEvent, "details">, key: string): string | null {
  const value = event.details[key];
  return typeof value === "string" && value.length <= 200 ? value : null;
}
