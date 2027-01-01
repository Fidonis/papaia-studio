/**
 * Contract between the console and the servers it calls.
 *
 * 1. Generated types: `src/api/generated/control-plane.ts` must equal what
 *    `scripts/generate-api-types.mjs` renders from the committed OpenAPI
 *    document, so request and response shapes cannot drift (ADR-0015,
 *    ADR-0026). Endpoint functions are typed against that file, so a shape
 *    change is a compile error in `src/api/endpoints.ts`.
 * 2. Routes: every endpoint function of `src/api/endpoints.ts` is invoked once;
 *    the recorded method and path must exist in the control plane's committed
 *    OpenAPI document or among the gateway's routes (read from its FastAPI
 *    sources). `KNOWN_GAPS` must stay empty: a console call without a server
 *    route is a broken feature. Release 0.2 is built in parallel (contract
 *    §0.5): a route the console calls before the OpenAPI document or the
 *    gateway sources carry it is accepted only when the binding contract
 *    (`docs/architecture/backlog-0.2-contract.md`) declares it, and the test
 *    lists those calls so integration can see what is still pending.
 *    route is a broken feature, not a backlog item (ADR-0018).
 */
import { existsSync, readdirSync, readFileSync } from "node:fs";
import { dirname, join } from "node:path";

import { describe, expect, it } from "vitest";

import { renderCurrent } from "../scripts/generate-api-types.mjs";
import { createApi, type Api } from "../src/api/endpoints";
import { ApiClient } from "../src/api/http";
import type { ConfigCollection } from "../src/api/types";
import { fakeFetch } from "./utils";

const OPENAPI = "services/control-plane/openapi.json";

/** The repository root, found from the working directory (vitest runs in apps/console). */
function repositoryRoot(): string {
  let dir = process.cwd();
  while (!existsSync(join(dir, OPENAPI))) {
    const parent = dirname(dir);
    if (parent === dir) {
      throw new Error(`${OPENAPI} not found above ${process.cwd()}`);
    }
    dir = parent;
  }
  return dir;
}

const root = repositoryRoot();
const CONTRACT = readFileSync(join(root, "docs/architecture/backlog-0.2-contract.md"), "utf8");

/**
 * Method and path templates the 0.2 contract declares, normalised like the
 * server routes (`{}` for parameters). Full routes are read wherever the
 * contract writes them (`GET /api/v1/...`); registry rows that continue a
 * route relative to the row's first path (`POST`, `PATCH /{id}`,
 * `POST /{id}:revoke`) are expanded from that path.
 */
function readContractRoutes(text: string): Set<string> {
  const routes = new Set<string>();
  const full = /^(GET|POST|PUT|PATCH|DELETE) (\/(?:api|gw|internal)\/v1\/[^?\s]+)/u;
  const relative = /^(GET|POST|PUT|PATCH|DELETE)(?: (\/[^?\s]*))?$/u;
  for (const line of text.split("\n")) {
    let base: string | null = null;
    for (const [, token = ""] of line.matchAll(/`([^`]+)`/gu)) {
      const absolute = full.exec(token);
      if (absolute !== null) {
        base = absolute[2] ?? null;
        routes.add(`${absolute[1] ?? ""} ${normalizeTemplate(base ?? "")}`);
        continue;
      }
      const rel = relative.exec(token);
      if (rel !== null && base !== null) routes.add(`${rel[1] ?? ""} ${normalizeTemplate(`${base}${rel[2] ?? ""}`)}`);
    }
  }
  return routes;
}

const contractRoutes: ReadonlySet<string> = readContractRoutes(CONTRACT);
const openapi = JSON.parse(readFileSync(join(root, OPENAPI), "utf8")) as {
  paths: Record<string, Record<string, unknown>>;
};
// Every gateway module that registers routes: app.py plus each routes_*.py, so a
// new route module (0.2 added routes_devices.py) is compared without editing this list.
const GATEWAY_DIR = join(root, "services/gateway/src/papaia_studio_gateway");
const GATEWAY_SOURCES = readdirSync(GATEWAY_DIR)
  .filter((file) => file === "app.py" || /^routes_[a-z_]+\.py$/u.test(file))
  .sort()
  .map((file) => readFileSync(join(GATEWAY_DIR, file), "utf8"));

/** Placeholder for every path argument; the recorded path then reads like a template. */
const ARG = "ARG";

/** `/api/v1/apps/{app_id}:fork` -> `/api/v1/apps/{}:fork` (parameter names do not matter). */
function normalizeTemplate(template: string): string {
  return template.replace(/\{[^}]+\}/gu, "{}");
}

const HTTP_METHODS = new Set(["get", "post", "put", "patch", "delete"]);
const controlPlaneRoutes: ReadonlySet<string> = new Set(
  Object.entries(openapi.paths).flatMap(([template, operations]) =>
    Object.keys(operations)
      .filter((method) => HTTP_METHODS.has(method))
      .map((method) => `${method.toUpperCase()} ${normalizeTemplate(template)}`),
  ),
);
const gatewayRoutes: ReadonlySet<string> = new Set(
  GATEWAY_SOURCES.flatMap((source) =>
    [...source.matchAll(/@app\.(get|post|put|patch|delete)\("(\/gw\/[^"]+)"/gu)].map(
      (match) => `${(match[1] ?? "").toUpperCase()} ${normalizeTemplate(match[2] ?? "")}`,
    ),
  ),
);

/**
 * Console endpoints without a server route (ADR-0018). Must stay empty; an
 * entry is only acceptable on a branch that adds the route.
 */
const KNOWN_GAPS: readonly string[] = [];

type Invocation = (api: Api) => Promise<unknown>;

/** One call per endpoint with placeholder arguments. */
const INVOCATIONS: Readonly<Record<Exclude<keyof Api, `${string}Url`>, Invocation>> = {
  session: (a) => a.session(),
  platformHalt: (a) => a.platformHalt(),
  logout: (a) => a.logout(),
  deviceGrants: (a) => a.deviceGrants(),
  revokeDeviceGrant: (a) => a.revokeDeviceGrant(ARG),
  me: (a) => a.me(),
  myTasks: (a) => a.myTasks(),
  toolChanges: (a) => a.toolChanges(),
  notifications: (a) => a.notifications(true),
  markNotificationRead: (a) => a.markNotificationRead(ARG),
  launch: (a) => a.launch(ARG),
  createFrame: (a) => a.createFrame("abc", "r1"),
  reportProblem: (a) => a.reportProblem(ARG, { category: "other", message: "mmm" }),
  problemReports: (a) => a.problemReports(ARG),
  resolveProblemReport: (a) => a.resolveProblemReport(ARG, ARG),
  reportSecurityEvent: (a) => a.reportSecurityEvent({ kind: "link_blocked", method: "ui.openLink", app_slug: "abc", version: "1", host: "x.example" }),
  catalog: (a) => a.catalog({ q: "x" }),
  catalogFacets: (a) => a.catalogFacets(),
  catalogSuggestion: (a) => a.catalogSuggestion("bngo"),
  myAppLists: (a) => a.myAppLists(),
  addFavourite: (a) => a.addFavourite(ARG),
  removeFavourite: (a) => a.removeFavourite(ARG),
  clearRecentApps: (a) => a.clearRecentApps(),
  myProblemReports: (a) => a.myProblemReports(),
  similarApps: (a) => a.similarApps("purpose"),
  myApps: (a) => a.myApps(),
  allApps: (a) => a.allApps({ q: "x" }),
  app: (a) => a.app(ARG),
  createApp: (a) => a.createApp({ name: "n", slug: "abc", team: "t" }),
  forkApp: (a) => a.forkApp(ARG, { name: "n", slug: "abc", team: "t" }),
  appAction: (a) => a.appAction(ARG, "freeze"),
  owners: (a) => a.owners(ARG),
  setOwners: (a) => a.setOwners(ARG, { accountable: "p" }),
  appDeputyCandidates: (a) => a.appDeputyCandidates(ARG, "be"),
  setAppDeputy: (a) => a.setAppDeputy(ARG, "h".repeat(22)),
  appAccountableCandidates: (a) => a.appAccountableCandidates(ARG, "be"),
  setAppAccountable: (a) => a.setAppAccountable(ARG, "h".repeat(22)),
  shares: (a) => a.shares(ARG),
  shareOptions: (a) => a.shareOptions(ARG),
  audienceEstimate: (a) => a.audienceEstimate(ARG, "idp_group", "g-1", true),
  createShare: (a) => a.createShare(ARG, { audience_kind: "idp_group", principal: "g-1", role: "viewer" }),
  revokeShare: (a) => a.revokeShare(ARG, ARG),
  appCatalog: (a) => a.appCatalog(),
  installCatalogApp: (a) => a.installCatalogApp(ARG, ARG, { team: "t" }),
  catalogOrigin: (a) => a.catalogOrigin(ARG),
  updateFromCatalog: (a) => a.updateFromCatalog(ARG),
  blockRuntime: (a) => a.blockRuntime(ARG),
  upgradeBlockRuntime: (a) => a.upgradeBlockRuntime(ARG),
  outdatedBlockRuntimes: (a) => a.outdatedBlockRuntimes(),
  appCatalogSources: (a) => a.appCatalogSources(),
  refreshCatalogSource: (a) => a.refreshCatalogSource(ARG),
  importCatalogFile: (a) => a.importCatalogFile(ARG, new Blob(["PK"], { type: "application/zip" }), "catalog.zip"),
  coAuthors: (a) => a.coAuthors(ARG),
  inviteCoAuthor: (a) => a.inviteCoAuthor(ARG, ARG),
  removeCoAuthor: (a) => a.removeCoAuthor(ARG, ARG),
  commits: (a) => a.commits(ARG),
  reviewCodeDiff: (a) => a.reviewCodeDiff(ARG),
  reviewPreview: (a) => a.reviewPreview(ARG),
  commitDiff: (a) => a.commitDiff(ARG, ARG),
  restoreCommit: (a) => a.restoreCommit(ARG, ARG, "note"),
  releases: (a) => a.releases(ARG),
  release: (a) => a.release(ARG, ARG),
  promoteRelease: (a) => a.promoteRelease(ARG, ARG),
  rollbackRelease: (a) => a.rollbackRelease(ARG, ARG),
  restoreRelease: (a) => a.restoreRelease(ARG, ARG),
  appSecuritySheet: (a) => a.appSecuritySheet(ARG),
  compareReleases: (a) => a.compareReleases(ARG, ARG, ARG),
  withdrawRelease: (a) => a.withdrawRelease(ARG, ARG),
  appDataFlows: (a) => a.appDataFlows(ARG),
  appFlowLinks: (a) => a.appFlowLinks(ARG, ARG),
  flowLinks: (a) => a.flowLinks(),
  draft: (a) => a.draft(ARG),
  readFile: (a) => a.readFile(ARG, ARG, "index.html"),
  saveFile: (a) => a.saveFile(ARG, ARG, "index.html", { content: "", base_commit_id: "c" }),
  preview: (a) => a.preview(ARG, ARG),
  builderChat: (a) => a.builderChat({ app_id: "a", draft_id: "d", messages: [] }),
  applyProposal: (a) => a.applyProposal({ proposal: "sealed-token" }),
  commitDraft: (a) => a.commitDraft(ARG, ARG, { parent: "0".repeat(40), message: "m", changes: [{ op: "put", path: "app.screens.json", content_b64: "e30=" }] }),
  builderScreens: (a) => a.builderScreens({ description: "a form" }),
  openAssistantDraft: (a) => a.openAssistantDraft("sealed-offer"),
  builderStatus: (a) => a.builderStatus(),
  openHandover: (a) => a.openHandover(ARG, "data:analysis:x~1"),
  requestBuildRight: (a) => a.requestBuildRight(),
  flowProcesses: (a) => a.flowProcesses(),
  requestFlowEnabling: (a) => a.requestFlowEnabling("w"),
  flowEnableRequests: (a) => a.flowEnableRequests(),
  declineFlowEnabling: (a) => a.declineFlowEnabling(ARG, "r"),
  flowDelegation: (a) => a.flowDelegation(),
  flowAppUses: (a) => a.flowAppUses([{ id: ARG, slug: "abc", serves: true, assigns: false }]),
  flowWorkflowRequests: (a) => a.flowWorkflowRequests(),
  submitWorkflowRequest: (a) => a.submitWorkflowRequest({ title: "t", description: "", key: ARG }),
  managerRoles: (a) => a.managerRoles(),
  requestIntegration: (a) => a.requestIntegration(),
  createHandoverDraft: (a) =>
    a.createHandoverDraft(ARG, { slug: "auftragswert", name: "Auftragswert", team: "vertrieb", files: [{ path: "app.screens.json", content_base64: "e30=" }] }),
  handoverOrigin: (a) => a.handoverOrigin(ARG),
  publishPreview: (a) => a.publishPreview(ARG, ARG),
  requestPublish: (a) => a.requestPublish(ARG, { draft: "main" }),
  reviews: (a) => a.reviews("open"),
  // Two requests (review and its diff); both are checked below.
  review: (a) => a.review(ARG),
  approvalRules: (a) => a.approvalRules(),
  approvalRuleOptions: (a) => a.approvalRuleOptions(),
  reassignReview: (a) => a.reassignReview(ARG, "group is gone"),
  claimReview: (a) => a.claimReview(ARG, "team_reviewer"),
  approveReview: (a) => a.approveReview(ARG, { role: "team_reviewer" }),
  rejectReview: (a) => a.rejectReview(ARG, { role: "team_reviewer", reason: "r" }),
  requestReviewChanges: (a) => a.requestReviewChanges(ARG, { role: "team_reviewer", comment: "c" }),
  delegateReview: (a) => a.delegateReview(ARG, {} as never),
  inventory: (a) => a.inventory(),
  legacyTools: (a) => a.legacyTools(),
  registerLegacyTool: (a) => a.registerLegacyTool({} as never),
  handoverTasks: (a) => a.handoverTasks(),
  completeHandover: (a) => a.completeHandover(ARG, {} as never),
  recertifications: (a) => a.recertifications(),
  confirmRecertification: (a) => a.confirmRecertification(ARG, {} as never),
  qualification: (a) => a.qualification(),
  quizzes: (a) => a.quizzes("en"),
  quiz: (a) => a.quiz(ARG, "en"),
  submitQuiz: (a) => a.submitQuiz(ARG, { answers: {} }),
  connectors: (a) => a.connectors(),
  platformSources: (a) => a.platformSources(),
  connectPlatformSource: (a) => a.connectPlatformSource(ARG, { name: "dms" }),
  connectorTools: (a) => a.connectorTools(ARG),
  connectorDrift: (a) => a.connectorDrift(ARG),
  pinTool: (a) => a.pinTool(ARG, ARG),
  approveToolChange: (a) => a.approveToolChange(ARG, ARG),
  dataSources: (a) => a.dataSources(),
  views: (a) => a.views(),
  manifestOptions: (a) => a.manifestOptions(),
  llmModels: (a) => a.llmModels(),
  quotas: (a) => a.quotas(),
  updateQuota: (a) => a.updateQuota(ARG, 1),
  resetQuota: (a) => a.resetQuota(ARG),
  policies: (a) => a.policies(),
  policyDetail: (a) => a.policyDetail(ARG),
  presets: (a) => a.presets(),
  proposePolicy: (a) => a.proposePolicy({ content: "x" }),
  approvePolicy: (a) => a.approvePolicy(ARG),
  rejectPolicy: (a) => a.rejectPolicy(ARG, "r"),
  configDocuments: (a) => a.configDocuments(ARG as ConfigCollection),
  applyConfig: (a) => a.applyConfig(ARG as ConfigCollection, ARG, { spec: {} }, true),
  configChanges: (a) => a.configChanges(true),
  approveConfigChange: (a) => a.approveConfigChange(ARG),
  rejectConfigChange: (a) => a.rejectConfigChange(ARG, "r"),
  removeConfig: (a) => a.removeConfig(ARG as ConfigCollection, ARG),
  killSwitches: (a) => a.killSwitches(),
  killTargets: (a) => a.killTargets("app", "kpi"),
  killImpact: (a) => a.killImpact({ level: "app", target: "a1" }),
  createKillSwitch: (a) => a.createKillSwitch({ level: "app", target: "a1", reason: "r" }),
  confirmKillSwitch: (a) => a.confirmKillSwitch(ARG),
  liftKillSwitch: (a) => a.liftKillSwitch(ARG, "r"),
  worksCouncil: (a) => a.worksCouncil(),
  subjectRequests: (a) => a.subjectRequests(),
  subjectRequest: (a) => a.subjectRequest(ARG),
  subjectExport: (a) => a.subjectExport(ARG),
  searchSubject: (a) => a.searchSubject({ identifiers: ["x"], reference: "r" }),
  approveSubjectRequest: (a) => a.approveSubjectRequest({ id: ARG }),
  rejectSubjectRequest: (a) => a.rejectSubjectRequest(ARG),
  closeCorrection: (a) => a.closeCorrection(ARG, { outcome: "done" }),
  trail: (a) => a.trail({}),
  verifyTrail: (a) => a.verifyTrail(),
  metrics: (a) => a.metrics(),
  adminDashboard: (a) => a.adminDashboard(),
  adminSetup: (a) => a.adminSetup(),
  rbacOverview: (a) => a.rbacOverview(),
  simulateAccess: (a) => a.simulateAccess({ app_id: "a", sub: "s" }),
  simulateGroup: (a) => a.simulateGroup({ groups: ["g"] }),
  dataFlows: (a) => a.dataFlows(true),
  securityEvents: (a) => a.securityEvents({ severity: "high" }),
  acknowledgeSecurityEvents: (a) => a.acknowledgeSecurityEvents([ARG], "note"),
  acknowledgeSecurityEvent: (a) => a.acknowledgeSecurityEvent(ARG, "n"),
  anomalies: (a) => a.anomalies(),
  branding: (a) => a.branding(),
  adminBranding: (a) => a.adminBranding(),
  updateBranding: (a) => a.updateBranding({ name: "Muster", accent: "blue" }),
  uploadBrandingLogo: (a) => a.uploadBrandingLogo(new Blob(["<svg/>"], { type: "image/svg+xml" }), "logo.svg"),
  deleteBrandingLogo: (a) => a.deleteBrandingLogo(),
  resetBranding: (a) => a.resetBranding(),
  tenantSettings: (a) => a.tenantSettings(),
  updateTenantSettings: (a) => a.updateTenantSettings({ anomaly_response: "notify" }),
  selectPreset: (a) => a.selectPreset("p"),
  users: (a) => a.users({ q: "x" }),
  user: (a) => a.user(ARG),
  grantQualification: (a) => a.grantQualification(ARG, { level: "Q2", note: "n" }),
  revokeQualification: (a) => a.revokeQualification(ARG, ARG, "r"),
  decisions: (a) => a.decisions({ decision: "deny" }),
  simulateGateway: (a) => a.simulateGateway({ app_slug: "abc", version: "1", scope: "view:x", subject: { groups: [], roles: [] } }),
  testModel: (a) => a.testModel("chat", "main"),
  freezes: (a) => a.freezes(),
  roleMapping: (a) => a.roleMapping(),
  liftFreeze: (a) => a.liftFreeze(ARG),
  importApp: (a) => a.importApp({ name: "n", team: "t" }, { kind: "archive", archive: new Blob(["x"]), filename: "a.zip" }),
  importDraft: (a) => a.importDraft(ARG, ARG, { mode: "replace" }, { kind: "files", files: [{ path: "index.html", file: new Blob(["x"]) }] }),
  applyImportFixes: (a) => a.applyImportFixes(ARG, ARG, ARG, ["f"]),
  promptPack: (a) => a.promptPack("en"),
  knowledgeHints: (a) => a.knowledgeHints("purpose"),
  flowTask: (a) => a.flowTask(ARG),
  worksCouncilFeed: (a) => a.worksCouncilFeed("open"),
  worksCouncilItem: (a) => a.worksCouncilItem(ARG),
  raiseObjection: (a) => a.raiseObjection(ARG, "reason text"),
  withdrawObjection: (a) => a.withdrawObjection(ARG, ""),
  recordAgreement: (a) => a.recordAgreement(ARG, "BV-1", ""),
  worksCouncilDigest: (a) => a.worksCouncilDigest(),
  setWorksCouncilDigest: (a) => a.setWorksCouncilDigest({ enabled: true, cadence: "weekly", immediate: true, locale: null }),
  adminProfile: (a) => a.adminProfile(),
  setAdminProfile: (a) => a.setAdminProfile({ size_profile: "small", works_council_present: false }),
  revokeUserAccess: (a) => a.revokeUserAccess(ARG, "reason text"),
  myDeputies: (a) => a.myDeputies(),
  deputyCandidates: (a) => a.deputyCandidates(),
  addDeputy: (a) => a.addDeputy({ deputy_sub: "s", roles: ["team_reviewer"], valid_from: "2026-01-01", valid_until: "2026-01-02" }),
  removeDeputy: (a) => a.removeDeputy(ARG),
  reviewerCapacity: (a) => a.reviewerCapacity(),
  myData: (a) => a.myData(),
  myDataRequests: (a) => a.myDataRequests(),
  requestMyData: (a) => a.requestMyData("access", ""),
  setAuditRelevant: (a) => a.setAuditRelevant(ARG, true, "reason"),
  kioskDevices: (a) => a.kioskDevices(),
  createKioskDevice: (a) => a.createKioskDevice({ name: "n", location: "l", allowed_app_ids: [], idle_seconds: 60, max_session_minutes: 60, allow_export: false }),
  updateKioskDevice: (a) => a.updateKioskDevice(ARG, { name: "n" }),
  revokeKioskDevice: (a) => a.revokeKioskDevice(ARG),
  kioskEnrolmentCode: (a) => a.kioskEnrolmentCode(ARG),
  enrolKiosk: (a) => a.enrolKiosk("ABCD-EFGH"),
  kioskDeviceInfo: (a) => a.kioskDeviceInfo(),
  kioskAppChoices: (a) => a.kioskAppChoices(),
  validatePreset: (a) => a.validatePreset("name: x"),
  policyDiff: (a) => a.policyDiff(ARG),
  previewPresetDiff: (a) => a.previewPresetDiff("name: x"),
  uploadAttachment: (a) => a.uploadAttachment(new Blob(["x"], { type: "image/jpeg" }), { appSlug: "app", releaseId: "rel", frame: "frame" }),
  uploadFile: (a) => a.uploadFile(new Blob(["x"]), "Plan März.pdf", { appSlug: "app", releaseId: "rel", frame: "frame" }),
};

/** Further variants of endpoints that pick a route from an argument. */
const VARIANTS: readonly Invocation[] = (["archive", "restore", "freeze", "unfreeze", "keep", "seasonal"] as const).map(
  (action) => (a: Api) => a.appAction(ARG, action),
);

/** Endpoints that send more than one request. */
const MULTI_REQUEST: Readonly<Partial<Record<keyof Api, number>>> = { review: 2 };

const URL_BUILDERS: Readonly<Record<Extract<keyof Api, `${string}Url`>, (api: Api) => string>> = {
  inventoryExportUrl: (a) => a.inventoryExportUrl("csv"),
  vvtExportUrl: (a) => a.vvtExportUrl("csv"),
  trailExportUrl: (a) => a.trailExportUrl(10),
  releaseArchiveUrl: (a) => a.releaseArchiveUrl(ARG, ARG),
  stepUpUrl: (a) => a.stepUpUrl("/gw/v1/auth/login?step_up=1", "/admin"),
  deviceConfirmUrl: (a) => a.deviceConfirmUrl("ABCD-EFGH"),
};

/**
 * True when the server offers the call. Segments the console filled with
 * {@link ARG} must sit where the server template has a parameter, and every
 * other segment must match literally; so `GET /api/v1/apps/facets` is not
 * mistaken for `GET /api/v1/apps/{app_id}`.
 */
function served(method: string, url: string): boolean {
  const pathOnly = (url.split("?")[0] ?? url).split("/").map((segment) => {
    const decoded = decodeURIComponent(segment);
    return decoded === ARG ? "{}" : decoded.replace(new RegExp(`^${ARG}:`, "u"), "{}:");
  });
  const key = `${method} ${pathOnly.join("/")}`;
  return (key.includes(" /gw/") ? gatewayRoutes : controlPlaneRoutes).has(key);
}

/** Template key of a recorded call (`{}` where the console sent {@link ARG}). */
function routeKey(method: string, url: string): string {
  const pathOnly = (url.split("?")[0] ?? url).split("/").map((segment) => {
    const decoded = decodeURIComponent(segment);
    return decoded === ARG ? "{}" : decoded.replace(new RegExp(`^${ARG}:`, "u"), "{}:");
  });
  return `${method} ${pathOnly.join("/")}`;
}

/** True when the 0.2 contract declares the call (parallel build, contract §0.5). */
function declaredByContract(method: string, url: string): boolean {
  return contractRoutes.has(routeKey(method, url));
}

describe("generated types", () => {
  it("match the committed OpenAPI document (run `npm run api:generate` after a server change)", async () => {
    const committed = readFileSync(join(root, "apps/console/src/api/generated/control-plane.ts"), "utf8");
    expect(committed === (await renderCurrent()), "src/api/generated/control-plane.ts is stale").toBe(true);
  });
});

describe("route contract", () => {
  it("finds the server routes it compares against", () => {
    expect(controlPlaneRoutes.size).toBeGreaterThan(50);
    expect(gatewayRoutes.has("POST /gw/v1/rpc")).toBe(true);
    expect(gatewayRoutes.has("POST /gw/v1/builder/chat")).toBe(true);
    expect(gatewayRoutes.has("GET /gw/v1/admin/decisions")).toBe(true);
    expect(served("POST", "/api/v1/reviews/ARG:approve")).toBe(true);
    expect(served("GET", "/api/v1/apps/facets")).toBe(true);
    expect(served("GET", "/api/v1/apps/ARG/no-such-route")).toBe(false);
  });

  it("accepts a contract route only when the contract really declares it", () => {
    expect(declaredByContract("GET", "/api/v1/works-council/feed")).toBe(true);
    expect(declaredByContract("POST", `/api/v1/works-council/feed/${ARG}:object`)).toBe(true);
    expect(declaredByContract("POST", "/gw/v1/attachments")).toBe(true);
    expect(declaredByContract("GET", "/api/v1/no-such-route")).toBe(false);
    expect(declaredByContract("POST", `/api/v1/apps/${ARG}:no-such-action`)).toBe(false);
  });

  it("calls only routes the servers offer, apart from the recorded gaps", async () => {
    const missing: string[] = [];
    const pendingIntegration: string[] = [];
    for (const [name, invoke] of Object.entries(INVOCATIONS)) {
      const { fetch, calls } = fakeFetch({});
      const api = createApi(
        new ApiClient({ baseUrl: "/api/v1", csrfToken: () => "t", fetch, newKey: () => "k" }),
        new ApiClient({ baseUrl: "/gw", csrfToken: () => "t", fetch, newKey: () => "k" }),
      );
      await Promise.allSettled([invoke(api)]);
      expect(calls.length, name).toBe(MULTI_REQUEST[name as keyof Api] ?? 1);
      for (const call of calls.filter((c) => !served(c.method, c.url))) {
        if (declaredByContract(call.method, call.url)) pendingIntegration.push(`${name}: ${routeKey(call.method, call.url)}`);
        else missing.push(name);
      }
    }
    for (const [name, build] of Object.entries(URL_BUILDERS)) {
      const { fetch } = fakeFetch({});
      const api = createApi(
        new ApiClient({ baseUrl: "/api/v1", csrfToken: () => "t", fetch, newKey: () => "k" }),
        new ApiClient({ baseUrl: "/gw", csrfToken: () => "t", fetch, newKey: () => "k" }),
      );
      if (!served("GET", build(api))) {
        missing.push(name);
      }
    }
    expect(missing.sort()).toEqual(KNOWN_GAPS);
    expect(KNOWN_GAPS).toEqual([]);
    // Routes the 0.2 contract declares that the committed server sources do
    // not offer yet; integration regenerates the OpenAPI document and this
    // list empties itself. Printed so the gap is visible, never hidden.
    if (pendingIntegration.length > 0) {
      console.info(`console calls ${String(pendingIntegration.length)} 0.2 contract routes not yet in the server sources:\n  ${pendingIntegration.sort().join("\n  ")}`);
    }
  });

  it("covers every public control-plane route the console needs and nothing unknown", () => {
    // Routes the console deliberately does not call: machine-to-machine
    // (CLI imports, journal replay, re-identification break-glass is a
    // separate audited flow) and legacy duplicates of newer routes.
    const notForConsole = new Set([
      "GET /api/v1/apps/{}/commits/{}/files",
      "GET /api/v1/apps/{}/commits/{}/files/{}",
      "POST /api/v1/apps/{}/commits",
      "GET /api/v1/apps/{}/drafts",
      "POST /api/v1/apps/{}/drafts",
      "GET /api/v1/apps/{}/drafts/{}",
      "GET /api/v1/apps/{}/drafts/{}/bundle",
      // Read by the browser itself through the document's link (ADR-0105).
      "GET /api/v1/apps/{}/manifest.webmanifest",
      "GET /api/v1/apps/{}/drafts/{}/files/{}",
      "PATCH /api/v1/apps/{}",
      "PATCH /api/v1/legacy-tools/{}",
      "PUT /api/v1/connectors/{}",
      "PUT /api/v1/connectors/{}/tools",
      "PUT /api/v1/data-sources/{}",
      "PUT /api/v1/views/{}",
      "PUT /api/v1/llm-models/{}",
      "GET /api/v1/owners",
      "GET /api/v1/qualifications/me",
      "POST /api/v1/qualifications:import",
      "POST /api/v1/qualifications:import-csv",
      "POST /api/v1/quiz/{}:submit",
      "GET /api/v1/killswitches:preview",
      "POST /api/v1/subjects/erase",
      "POST /api/v1/subjects/journal:reapply",
      "POST /api/v1/subjects/requests/{}:approve-erasure",
      "POST /api/v1/subjects/requests/{}:approve-export",
      "POST /api/v1/trail:reidentify",
      "GET /api/v1/trail:verify",
      // Deleting an archived app with its data (erasure journal, STU-37): no
      // console action yet; owners use the API or the retention job.
      "POST /api/v1/apps/{}:erase",
      // Release 0.2: compatibility alias of the works-council feed, deprecated
      // for one release (contract §4 M8); the console uses the feed.
      "GET /api/v1/compliance/works-council",
      // The tenant logo: the browser loads it through `<img src>` from the
      // `logo_url` of `GET /branding`, never through fetch (ADR-0059).
      "GET /api/v1/branding/logo",
      "GET /api/v1/admin/branding/pending-logo",
      // The task routes of "Meine Aufgaben" (task source, ADR-0066): the
      // gateway's collector and the other modules read them; the console
      // reads the merged list and count at `GET /gw/v1/me/tasks` (PLT-81).
      "GET /api/v1/me/tasks",
      "GET /api/v1/me/tasks/summary",
    ]);
    const called = new Set<string>();
    const record = (method: string, url: string): void => {
      const pathOnly = (url.split("?")[0] ?? url).split("/").map((segment) => {
        const decoded = decodeURIComponent(segment);
        return decoded === ARG ? "{}" : decoded.replace(new RegExp(`^${ARG}:`, "u"), "{}:");
      });
      called.add(`${method} ${pathOnly.join("/")}`);
    };
    return (async () => {
      for (const invoke of [...Object.values(INVOCATIONS), ...VARIANTS]) {
        const { fetch, calls } = fakeFetch({});
        const api = createApi(
          new ApiClient({ baseUrl: "/api/v1", csrfToken: () => "t", fetch, newKey: () => "k" }),
          new ApiClient({ baseUrl: "/gw", csrfToken: () => "t", fetch, newKey: () => "k" }),
        );
        await Promise.allSettled([invoke(api)]);
        for (const call of calls) record(call.method, call.url);
        for (const build of Object.values(URL_BUILDERS)) record("GET", build(api));
      }
      const uncovered = [...controlPlaneRoutes]
        .filter((route) => route.includes(" /api/v1/"))
        .filter((route) => !called.has(route) && !notForConsole.has(route))
        .sort();
      expect(uncovered).toEqual([]);
    })();
  });
});
