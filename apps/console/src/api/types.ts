/**
 * Console names for the wire types.
 *
 * Control-plane shapes are aliases of the schemas generated from
 * `services/control-plane/openapi.json` (`generated/control-plane.ts`); none
 * is written by hand, so a server change that the console does not follow is
 * a compile error. Gateway shapes live in `gateway.ts`. The constants below
 * are UI vocabularies (ordering of data classes and tiers, role names that
 * unlock areas); the server enforces every right on every call.
 */
import type { QueryOf, Schemas } from "./schema";

export type {
  ApplyProposalInput,
  AppFreeze,
  BridgeEventKind,
  BuilderChatInput,
  BuilderChatResult,
  BuilderProposal,
  ChatMessage,
  DecisionFilters,
  DecisionRecord,
  DeviceGrant,
  FlowLabel,
  Frame,
  GatewaySimulationInput,
  GatewaySimulationResult,
  ModelTestResult,
  LogoutResult,
  ProposedChange,
  SecurityEventReport,
  Session,
} from "./gateway";
export type { Schemas } from "./schema";

/** Ordered data classes (`papaia_studio_core.classes.DataClass`), lowest first. */
export const DATA_CLASSES = [
  "public",
  "internal",
  "partner_contact",
  "personal",
  "employee",
  "confidential",
  "special",
  "professional_secret",
] as const satisfies readonly Schemas["DataClass"][];
export type DataClass = Schemas["DataClass"];

/** Risk tiers (`papaia_studio_core.risk.RiskTier`), lowest first. */
export const RISK_TIERS = ["G", "T", "H", "K"] as const satisfies readonly Schemas["PublishPreviewOut"]["tier"][];
export type RiskTier = (typeof RISK_TIERS)[number];

/** Narrows a server string to a data class (unknown values count as the highest class, fail-safe). */
export function asDataClass(value: string | null | undefined): DataClass {
  return (DATA_CLASSES as readonly string[]).includes(value ?? "") ? (value as DataClass) : "professional_secret";
}

/** Narrows a server string to a risk tier, or `null` when absent or unknown. */
export function asRiskTier(value: string | null | undefined): RiskTier | null {
  return (RISK_TIERS as readonly string[]).includes(value ?? "") ? (value as RiskTier) : null;
}

/** Roles that unlock console areas. The server enforces them on every call. */
export const ROLES = {
  admin: "platform_admin",
  policyAdmin: "policy_admin",
  killswitch: "killswitch",
  reviewer: "reviewer",
  worksCouncil: "works_council",
  privacy: "privacy_coordinator",
  auditor: "auditor",
  inventory: "inventory_manager",
  iso: "iso",
  dpo: "dpo",
  helpdesk: "helpdesk",
} as const;
export type Role = (typeof ROLES)[keyof typeof ROLES];

/** A page of results. Pass `next_page_token` back as `page_token`. */
export interface Page<T> {
  readonly items: readonly T[];
  readonly next_page_token?: string | null;
}

export type ExportFormat = "csv" | "json";

/** Lifecycle states the UI styles (spec §6.4); the server sends them as plain strings. */
export type LifecycleState = "draft" | "in_review" | "released" | "frozen" | "archived" | "killed";

/** Review deadline state, derived from `due_at` in the browser (display only). */
export type SlaState = "ok" | "due_soon" | "overdue";

/** `overdue` after `dueAt`, `due_soon` within the last working day before it. */
export function slaStateOf(dueAt: string, now: Date = new Date()): SlaState {
  const due = new Date(dueAt).getTime();
  if (Number.isNaN(due)) return "ok";
  const left = due - now.getTime();
  if (left < 0) return "overdue";
  return left < 24 * 3600 * 1000 ? "due_soon" : "ok";
}

/** Check counts by severity, with absent severities as zero. */
export function severityCounts(counts: Readonly<Record<string, number>>): Readonly<Record<"info" | "warn" | "block", number>> {
  return { info: counts["info"] ?? 0, warn: counts["warn"] ?? 0, block: counts["block"] ?? 0 };
}
export type QualificationLevel = 0 | 1 | 2 | 3 | 4;

// --- People ------------------------------------------------------------------
export type PersonRef = Schemas["PersonRefOut"];
export type Me = Schemas["MeOut"];
export type Notification = Schemas["NotificationOut"];

// --- Runner ------------------------------------------------------------------
export type AppLaunch = Schemas["LaunchOut"];
export type AppStatus = AppLaunch["status"];
export type DataAccessItem = Schemas["DataAccessItemOut"];
export type DataAccessKind = DataAccessItem["kind"];
export type Access = NonNullable<DataAccessItem["access"]>;
export type KillNotice = Schemas["KillNoticeOut"];
export type FramePolicy = Schemas["FramePolicyOut"];
export type LinkPolicyOut = Schemas["LinkPolicyOut"];
export type ProblemReportInput = Schemas["ProblemReportIn"];
export type ProblemReportReceipt = Schemas["ProblemReportReceiptOut"];
export type ProblemReport = Schemas["ProblemReportOut"];

/**
 * Which app serves a Flow task: `app_ref` is the app's id or address name;
 * `app_slug` is `null` when Flow names the app by its id. An older gateway
 * sends only `app_slug`.
 */
export interface FlowTaskRef {
  readonly app_ref?: string | null;
  readonly app_slug: string | null;
}

// --- Catalog and apps ----------------------------------------------------------
export type AppSummary = Schemas["AppOut"];
export type CatalogApp = Schemas["CatalogAppOut"];
export type AppCreateInput = Schemas["AppCreate"];
export type ForkInput = Schemas["ForkCreate"];
export type Owners = Schemas["OwnersOut"];
export type AppShare = Schemas["ShareOut"];
export type AppShares = Schemas["SharesOut"];
export type ShareOptions = Schemas["ShareOptionsOut"];
export type AudienceEstimate = Schemas["AudienceEstimateOut"];
export type AudienceEstimateKind = "only_me" | "persons" | "team" | "idp_group" | "organisation";
export type ShareTable = Schemas["ShareTableOut"];
export type ShareLabel = Schemas["ShareLabel"];
export type OwnersInput = Schemas["OwnersIn"];
export type CatalogFacets = Schemas["CatalogFacetsOut"];
export type SimilarApps = Schemas["SimilarAppsOut"];
export type SimilarApp = Schemas["SimilarAppOut"];

/** Filters of the catalog (`GET /apps/catalog`). */
export type CatalogFilters = NonNullable<QueryOf<"/api/v1/apps/catalog", "get">>;

// --- Versions ----------------------------------------------------------------
export type Commit = Schemas["CommitOut"];
export type DiffLine = Schemas["DiffLineOut"];
export type DiffHunk = Schemas["DiffHunkOut"];
export type FileDiff = Schemas["FileDiffOut"];
export type CommitDiff = Schemas["CommitDiffOut"];
export type ReviewCodeDiff = Schemas["ReviewCodeDiffOut"];
export type ReviewPreview = Schemas["ReviewPreviewOut"];
export type Release = Schemas["ReleaseOut"];
export type ReleaseDetail = Schemas["ReleaseDetailOut"];

// --- Drafts and builder -------------------------------------------------------
export type DraftFile = Schemas["DraftFileOut"];
export type Draft = Schemas["DraftDetailOut"];
export type FileContent = Schemas["DraftFileContentOut"];
export type SaveFileInput = Schemas["SaveFileIn"];
export type Preview = Schemas["PreviewOut"];

// --- Checks, capability diff, publish ---------------------------------------
export type CheckFinding = Schemas["CheckFindingOut"];
export type Severity = CheckFinding["severity"];
export type CheckReport = Schemas["CheckReportOut"];
export type CapabilityChange = Schemas["CapabilityChangeOut"];
export type DataSheet = Schemas["DataSheetOut"];
export type PublishPreview = Schemas["PublishPreviewOut"];
/** Choices of the manifest form for the signed-in author (`GET /builder/manifest-options`). */
export type ManifestOptions = Schemas["ManifestOptionsOut"];
export type PublishAuthorization = Schemas["PublishAuthorizationOut"];
export type PublishRequestInput = Schemas["ReleaseCreate"];
export type PublishRequestResult = Schemas["ReleaseOut"];
export type PublishOutcome = "in_review" | "promoted" | "promoted_sampled";

/** What happened to a publish request, from the release the server created. */
export function publishOutcomeOf(release: PublishRequestResult): PublishOutcome {
  if (release.status !== "approved" || release.promoted_at === null) return "in_review";
  return release.sampled ? "promoted_sampled" : "promoted";
}

// --- Reviews -----------------------------------------------------------------
/** Key of a review's entry: the name of an approver role, or `entry-…` (ADR-0109). */
export type EntryKey = Schemas["ReviewRoleIn"]["role"];
/** One decision a version needs; any one of its alternatives gives it. */
export type ApprovalEntry = Schemas["ApprovalEntryOut"];
/** The approval rules with their effect, warnings and running versions below them. */
export type ApprovalRules = Schemas["ApprovalRulesOut"];
export type ApprovalRuleOptions = Schemas["ApprovalRuleOptionsOut"];
export type RuleRow = Schemas["RuleRowOut"];
export type RuleEntry = Schemas["RuleEntryOut"];
export type RuleApprover = Schemas["RuleApproverOut"];
/** Who approves a version and when, as the preview says it. */
export type VersionApproval = Schemas["ApprovalOut"];
export type ReviewSummary = Schemas["ReviewOut"];
export type ReviewDiff = Schemas["ReviewDiffOut"];
/** The security sheet of an app's current release (user or full view). */
export type SecuritySheet = Schemas["SecuritySheetOut"];
/** A review with its capability diff and findings (two server answers, fetched together). */
export interface ReviewDetail {
  readonly review: ReviewSummary;
  readonly diff: ReviewDiff;
}
export type ReviewApproveInput = Schemas["ReviewApproveIn"];
export type ReviewRejectInput = Schemas["ReviewRejectIn"];
export type ReviewDelegateInput = Schemas["ReviewDelegateIn"];
export type ReviewStatusFilter = "open" | "approved" | "rejected" | "returned";

// --- Inventory and lifecycle ---------------------------------------------------
export type InventoryItem = Schemas["InventoryRowOut"];
export type LegacyToolInput = Schemas["LegacyToolIn"];
export type LegacyToolKind = LegacyToolInput["kind"];
export type LegacyTool = Schemas["LegacyToolOut"];
export type HandoverTask = Schemas["HandoverOut"];
export type Recertification = Schemas["RecertificationOut"];
export type RecertificationInput = Schemas["RecertificationConfirm"];

// --- Qualification -----------------------------------------------------------
export type QualificationSelf = Schemas["QualificationSelfOut"];
export type QualificationState = "none" | "valid" | "expiring" | "grace" | "expired";
export type QualificationModule = Schemas["QualificationModuleOut"];
export type Quiz = Schemas["QuizOut"];
export type QuizQuestion = Schemas["QuizQuestionOut"];
export type QuizAnswers = Schemas["QuizAnswersIn"];
export type QuizResult = Schemas["QuizAnswerResultOut"];

// --- Catalog administration -------------------------------------------------------
export type AuthMode = "gateway_sts" | "token_exchange" | "service_view" | "legacy_passthrough";
export type Connector = Schemas["ConnectorOut"];
export type OfferedSource = Schemas["OfferedSourceOut"];
export type ConnectPlatformSource = Schemas["ConnectIn"];
export type ConnectorTool = Schemas["ToolOut"];
export type DriftReport = Schemas["DriftReport"];
export type DataView = Schemas["ViewOut"];
export type DataSource = Schemas["DataSourceOut"];
export type LlmModel = Schemas["LlmModelOut"];
export type Quota = Schemas["QuotaOut"];

// --- Policies and presets ------------------------------------------------------
export type PolicyChange = Schemas["PolicyOut"];
export type PolicyDetail = Schemas["PolicyDetailOut"];
export type PolicyChangeInput = Schemas["PolicyIn"];
export type Presets = Schemas["PresetsOut"];

// --- Kill switches ---------------------------------------------------------------
export type KillLevel = Schemas["KillLevel"];
export type KillTarget = Schemas["KillTargetIn"];
/** Levels whose targets can be found by name; `scope` is a pattern, `tenant` the own one. */
export type KillListedLevel = Exclude<KillLevel, "scope" | "tenant">;
export type KillFoundTarget = Schemas["KillTargetOut"];
export type KillImpact = Schemas["KillImpactOut"];
export type KillImpactApp = Schemas["KillImpactAppOut"];
export type KillSwitch = Schemas["KillSwitchOut"];
export type KillSwitchInput = Schemas["KillSwitchIn"];

// --- Compliance --------------------------------------------------------------
export type WorksCouncilItem = Schemas["WorksCouncilItemOut"];
export type SubjectMatch = Schemas["SubjectMatchOut"];
export type SubjectRequest = Schemas["SubjectRequestSummaryOut"];
export type SubjectRequestDetail = Schemas["SubjectRequestOut"];
/** A request with the date its answer is due (one calendar month); absent on an older control plane. */
export interface AnswerDue {
  readonly created_at: string;
  readonly due_at?: string | null;
}
export type SubjectExportTable = Schemas["SubjectExportTableOut"];
export type SubjectSearchInput = Schemas["SubjectSearchIn"];
export type TrailEvent = Schemas["TrailEventOut"];
export type TrailPage = Schemas["TrailPage"];
export type TrailVerification = Schemas["TrailVerifyOut"];
export type Metrics = Schemas["MetricsOut"];

// --- Administration (ADR-0023) ------------------------------------------------
export type Dashboard = Schemas["DashboardOut"];
export type AdminSetup = Schemas["SetupOut"];
export type RbacOverview = Schemas["RbacOverviewOut"];
export type AccessSimulationInput = Schemas["AccessSimulationIn"];
export type AccessSimulation = Schemas["AccessSimulationOut"];
export type GroupSimulation = Schemas["GroupSimulationOut"];
export type AppFlows = Schemas["AppFlowsOut"];
export type SecurityEvent = Schemas["SecurityEventOut"];
export type TenantSettings = Schemas["TenantSettings"];
export type TenantSettingsState = Schemas["TenantSettingsOut"];
export type AdminUser = Schemas["UserOut"];
export type AdminUserDetail = Schemas["UserDetailOut"];
export type GrantQualificationInput = Schemas["GrantQualificationIn"];
export type ConfigChange = Schemas["ConfigChangeOut"];
export type ConfigDocument = Schemas["ConfigDocumentOut"];
export type ConfigDocumentInput = Schemas["ConfigDocumentIn"];
export type ConfigApplyResult = Schemas["ApplyResultOut"];

/** Collections of `PUT /config/{collection}/{name}` (config as code, ADR-0023). */
export const CONFIG_COLLECTIONS = [
  "connectors",
  "data-sources",
  "views",
  "llm-models",
  "presets",
  "role-mappings",
  "builder-clients",
  "egress-targets",
  "clearances",
  "qualification-courses",
  "tenant-settings",
  "approval-rules",
  "app-catalogs",
] as const;
export type ConfigCollection = (typeof CONFIG_COLLECTIONS)[number];

/** App catalogs (ADR-0116). */
export type AppCatalogList = Schemas["AppCatalogListOut"];
export type AppCatalog = Schemas["AppCatalogOut"];
export type AppCatalogEntry = Schemas["AppCatalogEntryOut"];
export type CatalogRequirements = Schemas["AppCatalogRequirementsOut"];
export type CatalogOrigin = Schemas["AppCatalogOriginOut"];
export type CatalogImportResult = Schemas["AppCatalogImportOut"];

/** Block runtime of an app (ADR-0119). */
export type BlockRuntime = Schemas["BlockRuntimeOut"];
export type BlockRuntimeState = Schemas["BlockRuntimeStateOut"];
export type BlockRuntimeUpgrade = Schemas["BlockRuntimeUpgradeOut"];
export type BlockRuntimeInventory = Schemas["BlockRuntimeInventoryOut"];
export type CatalogSourceStatus = Schemas["AppCatalogSourceStatusOut"];
