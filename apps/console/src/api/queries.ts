/**
 * Query and mutation hooks over the endpoint set.
 *
 * Why one table instead of ad-hoc `useQuery` calls per screen:
 *
 * - **One key per read.** The key of a read is `[name, ...args]`, where `name`
 *   is the endpoint function. Two screens that show the same list share one
 *   cache entry and one request, and an invalidation cannot miss a screen
 *   because it spelled the key differently.
 * - **Caching is a policy, not a habit.** Each read declares how long its data
 *   may be shown without asking the server again. Governance state that a
 *   decision depends on (kill switches, reviews, security events) is short;
 *   catalogue data is longer.
 * - **Writes invalidate by domain.** Each mutation names the reads it can make
 *   stale, so an approved review refreshes the queue and the dashboard
 *   without the screen knowing about either.
 * - **Data never outlives the session.** {@link clearSessionData} drops every
 *   cached answer on sign-out or expiry, so the next person on a shared
 *   device cannot see the previous person's data from memory.
 */
import {
  type QueryClient,
  type QueryKey,
  useMutation,
  type UseMutationOptions,
  type UseMutationResult,
  useQuery,
  useQueryClient,
  type UseQueryOptions,
  type UseQueryResult,
} from "@tanstack/react-query";

import { useApi } from "./context";
import type { Api } from "./endpoints";
import { ApiError } from "./http";

type Fn = (...args: never[]) => Promise<unknown>;
type ApiFunctions = { [K in keyof Api as Api[K] extends Fn ? K : never]: Api[K] };

/** Names of endpoint functions that only read. */
export type ReadName = keyof typeof READ_POLICY;
/** Names of endpoint functions that change state. */
export type WriteName = keyof typeof INVALIDATES;

type ArgsOf<N extends keyof ApiFunctions> = Parameters<ApiFunctions[N]>;
type DataOf<N extends keyof ApiFunctions> = Awaited<ReturnType<ApiFunctions[N]>>;

const SECOND = 1000;
const MINUTE = 60 * SECOND;

/**
 * Every read the console performs and how long its answer counts as fresh.
 * `0` means "always revalidate when a screen mounts" (state that a decision
 * or a security judgement depends on).
 */
const READ_POLICY = {
  session: 5 * MINUTE,
  // The halt notice must appear within the platform's 60 s (PLT-61-A1).
  platformHalt: 0,
  me: 5 * MINUTE,
  deviceGrants: 0,
  notifications: 30 * SECOND,
  launch: 0,
  problemReports: 30 * SECOND,
  catalog: MINUTE,
  catalogFacets: 5 * MINUTE,
  catalogSuggestion: MINUTE,
  // Changes with every app launch; refetched whenever the catalog mounts.
  myAppLists: 0,
  myProblemReports: 0,
  similarApps: MINUTE,
  builderStatus: 5 * MINUTE,
  // Another process or a target enabled meanwhile shows when the builder is opened again.
  flowProcesses: 30 * SECOND,
  flowEnableRequests: 0,
  // Flow's answer for the person: which workflows use an app, what became of a request.
  flowAppUses: 30 * SECOND,
  flowWorkflowRequests: 0,
  // Fixed once the draft exists (S-15); a handover is never edited.
  handoverOrigin: 5 * MINUTE,
  myApps: 30 * SECOND,
  allApps: 30 * SECOND,
  app: 30 * SECOND,
  owners: MINUTE,
  appDeputyCandidates: 0,
  appAccountableCandidates: 0,
  // Who may open an app: always asked anew, a revocation must show at once.
  shares: 0,
  appCatalog: 60 * SECOND,
  appCatalogSources: 0,
  catalogOrigin: 0,
  blockRuntime: 0,
  outdatedBlockRuntimes: MINUTE,
  shareOptions: MINUTE,
  audienceEstimate: MINUTE,
  commits: 30 * SECOND,
  commitDiff: 10 * MINUTE,
  reviewCodeDiff: MINUTE,
  reviewPreview: MINUTE,
  releases: 30 * SECOND,
  release: MINUTE,
  appSecuritySheet: MINUTE,
  // Two immutable releases always compare the same.
  compareReleases: 10 * MINUTE,
  appDataFlows: 30 * SECOND,
  appFlowLinks: 30 * SECOND,
  flowLinks: 30 * SECOND,
  draft: 0,
  readFile: 0,
  publishPreview: 0,
  manifestOptions: MINUTE,
  reviews: 0,
  review: 0,
  inventory: MINUTE,
  legacyTools: MINUTE,
  handoverTasks: MINUTE,
  recertifications: MINUTE,
  qualification: MINUTE,
  quizzes: 10 * MINUTE,
  quiz: 10 * MINUTE,
  connectors: MINUTE,
  // The control plane reads the catalog every 30 s (S-03).
  platformSources: 30 * SECOND,
  connectorTools: 30 * SECOND,
  connectorDrift: 30 * SECOND,
  dataSources: MINUTE,
  views: MINUTE,
  llmModels: MINUTE,
  quotas: 30 * SECOND,
  policies: 30 * SECOND,
  policyDetail: MINUTE,
  presets: 5 * MINUTE,
  configDocuments: 30 * SECOND,
  configChanges: 0,
  killSwitches: 0,
  killTargets: 0,
  worksCouncil: MINUTE,
  subjectRequests: 0,
  subjectRequest: 0,
  subjectExport: 0,
  trail: 30 * SECOND,
  verifyTrail: 0,
  metrics: 5 * MINUTE,
  adminDashboard: 30 * SECOND,
  adminSetup: 0,
  rbacOverview: MINUTE,
  dataFlows: 30 * SECOND,
  securityEvents: 0,
  anomalies: 0,
  tenantSettings: MINUTE,
  branding: MINUTE,
  adminBranding: MINUTE,
  users: MINUTE,
  user: 30 * SECOND,
  decisions: 0,
  freezes: 0,
  roleMapping: MINUTE,
  // Release 0.2
  promptPack: 10 * MINUTE,
  worksCouncilFeed: 0,
  worksCouncilItem: 0,
  worksCouncilDigest: 0,
  adminProfile: 0,
  myDeputies: 30 * SECOND,
  deputyCandidates: MINUTE,
  reviewerCapacity: MINUTE,
  approvalRules: MINUTE,
  approvalRuleOptions: MINUTE,
  myData: 0,
  myDataRequests: 0,
  kioskDevices: 0,
  kioskAppChoices: 30 * SECOND,
  kioskDeviceInfo: MINUTE,
  policyDiff: 0,
  // "Meine Aufgaben" of every module (ADR-0066, PLT-81): revalidated on every
  // visit and by the badge; a task done elsewhere leaves within 60 s.
  myTasks: 0,
  // Configuration of the platform: changes only with a redeploy.
  managerRoles: 5 * MINUTE,
  toolChanges: 0,
  // A task can be decided elsewhere at any time: always ask Flow again.
  flowTask: 0,
} as const satisfies Partial<Record<keyof ApiFunctions, number>>;

/**
 * Reads a write can make stale. Prefix match on the key's first element, so
 * `"reviews"` refreshes every page and filter of the review queue.
 */
const INVALIDATES = {
  logout: [],
  revokeDeviceGrant: ["deviceGrants"],
  markNotificationRead: ["notifications"],
  addFavourite: ["myAppLists", "myData"],
  removeFavourite: ["myAppLists", "myData"],
  clearRecentApps: ["myAppLists", "myData"],
  createFrame: [],
  reportProblem: ["problemReports", "adminDashboard", "myProblemReports"],
  resolveProblemReport: ["problemReports", "adminDashboard"],
  reportSecurityEvent: [],
  createApp: ["myApps", "catalog", "inventory"],
  forkApp: ["myApps", "catalog", "inventory"],
  appAction: ["app", "myApps", "allApps", "catalog", "inventory", "adminDashboard"],
  setOwners: ["owners", "app", "inventory"],
  setAppDeputy: ["owners", "appDeputyCandidates", "publishPreview", "app"],
  setAppAccountable: ["owners", "appDeputyCandidates", "appAccountableCandidates", "publishPreview", "app", "myApps"],
  createShare: ["shares", "app"],
  revokeShare: ["shares", "app"],
  installCatalogApp: ["appCatalog", "myApps", "catalogOrigin"],
  updateFromCatalog: ["appCatalog", "catalogOrigin", "draft", "commits", "blockRuntime"],
  upgradeBlockRuntime: ["blockRuntime", "outdatedBlockRuntimes", "catalogOrigin", "draft", "commits", "publishPreview"],
  refreshCatalogSource: ["appCatalogSources"],
  importCatalogFile: ["appCatalogSources", "appCatalog"],
  restoreCommit: ["commits", "draft", "readFile"],
  promoteRelease: ["releases", "release", "app", "myApps", "catalog", "launch"],
  rollbackRelease: ["releases", "release", "app", "myApps", "catalog", "launch"],
  withdrawRelease: ["releases", "release", "app", "myApps", "publishPreview", "reviews"],
  restoreRelease: ["releases", "release", "app", "myApps", "catalog", "launch", "reviews"],
  saveFile: ["draft", "readFile", "commits", "publishPreview"],
  preview: [],
  builderChat: [],
  applyProposal: ["draft", "readFile", "commits", "publishPreview"],
  commitDraft: ["draft", "readFile", "commits", "publishPreview"],
  builderScreens: [],
  openAssistantDraft: [],
  openHandover: [],
  createHandoverDraft: ["myApps", "catalog", "inventory"],
  requestPublish: ["releases", "reviews", "myApps", "adminDashboard"],
  claimReview: ["reviews", "review", "myTasks"],
  reassignReview: ["reviews", "review", "myTasks"],
  approveReview: ["reviews", "review", "releases", "myApps", "catalog", "adminDashboard", "myTasks"],
  rejectReview: ["reviews", "review", "releases", "myApps", "adminDashboard", "myTasks"],
  requestReviewChanges: ["reviews", "review", "releases", "myApps", "adminDashboard", "myTasks"],
  delegateReview: ["reviews", "review", "myTasks"],
  registerLegacyTool: ["inventory", "legacyTools"],
  completeHandover: ["handoverTasks", "inventory"],
  confirmRecertification: ["recertifications", "inventory", "allApps"],
  submitQuiz: ["qualification", "me"],
  pinTool: ["connectorTools", "connectorDrift", "adminDashboard", "toolChanges", "myTasks"],
  approveToolChange: ["connectorTools", "connectorDrift", "adminDashboard", "myTasks", "toolChanges"],
  connectPlatformSource: ["platformSources", "connectors", "configChanges"],
  updateQuota: ["quotas"],
  proposePolicy: ["policies", "adminDashboard"],
  approvePolicy: ["policies", "policyDetail", "presets", "tenantSettings", "adminDashboard", "myTasks"],
  rejectPolicy: ["policies", "policyDetail", "adminDashboard", "myTasks"],
  requestFlowEnabling: ["flowProcesses", "flowEnableRequests", "myTasks"],
  declineFlowEnabling: ["flowProcesses", "flowEnableRequests", "myTasks"],
  submitWorkflowRequest: ["flowWorkflowRequests"],
  applyConfig: ["configDocuments", "configChanges", "connectors", "dataSources", "views", "llmModels", "manifestOptions", "tenantSettings", "rbacOverview", "approvalRules"],
  approveConfigChange: ["approvalRules", "flowProcesses", "flowEnableRequests", "configChanges", "configDocuments", "connectors", "dataSources", "views", "llmModels", "manifestOptions", "tenantSettings", "rbacOverview", "adminDashboard", "branding", "adminBranding", "myTasks"],
  rejectConfigChange: ["approvalRules", "configChanges", "adminDashboard", "adminBranding", "myTasks"],
  removeConfig: ["configDocuments", "configChanges", "myTasks"],
  createKillSwitch: ["killSwitches", "adminDashboard", "catalog", "launch", "inventory", "allApps", "app"],
  // A preview reads nothing back; it is a POST because the target is a body.
  killImpact: [],
  confirmKillSwitch: ["killSwitches", "adminDashboard", "myTasks"],
  liftKillSwitch: ["killSwitches", "adminDashboard", "catalog", "launch", "inventory", "allApps", "app", "myTasks"],
  searchSubject: ["subjectRequests"],
  approveSubjectRequest: ["subjectRequests", "subjectRequest", "myTasks"],
  closeCorrection: ["subjectRequests", "subjectRequest", "myTasks"],
  rejectSubjectRequest: ["subjectRequests", "subjectRequest", "myTasks"],
  simulateAccess: ["trail"],
  // Reads only and is not trailed.
  simulateGroup: [],
  acknowledgeSecurityEvent: ["securityEvents", "anomalies", "adminDashboard"],
  acknowledgeSecurityEvents: ["securityEvents", "anomalies", "adminDashboard"],
  updateTenantSettings: ["tenantSettings", "configChanges"],
  updateBranding: ["adminBranding", "configChanges"],
  uploadBrandingLogo: ["adminBranding", "configChanges"],
  deleteBrandingLogo: ["adminBranding", "configChanges"],
  resetBranding: ["adminBranding", "configChanges"],
  selectPreset: ["policies", "tenantSettings", "adminDashboard"],
  grantQualification: ["user", "users", "rbacOverview"],
  revokeQualification: ["user", "users", "rbacOverview"],
  simulateGateway: [],
  testModel: [],
  liftFreeze: ["freezes", "securityEvents", "adminDashboard"],
  // Release 0.2
  importApp: ["myApps", "catalog", "inventory"],
  importDraft: ["draft", "readFile", "commits", "publishPreview"],
  applyImportFixes: ["draft", "readFile", "commits", "publishPreview"],
  // Hints read nothing back; a POST because the purpose is a body.
  knowledgeHints: [],
  raiseObjection: ["worksCouncilFeed", "worksCouncilItem", "releases", "myApps"],
  withdrawObjection: ["worksCouncilFeed", "worksCouncilItem", "releases", "myApps"],
  recordAgreement: ["worksCouncilFeed", "worksCouncilItem", "releases", "myApps"],
  setWorksCouncilDigest: ["worksCouncilDigest"],
  setAdminProfile: ["adminProfile", "policies", "presets", "tenantSettings", "me", "adminDashboard"],
  revokeUserAccess: ["user", "users"],
  addDeputy: ["myDeputies", "reviewerCapacity"],
  removeDeputy: ["myDeputies", "reviewerCapacity"],
  requestMyData: ["myData", "myDataRequests"],
  setAuditRelevant: ["app", "myApps", "inventory", "allApps"],
  createKioskDevice: ["kioskDevices"],
  updateKioskDevice: ["kioskDevices"],
  revokeKioskDevice: ["kioskDevices"],
  kioskEnrolmentCode: ["kioskDevices"],
  enrolKiosk: [],
  validatePreset: [],
  previewPresetDiff: [],
  uploadAttachment: [],
  uploadFile: [],
  requestIntegration: [],
} as const satisfies Partial<Record<keyof ApiFunctions, readonly ReadName[]>>;

/** Query key of a read: the endpoint name followed by its arguments. */
export function queryKey<N extends ReadName>(name: N, ...args: ArgsOf<N>): QueryKey {
  // `undefined` arguments are dropped so `myApps()` and `myApps(undefined)` share a key.
  const trimmed = [...(args as readonly unknown[])];
  while (trimmed.length > 0 && trimmed[trimmed.length - 1] === undefined) {
    trimmed.pop();
  }
  return [name, ...trimmed];
}

/** How long the answer of `name` stays fresh, in milliseconds. */
export function staleTimeOf(name: ReadName): number {
  return READ_POLICY[name];
}

/** Reads that `name` makes stale. */
export function invalidatedBy(name: WriteName): readonly ReadName[] {
  return INVALIDATES[name];
}

export type ReadOptions<N extends ReadName> = Omit<
  UseQueryOptions<DataOf<N>, ApiError>,
  "queryKey" | "queryFn"
>;

/**
 * Runs the read `name` with `args` through the shared cache.
 *
 * @example const reviews = useRead("reviews", ["open"]);
 */
export function useRead<N extends ReadName>(name: N, args: ArgsOf<N>, options: ReadOptions<N> = {}): UseQueryResult<DataOf<N>, ApiError> {
  const api = useApi();
  return useQuery<DataOf<N>, ApiError>({
    staleTime: READ_POLICY[name],
    ...options,
    queryKey: queryKey(name, ...args),
    queryFn: () => (api[name] as (...a: ArgsOf<N>) => Promise<DataOf<N>>)(...args),
  });
}

export type WriteOptions<N extends WriteName> = Omit<
  UseMutationOptions<DataOf<N>, ApiError, ArgsOf<N>>,
  "mutationFn"
>;

/**
 * A write. Call `mutate(args)` with the endpoint's arguments as a tuple; on
 * success the reads listed in {@link INVALIDATES} are refetched.
 *
 * @example const approve = useWrite("approveReview"); approve.mutate([id, { role, comment }]);
 */
export function useWrite<N extends WriteName>(name: N, options: WriteOptions<N> = {}): UseMutationResult<DataOf<N>, ApiError, ArgsOf<N>> {
  const api = useApi();
  const client = useQueryClient();
  const { onSuccess, ...rest } = options;
  return useMutation<DataOf<N>, ApiError, ArgsOf<N>>({
    ...rest,
    mutationFn: (args) => (api[name] as (...a: ArgsOf<N>) => Promise<DataOf<N>>)(...args),
    onSuccess: async (...params) => {
      await invalidate(client, name);
      await onSuccess?.(...params);
    },
  });
}

/** Marks every read that `name` affects as stale and refetches the visible ones. */
export async function invalidate(client: QueryClient, name: WriteName): Promise<void> {
  await Promise.all(INVALIDATES[name].map((read) => client.invalidateQueries({ queryKey: [read] })));
}

/**
 * Drops every cached answer. Called when the session ends (sign-out, expiry):
 * cached data belongs to one person and must not be shown to the next one.
 */
export function clearSessionData(client: QueryClient): void {
  client.cancelQueries().catch(() => undefined);
  client.clear();
}

/** Retry policy: never retry a refusal (4xx), retry transport and server faults twice. */
export function shouldRetry(failureCount: number, error: unknown): boolean {
  if (error instanceof ApiError && error.status >= 400 && error.status < 500) {
    return false;
  }
  return failureCount < 2;
}
