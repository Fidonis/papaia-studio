/**
 * Which administration and compliance screens and controls a session may see.
 *
 * Why a separate table instead of `ROLES` from `api/types`: the control plane
 * checks the sixteen platform roles of `papaia_studio_core.roles` (the IdP groups
 * are mapped to them by the gateway). The console must offer exactly the
 * controls the server will accept, otherwise people see buttons that fail
 * with "forbidden" or miss areas they are entitled to. The role names here
 * mirror the server guards route by route; `test/admin/permissions.test.ts`
 * compares them with `papaia_studio_core.roles.PLATFORM_ROLE_NAMES` and with the
 * guards in the control-plane sources, so a renamed role fails in CI.
 *
 * Hiding is a convenience only. Every call is enforced by the server again,
 * and pages still render the server's refusal if a hint was wrong.
 */
import { useSession } from "../../api/context";

/** Platform roles (`papaia_studio_core.roles.PLATFORM_ROLE_NAMES`). */
export const PLATFORM_ROLES = {
  platformAdmin: "platform_admin",
  connectorAdmin: "connector_admin",
  killswitch: "killswitch",
  privacyCoordinator: "privacy_coordinator",
  isoBreakglass: "iso_breakglass",
  helpdesk: "helpdesk",
  qualificationAdmin: "qualification_admin",
  inventoryAdmin: "inventory_admin",
  worksCouncilReader: "works_council_reader",
  dpoReader: "dpo_reader",
  auditor: "auditor",
  teamReviewer: "team_reviewer",
  dataOwner: "data_owner",
  iso: "iso",
  dpo: "dpo",
  worksCouncil: "works_council",
} as const;

export type PlatformRole = (typeof PLATFORM_ROLES)[keyof typeof PLATFORM_ROLES];

const R = PLATFORM_ROLES;

/** Read-only compliance roles (`COMPLIANCE_READERS` in the control plane). */
const COMPLIANCE_READERS: readonly PlatformRole[] = [R.worksCouncilReader, R.dpoReader, R.auditor];
/** Administration readers (`_READERS` in `api/admin.py`). */
const ADMIN_READERS: readonly PlatformRole[] = [R.platformAdmin, R.inventoryAdmin, ...COMPLIANCE_READERS];

/**
 * Capability -> roles that unlock it. Each entry names the server guard it
 * mirrors, so a reviewer can check the pair.
 */
export const CAPABILITIES = {
  /** `GET /admin/dashboard|rbac|data-flows|settings` (`_READERS`). */
  adminRead: ADMIN_READERS,
  /** `POST /admin/access-simulations` (`_SIMULATORS`). */
  simulateAccess: [R.platformAdmin, R.helpdesk, R.inventoryAdmin],
  /** Gateway `GET /gw/v1/admin/decisions`, `POST /gw/v1/admin/simulate`, freezes (`READ_ROLES`). */
  gatewayRead: [R.platformAdmin, R.iso, R.auditor, R.helpdesk, R.dpo, R.dpoReader, R.privacyCoordinator],
  /**
   * Gateway `GET /gw/v1/admin/decisions` with `user_sub`/`user` in the papaia
   * stack (`PERSON_FILTER_ROLE`, PLT-64-A1); standalone it is `gatewayRead`.
   */
  decisionPersonFilter: [R.auditor],
  /** Gateway `POST /gw/v1/admin/freezes/{app}:lift` (`WRITE_ROLES`). */
  liftFreeze: [R.platformAdmin, R.iso, R.killswitch],
  /** `GET /admin/security-events`, `GET /admin/anomalies`. */
  securityRead: [...ADMIN_READERS, R.killswitch],
  /** `POST /admin/security-events/{id}:acknowledge`. */
  securityAcknowledge: [R.platformAdmin, R.killswitch],
  /** `PUT /admin/settings`, presets, policies, configuration documents, quotas. */
  platformWrite: [R.platformAdmin],
  /** `GET /admin/users[/{sub}]`. */
  usersRead: [R.platformAdmin, R.helpdesk, R.qualificationAdmin],
  /** `POST /admin/users/{sub}/qualifications[...:revoke]`. */
  qualificationWrite: [R.qualificationAdmin],
  /** `GET /inventory`, owners, handover tasks, recertifications (`_INVENTORY_READERS`). */
  inventoryRead: [...COMPLIANCE_READERS, R.inventoryAdmin, R.platformAdmin, R.helpdesk],
  /** `GET /apps?view=all` returns every app only for these roles. */
  appsReadAll: [...COMPLIANCE_READERS, R.inventoryAdmin],
  /**
   * `GET /apps/{id}`, its releases and owners for any app (`_REGISTRY_READERS`
   * in `api/apps.py`), so an inventory row opens the app; not the helpdesk.
   */
  appRecordRead: [...COMPLIANCE_READERS, R.inventoryAdmin, R.platformAdmin],
  /** `POST /apps/{id}:freeze|:unfreeze`. */
  appsFreeze: [R.platformAdmin, R.inventoryAdmin],
  /** `GET /killswitches`. */
  killRead: [R.killswitch, R.platformAdmin, R.helpdesk, ...COMPLIANCE_READERS],
  /** `POST /killswitches[...]`, `:preview`, `:confirm`, `:lift`. */
  killWrite: [R.killswitch],
  /** Full catalog entries (URLs, definitions, backends, drift). */
  catalogRead: [R.connectorAdmin, R.platformAdmin, R.inventoryAdmin, ...COMPLIANCE_READERS],
  /** `POST /connectors/{c}/tools/{t}:pin`. */
  catalogWrite: [R.connectorAdmin, R.platformAdmin],
  /**
   * `GET /reviews` lists reviews for every approver role and for compliance
   * readers (`services/reviews.py` `queue_query`). Q4 team members (the
   * "champion") are unlocked by level in the navigation, not by role.
   */
  reviewsRead: [R.teamReviewer, R.dataOwner, R.iso, R.dpo, R.worksCouncil, ...COMPLIANCE_READERS],
  /**
   * Roles that can approve something (`GET /me/tasks`,
   * ADR-0066): approvers, kill-switch holders, platform administrators,
   * data owners and privacy coordinators. The list itself is open to
   * everyone; the menu entry only shows where work can arrive.
   */
  tasksRead: [R.teamReviewer, R.dataOwner, R.iso, R.dpo, R.worksCouncil, R.killswitch, R.platformAdmin, R.privacyCoordinator],
  /** `POST /connectors/{c}/tools/{t}:approve-change` (data owner). */
  toolChangeApprove: [R.dataOwner],
  /** `GET /tool-changes` (F2): data owners decide, catalog readers look. */
  toolChangesRead: [R.dataOwner, R.connectorAdmin, R.platformAdmin, R.inventoryAdmin, ...COMPLIANCE_READERS],
  /** `GET /policies[/{id}]`, `GET /presets`. */
  policiesRead: [R.platformAdmin, ...COMPLIANCE_READERS],
  /** `GET /quotas`. */
  quotasRead: [R.platformAdmin, R.inventoryAdmin, ...COMPLIANCE_READERS],
  /** `GET /trail`, `GET /trail/export`. */
  trailRead: [...COMPLIANCE_READERS, R.platformAdmin, R.isoBreakglass],
  /** `GET /trail/verify`. */
  trailVerify: [R.auditor, R.dpoReader, R.isoBreakglass, R.platformAdmin],
  /** `GET /reports/metrics`, `GET /exports/inventory`. */
  reportsRead: [...COMPLIANCE_READERS, R.platformAdmin, R.inventoryAdmin],
  /** `GET /exports/vvt`: also the data protection officer, who completes the records. */
  vvtRead: [...COMPLIANCE_READERS, R.platformAdmin, R.inventoryAdmin, R.dpo],
  /** `GET /compliance/works-council`. */
  worksCouncilRead: [R.worksCouncilReader, R.worksCouncil, R.dpoReader],
  /** `GET /subjects/requests`. */
  subjectsRead: [R.privacyCoordinator, R.dpoReader],
  /** `POST /subjects/search`, approvals, exports. */
  subjectsWrite: [R.privacyCoordinator],
} as const satisfies Readonly<Record<string, readonly PlatformRole[]>>;

export type Capability = keyof typeof CAPABILITIES;

/** Whether `roles` unlock `capability`. */
export function can(roles: readonly string[], capability: Capability): boolean {
  return (CAPABILITIES[capability] as readonly string[]).some((role) => roles.includes(role));
}

/** Capability check for the signed-in session (UI hint; the server enforces). */
export function useCan(): (capability: Capability) => boolean {
  const roles = useSession().user.roles;
  return (capability) => can(roles, capability);
}
