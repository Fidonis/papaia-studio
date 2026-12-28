/**
 * API fixtures for page tests. Shapes are the generated control-plane types
 * (src/api/generated/control-plane.ts), so a server change that a screen
 * depends on fails type-checking here first.
 */
import type {
  AppSummary,
  CatalogApp,
  Commit,
  Connector,
  ConnectorTool,
  Draft,
  InventoryItem,
  KillImpact,
  KillSwitch,
  Metrics,
  PolicyChange,
  QualificationSelf,
  Quiz,
  ReviewSummary,
  SubjectRequest,
  TrailEvent,
  WorksCouncilItem,
} from "../src/api/types";

export const APP: AppSummary = {
  id: "app-1",
  slug: "purchase-requests",
  name: "Purchase requests",
  description: "Collect and approve purchase requests",
  team: "Purchasing",
  state: "released",
  tier: "T",
  data_class: "internal",
  reach: "team",
  criticality: "medium",
  current_release_id: "r1",
  emergency_contact: null,
  forked_from_app_id: null,
  last_used_at: "2026-11-10T00:00:00Z",
  next_recert_due_at: null,
  seasonal: false,
  created_at: "2026-11-01T10:00:00Z",
};

export const CATALOG_APP: CatalogApp = {
  id: "app-1",
  slug: "purchase-requests",
  name: "Purchase requests",
  description: "Collect and approve purchase requests",
  purpose: "Internal purchase approvals",
  team: "Purchasing",
  department: "Finance",
  owner: { display_name: "Max Muster" },
  status: "reviewed",
  state: "released",
  tier: "T",
  data_class: "internal",
  reach: "team",
  criticality: "medium",
  release_number: 3,
  updated_at: "2026-11-01T10:00:00Z",
  features: [],
};

export const page = <T,>(items: readonly T[]): { items: readonly T[]; next_page_token: null } => ({ items, next_page_token: null });

export const COMMITS: Commit[] = [
  { sha: "c2", created_at: "2026-11-02T10:00:00Z", message: "Fix label", via: "ui", draft: "main", parent_sha: "c1" },
  { sha: "c1", created_at: "2026-11-01T10:00:00Z", message: "", via: "cli", draft: "main", parent_sha: null },
];

export const DRAFT: Draft = {
  id: "d-1",
  app_id: "app-1",
  app_name: "Purchase requests",
  app_slug: "purchase-requests",
  commit_id: "c2",
  head_commit_id: "c2",
  console_url: null,
  updated_at: "2026-11-02T10:00:00Z",
  files: [
    { path: "papaia-studio.yaml", size: 300, sha256: "a".repeat(64) },
    { path: "index.html", size: 120, sha256: "b".repeat(64) },
  ],
};

export const REVIEWS: ReviewSummary[] = [
  {
    id: "rv-1",
    app_id: "app-1",
    app_name: "Purchase requests",
    app_slug: "purchase-requests",
    release_id: "r2",
    tier: "H",
    kind: "pre",
    status: "open",
    required_roles: ["team_reviewer", "data_owner"],
    entries: [],
    decisions: [],
    claimed_by: null,
    claimed_by_me: false,
    created_at: "2026-11-10T09:00:00Z",
    due_at: "2026-11-12T09:00:00Z",
    closed_at: null,
  },
];

const INVENTORY_BASE = {
  slug: null,
  deputy: null,
  reach: null,
  criticality: null,
  location: null,
  target_date: null,
  forked_from: null,
  next_recertification: null,
} as const;

export const INVENTORY: InventoryItem[] = [
  { ...INVENTORY_BASE, id: "app-1", kind: "app", name: "Purchase requests", slug: "purchase-requests", accountable: "Max Muster", team: "Purchasing", tier: "T", data_class: "internal", state: "released", legacy_kind: null, next_recertification: "2027-05-01" },
  { ...INVENTORY_BASE, id: "l-1", kind: "legacy_tool", name: "Travel costs.xlsm", accountable: null, team: "HR", tier: null, data_class: "employee", state: "registered", legacy_kind: "spreadsheet", location: "\\\\share\\hr" },
];

export const QUALIFICATION: QualificationSelf = {
  level: 1,
  level_name: "Q1",
  maintenance_level: "Q1",
  state: "expiring",
  achieved_at: "2025-01-01T00:00:00Z",
  // Expiring means inside the reminder window: 20 days after the test run, so
  // the page keeps showing the days left whatever the date of the run.
  valid_until: new Date(Date.now() + 20 * 86_400_000).toISOString(),
  grace_until: null,
  reminder_days: 30,
  source: "quiz",
  modules: [
    { id: "m-q2", title: "Team builder basics", level: 2, duration_minutes: 30, completed_at: null, has_quiz: true, version: "1" },
    { id: "m-q3", title: "Working with personal data", level: 3, duration_minutes: 60, completed_at: null, has_quiz: true, version: "1" },
  ],
};

export const QUIZ: Quiz = {
  id: "m-q2",
  title: "Team builder basics",
  level: "Q2",
  version: "1",
  questions: [
    { id: "q1", text: "Where may an app store data?", multiple: false, options: [{ id: "a", text: "In its own table via the platform" }, { id: "b", text: "In the browser" }] },
    { id: "q2", text: "Which are personal data?", multiple: true, options: [{ id: "a", text: "Name" }, { id: "b", text: "Room number" }] },
  ],
};

const CONNECTOR_BASE = {
  audience: "papaia-studio",
  config: {},
  created_at: "2026-10-01T00:00:00Z",
  enabled: true,
  location: "local",
  processor_agreement: false,
  transport: "streamable_http",
} as const;

export const CONNECTORS: Connector[] = [
  { ...CONNECTOR_BASE, id: "c-erp", name: "erp", url: "https://erp.internal.test/mcp", auth_mode: "gateway_sts" },
  { ...CONNECTOR_BASE, id: "c-old", name: "old", url: "https://share.internal.test/mcp", auth_mode: "legacy_passthrough" },
];

export const TOOLS: ConnectorTool[] = [
  {
    name: "get_order",
    data_class: "internal",
    access: "read",
    schema_hash: "aaaaaaaaaaaaaaaa",
    observed_schema_hash: "bbbbbbbbbbbbbbbb",
    observed_at: "2026-11-01T00:00:00Z",
    pinned_at: "2026-10-01T00:00:00Z",
    drift: true,
    missing: false,
    required_groups: [],
  },
];

export const POLICIES: PolicyChange[] = [
  { id: "p-1", kind: "preset", name: "strict", status: "proposed", version: 5, content_hash: "c".repeat(64), created_at: "2026-11-13T10:00:00Z", decided_at: null, is_own: true },
  { id: "p-2", kind: "preset", name: "codetermined", status: "proposed", version: 6, content_hash: "e".repeat(64), created_at: "2026-11-13T11:00:00Z", decided_at: null, is_own: false },
  { id: "p-0", kind: "preset", name: "midsize", status: "approved", version: 4, content_hash: "d".repeat(64), created_at: "2026-10-01T10:00:00Z", decided_at: "2026-10-02T10:00:00Z", is_own: false },
];

export const PRESETS = { active: {}, active_name: "midsize", active_version: 4, builtin: ["midsize", "strict", "codetermined"] };

export const KILLS: KillSwitch[] = [
  { id: "k-1", level: "app", target: "app-9", reason: "Data leak suspected", active: true, created_at: "2026-11-14T08:00:00Z", confirmed_at: null, escalated_at: null, lifted_at: null, is_own: true, target_name: "Expense tracker", target_app_id: "app-9", target_release_number: null },
];

export const IMPACT: KillImpact = {
  apps: [
    { id: "app-1", slug: "purchase-requests", name: "Purchase requests", criticality: "high", tier: "T", active_users: null, emergency_contact: "+49 0000 000" },
    { id: "app-2", slug: "travel", name: "Travel", criticality: "low", tier: "G", active_users: 12, emergency_contact: null },
  ],
  total_apps: 2,
  high_criticality: 1,
  users: null,
};

export const WORKS_COUNCIL: WorksCouncilItem[] = [
  {
    id: "w-1",
    app: { id: "app-3", name: "Shift planner" },
    category: "case_by_case",
    state: "pending",
    objection_deadline: "2026-11-30T00:00:00Z",
    data_classes: ["employee"],
    purpose: "Plan shifts",
    reach: "department",
    release_number: 2,
    active_users: null,
    created_at: "2026-11-10T00:00:00Z",
  },
];

export const SUBJECT_REQUESTS: SubjectRequest[] = [
  {
    id: "s-1",
    kind: "erasure",
    state: "awaiting_second_person",
    status: "awaiting_second_person",
    reference: "DSR-2026-17",
    created_at: "2026-11-13T10:00:00Z",
    due_at: "2026-12-13T10:00:00Z",
    completed_at: null,
    is_own: true,
    matches: [{ app: "Purchase requests", app_id: "app-1", table: "requests", rows: 3, data_class: "personal" }],
  },
  {
    id: "s-2",
    kind: "access",
    state: "awaiting_second_person",
    status: "awaiting_second_person",
    reference: "DSR-2026-18",
    created_at: "2026-11-13T11:00:00Z",
    due_at: "2026-12-13T11:00:00Z",
    completed_at: null,
    is_own: false,
    matches: [],
  },
];

export const TRAIL: TrailEvent[] = [
  { seq: 2, occurred_at: "2026-11-14T09:00:00Z", event_type: "app.published", actor: "p:3f2a", body: { app_id: "app-1" }, hash: "b".repeat(64), prev_hash: "a".repeat(64) },
];

export const METRICS: Metrics = {
  generated_at: "2026-11-01T00:00:00Z",
  k_min: 5,
  apps: { by_tier: { G: 10, T: 4, H: 2, K: 1 }, by_state: { released: 15 }, total: 17 },
  reviews: { open: 3, overdue: 1, closed_last_year: 40, closed_within_sla_percent: "92.5" },
  usage_last_30_days: [
    { app: "Purchase requests", calls: 900, max_daily_users: 40 },
    { app: "Tiny tool", calls: null, max_daily_users: null },
  ],
  legacy_tools: { by_status: { active: 7 }, total: 7 },
  qualification: { principals_by_level: { Q1: 20 } },
  recertification: { due_last_year: 4, on_time_percent: "100.0" },
};
