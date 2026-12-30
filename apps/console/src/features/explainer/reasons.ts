/**
 * Reason codes explained in plain language ("why can't I ...?").
 *
 * The gateway and the control plane refuse with closed reason codes
 * (`papaia_studio_core.policy`, gateway `message_key`s, problem `code`s). This
 * module maps every code a person can meet to one explanation entry, so a
 * link from an error, the runner's info panel or a support conversation
 * always lands on the right paragraph. Unknown codes fall back to a generic
 * entry instead of a dead link. The mapping never reveals anything the code
 * itself does not: the explanation is per code, not per resource.
 */

export const REASON_GROUPS = ["access", "app", "dataProtection", "building", "limits"] as const;
export type ReasonGroup = (typeof REASON_GROUPS)[number];

export const REASONS = {
  user_forbidden: "access",
  attribute_required: "access",
  ifc_label: "access",
  ifc_reader_groups: "access",
  tenant_mismatch: "access",
  app_unavailable: "access",
  killed: "app",
  undeclared: "app",
  unapproved: "app",
  author_ceiling: "app",
  constraint: "app",
  schema_drift: "app",
  source_missing: "app",
  class_policy: "dataProtection",
  ifc_egress: "dataProtection",
  ifc_export: "dataProtection",
  ifc_llm: "dataProtection",
  llm_route_unavailable: "dataProtection",
  network_blocked: "dataProtection",
  link_blocked: "dataProtection",
  volume: "dataProtection",
  confirmation_required: "dataProtection",
  qualification_required: "building",
  qualification_expired: "building",
  separation_of_duties: "building",
  account_not_personal: "building",
  step_up_required: "building",
  channel_forbidden: "building",
  rate_limited: "limits",
  quota_exceeded: "limits",
  generic: "limits",
} as const satisfies Readonly<Record<string, ReasonGroup>>;

export type ReasonId = keyof typeof REASONS;

const ALIASES: Readonly<Record<string, ReasonId>> = {
  ifc_label_above_clearance: "ifc_label",
  ifc_reader_groups_missing: "ifc_reader_groups",
  ifc_egress_label: "ifc_egress",
  ifc_egress_restricted: "ifc_egress",
  ifc_egress_target: "ifc_egress",
  // Data would flow to a less protected source or to rows others can see.
  ifc_tool_argument_label: "ifc_egress",
  ifc_store_write_down: "ifc_egress",
  // The row would be above what its own writer may see.
  ifc_store_above_clearance: "ifc_label",
  ifc_export_label: "ifc_export",
  ifc_llm_label: "ifc_llm",
  ifc_frame_foreign_release: "app_unavailable",
  ifc_frame_foreign_session: "app_unavailable",
  ifc_frame_required: "app_unavailable",
  ifc_frame_unknown: "app_unavailable",
  volume_budget: "volume",
  volume_frozen: "volume",
  not_found: "app_unavailable",
  forbidden: "user_forbidden",
  method_not_allowed: "undeclared",
  blocked_api: "network_blocked",
  link_opened: "link_blocked",
};

/** Explanation entry for a reason code, message key or problem code. */
export function reasonOf(code: string | null | undefined): ReasonId {
  if (code === null || code === undefined) return "generic";
  const bare = code.trim().replace(/^(policy|gateway|errors\.codes)\./u, "");
  if (Object.hasOwn(REASONS, bare)) return bare as ReasonId;
  // Own properties only: "__proto__" or "constructor" must not resolve to Object.prototype members.
  return Object.hasOwn(ALIASES, bare) ? (ALIASES[bare] ?? "generic") : "generic";
}

/** Link to the explanation of `code`. */
export function whyPath(code: string | null | undefined): string {
  return `/help/why?code=${encodeURIComponent(reasonOf(code))}`;
}

/** Reasons of a group, in declaration order. */
export function reasonsIn(group: ReasonGroup): ReasonId[] {
  return (Object.keys(REASONS) as ReasonId[]).filter((id) => REASONS[id] === group);
}
