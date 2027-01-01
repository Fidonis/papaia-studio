/**
 * Wire types of the gateway routes the console calls (`/gw/v1/...`).
 *
 * The control plane publishes a committed OpenAPI document and the console's
 * types for it are generated (`generated/control-plane.ts`). Most gateway
 * routes answer plain JSON documents without response models, so their shapes
 * are written down here, next to the source they mirror. Each interface names
 * the gateway function that produces it; `test/contract.test.ts` checks that
 * every route the console calls exists in the gateway source.
 */
import type { KioskSessionInfo } from "./contract02";
import type { Schemas } from "./schema";

export type DataClass = Schemas["DataClass"];
export type QualificationLevel = 0 | 1 | 2 | 3 | 4;

/** Answer of `GET /gw/v1/session` (`app.session_info`). */
export interface Session {
  readonly user: {
    readonly display_name: string;
    readonly locale: string | null;
    /** UI hint only; every right is enforced server-side. */
    readonly roles: readonly string[];
    /** IdP-asserted level (0 when none); stored evidence is applied server-side. */
    readonly qualification: QualificationLevel;
    /** Reviews may wait for the person although no review role says so (a colleague who may approve). */
    readonly reviewer?: boolean;
    readonly department: string | null;
  };
  /**
   * Double-submit token. The gateway sets it as a readable cookie and keeps
   * only its hash, so the answer normally omits it; honoured when a deployment
   * terminates cookies elsewhere.
   */
  readonly csrf_token?: string;
  readonly authenticated?: boolean;
  /** Absolute session expiry (ISO 8601). */
  readonly expires_at?: string;
  /** Present in a kiosk session on a shared terminal (contract §5 S9). */
  readonly kiosk?: KioskSessionInfo | null;
  /** The installation's contact point (PLT-82) as plain text; `null` when none is set. */
  readonly contact?: string | null;
  /** Whether speech recognition is set up (ADR-0090); absent from an older gateway. */
  readonly speech?: boolean;
}

/**
 * Answer of `GET /gw/v1/halt` (`app.platform_halt`): whether the platform-wide
 * emergency halt is active, and whether the platform is being updated
 * (ADR-0100). Only the flags and the keys of the fixed notices; reason and
 * author of the halt never leave the platform's state file.
 */
export interface PlatformHalt {
  readonly active: boolean;
  readonly message_key: string;
  /** Writes wait, reading goes on; absent from an older gateway. */
  readonly update?: boolean;
  readonly update_message_key?: string;
  /**
   * Whether the app named in the question was stopped; `null` while the gateway
   * does not know, absent without an app or from an older gateway.
   */
  readonly app_stopped?: boolean | null;
}

/** The open app a halt question is asked for (`GET /gw/v1/halt?app_id=...`). */
export interface OpenApp {
  readonly app_id: string;
  readonly app_slug: string;
  /** Release id, as in the RPC envelope. */
  readonly version: string;
}

/** Answer of `POST /gw/v1/auth/logout`: the IdP end-session URL, if any. */
export interface LogoutResult {
  readonly logout_url: string | null;
}

/** Kinds of `POST /gw/v1/security-events` (`app.BridgeSecurityReport`, closed vocabulary). */
export type BridgeEventKind =
  | "foreign_source"
  | "foreign_origin"
  | "duplicate_handshake"
  | "handshake_mismatch"
  | "malformed_message"
  | "unsupported_protocol"
  | "method_not_allowed"
  | "payload_too_large"
  | "invalid_params"
  | "too_many_in_flight"
  | "request_rate"
  | "duplicate_id"
  | "replayed_id"
  | "blocked_api"
  | "link_blocked"
  | "link_opened"
  | "frame_navigation";

/** A bridge observation (kind and method only, never payloads; spec §7). */
export interface SecurityEventReport {
  readonly kind: BridgeEventKind | (string & {});
  readonly method: string | null;
  readonly app_slug: string;
  readonly version: string;
  /** For `blocked_api`: the API the app tried (closed vocabulary of the prelude). */
  readonly api?: string;
  /** For link events: the target host only, never the path or query. */
  readonly host?: string;
}

/** Information-flow label (`ifc.Label.to_json`). */
export interface FlowLabel {
  readonly class: DataClass;
  /** Reader clauses: a reader needs every group of at least one clause. */
  readonly readers: readonly (readonly string[])[];
}

/** Answer of `POST /gw/v1/frames` (ADR-0020). */
/** `GET /gw/v1/tasks/{task_id}`: which app serves a Flow task (S-18); never the step's data. */
export interface FlowTaskOpen {
  readonly task_id: string;
  readonly kind: "approval" | "form";
  readonly state: string;
  readonly app_slug: string;
  readonly min_release: number | null;
}

export interface Frame {
  /** Opaque token the bridge sends with every RPC of this iframe. */
  readonly frame: string;
  readonly expires_at: string;
  readonly label: FlowLabel;
}

// --- Builder chat (ADR-0021) ---------------------------------------------------

export interface ChatMessage {
  /** `system` messages from the browser are dropped by the gateway. */
  readonly role: "system" | "user" | "assistant";
  readonly content: string;
}

export interface BuilderChatInput {
  readonly app_id: string;
  readonly draft_id: string;
  readonly messages: readonly ChatMessage[];
}

/** `papaia_studio_core.checks.Finding.to_dict`. */
export interface CheckFinding {
  readonly severity: "info" | "warn" | "block";
  readonly code: string;
  readonly file: string | null;
  readonly line: number | null;
  readonly message_key: string;
  readonly detail: string | null;
}

export interface ProposedChange {
  readonly path: string;
  readonly op: "put" | "delete";
  readonly size: number;
  readonly content: string | null;
}

/** What the model proposed and what the platform's checks think of it. */
export interface BuilderProposal {
  readonly app_id: string;
  readonly draft_id: string;
  readonly parent: string | null;
  readonly changes: readonly ProposedChange[];
  readonly findings: readonly CheckFinding[];
  /** Scopes beyond the author's own rights; any entry rejects the whole proposal. */
  readonly denied_scopes: readonly { readonly scope: string; readonly reason: string }[];
  /** Changes dropped before checking (invalid path, too large, binary). */
  readonly dropped: readonly { readonly path: string; readonly reason: string }[];
  readonly applicable: boolean;
  /** Sealed proposal (30 minutes, bound to person, app, draft and parent); only when applicable. */
  readonly token?: string;
}

/** Answer of `POST /gw/v1/builder/chat` (`routes_builder.chat`). */
export interface BuilderChatResult {
  readonly message: ChatMessage;
  readonly model: string;
  readonly proposal?: BuilderProposal;
}

/** Body of `POST /gw/v1/builder/proposals:apply`. */
export interface ApplyProposalInput {
  /** The sealed `proposal.token`. */
  readonly proposal: string;
  readonly message?: string;
}

/**
 * Body of `POST /gw/v1/builder/screens` (block apps, ADR-0058): the assistant
 * writes `app.screens.json` from a description, optionally changing `current`.
 */
export interface BuilderScreensInput {
  readonly description: string;
  /** The app's current screens when the assistant should change them. */
  readonly current?: unknown;
  /** The draft whose screens and metadata the gateway reads instead of `current`. */
  readonly app_id?: string;
  readonly draft_id?: string;
}

/**
 * Answer of `POST /gw/v1/builder/screens`. The gateway takes the language from
 * the session and the data sources from the catalog itself; it computes the
 * governance consequence with the platform's risk rules, not with the model.
 */
export interface BuilderScreensResult {
  /** Proposed `app.screens.json`; the console validates it before use. */
  readonly screens: unknown;
  /** What was built or changed, in plain language. */
  readonly summary: string;
  readonly governance?: {
    readonly tier: string;
    readonly reasons: readonly string[];
    readonly data_class?: string;
    readonly approver?: string;
    readonly blocked?: boolean;
  } | null;
  /** Plain-language notes, e.g. a data view that was left out and why. */
  readonly notes?: readonly string[];
  readonly warnings?: readonly string[];
}

/**
 * A draft an assistant prepared in a chat (`POST /gw/v1/assistant/drafts:open`,
 * ADR-0072). It only becomes an app when the person creates it here.
 */
export interface AssistantDraft {
  readonly name: string;
  readonly description: string;
  readonly screens: unknown;
  readonly summary: string;
  readonly governance?: BuilderScreensResult["governance"];
  readonly notes?: readonly string[];
}

/** An identifier with its version in papaia Data. */
export interface DataVersionRef {
  readonly id: string;
  readonly version: number;
}

/** Where a handover from papaia Data came from (S-15): shown as the draft's banner. */
export interface HandoverOrigin {
  readonly title: string;
  readonly dataset: DataVersionRef;
  readonly analysis: DataVersionRef;
  /** Number of metrics the analysis version names. */
  readonly metrics: number;
  /** The way back to Data (an https address Data sent). */
  readonly return_url: string;
  /** `data:analysis:<id>~<version>`, the `from=` of the draft's address. */
  readonly from: string;
}

/**
 * Answer of `POST /gw/v1/handovers/{id}:open`: Data confirmed the analysis
 * version for the person (`checked`, with the screens of the draft) or the
 * draft exists already (`drafted`).
 */
export interface HandoverLanding {
  readonly id: string;
  readonly draft_id: string;
  readonly state: "checked" | "drafted";
  readonly banner: HandoverOrigin;
  readonly screens?: unknown;
}

/**
 * Answer of `POST /gw/v1/build-requests` ("Baurecht anfragen", RE-77): the
 * request waits for the administration, or the person can build already.
 */
export interface BuildRequestResult {
  readonly state: "requested" | "not_needed";
}

/** A field a process of papaia Flow asks for when it starts. */
export interface FlowProcessField {
  readonly name: string;
  readonly type: "text" | "longtext" | "number" | "date" | "boolean" | "choice";
  readonly label: string;
  readonly required: boolean;
  readonly options: readonly string[];
}

/** A process the person may start in papaia Flow (`routes_flow._shown`, ADR-0092). */
export interface FlowProcess {
  readonly workflow: string;
  readonly title: { readonly de: string; readonly en: string };
  readonly description: { readonly de: string; readonly en: string } | null;
  /** Name of the start target apps use; `null` until the administration enabled the process. */
  readonly target: string | null;
  /** An enabling request is open. */
  readonly requested: boolean;
  /** The answer to the person's own last request, when it was no; absent from an older gateway. */
  readonly declined?: { readonly at: string; readonly reason: string | null; readonly expired: boolean } | null;
  readonly fields: readonly FlowProcessField[];
  /** Inputs no form field fits; the process cannot be started from a building block. */
  readonly unsupported: readonly string[];
}

/** Answer of `GET /gw/v1/flow/processes`. */
export interface FlowProcessList {
  readonly state: "ready" | "absent" | "stopped" | "unavailable";
  readonly items: readonly FlowProcess[];
  /** Flow's console (https), for links to a workflow or a run; absent while Flow is not ready. */
  readonly console?: string | null;
}

/** An open request to enable a process for apps (`GET /gw/v1/flow/enable-requests`). */
export interface FlowEnableRequest {
  readonly id: string;
  readonly workflow: string;
  readonly title: string;
  readonly requested_by: string | null;
  readonly created_at: string;
}

/** `ready`, or why Flow's answer is missing; `unsupported`: a Flow before 0.5 (ADR-0123). */
export type FlowAnswerState = "ready" | "absent" | "stopped" | "unavailable" | "unsupported";

/** One app of `POST /gw/v1/flow/app-uses`, with the links of its release that Flow decides. */
export interface FlowAppAsked {
  readonly id: string;
  readonly slug: string;
  /** The app's code serves a Flow step. */
  readonly serves: boolean;
  /** A table of the app may be assigned by a run. */
  readonly assigns: boolean;
}

/** A workflow the person may see in Flow that uses an app (ADR-0123, Flow ADR 0234). */
export interface FlowAppUse {
  readonly workflow: string;
  readonly title: string;
  readonly status: "draft" | "in_review" | "approved" | "active" | "rejected" | "archived";
  readonly has_active: boolean;
  /** A step of it is shown by the app. */
  readonly serves_step: boolean;
  /** A step assigns entries of this app (`fixed`), or of the app the run names (`run`). */
  readonly assigns: "fixed" | "run" | null;
}

/** Answer of `POST /gw/v1/flow/app-uses`: per app id, the workflows that use it. */
export interface FlowAppUses {
  readonly state: FlowAnswerState;
  readonly apps: Readonly<Record<string, { readonly uses: readonly FlowAppUse[]; readonly truncated: boolean }>>;
  readonly console: string | null;
}

/** One of the person's requests for a workflow (Flow ADR 0235). */
export interface FlowWorkflowRequest {
  readonly id: string;
  readonly title: string;
  readonly description: string;
  readonly app_id: string | null;
  readonly state: "open" | "accepted" | "declined" | "done";
  /** Why it was declined, or the note of an acceptance; written by the people who build workflows. */
  readonly reason: string | null;
  /** The workflow that answers a `done` request, when the person may see it. */
  readonly workflow: { readonly name: string; readonly title: string } | null;
  readonly created_at: string | null;
  readonly decided_at: string | null;
}

/** Answer of `GET /gw/v1/flow/workflow-requests`. */
export interface FlowWorkflowRequests {
  readonly state: FlowAnswerState;
  readonly items: readonly FlowWorkflowRequest[];
  /** Undecided requests a person may have at a time; 0 when unknown. */
  readonly open_max: number;
  readonly console: string | null;
}

/** Body of `POST /gw/v1/flow/workflow-requests`; `key` names this one attempt. */
export interface FlowWorkflowRequestInput {
  readonly title: string;
  readonly description: string;
  readonly app?: { readonly id: string; readonly slug: string; readonly name: string };
  readonly key: string;
}

/** Answer of `GET /gw/v1/builder/status`: is the describe builder set up? */
export interface BuilderStatus {
  readonly available: boolean;
}

// --- CLI and builder sign-ins (ADR-0021) ----------------------------------------

/** One active CLI or builder sign-in of the current person (`GET /gw/v1/oauth/grants`). */
export interface DeviceGrant {
  readonly id: string;
  readonly client_id: string;
  readonly client_name: string;
  readonly channel: "cli" | "builder" | (string & {});
  readonly class_ceiling: DataClass;
  readonly created_at: string;
  readonly expires_at: string;
}

// --- Administration (routes_admin) ----------------------------------------------

/** Filters of `GET /gw/v1/admin/decisions`. */
export interface DecisionFilters {
  /** Subject id; the gateway pseudonymises it with the same key as the log. */
  readonly user_sub?: string;
  /** Pseudonym as shown in the log. */
  readonly user?: string;
  readonly app_id?: string;
  readonly decision?: "allow" | "deny";
  readonly reason?: string;
  readonly decision_id?: string;
  readonly since?: string;
  readonly until?: string;
  readonly limit?: number;
  readonly page_token?: string;
}

/** One pseudonymous, payload-free decision (`decisions.DecisionRecord`). */
export interface DecisionRecord {
  readonly id: string;
  readonly at: string;
  readonly tenant: string;
  readonly user: string;
  readonly app_id: string | null;
  readonly release_id: string | null;
  readonly method: string;
  readonly scope: string | null;
  readonly decision: "allow" | "deny" | (string & {});
  readonly reason_codes: readonly string[];
  readonly label: string | null;
  readonly channel: "shell" | "cli" | "builder" | (string & {});
  readonly request_id: string | null;
  readonly obligations: readonly string[];
  readonly details: Readonly<Record<string, number>>;
}

/** Body of `POST /gw/v1/admin/simulate`: a hypothetical person making one call. */
export interface GatewaySimulationInput {
  readonly app_slug: string;
  readonly version: string;
  readonly scope: string;
  readonly subject: {
    readonly groups: readonly string[];
    readonly roles: readonly string[];
    readonly attributes?: Readonly<Record<string, string>>;
  };
  /** Frame label to assume (default: the lowest). */
  readonly label_class?: DataClass | null;
}

/** `GET /gw/v1/admin/role-mapping`: how the gateway reads roles, groups and level (read-only). */
export interface RoleMappingInfo {
  readonly claims: { readonly roles: string; readonly groups: string; readonly qualification: string };
  /** Group pattern whose first capture is the level, if the level comes from a group. */
  readonly qualification_group: string | null;
  readonly suite: boolean;
  /** Platform role names the gateway turns into Studio roles. */
  readonly translations: readonly { readonly idp_role: string; readonly studio_roles: readonly string[] }[];
}

/** Answer of the gateway simulator (`rpc.simulate`). */
export interface GatewaySimulationResult {
  readonly allow: boolean;
  readonly reason_codes: readonly string[];
  readonly obligations: readonly string[];
  readonly clearance: DataClass;
  readonly source_class: DataClass | null;
  readonly app_ceiling: FlowLabel;
  readonly app_id: string;
  readonly release_id: string;
}

/** Words of `POST /gw/v1/admin/models/test` (`model_test.Outcome`); `test/admin/models.test.tsx` compares them. */
export const MODEL_TEST_OUTCOMES = [
  "works",
  "address_not_allowed",
  "location_not_allowed",
  "route_closed",
  "key_missing",
  "not_reachable",
  "too_slow",
  "failing",
  "no_model_service",
  "key_refused",
  "model_not_allowed",
  "model_unknown",
  "class_refused",
  "no_images",
  "wrong_form",
  "picture_not_read",
  "no_speech",
] as const;
export type ModelTestOutcome = (typeof MODEL_TEST_OUTCOMES)[number];

/** What a test of a model found: one word, never the answer of the address. */
export interface ModelTestResult {
  readonly outcome: ModelTestOutcome;
  readonly step: "question" | "picture" | "speech" | null;
  readonly seconds: number;
}

/** An app frozen by the volume guard (`volume.Freeze.to_json`). */
export interface AppFreeze {
  readonly tenant: string;
  readonly app_id: string;
  readonly reason: string;
  readonly since: string;
  readonly rows_today: number;
  readonly baseline: number;
}

/** `{ items }` list without paging (the gateway returns small, bounded lists). */
export interface Items<T> {
  readonly items: readonly T[];
}

/** A page of gateway results. */
export interface GatewayPage<T> {
  readonly items: readonly T[];
  readonly next_page_token: string | null;
}
