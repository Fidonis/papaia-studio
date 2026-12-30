/**
 * Pure helpers of the administration area: exports (formula injection),
 * class ranking, YAML, event grouping, flow risk, kill targets, settings
 * diffs and the legacy `/admin?tab=` forwarding.
 */
import { describe, expect, it } from "vitest";

import type { AppFlows, Dashboard, RbacOverview } from "../../src/api/types";
import { declaredScopes, groupReach } from "../../src/features/admin/access/AccessSimulatorPage";
import { adminTarget } from "../../src/features/admin/AdminPage";
import { appUsesSource, edgeClass, flowEdges, flowMatrix, riskCounts, riskOf, sourceKey, sourceMatrix } from "../../src/features/admin/dataflows/flows";
import { checkablePropagation, confirmationOverdue, confirmDue, killTarget, liftStep } from "../../src/features/admin/killswitch/KillSwitchesPage";
import { attentionItems } from "../../src/features/admin/overview/OverviewPage";
import { asManifest, EXPORT_COLLECTIONS, KIND_OF } from "../../src/features/admin/policies/PoliciesPage";
import { categoryOf, detailNumber, isUrgent, severityOf } from "../../src/features/admin/security/events";
import { changedFields, invalidHosts } from "../../src/features/admin/settings/SettingsPage";
import { dailyBuckets } from "../../src/features/admin/shared/charts";
import { classRank, isRiskyFlow, isSensitive, maxClass } from "../../src/features/admin/shared/classes";
import { csvCell, safeFileName, toCsv } from "../../src/features/admin/shared/download";
import { toYaml, toYamlStream } from "../../src/features/admin/shared/yaml";
import { createTranslator } from "../../src/i18n";
import { parseList } from "../../src/features/admin/shared/people";

describe("CSV export", () => {
  it("neutralises spreadsheet formulas and quotes separators", () => {
    expect(csvCell("=HYPERLINK(\"x\")")).toBe("\"'=HYPERLINK(\"\"x\"\")\"");
    expect(csvCell("+1")).toBe("'+1");
    expect(csvCell("-2")).toBe("'-2");
    expect(csvCell("@sum")).toBe("'@sum");
    expect(csvCell(-2)).toBe("-2");
    expect(csvCell("a;b")).toBe("\"a;b\"");
    expect(csvCell(null)).toBe("");
  });

  it("writes a header and CRLF line ends", () => {
    expect(toCsv([{ a: 1 }], [{ header: "a", value: (r) => r.a }])).toBe("a\r\n1\r\n");
  });

  it("keeps file names free of path separators", () => {
    expect(safeFileName("../etc/passwd")).not.toContain("/");
  });
});

describe("data classes", () => {
  it("ranks classes and treats unknown ones as the highest", () => {
    expect(classRank("public")).toBeLessThan(classRank("personal"));
    expect(classRank("something-new")).toBeGreaterThan(classRank("special"));
    expect(maxClass(["internal", null, "personal"])).toBe("personal");
    expect(maxClass([])).toBeNull();
  });

  it("calls personal data and above sensitive, and flags it towards external sinks", () => {
    expect(isSensitive("internal")).toBe(false);
    expect(isSensitive("personal")).toBe(true);
    expect(isRiskyFlow("llm", "personal")).toBe(true);
    expect(isRiskyFlow("store", "special")).toBe(false);
    expect(isRiskyFlow("egress", "internal")).toBe(false);
  });
});

describe("YAML", () => {
  it("quotes strings so values cannot change type or structure", () => {
    const text = toYaml({ name: "yes", list: ["a: b", 1, true], nested: { empty: [] } });
    expect(text).toContain('name: "yes"');
    expect(text).toContain('- "a: b"');
    expect(text).toContain("- 1");
    expect(text).toContain("empty: []");
  });

  it("separates documents", () => {
    expect(toYamlStream([{ a: 1 }, { b: 2 }]).match(/^---$/gmu)).toHaveLength(2);
  });

  it("exports configuration documents in the papaia-studio/v1 format", () => {
    const doc = { collection: "role-mappings", content_hash: "h", name: "admins", spec: { idp_groups: ["it"], roles: ["platform_admin"] }, updated_at: null, version: 3 };
    expect(asManifest("role-mappings", doc)).toEqual({
      apiVersion: "papaia-studio/v1",
      kind: "RoleMapping",
      metadata: { name: "admins", version: 3, contentHash: "h" },
      spec: doc.spec,
    });
    expect(EXPORT_COLLECTIONS.every((c) => KIND_OF[c] !== "")).toBe(true);
  });
});

describe("security events", () => {
  it("groups kinds into categories and keeps unknown ones visible", () => {
    expect(categoryOf("link_blocked")).toBe("exfiltration");
    expect(categoryOf("ifc_something_new")).toBe("flow");
    expect(categoryOf("anomaly.rows")).toBe("anomaly");
    expect(categoryOf("csrf_failure")).toBe("auth");
    expect(categoryOf("file_infected")).toBe("malware");
    expect(createTranslator("de").label("adminArea.security.kinds", "file_infected")).toBe("Schädliche Datei abgelehnt");
    expect(categoryOf("whatever")).toBe("other");
  });

  it("normalises severities and reads numeric details defensively", () => {
    expect(severityOf("bogus")).toBe("info");
    expect(isUrgent({ severity: "critical" })).toBe(true);
    expect(isUrgent({ severity: "warn" })).toBe(false);
    expect(detailNumber({ details: { rows_today: 12 } }, "rows_today")).toBe(12);
    expect(detailNumber({ details: { rows_today: "12" } }, "rows_today")).toBeNull();
  });

  it("buckets events per day, oldest first, with highlights", () => {
    const now = new Date(2026, 10, 14, 12);
    const items = [{ at: new Date(2026, 10, 14, 9).toISOString(), high: true }, { at: new Date(2026, 10, 13, 9).toISOString(), high: false }, { at: "2020-01-01T00:00:00Z", high: true }];
    const days = dailyBuckets(items, (i) => i.at, 3, (i) => i.high, now);
    expect(days.map((d) => d.value)).toEqual([0, 1, 1]);
    expect(days.map((d) => d.highlight)).toEqual([0, 0, 1]);
    expect(days[2]?.label).toBe("2026-11-14");
  });
});

const DASHBOARD: Dashboard = {
  active_kill_switches: 1,
  apps_by_state: {},
  apps_by_tier: {},
  apps_total: 3,
  drifted_tools: 0,
  expiring_qualifications: null,
  frozen_apps: 0,
  generated_at: "2026-11-14T10:00:00Z",
  inactive_apps: 2,
  killed_apps: 0,
  open_problem_reports: 0,
  open_security_events: 4,
  overdue_reviews: 1,
  pending_config_changes: 0,
  pending_policies: 0,
  pending_reviews: 2,
  top_data_classes: [],
  unacknowledged_high: 3,
  unconfirmed_kill_switches: 1,
};

describe("needs attention", () => {
  it("lists only open items, most urgent first", () => {
    const items = attentionItems(DASHBOARD, 2);
    expect(items.map((i) => i.id)).toEqual(["unacknowledgedHigh", "flowViolations", "unconfirmedKillSwitches", "overdueReviews", "inactiveApps"]);
    expect(items[0]?.to).toBe("/admin/security-events?acknowledged=false&severity=high");
    expect(attentionItems({ ...DASHBOARD, unacknowledged_high: 0, unconfirmed_kill_switches: 0, overdue_reviews: 0, inactive_apps: 0 }, null)).toEqual([]);
  });
});

function sink(over: Partial<AppFlows["sinks"][number]>): AppFlows["sinks"][number] {
  return {
    allowed: true,
    max_class_in: "internal",
    note: null,
    obligations: [],
    observed: { allowed: 0, denied: 0, last_day: null, max_class: null },
    reason_code: "ok",
    scope: null,
    sink: "store",
    status: "ok",
    target: "",
    ...over,
  };
}

describe("data flows", () => {
  const apps: AppFlows[] = [
    {
      app_id: "a1",
      label_ceiling: "personal",
      name: "HR helper",
      release_id: "r1",
      slug: "hr",
      sources: [{ data_class: "personal", kind: "view", scope: "view:staff" }],
      warnings: [],
      sinks: [
        sink({ sink: "llm", target: "default", max_class_in: "personal" }),
        sink({ sink: "store" }),
        sink({ sink: "egress", target: "mail", status: "violation", observed: { allowed: 3, denied: 0, last_day: "2026-11-13", max_class: "special" } }),
        sink({ sink: "export", status: "blocked_by_policy", allowed: false }),
      ],
    },
  ];

  it("takes the server's verdict first and flags sensitive data leaving the app", () => {
    expect(riskOf(sink({ status: "violation" }))).toBe("violation");
    expect(riskOf(sink({ status: "blocked_by_policy", sink: "llm", max_class_in: "special" }))).toBe("blocked");
    expect(riskOf(sink({ sink: "llm", max_class_in: "personal" }))).toBe("risky");
    expect(riskOf(sink({ sink: "llm", observed: { allowed: 1, denied: 0, last_day: null, max_class: "special" } }))).toBe("risky");
  });

  it("sorts by risk and files edges under the higher of policy and observed class", () => {
    const edges = flowEdges(apps);
    expect(edges.map((e) => e.risk)).toEqual(["violation", "risky", "blocked", "ok"]);
    expect(edgeClass(edges[0] ?? { classIn: "", observedClass: null })).toBe("special");
    expect(riskCounts(edges)).toEqual({ violation: 1, risky: 1, blocked: 1, ok: 1 });
    const matrix = flowMatrix(edges);
    expect(matrix.sinks).toEqual(["store", "export", "llm", "egress"]);
    expect(matrix.classes[0]).toBe("special");
    expect(matrix.cells.get("special|egress")?.risk).toBe("violation");
  });

  it("groups flows by data source, so admins see where HR data can go (UX-15)", () => {
    expect(sourceKey("tool:hr/get_employee:read")).toBe("connector:hr");
    expect(sourceKey("view:staff")).toBe("view:staff");
    expect(sourceKey("store:notes")).toBe("store");
    expect(sourceKey("llm:default:data")).toBeNull();
    expect(sourceKey("garbage")).toBeNull();
    const [hr] = apps;
    if (hr === undefined) throw new Error("fixture");
    const payroll: AppFlows = {
      ...hr,
      app_id: "a2",
      name: "Payroll",
      sources: [
        { data_class: "employee", kind: "tool", scope: "tool:hr/get_salary:read" },
        { data_class: "internal", kind: "tool", scope: "tool:hr/list_units:read" },
        { data_class: "internal", kind: "store", scope: "store:notes" },
      ],
      sinks: [sink({ sink: "store" }), sink({ sink: "share", target: "org" })],
    };
    const two: AppFlows[] = [hr, payroll];
    const m = sourceMatrix(two);
    expect(m.rows.map((r) => [r.key, r.cls])).toEqual([
      ["connector:hr", "employee"],
      ["view:staff", "personal"],
      ["store", "internal"],
    ]);
    expect(m.rows[0]).toMatchObject({ kind: "connector", name: "hr" });
    // Both hr tools of one app count once per sink.
    expect(m.cells.get("connector:hr|store")?.count).toBe(1);
    expect(m.cells.get("connector:hr|share")?.count).toBe(1);
    expect(m.cells.get("view:staff|egress")?.risk).toBe("violation");
    expect(m.sinks).toEqual(["store", "share", "export", "llm", "egress"]);
    expect(appUsesSource(payroll, "connector:hr")).toBe(true);
    expect(appUsesSource(hr, "connector:hr")).toBe(false);
  });
});

const RBAC: RbacOverview = {
  k_min: 5,
  mappings: [],
  qualification_by_level: {},
  roles: [],
  apps: [
    { app_id: "a1", author_level: "Q2", data_class: "personal", groups: ["hr"], label_ceiling: "personal", name: "HR", reach: "groups", required_groups: { "view:staff": ["hr"], "tool:mail": ["hr", "mail"] }, slug: "hr", team: "people", testgroup_size: 0, tier: "H" },
    { app_id: "a2", author_level: "Q1", data_class: "internal", groups: [], label_ceiling: "internal", name: "Menu", reach: "org", required_groups: {}, slug: "menu", team: "canteen", testgroup_size: 0, tier: "G" },
    { app_id: "a3", author_level: "Q1", data_class: "internal", groups: ["finance"], label_ceiling: "internal", name: "Budget", reach: "groups", required_groups: {}, slug: "budget", team: "finance", testgroup_size: 0, tier: "T" },
  ],
};

describe("access", () => {
  it("lists the scopes a release declares", () => {
    expect(declaredScopes(RBAC.apps[0])).toEqual(["tool:mail", "view:staff"]);
    expect(declaredScopes(undefined)).toEqual([]);
  });

  it("estimates which apps a group reaches and which requirements it meets", () => {
    const reach = groupReach(RBAC, ["hr"]);
    expect(reach.map((r) => r.app.app_id)).toEqual(["a1", "a2"]);
    expect(reach[0]).toMatchObject({ scopes: 2, met: 1 });
  });

  it("parses comma and line separated lists without duplicates", () => {
    expect(parseList("a, b\nb,, c ")).toEqual(["a", "b", "c"]);
  });
});

describe("kill switch", () => {
  it("needs two people to lift: request, then another person agrees (KE-15)", () => {
    expect(liftStep({ active: true, lift_requested_at: null, lift_requested_by_me: false })).toBe("request");
    expect(liftStep({ active: true, lift_requested_at: "2026-11-23T08:00:00Z", lift_requested_by_me: false })).toBe("complete");
    expect(liftStep({ active: true, lift_requested_at: "2026-11-23T08:00:00Z", lift_requested_by_me: true })).toBe("own");
    expect(liftStep({ active: true, lift_requested_at: "2026-11-23T08:00:00Z", lift_requested_by_me: false, is_own: true })).toBe("set");
    expect(liftStep({ active: false, lift_requested_at: "2026-11-23T08:00:00Z", lift_requested_by_me: false })).toBeNull();
  });

  it("lets the requester and the person who set it complete the lift while four eyes are off", () => {
    const requested = { active: true, lift_requested_at: "2026-11-23T08:00:00Z" };
    expect(liftStep({ ...requested, lift_requested_by_me: true }, false)).toBe("complete");
    expect(liftStep({ ...requested, lift_requested_by_me: false, is_own: true }, false)).toBe("complete");
    expect(liftStep({ active: true, lift_requested_at: null, lift_requested_by_me: false }, false)).toBe("request");
    expect(liftStep({ ...requested, lift_requested_by_me: true }, true)).toBe("own");
  });

  it("targets the tenant id for a tenant-wide switch, never an empty string", () => {
    expect(killTarget("tenant", "ignored", "acme")).toEqual({ level: "tenant", target: "acme" });
    expect(killTarget("app", "  app-1 ", "acme")).toEqual({ level: "app", target: "app-1" });
  });

  it("gives the second person 48 hours and checks propagation where the gateway can", () => {
    expect(confirmDue("2026-11-14T10:00:00Z").toISOString()).toBe("2026-11-16T10:00:00.000Z");
    const ks = { created_at: "2026-11-14T10:00:00Z", confirmed_at: null, escalated_at: null };
    expect(confirmationOverdue(ks, new Date("2026-11-16T09:00:00Z"))).toBe(false);
    expect(confirmationOverdue(ks, new Date("2026-11-16T11:00:00Z"))).toBe(true);
    expect(confirmationOverdue({ ...ks, escalated_at: "2026-11-15T00:00:00Z" }, new Date("2026-11-15T01:00:00Z"))).toBe(true);
    expect(confirmationOverdue({ ...ks, confirmed_at: "2026-11-15T00:00:00Z" }, new Date("2026-11-20T00:00:00Z"))).toBe(false);
    expect(checkablePropagation("app")).toBe(true);
    expect(checkablePropagation("connector")).toBe(false);
  });
});

describe("settings", () => {
  it("accepts DNS names and wildcards only", () => {
    expect(invalidHosts(["intranet.example.org", "*.example.org", "https://x.org", "x", "a b.org"])).toEqual(["https://x.org", "x", "a b.org"]);
  });

  it("sends only changed fields", () => {
    expect(changedFields({ display_name: "A", link_allow_hosts: ["a.org"] }, { display_name: "A", link_allow_hosts: ["a.org", "b.org"], default_locale: "de" })).toEqual({
      link_allow_hosts: ["a.org", "b.org"],
      default_locale: "de",
    });
  });
});

describe("legacy admin links", () => {
  it("forwards old tabs to their new pages", () => {
    expect(adminTarget("killswitch")).toBe("/admin/emergency-stop");
    expect(adminTarget("quotas")).toBe("/admin/settings?tab=quotas");
    expect(adminTarget(null)).toBe("/admin/overview");
    expect(adminTarget("unknown")).toBe("/admin/overview");
  });
});
