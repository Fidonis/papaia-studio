/**
 * Wire shapes of release 0.2 routes and fields, written from the binding
 * contract (`docs/architecture/backlog-0.2-contract.md`) and ADR-0048.
 *
 * Why hand-written here instead of generated: release 0.2 is built in
 * parallel; the control plane's OpenAPI document gains these routes in the
 * same release, and the console must be written against the contract before
 * that document is regenerated (contract §0.5). Each type names the contract
 * section it mirrors. At integration, `npm run api:generate` regenerates
 * `generated/control-plane.ts`; a type here whose schema then exists becomes
 * an alias of `Schemas[...]` (`test/contract.test.ts` lists every route this
 * module calls that the OpenAPI document does not offer yet, and accepts it
 * only while the contract declares it).
 *
 * The field readers at the bottom read new fields of existing answers
 * defensively (`identity` on data-access items, `ui_profile` on `/me`, ...):
 * before integration the generated types do not know them, and a server that
 * does not send them yet must not break a screen. Unknown values fall back to
 * the safe reading (for example "runs with platform rights" is shown only when
 * the server says so; a missing value is never treated as "person").
 */
import type { CheckReport, DataAccessItem, DataClass, RiskTier } from "./types";

// --- B-BADGE: release status (contract §3) ---------------------------------------

/** `CatalogAppOut.status` / `LaunchOut.status` from release 0.2 on. */
export const RELEASE_STATUSES = ["private", "testgroup", "post_review_pending", "reviewed", "self_approved", "no_approval_needed", "rejected", "preview"] as const;
export type ReleaseStatus = (typeof RELEASE_STATUSES)[number];

/**
 * Narrows a server status to the 0.2 vocabulary. Release 0.1 servers send
 * `draft` for live private releases (the bug B-BADGE fixes) and `team` for
 * released team apps; both are mapped so a mixed deployment during an upgrade
 * never shows "Draft" for a live app again.
 */
export function asReleaseStatus(value: string | null | undefined): ReleaseStatus {
  if ((RELEASE_STATUSES as readonly string[]).includes(value ?? "")) return value as ReleaseStatus;
  if (value === "team") return "testgroup";
  if (value === "draft") return "private";
  return "preview";
}

// --- M5: bundle import (contract §4 M5) -----------------------------------------

export interface FixHint {
  /** Stable within the import: `<code>:<file>:<line>`. */
  readonly id: string;
  readonly code: string;
  readonly file: string;
  readonly line: number | null;
  readonly kind: "auto" | "guided";
  readonly title_key: string;
  readonly explain_key: string;
  /** Unified diff for `auto`, `null` for `guided`. */
  readonly patch: string | null;
}

export interface ImportResult {
  readonly import_id: string;
  readonly commit_sha: string;
  readonly files_added: number;
  readonly files_replaced: number;
  readonly files_removed: number;
  readonly manifest_generated: boolean;
  readonly entry: string;
  readonly report: CheckReport;
  readonly fixes: readonly FixHint[];
  /** Only on `POST /apps:import`: the app that was created. */
  readonly app?: { readonly id: string; readonly slug: string; readonly name: string };
}

/** Form fields of `POST /apps:import` besides the files. */
export interface ImportAppFields {
  readonly name: string;
  readonly team: string;
  readonly purpose?: string;
}

/** Form fields of `POST /apps/{id}/drafts/{draft}:import` besides the files. */
export interface ImportDraftFields {
  readonly mode: "replace" | "merge";
  readonly message?: string;
}

/** What is uploaded: one ZIP archive, or files with their relative paths. */
export type ImportPayload =
  | { readonly kind: "archive"; readonly archive: Blob; readonly filename: string }
  | { readonly kind: "files"; readonly files: readonly { readonly path: string; readonly file: Blob }[] };

// --- M8: works-council feed (contract §4 M8) --------------------------------------

export const WC_FEED_STATUSES = ["open", "objected", "awaiting_decision", "deemed_consented", "agreed"] as const;
export type WcFeedStatus = (typeof WC_FEED_STATUSES)[number];

export interface WcFeedSummary {
  readonly classes: readonly DataClass[];
  readonly reach: string;
  readonly audience_size: number | null;
  readonly sources: readonly string[];
  readonly aggregating_only: boolean;
  readonly k_min: number | null;
}

/** A source of the app resolved to its kind and stated purpose (UI-08). */
export interface WcSource {
  readonly name: string;
  readonly kind: "view" | "connector" | "unknown";
  readonly purpose?: string | null;
  readonly aggregating?: boolean | null;
  readonly k_min?: number | null;
}

export type WcFeedMode = "hold_until_deadline" | "live_during_period";

/** Objection as the works council sees it (ADR-0048: no names of other members). */
export interface WcObjection {
  readonly id: string;
  readonly reason: string;
  readonly raised_at: string;
  readonly withdrawn_at: string | null;
  readonly is_own?: boolean;
}

export interface WcFeedItem {
  readonly id: string;
  readonly app: { readonly id: string; readonly slug: string; readonly name: string; readonly team: string | null };
  readonly release_number: number;
  readonly category: "allowed" | "case_by_case" | "forbidden";
  readonly purpose_category: string;
  /** Stated purpose of processing (UI-08); absent from servers before 0.2.1. */
  readonly purpose?: string;
  readonly summary: WcFeedSummary;
  readonly sources?: readonly WcSource[];
  /** How the item holds the release (UI-16); `null` for items published before it was recorded. */
  readonly feed_mode?: WcFeedMode | null;
  readonly status: WcFeedStatus;
  readonly objection_deadline: string | null;
  readonly days_left: number | null;
  readonly published_at: string;
  readonly decided_at: string | null;
  readonly agreement_ref: string | null;
  readonly can_object: boolean;
  /** Status of the version; a rejected, returned or withdrawn one asks for nothing any more. */
  readonly release_status?: string;
  /** The open review that still needs the works council's own approval. */
  readonly review_waiting?: string | null;
  readonly objections?: readonly WcObjection[];
}

export interface WcFeedPage {
  readonly items: readonly WcFeedItem[];
  readonly next_page_token?: string | null;
}

/** M8: the caller's works-council mail digest (ADR-0056). */
export type WcDigestCadence = "weekly" | "daily";
export interface WcDigestSettings {
  /** False when the operator has not switched the digest on. */
  readonly available: boolean;
  /** Whether the verified address from the sign-in is known. */
  readonly address_known: boolean;
  /** Masked address, for example "b…@example.org". */
  readonly address_hint: string | null;
  /** The address lies outside the organisation's mail domains: no mail. */
  readonly address_refused: boolean;
  readonly enabled: boolean;
  readonly cadence: WcDigestCadence;
  readonly immediate: boolean;
  /** Chosen language; `null` follows the sign-in or the organisation. */
  readonly locale: "de" | "en" | null;
  readonly effective_locale: "de" | "en";
  readonly last_sent_at: string | null;
}
export interface WcDigestInput {
  readonly enabled: boolean;
  readonly cadence: WcDigestCadence;
  readonly immediate: boolean;
  readonly locale: "de" | "en" | null;
}

/** Works-council state of a release as the author sees it (ADR-0048). */
export interface ReleaseWorksCouncil {
  readonly status: WcFeedStatus;
  readonly objection_deadline: string | null;
  /** The version cannot go live now, whatever the review says. */
  readonly holds: boolean;
  /** Why the works council objected; it never says who. */
  readonly reasons: readonly string[];
}

// --- M9: size profiles (contract §4 M9) --------------------------------------------

export const SIZE_PROFILES = ["small", "professional", "midsize", "large"] as const;
export type SizeProfile = (typeof SIZE_PROFILES)[number];

/** Administration areas a profile may hide (never the access simulator or kill switches). */
export const ADMIN_AREAS = ["data-flows", "quotas", "security-events", "llm-models", "policies"] as const;
export type AdminArea = (typeof ADMIN_AREAS)[number];

export const MINIMUM_ROLES = ["platform_admin", "killswitch", "team_reviewer", "data_owner", "dpo"] as const;
export type MinimumRole = (typeof MINIMUM_ROLES)[number];

/** What one choice would bring, read from its preset on the server (UI-06). */
export interface ProfileOption {
  readonly size_profile: SizeProfile;
  readonly works_council_present: boolean;
  readonly preset_name: string;
  readonly hidden_areas: readonly AdminArea[];
  readonly role_minimums: Readonly<Partial<Record<MinimumRole, number>>>;
  readonly max_tier: string;
  readonly post_review: boolean;
  readonly works_council_features: boolean;
  /** The caller may activate this choice alone right now (ADR-0055). */
  readonly bootstrap_allowed: boolean;
}

export interface Profile {
  readonly size_profile: SizeProfile | null;
  readonly works_council_present: boolean;
  readonly preset_name: string;
  readonly pending_policy_id: string | null;
  readonly hidden_areas: readonly AdminArea[];
  readonly role_minimums: Readonly<Partial<Record<MinimumRole, number>>>;
  readonly role_counts: Readonly<Partial<Record<MinimumRole, number>>>;
  readonly unmet: readonly MinimumRole[];
  /** No preset was ever activated and exactly one platform administrator is known (ADR-0055). */
  readonly bootstrap_available?: boolean;
  /** Every choice with its preset data; absent from an older control plane. */
  readonly options?: readonly ProfileOption[];
}

export interface ProfileInput {
  readonly size_profile: SizeProfile;
  readonly works_council_present: boolean;
  /** First activation by the only administrator, without an approval (ADR-0055). */
  readonly activate_now?: boolean;
}

/** `GET /api/v1/me` → `ui_profile` (contract §4 M9). */
export interface UiProfile {
  readonly size_profile: SizeProfile | null;
  readonly hidden_areas: readonly AdminArea[];
  readonly works_council_features: boolean;
  /** Feed items that still hold or wait; the feed stays in the menu while any exist (UI-10). */
  readonly works_council_pending?: number;
  /** `false` in the papaia stack: audit is read in papaia-audit, not here (GV-01). */
  readonly module_audit_view?: boolean;
}

// --- M6: revoke access (contract §4 M6) ---------------------------------------------

export interface RevokeAccessResult {
  readonly revocation_seq: number;
}

// --- S2: deputies and capacity (contract §5 S2) --------------------------------------

export const DEPUTY_ROLES = ["team_reviewer", "data_owner", "dpo", "iso", "works_council"] as const;

export interface Deputy {
  readonly id: string;
  readonly deputy: { readonly sub: string; readonly display_name: string | null };
  readonly roles: readonly string[];
  readonly valid_from: string;
  readonly valid_until: string;
}

/** A person who can stand in for some of the caller's approver roles (UI-14). */
export interface DeputyCandidate {
  readonly sub: string;
  readonly display_name: string | null;
  /** Only the approver roles the caller and this person share. */
  readonly roles: readonly string[];
}

export interface DeputyInput {
  readonly deputy_sub: string;
  readonly roles: readonly string[];
  readonly valid_from: string;
  readonly valid_until: string;
}

export type CapacityWarning = "no_holder" | "single_holder" | "overdue_share_high";

export interface ReviewerCapacity {
  readonly per_tier: readonly {
    readonly tier: RiskTier;
    readonly open: number;
    readonly overdue: number;
    readonly median_hours_to_decision_90d: number | null;
    readonly role_holders: number;
    readonly holders_with_deputy: number;
  }[];
  readonly warnings: readonly CapacityWarning[];
}

// --- S3: build rules (contract §5 S3) -----------------------------------------------

export interface VettedLibrary {
  readonly name: string;
  readonly version: string;
  readonly license: string;
  readonly purpose: string;
}

export interface PromptPack {
  readonly locale: string;
  readonly markdown: string;
  readonly libraries: readonly VettedLibrary[];
}

// --- S9: kiosk devices (contract §5 S9) ----------------------------------------------

export interface KioskDevice {
  readonly id: string;
  readonly name: string;
  readonly location: string;
  readonly allowed_app_ids: readonly string[];
  readonly idle_seconds: number;
  readonly max_session_minutes: number;
  readonly allow_export: boolean;
  readonly created_at: string;
  readonly revoked_at: string | null;
  /** Whether a device secret is set (enrolled at least once). */
  readonly enrolled?: boolean;
}

export interface KioskDeviceInput {
  readonly name: string;
  readonly location: string;
  readonly allowed_app_ids: readonly string[];
  readonly idle_seconds: number;
  readonly max_session_minutes: number;
  readonly allow_export: boolean;
}

/** `GET /gw/v1/kiosk/device`: what the signed-out start page shows (UI-12). */
export interface KioskDeviceInfo {
  readonly device_name: string;
  readonly location: string;
}

export interface EnrolmentCode {
  readonly code: string;
  readonly expires_at: string;
}

/** `GET /gw/v1/session` → `kiosk` (contract §5 S9). */
export interface KioskSessionInfo {
  readonly device_name: string;
  readonly idle_seconds: number;
  readonly max_session_minutes: number;
  /** Apps the device is limited to; 0: no limit, the person's own apps. */
  readonly assigned_apps?: number;
}

// --- S10: My data (contract §5 S10) ---------------------------------------------------

export type NotHeld = "access_log_identity" | "content" | "keystrokes" | "screen_time";

export interface MyRequest {
  readonly id: string;
  readonly kind: "access" | "erasure" | "rectification";
  readonly status: string;
  readonly created_at: string;
  /** One calendar month after it came in; absent on an older control plane. */
  readonly due_at?: string;
  /** What the coordinators wrote with their decision (ADR-0100); absent on an older control plane. */
  readonly answer?: string | null;
}

export interface MyData {
  readonly profile: { readonly display_name: string | null; readonly department: string | null; readonly groups_count: number; readonly roles: readonly string[] };
  readonly qualifications: readonly { readonly level: string; readonly source: string; readonly achieved_at: string; readonly valid_until: string | null }[];
  readonly apps_owned: readonly { readonly name: string; readonly role: string }[];
  readonly legacy_tools_owned: number;
  readonly store_rows: readonly { readonly app_name: string; readonly table_label: string; readonly rows: number; readonly other_apps?: boolean }[];
  readonly requests: readonly MyRequest[];
  readonly not_held: readonly NotHeld[];
  /** Works-council mail digest subscription (M8); absent or `null` without one. */
  readonly works_council_digest?: MyDigest | null;
  /** Starred apps and "recently used" entries (ADR-0063); counts only. */
  readonly favourite_apps?: number;
  readonly recent_apps?: number;
  /** Workflows started from apps in the last 90 days, and own requests to enable one (ADR-0092). */
  readonly started_workflows?: number;
  readonly workflow_requests?: number;
}

/** The person's works-council mail digest subscription as "My data" shows it (M8, ADR-0056). */
export interface MyDigest {
  readonly address_hint: string | null;
  readonly enabled: boolean;
  readonly cadence: "weekly" | "daily";
  readonly immediate: boolean;
  readonly locale: "de" | "en" | null;
  readonly idp_locale: string | null;
  readonly last_sent_at: string | null;
  readonly created_at: string;
  readonly pending_mails: number;
  readonly served_periods: number;
}

// --- C6: preset editor (contract §6 C6) ------------------------------------------------

export interface PresetValidation {
  readonly valid: boolean;
  readonly errors: readonly { readonly field: string; readonly code: string; readonly message_key: string }[];
  /** The parsed YAML mapping (also below a floor); `null` when the text is not a mapping. */
  readonly document?: Readonly<Record<string, unknown>> | null;
}

/** `GET /presets` `fields[]`: how the editor renders one preset field (core `field_metadata`). */
export interface PresetFieldMeta {
  readonly name: string;
  readonly type: "bool" | "int" | "number" | "string" | "enum" | "enum_list" | "class" | "tier" | "map" | "object" | (string & {});
  readonly allowed: readonly string[];
  readonly floor_key: string | null;
  readonly help_key: string;
  readonly minimum?: number | null;
  readonly maximum?: number | null;
  /** Highest class a `class` field may take (its floor). */
  readonly ceiling?: string | null;
}

export interface PolicyDiff {
  readonly unified_diff: string;
  readonly changes: readonly { readonly field: string; readonly old: unknown; readonly new: unknown; readonly weakens: boolean }[];
}

// --- KM-5: knowledge hints (contract §7 KM-5) ------------------------------------------

export interface KnowledgeHint {
  readonly source_id: string;
  readonly system: string;
  readonly kind: "studio_connector" | "not_connected" | "reference";
  readonly connector: string | null;
  readonly suggested_scopes: readonly string[];
}

export interface KnowledgeHints {
  readonly available: boolean;
  readonly hints: readonly KnowledgeHint[];
}

// --- "Meine Aufgaben" of every module (gateway, PLT-81) ---------------------------------

/** Where a task opens: a console path, the Manager's role page, or another module's interface. */
export type TaskLink =
  | { readonly kind: "studio"; readonly path: string }
  | { readonly kind: "manager" }
  | { readonly kind: "module"; readonly url: string };

/** One task as the gateway shows it: no ids of the source, no deciding action. */
export interface TaskListItem {
  readonly id: string;
  readonly source: string;
  /** Name of the module the task comes from ("Studio", "Flow", "Data"). */
  readonly source_label: string;
  /** The same name in both languages; an older gateway sends only `source_label`. */
  readonly source_labels?: { readonly de: string; readonly en: string };
  readonly kind: string;
  readonly title: { readonly de?: string; readonly en?: string };
  readonly subject: string | null;
  readonly folder: string | null;
  readonly created_at: string | null;
  readonly due_at: string | null;
  readonly risk_level: "G" | "T" | "H" | "K" | null;
  /** `null`: the module gives no address; the console names the module instead. */
  readonly link: TaskLink | null;
}

/** `GET /gw/v1/me/tasks`: the list and the count of the platform kit's collector. */
export interface TaskList {
  readonly tasks: readonly TaskListItem[];
  readonly count: number;
  readonly overdue: number;
  /** Modules that did not answer, in the collector's order. */
  readonly unavailable: readonly string[];
  /** One hint line per module that did not answer, in both languages. */
  readonly hints: { readonly de: readonly string[]; readonly en: readonly string[] };
}

// --- S6: attachments (contract §5 S6) ---------------------------------------------------

export interface AttachmentReceipt {
  readonly id: string;
  readonly width: number;
  readonly height: number;
  readonly bytes: number;
}

/** A file the gateway checked and stored (ADR-0117, `POST /gw/v1/files`). */
export interface FileReceipt {
  readonly id: string;
  readonly name: string;
  readonly bytes: number;
  /** Type found from the content. */
  readonly mime: string;
  readonly status: "pending" | "clean" | "infected";
}

// --- Field readers for new fields on existing answers ----------------------------------

function field(value: unknown, name: string): unknown {
  return typeof value === "object" && value !== null ? (value as Readonly<Record<string, unknown>>)[name] : undefined;
}

function strings(value: unknown): string[] {
  return Array.isArray(value) ? value.filter((v): v is string => typeof v === "string") : [];
}

/** `DataAccessItemOut.identity` (S5): `platform` when the view runs with the platform's login. */
export function identityOf(item: DataAccessItem): "person" | "platform" | null {
  const value = field(item, "identity");
  return value === "person" || value === "platform" ? value : null;
}

/** `ViewOut.identity_mode` (S5). */
export function identityModeOf(view: unknown): "service" | "user_context" | "user_token" | null {
  const value = field(view, "identity_mode");
  return value === "service" || value === "user_context" || value === "user_token" ? value : null;
}

/** `state` of a connector, data source or LLM model (B-4EYES). */
export function isPendingCreation(entry: unknown): boolean {
  return field(entry, "state") === "pending_creation";
}

/** `ConnectorOut.context_assertion` (S1); `null` when the server does not say. */
export function contextAssertionOf(connector: unknown): "off" | "send" | null {
  const value = field(connector, "context_assertion");
  return value === "off" || value === "send" ? value : null;
}

/** `ConnectorOut.knowledge_source` (KM-4). */
export function knowledgeSourceOf(connector: unknown): string | null {
  const value = field(connector, "knowledge_source");
  return typeof value === "string" && value !== "" ? value : null;
}

/** `PresetsOut.fields` (C6): editor field metadata; malformed entries are dropped. */
export function presetFieldsOf(presets: unknown): PresetFieldMeta[] {
  const raw = field(presets, "fields");
  if (!Array.isArray(raw)) return [];
  const out: PresetFieldMeta[] = [];
  for (const item of raw as readonly unknown[]) {
    const name = field(item, "name");
    const type = field(item, "type");
    const help = field(item, "help_key");
    if (typeof name !== "string" || typeof type !== "string" || typeof help !== "string") continue;
    const floor = field(item, "floor_key");
    const num = (key: string): number | null => {
      const value = field(item, key);
      return typeof value === "number" && Number.isFinite(value) ? value : null;
    };
    const ceiling = field(item, "ceiling");
    out.push({
      name,
      type,
      allowed: strings(field(item, "allowed")),
      floor_key: typeof floor === "string" ? floor : null,
      help_key: help,
      minimum: num("minimum"),
      maximum: num("maximum"),
      ceiling: typeof ceiling === "string" ? ceiling : null,
    });
  }
  return out;
}

/** `PresetsOut.builtin_documents` (C6): the shipped presets' content by name. */
export function builtinDocumentsOf(presets: unknown): Readonly<Record<string, Readonly<Record<string, unknown>>>> {
  const raw = field(presets, "builtin_documents");
  if (typeof raw !== "object" || raw === null) return {};
  return Object.fromEntries(
    Object.entries(raw as Readonly<Record<string, unknown>>).filter(
      (entry): entry is [string, Readonly<Record<string, unknown>>] => typeof entry[1] === "object" && entry[1] !== null && !Array.isArray(entry[1]),
    ),
  );
}

/** `MeOut.ui_profile` (M9); `null` before the server sends it (nothing is hidden then). */
export function uiProfileOf(me: unknown): UiProfile | null {
  const raw = field(me, "ui_profile");
  if (typeof raw !== "object" || raw === null) return null;
  const size = field(raw, "size_profile");
  return {
    size_profile: (SIZE_PROFILES as readonly unknown[]).includes(size) ? (size as SizeProfile) : null,
    hidden_areas: strings(field(raw, "hidden_areas")).filter((a): a is AdminArea => (ADMIN_AREAS as readonly string[]).includes(a)),
    works_council_features: field(raw, "works_council_features") !== false,
    works_council_pending: typeof field(raw, "works_council_pending") === "number" ? (field(raw, "works_council_pending") as number) : 0,
    module_audit_view: field(raw, "module_audit_view") !== false,
  };
}

/** Audit-relevant flags of an app or inventory row (S11, ADR-0048). */
export function auditRelevanceOf(app: unknown): { readonly relevant: boolean; readonly forced: boolean } {
  const forced = field(app, "audit_relevant_forced") === true;
  return { relevant: forced || field(app, "audit_relevant") === true, forced };
}

/** `ReleaseOut.works_council` (M8, ADR-0048). */
export function releaseWorksCouncilOf(release: unknown): ReleaseWorksCouncil | null {
  const raw = field(release, "works_council");
  const status = field(raw, "status");
  if (!(WC_FEED_STATUSES as readonly unknown[]).includes(status)) return null;
  const deadline = field(raw, "objection_deadline");
  return { status: status as WcFeedStatus, objection_deadline: typeof deadline === "string" ? deadline : null, holds: field(raw, "holds") === true, reasons: strings(field(raw, "reasons")) };
}

/** `GET /gw/v1/session` → `kiosk` (S9). */
export function kioskOf(session: unknown): KioskSessionInfo | null {
  const raw = field(session, "kiosk");
  const name = field(raw, "device_name");
  const idle = field(raw, "idle_seconds");
  const max = field(raw, "max_session_minutes");
  if (typeof name !== "string" || typeof idle !== "number" || typeof max !== "number") return null;
  const assigned = field(raw, "assigned_apps");
  return { device_name: name, idle_seconds: idle, max_session_minutes: max, assigned_apps: typeof assigned === "number" ? assigned : 0 };
}

/** `DataSheetOut.platform_identity_sources` (S5, ADR-0048): sources read with platform rights. */
export function platformIdentitySourcesOf(sheet: unknown): string[] {
  return strings(field(sheet, "platform_identity_sources"));
}
