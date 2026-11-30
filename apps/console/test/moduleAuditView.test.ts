/**
 * In the papaia stack the audit page lives in papaia-audit (Manager), not in
 * Studio (GV-01, ISB-P16): the control plane reports `module_audit_view: false`
 * and the console drops its own audit page from the menu. A Studio running on
 * its own keeps it. Hiding is display only; the server answers 404 itself.
 */
import { screen, waitFor } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { uiProfileOf } from "../src/api/contract02";
import { PLATFORM_ROLES } from "../src/features/admin/permissions";
import { hiddenItemIds, visibleNavigation } from "../src/layout/navigation";
import { renderApp, sessionWith } from "./utils";

const AUDITOR = [PLATFORM_ROLES.auditor];

function itemIds(me: unknown): string[] {
  const hidden = hiddenItemIds(uiProfileOf(me));
  return visibleNavigation(AUDITOR, 0, undefined, hidden).flatMap((s) => s.items.map((i) => i.id));
}

const profile = (extra: Record<string, unknown>) => ({
  ui_profile: { size_profile: "large", hidden_areas: [], works_council_features: true, ...extra },
});

describe("module audit view", () => {
  it("drops the audit page when the platform reads audit centrally", () => {
    expect(uiProfileOf(profile({ module_audit_view: false }))?.module_audit_view).toBe(false);
    expect(itemIds(profile({ module_audit_view: false }))).not.toContain("audit");
  });

  it("keeps the audit page in a standalone Studio and for an older control plane", () => {
    expect(itemIds(profile({ module_audit_view: true }))).toContain("audit");
    expect(itemIds(profile({}))).toContain("audit");
  });
});

describe("audit page in the papaia stack", () => {
  it("says where audit is read and asks the trail nothing", async () => {
    const { calls } = renderApp("/compliance/audit", {
      session: sessionWith(AUDITOR, 2),
      routes: { "GET /api/v1/me": { sub: "u-audit", tenant: "default", roles: AUDITOR, groups: [], ...profile({ module_audit_view: false }) } },
    });
    expect(await screen.findByText("The papaia platform keeps the audit log")).toBeVisible();
    expect(screen.queryByRole("table")).toBeNull();
    expect(screen.queryByText(/hidden in the menu/u)).toBeNull();
    expect(calls.map((c) => c.url).filter((u) => u.includes("/trail"))).toEqual([]);
  });
});

describe("decision log person filter in the papaia stack", () => {
  const ADMIN = [PLATFORM_ROLES.platformAdmin];
  const routes = (roles: readonly string[], audit: boolean) => ({
    "GET /api/v1/me": { sub: "u-dora", tenant: "default", roles, groups: [], ...profile({ module_audit_view: audit }) },
    "GET /gw/v1/admin/decisions": { items: [], next_page_token: null },
  });

  it("hides the person field from an administrator without the auditor role (PLT-64-A1)", async () => {
    const { calls } = renderApp("/admin/security-events?tab=decisions", { session: sessionWith(ADMIN, 2), routes: routes(ADMIN, false) });
    expect(await screen.findByLabelText("App identifier")).toBeVisible();
    // The profile has arrived (and its answer rendered) before the field is judged.
    await waitFor(() => { expect(calls.some((c) => c.url.endsWith("/api/v1/me"))).toBe(true); });
    await new Promise((resolve) => setTimeout(resolve, 50));
    expect(screen.queryByLabelText(/^Person/u)).toBeNull();
    expect(calls.map((c) => c.url).filter((u) => u.includes("user_sub"))).toEqual([]);
  });

  it("keeps the person field for the auditor and in a standalone Studio", async () => {
    renderApp("/admin/security-events?tab=decisions", { session: sessionWith(AUDITOR, 2), routes: routes(AUDITOR, false) });
    expect(await screen.findByLabelText(/^Person/u)).toBeVisible();
  });

  it("keeps the person field for an administrator in a standalone Studio", async () => {
    renderApp("/admin/security-events?tab=decisions", { session: sessionWith(ADMIN, 2), routes: routes(ADMIN, true) });
    expect(await screen.findByLabelText(/^Person/u)).toBeVisible();
  });
});
