/**
 * Typed endpoint functions. This module is the single place that knows URLs;
 * screens call them through the query hooks in `queries.ts`.
 *
 * Control-plane calls go through {@link ControlPlane.call}, so method, path,
 * parameters, body and response are checked against the generated OpenAPI
 * types. Gateway calls use the hand-written shapes of `gateway.ts`.
 * `test/contract.test.ts` invokes every function once and checks that the
 * request it sends is a route the servers offer.
 */
import type {
  ApplyProposalInput,
  AssistantDraft,
  AppFreeze,
  BuilderChatInput,
  BuilderChatResult,
  BuilderScreensInput,
  BuilderScreensResult,
  BuilderStatus,
  BuildRequestResult,
  DecisionFilters,
  DecisionRecord,
  DeviceGrant,
  FlowTaskOpen,
  Frame,
  GatewayPage,
  GatewaySimulationInput,
  GatewaySimulationResult,
  ModelTestResult,
  RoleMappingInfo,
  HandoverLanding,
  FlowAppAsked,
  FlowAppUses,
  FlowEnableRequest,
  FlowProcessList,
  FlowWorkflowRequest,
  FlowWorkflowRequestInput,
  FlowWorkflowRequests,
  Items,
  LogoutResult,
  OpenApp,
  PlatformHalt,
  SecurityEventReport,
  Session,
} from "./gateway";
import type {
  AttachmentReceipt,
  FileReceipt,
  Deputy,
  DeputyCandidate,
  DeputyInput,
  EnrolmentCode,
  ImportAppFields,
  ImportDraftFields,
  ImportPayload,
  ImportResult,
  KioskDevice,
  KioskDeviceInfo,
  KioskDeviceInput,
  KnowledgeHints,
  MyData,
  MyRequest,
  PolicyDiff,
  PresetValidation,
  Profile,
  ProfileInput,
  PromptPack,
  ReviewerCapacity,
  RevokeAccessResult,
  TaskList,
  WcDigestInput,
  WcDigestSettings,
  WcFeedItem,
  WcFeedPage,
  WcFeedStatus,
} from "./contract02";
import { type ApiClient, path } from "./http";
import { type ApiPath, type BodyOf, ControlPlane, type MethodOf, type QueryOf, type ResponseOf } from "./schema";
import type {
  EntryKey,
  CatalogFilters,
  CatalogSourceStatus,
  ConfigCollection,
  ConnectPlatformSource,
  ExportFormat,
  KillListedLevel,
  KillTarget,
  ReviewDetail,
  ReviewStatusFilter,
  SubjectRequest,
  AudienceEstimateKind,
} from "./types";

/** Promise of the success body of `M P`. */
type R<P extends ApiPath, M extends MethodOf<P>> = Promise<ResponseOf<P, M>>;

/** Filters for the governance trail (`GET /trail`). */
export type TrailFilters = QueryOf<"/api/v1/trail", "get">;
/** Filters for security events (`GET /admin/security-events`). */
export type SecurityEventFilters = QueryOf<"/api/v1/admin/security-events", "get">;
/** Filters for the full app list (`GET /apps?view=all`). */
export type AppListFilters = Omit<NonNullable<QueryOf<"/api/v1/apps", "get">>, "view" | "mine">;
/** Filters for the user directory (`GET /admin/users`). */
export type UserFilters = QueryOf<"/api/v1/admin/users", "get">;

/**
 * Direction of a paginated control-plane list by creation time: `asc`
 * (oldest first, the server default, for queues) or `desc` (newest first,
 * for histories). A page token only continues the order that produced it.
 */
export type PageOrder = "asc" | "desc";

export type { SecurityEventReport } from "./gateway";

/** Every endpoint the console uses. */
export interface Api {
  // Session and sign-ins (gateway)
  session(): Promise<Session>;
  /** Platform-wide emergency halt (spec S-06 no. 3): the fixed notice on every page; with an open app also whether that one was stopped. */
  platformHalt(app?: OpenApp): Promise<PlatformHalt>;
  logout(): Promise<LogoutResult>;
  /** Same-origin URL that starts a fresh interactive sign-in and returns to `returnTo`. */
  stepUpUrl(stepUpPath: string, returnTo: string): string;
  deviceGrants(): Promise<Items<DeviceGrant>>;
  revokeDeviceGrant(grantId: string): Promise<void>;
  /** Device confirmation page of the gateway (scripts-free page; the console only links to it). */
  deviceConfirmUrl(userCode?: string): string;
  me(): R<"/api/v1/me", "get">;
  /** "Meine Aufgaben": the tasks of every module, merged by the gateway (ADR-0066, PLT-81). */
  myTasks(): Promise<TaskList>;
  notifications(unread?: boolean, pageToken?: string): R<"/api/v1/notifications", "get">;
  markNotificationRead(id: string): R<"/api/v1/notifications/{notification_id}:read", "post">;

  // Runner
  launch(slugOrId: string): R<"/api/v1/apps/{app_ref}/launch", "get">;
  /**
   * Starts an information-flow frame for one mounted app iframe (ADR-0020);
   * with `taskId` the frame serves that Flow task (S-18).
   */
  createFrame(appSlug: string, releaseId: string, taskId?: string): Promise<Frame>;
  /** Which app serves a Flow task the person is assigned to (S-18). */
  flowTask(taskId: string): Promise<FlowTaskOpen>;
  reportProblem(appId: string, input: BodyOf<"/api/v1/apps/{app_id}/problem-reports", "post">): R<"/api/v1/apps/{app_id}/problem-reports", "post">;
  problemReports(appId: string, pageToken?: string, order?: PageOrder): R<"/api/v1/apps/{app_id}/problem-reports", "get">;
  resolveProblemReport(appId: string, reportId: string): R<"/api/v1/apps/{app_id}/problem-reports/{report_id}:resolve", "post">;
  /** Bridge observation, including `link_opened` / `link_blocked` for `ui.openLink` (host only). */
  reportSecurityEvent(event: SecurityEventReport): Promise<void>;

  // Catalog and my apps
  /** Catalog cards of apps the caller may open (filters from `catalogFacets`). */
  catalog(filters: CatalogFilters): R<"/api/v1/apps/catalog", "get">;
  catalogFacets(): R<"/api/v1/apps/facets", "get">;
  /** The caller's favourite and recently used apps (ADR-0063; only their own). */
  myAppLists(): R<"/api/v1/me/apps", "get">;
  addFavourite(appId: string): R<"/api/v1/me/favourites/{app_id}", "put">;
  removeFavourite(appId: string): R<"/api/v1/me/favourites/{app_id}", "delete">;
  clearRecentApps(): R<"/api/v1/me/recent-apps", "delete">;
  /** The caller's own problem reports and their status (ADR-0063). */
  myProblemReports(): R<"/api/v1/me/problem-reports", "get">;
  /** "Did you mean …" for a search that found nothing (words of visible apps only). */
  catalogSuggestion(q: string): R<"/api/v1/apps/catalog/suggestion", "get">;
  similarApps(purpose: string): R<"/api/v1/apps/similar", "get">;
  /**
   * The caller's own apps, oldest first, one page. `name` narrows the list on
   * the server (search in name and description), so a check for an app of
   * the same name sees every match, not only the first page.
   */
  myApps(pageToken?: string, name?: string, order?: PageOrder): R<"/api/v1/apps", "get">;
  /**
   * Every app of the tenant for inventory and compliance readers (others get
   * their own apps only; the server decides). Used by the inventory for
   * lifecycle facts the inventory rows do not carry (last use, seasonal).
   */
  allApps(filters: AppListFilters): R<"/api/v1/apps", "get">;
  app(appId: string): R<"/api/v1/apps/{app_id}", "get">;
  createApp(input: BodyOf<"/api/v1/apps", "post">): R<"/api/v1/apps", "post">;
  forkApp(appId: string, input: BodyOf<"/api/v1/apps/{app_id}:fork", "post">): R<"/api/v1/apps/{app_id}:fork", "post">;
  appAction(appId: string, action: "archive" | "restore" | "freeze" | "unfreeze" | "keep" | "seasonal"): R<"/api/v1/apps/{app_id}:archive", "post">;
  owners(appId: string): R<"/api/v1/apps/{app_id}/owners", "get">;
  setOwners(appId: string, input: BodyOf<"/api/v1/apps/{app_id}/owners", "put">): R<"/api/v1/apps/{app_id}/owners", "put">;
  /** ADR-0060: people of the app's own team the accountable person may choose as deputy (names and opaque handles only). */
  appDeputyCandidates(appId: string, q?: string): R<"/api/v1/apps/{app_id}/deputy-candidates", "get">;
  /** ADR-0060: makes the person behind a handle from {@link appDeputyCandidates} the deputy; needs a recent sign-in. */
  setAppDeputy(appId: string, handle: string): R<"/api/v1/apps/{app_id}/deputy", "put">;
  /** People of the app's team the accountable person may hand the app over to (same rules as the deputy list). */
  appAccountableCandidates(appId: string, q?: string): R<"/api/v1/apps/{app_id}/accountable-candidates", "get">;
  /** Hands the app over to the person behind a handle from {@link appAccountableCandidates}; the deputy stays. */
  setAppAccountable(appId: string, handle: string): R<"/api/v1/apps/{app_id}/accountable", "put">;
  /** Who the app is shared with (owners only, spec S-13). */
  shares(appId: string): R<"/api/v1/apps/{app_id}/shares", "get">;
  /** Recipients the share dialog offers (directory groups without technical ones) and its text inputs. */
  shareOptions(appId: string): R<"/api/v1/apps/{app_id}/share-options", "get">;
  audienceEstimate(appId: string, kind: AudienceEstimateKind, principal?: string, names?: boolean): R<"/api/v1/apps/{app_id}/audience-estimate", "get">;
  /** Shares the app; widening waits for review, "only me" restricts at once. */
  createShare(appId: string, input: BodyOf<"/api/v1/apps/{app_id}/shares", "post">): R<"/api/v1/apps/{app_id}/shares", "post">;
  /** Ends a share at once; the app's data stays. */
  revokeShare(appId: string, shareId: string): R<"/api/v1/apps/{app_id}/shares/{share_id}:revoke", "post">;
  /** ADR-0116: the app catalogs with their apps and the caller's apps taken over from them. */
  appCatalog(): R<"/api/v1/app-catalog", "get">;
  /** ADR-0116: takes an app over as a new private draft through the upload checks. */
  installCatalogApp(catalog: string, entry: string, input: BodyOf<"/api/v1/app-catalog/{catalog}/apps/{entry}:install", "post">): R<"/api/v1/app-catalog/{catalog}/apps/{entry}:install", "post">;
  /** ADR-0116: where an app came from; `commit` decides "unchanged" or "adapted" (default: the draft). */
  catalogOrigin(appId: string, commit?: string): R<"/api/v1/apps/{app_id}/catalog-origin", "get">;
  /** ADR-0116: the catalog's newer version as one draft commit (owners). */
  updateFromCatalog(appId: string): R<"/api/v1/apps/{app_id}/catalog-origin:update", "post">;
  /** ADR-0119: the block runtime of the draft and of the running release, compared with the current one. */
  blockRuntime(appId: string): R<"/api/v1/apps/{app_id}/block-runtime", "get">;
  /** ADR-0119: the current block runtime as one draft commit (owners); the checks run, nothing goes live. */
  upgradeBlockRuntime(appId: string): R<"/api/v1/apps/{app_id}/block-runtime:upgrade", "post">;
  /** ADR-0119: apps whose draft or running release has an outdated block runtime (inventory readers). */
  outdatedBlockRuntimes(): R<"/api/v1/inventory/block-runtime", "get">;
  /** ADR-0120: trust, last good copy and last problem of every configured catalog source (platform administrators). */
  appCatalogSources(): R<"/api/v1/app-catalog/sources", "get">;
  /** ADR-0120: fetch a source at the gateway's next run. */
  refreshCatalogSource(key: string): R<"/api/v1/app-catalog/sources/{key}:refresh", "post">;
  /** ADR-0120: import a signed catalog file for a source; verified like a fetch, needs a recent sign-in. */
  importCatalogFile(key: string, file: Blob, filename: string): Promise<CatalogSourceStatus>;
  /** S-14 Nr. 2: co-authors of the app (owners, compliance readers, inventory administrators). */
  coAuthors(appId: string): R<"/api/v1/apps/{app_id}/co-authors", "get">;
  /** S-14 Nr. 2: invite a co-author (owners); later commits name them, so they cannot review the version while four eyes are on. */
  inviteCoAuthor(appId: string, sub: string): R<"/api/v1/apps/{app_id}/co-authors", "post">;
  /** S-14 Nr. 2: remove a co-author (owners); earlier commits keep naming them. */
  removeCoAuthor(appId: string, sub: string): R<"/api/v1/apps/{app_id}/co-authors/{sub}", "delete">;
  commits(appId: string, pageToken?: string, order?: PageOrder): R<"/api/v1/apps/{app_id}/commits", "get">;
  /** Every change since the last version a review approved. */
  reviewCodeDiff(reviewId: string): R<"/api/v1/reviews/{review_id}/code-diff", "get">;
  reviewPreview(reviewId: string): R<"/api/v1/reviews/{review_id}/preview", "get">;
  commitDiff(appId: string, sha: string): R<"/api/v1/apps/{app_id}/commits/{sha}/diff", "get">;
  restoreCommit(appId: string, sha: string, note: string): R<"/api/v1/apps/{app_id}/commits/{sha}:restore", "post">;
  releases(appId: string, pageToken?: string, order?: PageOrder): R<"/api/v1/apps/{app_id}/releases", "get">;
  release(appId: string, releaseId: string): R<"/api/v1/apps/{app_id}/releases/{release_id}", "get">;
  /** Needs a recent sign-in; answers `step_up_required` otherwise. */
  promoteRelease(appId: string, releaseId: string): R<"/api/v1/apps/{app_id}/releases/{release_id}:promote", "post">;
  /** Needs a recent sign-in; answers `step_up_required` otherwise. */
  rollbackRelease(appId: string, releaseId: string): R<"/api/v1/apps/{app_id}/releases/{release_id}:rollback", "post">;
  /** Withdraws a release request that still waits for review (owners only, ADR-0062). */
  withdrawRelease(appId: string, releaseId: string): R<"/api/v1/apps/{app_id}/releases/{release_id}:withdraw", "post">;
  /** Restores an approved version as a new version (owners, recent sign-in); more rights wait for a review (STU-10-A3). */
  restoreRelease(appId: string, releaseId: string): R<"/api/v1/apps/{app_id}/releases/{release_id}:restore", "post">;
  /** Capability changes and changed files from one version to another (spec S-12). */
  compareReleases(appId: string, releaseId: string, otherId: string): R<"/api/v1/apps/{app_id}/releases/{release_id}/compare/{other_id}", "get">;
  /** The app's security and data-protection sheet; the server decides the user or the full view. */
  appSecuritySheet(appId: string): R<"/api/v1/apps/{app_id}/security-sheet", "get">;
  /** Download link: the files of one version as a ZIP archive that the import reads (owners). */
  releaseArchiveUrl(appId: string, releaseId: string): string;
  appDataFlows(appId: string): R<"/api/v1/apps/{app_id}/data-flows", "get">;
  /** Links of one app with papaia Flow: the release in force, or the one under review. */
  appFlowLinks(appId: string, releaseId?: string): R<"/api/v1/apps/{app_id}/flow-links", "get">;
  /** Which apps use which workflows of papaia Flow (builders see their own apps). */
  flowLinks(): R<"/api/v1/flow-links", "get">;

  // Builder
  draft(appId: string): R<"/api/v1/apps/{app_id}/drafts/current", "get">;
  readFile(appId: string, draftId: string, filePath: string): Promise<ResponseOf<"/api/v1/apps/{app_id}/drafts/{draft}/files/{path}", "get">>;
  saveFile(appId: string, draftId: string, filePath: string, input: BodyOf<"/api/v1/apps/{app_id}/drafts/{draft}/files", "put">): R<"/api/v1/apps/{app_id}/drafts/{draft}/files", "put">;
  preview(appId: string, draftId: string): R<"/api/v1/apps/{app_id}/drafts/{draft}/preview", "post">;
  builderChat(input: BuilderChatInput, signal?: AbortSignal): Promise<BuilderChatResult>;
  /** Applies a sealed builder proposal as a draft commit (answers the control plane's commit). */
  applyProposal(input: ApplyProposalInput): R<"/api/v1/apps/{app_id}/drafts/{draft}/commits", "post">;
  publishPreview(appId: string, draftId: string): R<"/api/v1/apps/{app_id}/drafts/{draft}/publish-preview", "get">;
  requestPublish(appId: string, input: BodyOf<"/api/v1/apps/{app_id}/releases", "post">): R<"/api/v1/apps/{app_id}/releases", "post">;
  /** What the signed-in author may choose in the manifest form (views, tools, models, teams, preset facts). */
  manifestOptions(): R<"/api/v1/builder/manifest-options", "get">;
  /** One commit with several files (the simple builder writes screens and manifest together). */
  commitDraft(appId: string, draftId: string, input: BodyOf<"/api/v1/apps/{app_id}/drafts/{draft}/commits", "post">): R<"/api/v1/apps/{app_id}/drafts/{draft}/commits", "post">;
  /** Assistant for block apps (ADR-0058): `app.screens.json` from a description. */
  builderScreens(input: BuilderScreensInput, signal?: AbortSignal): Promise<BuilderScreensResult>;
  /** Opens a draft an assistant prepared (the sealed offer from the link fragment, ADR-0072). */
  openAssistantDraft(offer: string): Promise<AssistantDraft>;
  /** Whether the describe builder is set up on this platform (`GET /gw/v1/builder/status`). */
  builderStatus(): Promise<BuilderStatus>;
  /** Landing page of a handover from papaia Data: the gateway asks Data as the person (S-15). */
  openHandover(handoverId: string, from?: string): Promise<HandoverLanding>;
  /** "Baurecht anfragen" with the session: one request per day for the administration (RE-77). */
  requestBuildRight(): Promise<BuildRequestResult>;
  /** The Manager's role page where build requests are acted on (administrators, RE-77). */
  managerRoles(): R<"/api/v1/build-requests/manager", "get">;
  /** "Freischaltung anfragen" in the builder: one request per day for the administration (STU-31-A8). */
  requestIntegration(): R<"/api/v1/integration-requests", "post">;
  /** Processes of papaia Flow the person may start, with their fields (ADR-0092); a missing Flow is a state. */
  flowProcesses(): Promise<FlowProcessList>;
  /** Asks the administration to enable a process for apps; one open request per process. */
  requestFlowEnabling(workflow: string): Promise<{ readonly state: "requested" }>;
  /** Open enabling requests (administrators). */
  flowEnableRequests(): Promise<Items<FlowEnableRequest>>;
  /** Closes an enabling request without enabling the process (administrators). */
  declineFlowEnabling(requestId: string, reason: string): Promise<unknown>;
  /** Per app, the workflows the person may see in Flow that use it (ADR-0123); reads only. */
  flowAppUses(apps: readonly FlowAppAsked[]): Promise<FlowAppUses>;
  /** The person's own requests for workflows with state and reason (ADR-0123). */
  flowWorkflowRequests(): Promise<FlowWorkflowRequests>;
  /** Asks Flow for a new workflow as the person (ADR-0123). */
  submitWorkflowRequest(input: FlowWorkflowRequestInput): Promise<{ readonly id: string; readonly state: FlowWorkflowRequest["state"] }>;
  /** Where the person grants papaia Flow the delegation; `null` when the platform lists no address. */
  flowDelegation(): Promise<{ readonly url: string | null }>;
  /** The private draft of a checked handover, with the reserved id (once; again answers the same app). */
  createHandoverDraft(handoverId: string, input: BodyOf<"/api/v1/handovers/{handover_id}:draft", "post">): R<"/api/v1/handovers/{handover_id}:draft", "post">;
  /** Where an owner's draft came from in papaia Data (404 for other apps). */
  handoverOrigin(appId: string): R<"/api/v1/apps/{app_id}/handover", "get">;

  // Reviews
  reviews(status: ReviewStatusFilter, pageToken?: string): R<"/api/v1/reviews", "get">;
  /** Review plus its capability diff and findings. */
  review(reviewId: string): Promise<ReviewDetail>;
  /** The approval rules with their effect, warnings and running versions below them (ADR-0109). */
  approvalRules(): R<"/api/v1/approval-rules", "get">;
  /** Roles, groups, connections, data sources, targets and teams an approval rule can name. */
  approvalRuleOptions(): R<"/api/v1/approval-rules/options", "get">;
  /** Administrators: move an open review to the approvers of the rule in force, with a reason. */
  reassignReview(reviewId: string, reason: string): R<"/api/v1/reviews/{review_id}:reassign", "post">;
  claimReview(reviewId: string, role: EntryKey): R<"/api/v1/reviews/{review_id}:claim", "post">;
  /** Needs a recent sign-in; answers `step_up_required` otherwise. */
  approveReview(reviewId: string, input: BodyOf<"/api/v1/reviews/{review_id}:approve", "post">): R<"/api/v1/reviews/{review_id}:approve", "post">;
  rejectReview(reviewId: string, input: BodyOf<"/api/v1/reviews/{review_id}:reject", "post">): R<"/api/v1/reviews/{review_id}:reject", "post">;
  requestReviewChanges(reviewId: string, input: BodyOf<"/api/v1/reviews/{review_id}:request-changes", "post">): R<"/api/v1/reviews/{review_id}:request-changes", "post">;
  delegateReview(reviewId: string, input: BodyOf<"/api/v1/reviews/{review_id}:delegate", "post">): R<"/api/v1/reviews/{review_id}:delegate", "post">;

  // Inventory and lifecycle
  inventory(): R<"/api/v1/inventory", "get">;
  legacyTools(pageToken?: string): R<"/api/v1/legacy-tools", "get">;
  registerLegacyTool(input: BodyOf<"/api/v1/legacy-tools", "post">): R<"/api/v1/legacy-tools", "post">;
  /** Export link; `filters` are the inventory page's filters (F9), so the file holds what the page shows. */
  inventoryExportUrl(format: ExportFormat, filters?: Readonly<Record<string, string>>): string;
  handoverTasks(status?: string, pageToken?: string): R<"/api/v1/handover-tasks", "get">;
  completeHandover(taskId: string, input: BodyOf<"/api/v1/handover-tasks/{task_id}:complete", "post">): R<"/api/v1/handover-tasks/{task_id}:complete", "post">;
  recertifications(pageToken?: string): R<"/api/v1/recertifications", "get">;
  confirmRecertification(id: string, input: BodyOf<"/api/v1/recertifications/{recert_id}:confirm", "post">): R<"/api/v1/recertifications/{recert_id}:confirm", "post">;

  // Qualification
  qualification(): R<"/api/v1/qualifications/self", "get">;
  quizzes(locale: string): R<"/api/v1/quiz", "get">;
  quiz(moduleId: string, locale: string): R<"/api/v1/quiz/{module_id}", "get">;
  submitQuiz(moduleId: string, answers: BodyOf<"/api/v1/quiz/{module_id}/answers", "post">): R<"/api/v1/quiz/{module_id}/answers", "post">;

  // Catalog administration
  connectors(): R<"/api/v1/connectors", "get">;
  connectorTools(connector: string): R<"/api/v1/connectors/{name}/tools", "get">;
  connectorDrift(connector: string): R<"/api/v1/connectors/{name}/drift", "get">;
  pinTool(connector: string, tool: string): R<"/api/v1/connectors/{name}/tools/{tool}:pin", "post">;
  approveToolChange(connector: string, tool: string): R<"/api/v1/connectors/{name}/tools/{tool}:approve-change", "post">;
  /** Pending tool changes (data owners and catalog readers, F2). */
  toolChanges(): R<"/api/v1/tool-changes", "get">;
  /** Offered sources of the platform services catalogue (ADR-0070). */
  platformSources(): R<"/api/v1/platform-sources", "get">;
  /** Propose a connector for an offered source; never active before two approvals. */
  connectPlatformSource(sourceId: string, body: ConnectPlatformSource): R<"/api/v1/platform-sources/{source_id}:connect", "post">;
  dataSources(): R<"/api/v1/data-sources", "get">;
  views(): R<"/api/v1/views", "get">;
  llmModels(): R<"/api/v1/llm-models", "get">;
  quotas(): R<"/api/v1/quotas", "get">;
  updateQuota(quotaId: string, limit: number | null): R<"/api/v1/quotas/{quota_id}", "put">;
  /** Removes a budget: a storage budget returns to the default (ADR-0118). */
  resetQuota(quotaId: string): R<"/api/v1/quotas/{quota_id}", "delete">;

  // Policies, presets, config as code
  /** Policy versions, oldest first; `status: "proposed"` lists every open proposal. */
  policies(pageToken?: string, status?: "proposed" | "active" | "superseded" | "rejected", order?: PageOrder): R<"/api/v1/policies", "get">;
  policyDetail(policyId: string): R<"/api/v1/policies/{policy_id}", "get">;
  presets(): R<"/api/v1/presets", "get">;
  proposePolicy(input: BodyOf<"/api/v1/policies", "post">): R<"/api/v1/policies", "post">;
  /** Needs a recent sign-in; answers `step_up_required` otherwise. */
  approvePolicy(policyId: string): R<"/api/v1/policies/{policy_id}:approve", "post">;
  rejectPolicy(policyId: string, reason: string): R<"/api/v1/policies/{policy_id}:reject", "post">;
  configDocuments(collection: ConfigCollection): R<"/api/v1/config/{collection}", "get">;
  applyConfig(collection: ConfigCollection, name: string, input: BodyOf<"/api/v1/config/{collection}/{name}", "put">, dryRun: boolean): R<"/api/v1/config/{collection}/{name}", "put">;
  configChanges(pending?: boolean, pageToken?: string, order?: PageOrder, collection?: ConfigCollection): R<"/api/v1/config-changes", "get">;
  /** Proposes removing a document (clearances); it stays in force until another administrator approves. */
  removeConfig(collection: ConfigCollection, name: string): R<"/api/v1/config/{collection}/{name}", "delete">;
  approveConfigChange(changeId: string, reason?: string): R<"/api/v1/config-changes/{change_id}:approve", "post">;
  rejectConfigChange(changeId: string, reason?: string): R<"/api/v1/config-changes/{change_id}:reject", "post">;

  // Kill switches
  killSwitches(active?: boolean, pageToken?: string, order?: PageOrder): R<"/api/v1/killswitches", "get">;
  /** What a switch of one level can stop, by name (role `killswitch`). */
  killTargets(level: KillListedLevel, q: string): R<"/api/v1/killswitches:targets", "get">;
  killImpact(target: KillTarget): R<"/api/v1/killswitches:preview", "post">;
  createKillSwitch(input: BodyOf<"/api/v1/killswitches", "post">): R<"/api/v1/killswitches", "post">;
  confirmKillSwitch(id: string): R<"/api/v1/killswitches/{switch_id}:confirm", "post">;
  liftKillSwitch(id: string, reason: string): R<"/api/v1/killswitches/{switch_id}:lift", "post">;

  // Compliance
  worksCouncil(): R<"/api/v1/compliance/works-council", "get">;
  vvtExportUrl(format: ExportFormat): string;
  subjectRequests(): R<"/api/v1/subjects/requests", "get">;
  subjectRequest(id: string): R<"/api/v1/subjects/requests/{request_id}", "get">;
  subjectExport(id: string): R<"/api/v1/subjects/requests/{request_id}/export", "get">;
  searchSubject(input: BodyOf<"/api/v1/subjects/search", "post">): R<"/api/v1/subjects/search", "post">;
  /**
   * Second-person approval (four-eyes). Approving an erasure request executes
   * the erasure; approving an access request releases the export.
   */
  approveSubjectRequest(request: Pick<SubjectRequest, "id">): R<"/api/v1/subjects/requests/{request_id}:approve", "post">;
  rejectSubjectRequest(id: string, reason?: string): R<"/api/v1/subjects/requests/{request_id}:reject", "post">;
  /** Closes a correction (Art. 16) as done, or rejects it with a reason. */
  closeCorrection(id: string, input: BodyOf<"/api/v1/subjects/requests/{request_id}:close", "post">): R<"/api/v1/subjects/requests/{request_id}:close", "post">;
  trail(filters: TrailFilters): R<"/api/v1/trail", "get">;
  verifyTrail(): R<"/api/v1/trail/verify", "get">;
  trailExportUrl(afterSeq?: number): string;
  metrics(): R<"/api/v1/reports/metrics", "get">;

  // Administration: overview, RBAC, data flows, security (ADR-0023)
  adminDashboard(): R<"/api/v1/admin/dashboard", "get">;
  /** STU-31-A3: setup state for the first administrator, with the platform four-eyes setting (E-18). */
  adminSetup(): R<"/api/v1/admin/setup", "get">;
  rbacOverview(): R<"/api/v1/admin/rbac", "get">;
  simulateAccess(input: BodyOf<"/api/v1/admin/access-simulations", "post">): R<"/api/v1/admin/access-simulations", "post">;
  simulateGroup(input: BodyOf<"/api/v1/admin/group-simulations", "post">): R<"/api/v1/admin/group-simulations", "post">;
  dataFlows(onlyIssues?: boolean): R<"/api/v1/admin/data-flows", "get">;
  securityEvents(filters: SecurityEventFilters): R<"/api/v1/admin/security-events", "get">;
  acknowledgeSecurityEvent(id: string, note?: string): R<"/api/v1/admin/security-events/{event_id}:acknowledge", "post">;
  /** Several events with one required note; each is recorded on its own (F10). */
  acknowledgeSecurityEvents(ids: readonly string[], note: string): R<"/api/v1/admin/security-events:acknowledge", "post">;
  anomalies(pageToken?: string, order?: PageOrder): R<"/api/v1/admin/anomalies", "get">;
  /** ADR-0059: name, tagline, accent colour and logo URL the shell shows (every signed-in person). */
  branding(): R<"/api/v1/branding", "get">;
  adminBranding(): R<"/api/v1/admin/branding", "get">;
  updateBranding(input: BodyOf<"/api/v1/admin/branding", "put">): R<"/api/v1/admin/branding", "put">;
  /** The server detects the type from the content; an unsafe SVG is refused (422). */
  uploadBrandingLogo(file: Blob, filename: string): R<"/api/v1/admin/branding/logo", "put">;
  deleteBrandingLogo(): R<"/api/v1/admin/branding/logo", "delete">;
  resetBranding(): R<"/api/v1/admin/branding:reset", "post">;
  tenantSettings(): R<"/api/v1/admin/settings", "get">;
  updateTenantSettings(input: BodyOf<"/api/v1/admin/settings", "put">): R<"/api/v1/admin/settings", "put">;
  selectPreset(preset: string): R<"/api/v1/admin/settings/preset", "post">;
  users(filters: UserFilters): R<"/api/v1/admin/users", "get">;
  user(sub: string): R<"/api/v1/admin/users/{sub}", "get">;
  grantQualification(sub: string, input: BodyOf<"/api/v1/admin/users/{sub}/qualifications", "post">): R<"/api/v1/admin/users/{sub}/qualifications", "post">;
  revokeQualification(sub: string, evidenceId: string, reason: string): R<"/api/v1/admin/users/{sub}/qualifications/{evidence_id}:revoke", "post">;

  // Administration: gateway decision log, simulator, freezes (ADR-0020)
  decisions(filters: DecisionFilters): Promise<GatewayPage<DecisionRecord>>;
  simulateGateway(input: GatewaySimulationInput): Promise<GatewaySimulationResult>;
  /** Sends a fixed question, and a made-up picture where the entry says so, to one address in force; needs a recent sign-in. */
  testModel(alias: string, backend: string): Promise<ModelTestResult>;
  freezes(): Promise<Items<AppFreeze>>;
  /** Read-only: claim names and translated platform roles of the gateway. */
  roleMapping(): Promise<RoleMappingInfo>;
  /** Needs a recent sign-in; answers `step_up_required` otherwise. */
  liftFreeze(appId: string): Promise<void>;

  // Release 0.2 (contract shapes in contract02.ts until the OpenAPI document is regenerated)
  /** M5: creates an app from a ZIP archive or a folder; every check runs on the import. */
  importApp(fields: ImportAppFields, payload: ImportPayload): Promise<ImportResult>;
  /** M5: imports files into a draft (`replace` or `merge`). */
  importDraft(appId: string, draftId: string, fields: ImportDraftFields, payload: ImportPayload): Promise<ImportResult>;
  /** M5: applies selected automatic fixes as a new commit and re-runs the checks. */
  applyImportFixes(appId: string, draftId: string, importId: string, fixIds: readonly string[], message?: string): Promise<ImportResult>;
  /** S3: platform rules and vetted libraries for any chat assistant. */
  promptPack(locale: string): Promise<PromptPack>;
  /** KM-5: where data for a purpose lives (gateway; `available: false` when not configured). */
  knowledgeHints(purpose: string): Promise<KnowledgeHints>;
  /** M8: works-council feed. */
  worksCouncilFeed(status?: WcFeedStatus, pageToken?: string): Promise<WcFeedPage>;
  worksCouncilItem(itemId: string): Promise<WcFeedItem>;
  /** M8: needs a recent sign-in; only the role `works_council`, only before the deadline. */
  raiseObjection(itemId: string, reason: string): Promise<WcFeedItem>;
  /** Without `resolutionRef` only the caller's own objection; with it, all of them as a decision of the body (RT-16, UI-11). */
  withdrawObjection(itemId: string, note: string, resolutionRef?: string): Promise<WcFeedItem>;
  recordAgreement(itemId: string, agreementRef: string, note: string): Promise<WcFeedItem>;
  /** M8: the caller's mail digest settings (ADR-0056). */
  worksCouncilDigest(): Promise<WcDigestSettings>;
  setWorksCouncilDigest(input: WcDigestInput): Promise<WcDigestSettings>;
  /** M9: organisation profile. */
  adminProfile(): Promise<Profile>;
  /** M9: proposes the mapped preset (four eyes); needs a recent sign-in. */
  setAdminProfile(input: ProfileInput): Promise<Profile>;
  /** M6: ends every session and grant of a person; needs a recent sign-in. */
  revokeUserAccess(sub: string, reason: string): Promise<RevokeAccessResult>;
  /** S2: own deputies. */
  myDeputies(): Promise<readonly Deputy[]>;
  /** S2: people who hold an approver role the caller holds (the deputy picker). */
  deputyCandidates(): Promise<readonly DeputyCandidate[]>;
  addDeputy(input: DeputyInput): Promise<Deputy>;
  removeDeputy(id: string): Promise<void>;
  reviewerCapacity(): Promise<ReviewerCapacity>;
  /** S10: what the platform holds about the caller. */
  myData(): Promise<MyData>;
  myDataRequests(): Promise<readonly MyRequest[]>;
  requestMyData(kind: MyRequest["kind"], note: string): Promise<MyRequest>;
  /** S11: forced audit-relevant flag; needs a recent sign-in. */
  setAuditRelevant(appId: string, value: boolean, reason: string): Promise<unknown>;
  /** S9: kiosk devices. */
  kioskDevices(): Promise<readonly KioskDevice[]>;
  /** UI-13: the tenant's apps by name for the device form's app picker. */
  kioskAppChoices(): R<"/api/v1/admin/kiosk-devices/app-choices", "get">;
  createKioskDevice(input: KioskDeviceInput): Promise<KioskDevice>;
  updateKioskDevice(id: string, input: Partial<KioskDeviceInput>): Promise<KioskDevice>;
  revokeKioskDevice(id: string): Promise<KioskDevice>;
  kioskEnrolmentCode(id: string): Promise<EnrolmentCode>;
  /** S9: enrols this browser as a kiosk device (gateway sets the device cookie). */
  enrolKiosk(code: string): Promise<void>;
  /** S9/UI-12: name and location of this browser's enrolled device (no session; 404 when none). */
  kioskDeviceInfo(): Promise<KioskDeviceInfo>;
  /** C6: validates a preset document on the server. */
  validatePreset(yaml: string): Promise<PresetValidation>;
  /** C6: diff of a proposed policy against the active one, with weakening changes flagged. */
  policyDiff(policyId: string): Promise<PolicyDiff>;
  /** C6: diff of an unsaved preset document against the active one (nothing is proposed). */
  previewPresetDiff(yaml: string): Promise<PolicyDiff>;
  /**
   * S6: stores a photo the shell captured (S6). App, release and frame travel in
   * headers, never in the URL, so the frame token stays out of proxy logs.
   */
  uploadAttachment(photo: Blob, target: { readonly appSlug: string; readonly releaseId: string; readonly frame: string }): Promise<AttachmentReceipt>;
  /**
   * ADR-0117: stores a file the person chose in the shell's file dialog. The
   * gateway decides the type by content; the name travels percent-encoded in a
   * header, the body as plain bytes.
   */
  uploadFile(file: Blob, name: string, target: { readonly appSlug: string; readonly releaseId: string; readonly frame: string }): Promise<FileReceipt>;
}

/** Header with the chosen file name, percent-encoded (ADR-0117). */
export const FILE_NAME_HEADER = "X-Papaia-Studio-File-Name";

/** The file name for the header: the last part of the name, at most 255 characters before encoding. */
export function fileNameHeader(name: string): string {
  const base = name.split(/[\\/]/u).pop() ?? "";
  return encodeURIComponent(Array.from(base).slice(0, 255).join(""));
}

/**
 * Header that binds a photo upload to the running app's frame (ADR-0048). A
 * header rather than a query parameter, so the frame token never lands in
 * access logs.
 */
export const FRAME_HEADER = "X-Papaia-Studio-Frame";
/** App slug of an attachment upload (gateway `routes_devices._app_headers`). */
export const APP_HEADER = "X-Papaia-Studio-App";
/** Release id of an attachment upload. */
export const VERSION_HEADER = "X-Papaia-Studio-Version";

/**
 * Multipart body of an import (contract §4 M5): one `archive` part, or one
 * `files` part per file whose filename is the relative path. Empty optional
 * fields are left out so the server applies its defaults.
 */
export function importForm(payload: ImportPayload, fields: Readonly<Record<string, string | undefined>>): FormData {
  const form = new FormData();
  for (const [name, value] of Object.entries(fields)) {
    if (value !== undefined && value !== "") form.append(name, value);
  }
  if (payload.kind === "archive") {
    form.append("archive", payload.archive, payload.filename);
  } else {
    for (const entry of payload.files) form.append("files", entry.file, entry.path);
  }
  return form;
}

/** Creates the endpoint set over a control-plane client and a gateway client. */
export function createApi(client: ApiClient, gateway: ApiClient): Api {
  const cp = new ControlPlane(client);
  const token = (pageToken: string | undefined): { readonly page_token?: string } =>
    pageToken === undefined ? {} : { page_token: pageToken };
  const ordered = (order: PageOrder | undefined): { readonly order?: PageOrder } => (order === undefined ? {} : { order });

  return {
    session: () => gateway.get("v1/session"),
    platformHalt: (app) => gateway.get("v1/halt", app === undefined ? {} : { query: { ...app } }),
    logout: () => gateway.post("v1/auth/logout"),
    stepUpUrl: (stepUpPath, returnTo) => {
      const safeReturn = returnTo.startsWith("/") && !returnTo.startsWith("//") ? returnTo : "/";
      const base = stepUpPath.startsWith("/") && !stepUpPath.startsWith("//") ? stepUpPath : "/gw/v1/auth/login?step_up=1";
      return `${base}${base.includes("?") ? "&" : "?"}return_to=${encodeURIComponent(safeReturn)}`;
    },
    deviceGrants: () => gateway.get("v1/oauth/grants"),
    revokeDeviceGrant: (id) => gateway.delete(path`v1/oauth/grants/${id}`),
    deviceConfirmUrl: (userCode) => gateway.url("v1/oauth/device", { user_code: userCode }),
    me: () => cp.call("get", "/api/v1/me", {}),
    myTasks: () => gateway.get("v1/me/tasks"),
    notifications: (unread, pageToken) =>
      cp.call("get", "/api/v1/notifications", { query: { ...(unread === undefined ? {} : { unread }), ...token(pageToken) } }),
    markNotificationRead: (id) => cp.call("post", "/api/v1/notifications/{notification_id}:read", { path: { notification_id: id } }),

    launch: (ref) => cp.call("get", "/api/v1/apps/{app_ref}/launch", { path: { app_ref: ref } }),
    createFrame: (appSlug, releaseId, taskId) =>
      gateway.post("v1/frames", { body: { app_slug: appSlug, version: releaseId, ...(taskId === undefined ? {} : { task_id: taskId }) } }),
    flowTask: (taskId) => gateway.get(path`v1/tasks/${taskId}`),
    reportProblem: (appId, input) => cp.call("post", "/api/v1/apps/{app_id}/problem-reports", { path: { app_id: appId }, body: input }),
    problemReports: (appId, pageToken, order) =>
      cp.call("get", "/api/v1/apps/{app_id}/problem-reports", { path: { app_id: appId }, query: { ...token(pageToken), ...ordered(order) } }),
    resolveProblemReport: (appId, reportId) =>
      cp.call("post", "/api/v1/apps/{app_id}/problem-reports/{report_id}:resolve", { path: { app_id: appId, report_id: reportId } }),
    reportSecurityEvent: (event) => gateway.post("v1/security-events", { body: event }),

    catalog: (filters) => cp.call("get", "/api/v1/apps/catalog", { query: filters }),
    catalogFacets: () => cp.call("get", "/api/v1/apps/facets", {}),
    myAppLists: () => cp.call("get", "/api/v1/me/apps", {}),
    addFavourite: (appId) => cp.call("put", "/api/v1/me/favourites/{app_id}", { path: { app_id: appId } }),
    removeFavourite: (appId) => cp.call("delete", "/api/v1/me/favourites/{app_id}", { path: { app_id: appId } }),
    clearRecentApps: () => cp.call("delete", "/api/v1/me/recent-apps", {}),
    myProblemReports: () => cp.call("get", "/api/v1/me/problem-reports", {}),
    catalogSuggestion: (q) => cp.call("get", "/api/v1/apps/catalog/suggestion", { query: { q } }),
    similarApps: (purpose) => cp.call("get", "/api/v1/apps/similar", { query: { purpose } }),
    myApps: (pageToken, name, order) =>
      cp.call("get", "/api/v1/apps", { query: { view: "mine", ...token(pageToken), ...(name === undefined ? {} : { q: name }), ...ordered(order) } }),
    allApps: (filters) => cp.call("get", "/api/v1/apps", { query: { ...filters, view: "all" } }),
    app: (appId) => cp.call("get", "/api/v1/apps/{app_id}", { path: { app_id: appId } }),
    createApp: (input) => cp.call("post", "/api/v1/apps", { body: input }),
    forkApp: (appId, input) => cp.call("post", "/api/v1/apps/{app_id}:fork", { path: { app_id: appId }, body: input }),
    appAction: (appId, action) => {
      const args = { path: { app_id: appId } };
      switch (action) {
        case "archive":
          return cp.call("post", "/api/v1/apps/{app_id}:archive", args);
        case "restore":
          return cp.call("post", "/api/v1/apps/{app_id}:restore", args);
        case "freeze":
          return cp.call("post", "/api/v1/apps/{app_id}:freeze", args);
        case "unfreeze":
          return cp.call("post", "/api/v1/apps/{app_id}:unfreeze", args);
        case "keep":
          return cp.call("post", "/api/v1/apps/{app_id}:keep", args);
        case "seasonal":
          return cp.call("post", "/api/v1/apps/{app_id}:seasonal", args);
      }
    },
    owners: (appId) => cp.call("get", "/api/v1/apps/{app_id}/owners", { path: { app_id: appId } }),
    setOwners: (appId, input) => cp.call("put", "/api/v1/apps/{app_id}/owners", { path: { app_id: appId }, body: input }),
    appDeputyCandidates: (appId, q) =>
      cp.call("get", "/api/v1/apps/{app_id}/deputy-candidates", { path: { app_id: appId }, query: q === undefined || q === "" ? {} : { q } }),
    setAppDeputy: (appId, handle) => cp.call("put", "/api/v1/apps/{app_id}/deputy", { path: { app_id: appId }, body: { handle } }),
    appAccountableCandidates: (appId, q) =>
      cp.call("get", "/api/v1/apps/{app_id}/accountable-candidates", { path: { app_id: appId }, query: q === undefined || q === "" ? {} : { q } }),
    setAppAccountable: (appId, handle) => cp.call("put", "/api/v1/apps/{app_id}/accountable", { path: { app_id: appId }, body: { handle } }),
    shares: (appId) => cp.call("get", "/api/v1/apps/{app_id}/shares", { path: { app_id: appId } }),
    shareOptions: (appId) => cp.call("get", "/api/v1/apps/{app_id}/share-options", { path: { app_id: appId } }),
    audienceEstimate: (appId, kind, principal, names) =>
      cp.call("get", "/api/v1/apps/{app_id}/audience-estimate", {
        path: { app_id: appId },
        query: { kind, ...(principal === undefined ? {} : { principal }), ...(names === true ? { names } : {}) },
      }),
    createShare: (appId, input) => cp.call("post", "/api/v1/apps/{app_id}/shares", { path: { app_id: appId }, body: input }),
    revokeShare: (appId, shareId) => cp.call("post", "/api/v1/apps/{app_id}/shares/{share_id}:revoke", { path: { app_id: appId, share_id: shareId } }),
    appCatalog: () => cp.call("get", "/api/v1/app-catalog", {}),
    installCatalogApp: (catalog, entry, input) =>
      cp.call("post", "/api/v1/app-catalog/{catalog}/apps/{entry}:install", { path: { catalog, entry }, body: input }),
    catalogOrigin: (appId, commit) =>
      cp.call("get", "/api/v1/apps/{app_id}/catalog-origin", { path: { app_id: appId }, query: commit === undefined ? {} : { commit } }),
    updateFromCatalog: (appId) => cp.call("post", "/api/v1/apps/{app_id}/catalog-origin:update", { path: { app_id: appId } }),
    blockRuntime: (appId) => cp.call("get", "/api/v1/apps/{app_id}/block-runtime", { path: { app_id: appId } }),
    upgradeBlockRuntime: (appId) => cp.call("post", "/api/v1/apps/{app_id}/block-runtime:upgrade", { path: { app_id: appId } }),
    outdatedBlockRuntimes: () => cp.call("get", "/api/v1/inventory/block-runtime", {}),
    appCatalogSources: () => cp.call("get", "/api/v1/app-catalog/sources", {}),
    refreshCatalogSource: (key) => cp.call("post", "/api/v1/app-catalog/sources/{key}:refresh", { path: { key } }),
    importCatalogFile: (key, file, filename) => {
      const form = new FormData();
      form.append("file", file, filename);
      return client.post(`${path`app-catalog/sources/${key}`}:import`, { form });
    },
    coAuthors: (appId) => cp.call("get", "/api/v1/apps/{app_id}/co-authors", { path: { app_id: appId } }),
    inviteCoAuthor: (appId, sub) => cp.call("post", "/api/v1/apps/{app_id}/co-authors", { path: { app_id: appId }, body: { sub } }),
    removeCoAuthor: (appId, sub) => cp.call("delete", "/api/v1/apps/{app_id}/co-authors/{sub}", { path: { app_id: appId, sub } }),
    commits: (appId, pageToken, order) =>
      cp.call("get", "/api/v1/apps/{app_id}/commits", { path: { app_id: appId }, query: { ...token(pageToken), ...ordered(order) } }),
    reviewCodeDiff: (reviewId) => cp.call("get", "/api/v1/reviews/{review_id}/code-diff", { path: { review_id: reviewId } }),
    reviewPreview: (reviewId) => cp.call("get", "/api/v1/reviews/{review_id}/preview", { path: { review_id: reviewId } }),
    commitDiff: (appId, sha) => cp.call("get", "/api/v1/apps/{app_id}/commits/{sha}/diff", { path: { app_id: appId, sha } }),
    restoreCommit: (appId, sha, note) =>
      cp.call("post", "/api/v1/apps/{app_id}/commits/{sha}:restore", { path: { app_id: appId, sha }, body: { note } }),
    releases: (appId, pageToken, order) =>
      cp.call("get", "/api/v1/apps/{app_id}/releases", { path: { app_id: appId }, query: { ...token(pageToken), ...ordered(order) } }),
    release: (appId, releaseId) =>
      cp.call("get", "/api/v1/apps/{app_id}/releases/{release_id}", { path: { app_id: appId, release_id: releaseId } }),
    promoteRelease: (appId, releaseId) =>
      cp.call("post", "/api/v1/apps/{app_id}/releases/{release_id}:promote", { path: { app_id: appId, release_id: releaseId } }),
    rollbackRelease: (appId, releaseId) =>
      cp.call("post", "/api/v1/apps/{app_id}/releases/{release_id}:rollback", { path: { app_id: appId, release_id: releaseId } }),
    withdrawRelease: (appId, releaseId) =>
      cp.call("post", "/api/v1/apps/{app_id}/releases/{release_id}:withdraw", { path: { app_id: appId, release_id: releaseId } }),
    appSecuritySheet: (appId) => cp.call("get", "/api/v1/apps/{app_id}/security-sheet", { path: { app_id: appId } }),
    restoreRelease: (appId, releaseId) =>
      cp.call("post", "/api/v1/apps/{app_id}/releases/{release_id}:restore", { path: { app_id: appId, release_id: releaseId } }),
    compareReleases: (appId, releaseId, otherId) =>
      cp.call("get", "/api/v1/apps/{app_id}/releases/{release_id}/compare/{other_id}", {
        path: { app_id: appId, release_id: releaseId, other_id: otherId },
      }),
    releaseArchiveUrl: (appId, releaseId) =>
      cp.url("/api/v1/apps/{app_id}/releases/{release_id}/archive", { path: { app_id: appId, release_id: releaseId } }),
    appDataFlows: (appId) => cp.call("get", "/api/v1/apps/{app_id}/data-flows", { path: { app_id: appId } }),
    appFlowLinks: (appId, releaseId) =>
      cp.call("get", "/api/v1/apps/{app_id}/flow-links", { path: { app_id: appId }, query: releaseId === undefined ? {} : { release_id: releaseId } }),
    flowLinks: () => cp.call("get", "/api/v1/flow-links", {}),

    draft: (appId) => cp.call("get", "/api/v1/apps/{app_id}/drafts/current", { path: { app_id: appId } }),
    // The `?path=` form, because a file path contains slashes that a path
    // parameter would have to encode; both routes answer the same document.
    readFile: (appId, draftId, filePath) =>
      cp.call("get", "/api/v1/apps/{app_id}/drafts/{draft}/files", {
        path: { app_id: appId, draft: draftId },
        query: { path: filePath },
      }) as Promise<ResponseOf<"/api/v1/apps/{app_id}/drafts/{draft}/files/{path}", "get">>,
    saveFile: (appId, draftId, filePath, input) =>
      cp.call("put", "/api/v1/apps/{app_id}/drafts/{draft}/files", {
        path: { app_id: appId, draft: draftId },
        query: { path: filePath },
        body: input,
      }),
    preview: (appId, draftId) => cp.call("post", "/api/v1/apps/{app_id}/drafts/{draft}/preview", { path: { app_id: appId, draft: draftId } }),
    builderChat: (input, signal) => gateway.post("v1/builder/chat", signal === undefined ? { body: input } : { body: input, signal }),
    applyProposal: (input) => gateway.post("v1/builder/proposals:apply", { body: input }),
    publishPreview: (appId, draftId) =>
      cp.call("get", "/api/v1/apps/{app_id}/drafts/{draft}/publish-preview", { path: { app_id: appId, draft: draftId } }),
    requestPublish: (appId, input) => cp.call("post", "/api/v1/apps/{app_id}/releases", { path: { app_id: appId }, body: input }),
    manifestOptions: () => cp.call("get", "/api/v1/builder/manifest-options", {}),
    commitDraft: (appId, draftId, input) => cp.call("post", "/api/v1/apps/{app_id}/drafts/{draft}/commits", { path: { app_id: appId, draft: draftId }, body: input }),
    builderScreens: (input, signal) => gateway.post("v1/builder/screens", signal === undefined ? { body: input } : { body: input, signal }),
    openAssistantDraft: (offer) => gateway.post("v1/assistant/drafts:open", { body: { offer } }),
    builderStatus: () => gateway.get("v1/builder/status"),
    openHandover: (handoverId, from) =>
      gateway.post(`v1/handovers/${encodeURIComponent(handoverId)}:open`, from === undefined || from === "" ? {} : { query: { from } }),
    requestBuildRight: () => gateway.post("v1/build-requests"),
    managerRoles: () => cp.call("get", "/api/v1/build-requests/manager", {}),
    requestIntegration: () => cp.call("post", "/api/v1/integration-requests", { body: {} }),
    flowProcesses: () => gateway.get("v1/flow/processes"),
    requestFlowEnabling: (workflow) => gateway.post("v1/flow/enable-requests", { body: { workflow } }),
    flowEnableRequests: () => gateway.get("v1/flow/enable-requests"),
    declineFlowEnabling: (requestId, reason) => gateway.post(path`v1/flow/enable-requests/${requestId}/decline`, { body: { reason } }),
    flowDelegation: () => gateway.get("v1/flow/delegation"),
    flowAppUses: (apps) => gateway.post("v1/flow/app-uses", { body: { apps } }),
    flowWorkflowRequests: () => gateway.get("v1/flow/workflow-requests"),
    submitWorkflowRequest: (input) => gateway.post("v1/flow/workflow-requests", { body: input }),
    createHandoverDraft: (handoverId, input) =>
      cp.call("post", "/api/v1/handovers/{handover_id}:draft", { path: { handover_id: handoverId }, body: input }),
    handoverOrigin: (appId) => cp.call("get", "/api/v1/apps/{app_id}/handover", { path: { app_id: appId } }),

    reviews: (status, pageToken) => cp.call("get", "/api/v1/reviews", { query: { status, ...token(pageToken) } }),
    review: async (reviewId) => {
      const args = { path: { review_id: reviewId } };
      const [review, diff] = await Promise.all([
        cp.call("get", "/api/v1/reviews/{review_id}", args),
        cp.call("get", "/api/v1/reviews/{review_id}/diff", args),
      ]);
      return { review, diff };
    },
    approvalRules: () => cp.call("get", "/api/v1/approval-rules", {}),
    approvalRuleOptions: () => cp.call("get", "/api/v1/approval-rules/options", {}),
    reassignReview: (reviewId, reason) => cp.call("post", "/api/v1/reviews/{review_id}:reassign", { path: { review_id: reviewId }, body: { reason } }),
    claimReview: (reviewId, role) => cp.call("post", "/api/v1/reviews/{review_id}:claim", { path: { review_id: reviewId }, body: { role } }),
    approveReview: (reviewId, input) => cp.call("post", "/api/v1/reviews/{review_id}:approve", { path: { review_id: reviewId }, body: input }),
    rejectReview: (reviewId, input) => cp.call("post", "/api/v1/reviews/{review_id}:reject", { path: { review_id: reviewId }, body: input }),
    requestReviewChanges: (reviewId, input) => cp.call("post", "/api/v1/reviews/{review_id}:request-changes", { path: { review_id: reviewId }, body: input }),
    delegateReview: (reviewId, input) =>
      cp.call("post", "/api/v1/reviews/{review_id}:delegate", { path: { review_id: reviewId }, body: input }),

    inventory: () => cp.call("get", "/api/v1/inventory", {}),
    legacyTools: (pageToken) => cp.call("get", "/api/v1/legacy-tools", { query: token(pageToken) }),
    registerLegacyTool: (input) => cp.call("post", "/api/v1/legacy-tools", { body: input }),
    inventoryExportUrl: (format, filters = {}) => cp.url("/api/v1/exports/inventory", { query: { ...filters, format } }),
    handoverTasks: (status, pageToken) =>
      cp.call("get", "/api/v1/handover-tasks", { query: { ...(status === undefined ? {} : { status }), ...token(pageToken) } }),
    completeHandover: (taskId, input) =>
      cp.call("post", "/api/v1/handover-tasks/{task_id}:complete", { path: { task_id: taskId }, body: input }),
    recertifications: (pageToken) => cp.call("get", "/api/v1/recertifications", { query: token(pageToken) }),
    confirmRecertification: (id, input) =>
      cp.call("post", "/api/v1/recertifications/{recert_id}:confirm", { path: { recert_id: id }, body: input }),

    qualification: () => cp.call("get", "/api/v1/qualifications/self", {}),
    quizzes: (locale) => cp.call("get", "/api/v1/quiz", { query: { locale } }),
    quiz: (moduleId, locale) => cp.call("get", "/api/v1/quiz/{module_id}", { path: { module_id: moduleId }, query: { locale } }),
    submitQuiz: (moduleId, answers) => cp.call("post", "/api/v1/quiz/{module_id}/answers", { path: { module_id: moduleId }, body: answers }),

    connectors: () => cp.call("get", "/api/v1/connectors", {}),
    connectorTools: (name) => cp.call("get", "/api/v1/connectors/{name}/tools", { path: { name } }),
    connectorDrift: (name) => cp.call("get", "/api/v1/connectors/{name}/drift", { path: { name } }),
    pinTool: (name, tool) => cp.call("post", "/api/v1/connectors/{name}/tools/{tool}:pin", { path: { name, tool } }),
    toolChanges: () => cp.call("get", "/api/v1/tool-changes", {}),
    approveToolChange: (name, tool) => cp.call("post", "/api/v1/connectors/{name}/tools/{tool}:approve-change", { path: { name, tool } }),
    platformSources: () => cp.call("get", "/api/v1/platform-sources", {}),
    connectPlatformSource: (source_id, body) =>
      cp.call("post", "/api/v1/platform-sources/{source_id}:connect", { path: { source_id }, body }),
    dataSources: () => cp.call("get", "/api/v1/data-sources", {}),
    views: () => cp.call("get", "/api/v1/views", {}),
    llmModels: () => cp.call("get", "/api/v1/llm-models", {}),
    quotas: () => cp.call("get", "/api/v1/quotas", {}),
    updateQuota: (quotaId, limit) => cp.call("put", "/api/v1/quotas/{quota_id}", { path: { quota_id: quotaId }, body: { limit } }),
    resetQuota: (quotaId) => cp.call("delete", "/api/v1/quotas/{quota_id}", { path: { quota_id: quotaId } }),

    policies: (pageToken, status, order) =>
      cp.call("get", "/api/v1/policies", { query: { ...token(pageToken), ...(status === undefined ? {} : { status }), ...ordered(order) } }),
    policyDetail: (policyId) => cp.call("get", "/api/v1/policies/{policy_id}", { path: { policy_id: policyId } }),
    presets: () => cp.call("get", "/api/v1/presets", {}),
    proposePolicy: (input) => cp.call("post", "/api/v1/policies", { body: input }),
    approvePolicy: (policyId) => cp.call("post", "/api/v1/policies/{policy_id}:approve", { path: { policy_id: policyId } }),
    rejectPolicy: (policyId, reason) =>
      cp.call("post", "/api/v1/policies/{policy_id}:reject", { path: { policy_id: policyId }, body: { reason } }),
    configDocuments: (collection) => cp.call("get", "/api/v1/config/{collection}", { path: { collection } }),
    applyConfig: (collection, name, input, dryRun) =>
      cp.call("put", "/api/v1/config/{collection}/{name}", { path: { collection, name }, query: { dry_run: dryRun }, body: input }),
    configChanges: (pending, pageToken, order, collection) =>
      cp.call("get", "/api/v1/config-changes", { query: { ...(pending === undefined ? {} : { pending }), ...token(pageToken), ...ordered(order), ...(collection === undefined ? {} : { collection }) } }),
    removeConfig: (collection, name) => cp.call("delete", "/api/v1/config/{collection}/{name}", { path: { collection, name } }),
    approveConfigChange: (changeId, reason) =>
      cp.call("post", "/api/v1/config-changes/{change_id}:approve", {
        path: { change_id: changeId },
        ...(reason === undefined ? {} : { body: { reason } }),
      }),
    rejectConfigChange: (changeId, reason) =>
      cp.call("post", "/api/v1/config-changes/{change_id}:reject", {
        path: { change_id: changeId },
        ...(reason === undefined ? {} : { body: { reason } }),
      }),

    killSwitches: (active, pageToken, order) =>
      cp.call("get", "/api/v1/killswitches", { query: { ...(active === undefined ? {} : { active }), ...token(pageToken), ...ordered(order) } }),
    killTargets: (level, q) => cp.call("get", "/api/v1/killswitches:targets", { query: { level, ...(q === "" ? {} : { q }) } }),
    killImpact: (target) => cp.call("post", "/api/v1/killswitches:preview", { body: target }),
    createKillSwitch: (input) => cp.call("post", "/api/v1/killswitches", { body: input }),
    confirmKillSwitch: (id) => cp.call("post", "/api/v1/killswitches/{switch_id}:confirm", { path: { switch_id: id } }),
    liftKillSwitch: (id, reason) => cp.call("post", "/api/v1/killswitches/{switch_id}:lift", { path: { switch_id: id }, body: { reason } }),

    worksCouncil: () => cp.call("get", "/api/v1/compliance/works-council", {}),
    vvtExportUrl: (format) => cp.url("/api/v1/exports/vvt", { query: { format } }),
    subjectRequests: () => cp.call("get", "/api/v1/subjects/requests", {}),
    subjectRequest: (id) => cp.call("get", "/api/v1/subjects/requests/{request_id}", { path: { request_id: id } }),
    subjectExport: (id) => cp.call("get", "/api/v1/subjects/requests/{request_id}/export", { path: { request_id: id } }),
    searchSubject: (input) => cp.call("post", "/api/v1/subjects/search", { body: input }),
    approveSubjectRequest: (request) => cp.call("post", "/api/v1/subjects/requests/{request_id}:approve", { path: { request_id: request.id } }),
    rejectSubjectRequest: (id, reason) =>
      cp.call("post", "/api/v1/subjects/requests/{request_id}:reject", {
        path: { request_id: id },
        ...(reason === undefined ? {} : { body: { reason } }),
      }),
    closeCorrection: (id, input) => cp.call("post", "/api/v1/subjects/requests/{request_id}:close", { path: { request_id: id }, body: input }),
    trail: (filters) => cp.call("get", "/api/v1/trail", { query: filters }),
    verifyTrail: () => cp.call("get", "/api/v1/trail/verify", {}),
    trailExportUrl: (afterSeq) => cp.url("/api/v1/trail/export", { query: { after_seq: afterSeq } }),
    metrics: () => cp.call("get", "/api/v1/reports/metrics", {}),

    adminDashboard: () => cp.call("get", "/api/v1/admin/dashboard", {}),
    adminSetup: () => cp.call("get", "/api/v1/admin/setup", {}),
    rbacOverview: () => cp.call("get", "/api/v1/admin/rbac", {}),
    simulateAccess: (input) => cp.call("post", "/api/v1/admin/access-simulations", { body: input }),
    simulateGroup: (input) => cp.call("post", "/api/v1/admin/group-simulations", { body: input }),
    dataFlows: (onlyIssues) =>
      cp.call("get", "/api/v1/admin/data-flows", { query: onlyIssues === undefined ? {} : { only_issues: onlyIssues } }),
    securityEvents: (filters) => cp.call("get", "/api/v1/admin/security-events", { query: filters }),
    acknowledgeSecurityEvents: (ids, note) =>
      cp.call("post", "/api/v1/admin/security-events:acknowledge", { body: { ids: [...ids], note } }),
    acknowledgeSecurityEvent: (id, note) =>
      cp.call("post", "/api/v1/admin/security-events/{event_id}:acknowledge", {
        path: { event_id: id },
        ...(note === undefined ? {} : { body: { note } }),
      }),
    anomalies: (pageToken, order) => cp.call("get", "/api/v1/admin/anomalies", { query: { ...token(pageToken), ...ordered(order) } }),
    branding: () => cp.call("get", "/api/v1/branding", {}),
    adminBranding: () => cp.call("get", "/api/v1/admin/branding", {}),
    updateBranding: (input) => cp.call("put", "/api/v1/admin/branding", { body: input }),
    uploadBrandingLogo: (file, filename) => {
      const form = new FormData();
      form.append("file", file, filename);
      return client.put("admin/branding/logo", { form });
    },
    deleteBrandingLogo: () => cp.call("delete", "/api/v1/admin/branding/logo", {}),
    resetBranding: () => cp.call("post", "/api/v1/admin/branding:reset", {}),
    tenantSettings: () => cp.call("get", "/api/v1/admin/settings", {}),
    updateTenantSettings: (input) => cp.call("put", "/api/v1/admin/settings", { body: input }),
    selectPreset: (preset) => cp.call("post", "/api/v1/admin/settings/preset", { body: { preset } }),
    users: (filters) => cp.call("get", "/api/v1/admin/users", { query: filters }),
    user: (sub) => cp.call("get", "/api/v1/admin/users/{sub}", { path: { sub } }),
    grantQualification: (sub, input) => cp.call("post", "/api/v1/admin/users/{sub}/qualifications", { path: { sub }, body: input }),
    revokeQualification: (sub, evidenceId, reason) =>
      cp.call("post", "/api/v1/admin/users/{sub}/qualifications/{evidence_id}:revoke", {
        path: { sub, evidence_id: evidenceId },
        body: { reason },
      }),

    decisions: (filters) => gateway.get("v1/admin/decisions", { query: { ...filters } }),
    simulateGateway: (input) => gateway.post("v1/admin/simulate", { body: input }),
    testModel: (alias, backend) => gateway.post("v1/admin/models/test", { body: { alias, backend } }),
    freezes: () => gateway.get("v1/admin/freezes"),
    roleMapping: () => gateway.get("v1/admin/role-mapping"),
    liftFreeze: (appId) => gateway.post(`${path`v1/admin/freezes/${appId}`}:lift`),

    importApp: (fields, payload) => client.post("apps:import", { form: importForm(payload, { name: fields.name, team: fields.team, purpose: fields.purpose }) }),
    importDraft: (appId, draftId, fields, payload) =>
      client.post(`${path`apps/${appId}/drafts/${draftId}`}:import`, { form: importForm(payload, { mode: fields.mode, message: fields.message }) }),
    applyImportFixes: (appId, draftId, importId, fixIds, message) =>
      client.post(`${path`apps/${appId}/drafts/${draftId}/imports/${importId}`}:apply-fixes`, {
        body: { fix_ids: fixIds, ...(message === undefined ? {} : { message }) },
      }),
    promptPack: (locale) => client.get("builder/prompt-pack", { query: { locale } }),
    knowledgeHints: (purpose) => gateway.post("v1/builder/knowledge-hints", { body: { purpose } }),
    worksCouncilFeed: (status, pageToken) => client.get("works-council/feed", { query: { status, ...token(pageToken) } }),
    worksCouncilItem: (itemId) => client.get(path`works-council/feed/${itemId}`),
    raiseObjection: (itemId, reason) => client.post(`${path`works-council/feed/${itemId}`}:object`, { body: { reason } }),
    withdrawObjection: (itemId, note, resolutionRef) =>
      client.post(`${path`works-council/feed/${itemId}`}:withdraw-objection`, {
        body: resolutionRef === undefined ? { note } : { note, resolution_ref: resolutionRef },
      }),
    recordAgreement: (itemId, agreementRef, note) =>
      client.post(`${path`works-council/feed/${itemId}`}:record-agreement`, { body: { agreement_ref: agreementRef, note } }),
    worksCouncilDigest: () => client.get("works-council/digest"),
    setWorksCouncilDigest: (input) => client.put("works-council/digest", { body: input }),
    adminProfile: () => client.get("admin/profile"),
    setAdminProfile: (input) => client.put("admin/profile", { body: input }),
    revokeUserAccess: (sub, reason) => client.post(`${path`admin/users/${sub}`}:revoke-access`, { body: { reason } }),
    myDeputies: () => client.get("me/deputies"),
    deputyCandidates: () => client.get("me/deputies/candidates"),
    addDeputy: (input) => client.post("me/deputies", { body: input }),
    removeDeputy: (id) => client.delete(path`me/deputies/${id}`),
    reviewerCapacity: () => client.get("admin/reviewer-capacity"),
    myData: () => client.get("me/data"),
    myDataRequests: () => client.get("me/data/requests"),
    requestMyData: (kind, note) => client.post("me/data/requests", { body: { kind, note } }),
    setAuditRelevant: (appId, value, reason) => client.post(`${path`apps/${appId}`}:set-audit-relevant`, { body: { value, reason } }),
    kioskDevices: () => client.get("admin/kiosk-devices"),
    kioskAppChoices: () => cp.call("get", "/api/v1/admin/kiosk-devices/app-choices", {}),
    createKioskDevice: (input) => client.post("admin/kiosk-devices", { body: input }),
    updateKioskDevice: (id, input) => client.request("PATCH", path`admin/kiosk-devices/${id}`, { body: input }),
    revokeKioskDevice: (id) => client.post(`${path`admin/kiosk-devices/${id}`}:revoke`),
    kioskEnrolmentCode: (id) => client.post(`${path`admin/kiosk-devices/${id}`}:enrolment-code`),
    enrolKiosk: (code) => gateway.post("v1/kiosk/enrol", { body: { code } }),
    kioskDeviceInfo: () => gateway.get("v1/kiosk/device"),
    validatePreset: (yaml) => client.post("presets:validate", { body: { yaml } }),
    policyDiff: (policyId) => client.get(path`policies/${policyId}/diff`, { query: { against: "active" } }),
    previewPresetDiff: (yaml) => client.post("presets:diff", { body: { yaml } }),
    uploadAttachment: (photo, target) =>
      gateway.request("POST", "v1/attachments", {
        raw: { data: photo, type: "image/jpeg" },
        headers: { [APP_HEADER]: target.appSlug, [VERSION_HEADER]: target.releaseId, [FRAME_HEADER]: target.frame },
      }),
    uploadFile: (file, name, target) =>
      gateway.request("POST", "v1/files", {
        raw: { data: file, type: "application/octet-stream" },
        headers: { [APP_HEADER]: target.appSlug, [VERSION_HEADER]: target.releaseId, [FRAME_HEADER]: target.frame, [FILE_NAME_HEADER]: fileNameHeader(name) },
      }),
  };
}
