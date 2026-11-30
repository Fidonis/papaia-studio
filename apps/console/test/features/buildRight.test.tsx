/**
 * Build right (S-15 Nr. 2, S-27, RE-77): a person without it who opens a
 * landing page directly sees `STUDIO-BUILD-001`, can ask for the build right
 * and has the way back to Data; administrators see the request as a task that
 * links to the Manager, where roles are assigned. The task stays the shared
 * `papaia.task-item/1` (`open_in` names the Manager); the address of the
 * Manager's role page comes from `GET /api/v1/build-requests/manager`.
 */
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { PLATFORM_ROLES } from "../../src/features/admin/permissions";
import { managerLink } from "../../src/features/inbox/InboxPage";
import { axe, json, renderApp, sessionWith } from "../utils";

const HANDOVER = "0b9d6f43-2c61-4c3e-9a51-d8e7a0f1c2b3";
const FROM = "data:analysis:nach-region~3";
const RETURN = "https://data.example.com/analyses/nach-region/versions/3";
const MANAGER = "https://manager.example.com/users?module=studio";
const OPTIONS = {
  author: { level: "Q0", state: "none", attribute_names: [] },
  teams: [],
  views: [],
  connectors: [],
  llm_models: [],
  export_formats: [],
  egress_targets: [],
  preset: {
    name: "strict",
    testgroup_max: 5,
    reach_review_threshold: 50,
    offline_max_class: "internal",
    egress_max_class: "internal",
    works_council_enabled: true,
    purpose_categories: { allowed: [], case_by_case: [], forbidden: [] },
    export_rules: {},
    review: [],
  },
};
const REFUSED = json(
  { title: "Forbidden", status: 403, code: "STUDIO-BUILD-001", error: "forbidden_or_not_found", return_url: RETURN },
  403,
);

function routes(open: unknown, request: unknown = json({ state: "requested" }, 202)): Record<string, unknown> {
  return {
    "GET /api/v1/me": { sub: "u-anna", tenant: "default", roles: [], groups: [], qualification: { level: "Q0", maintenance_level: "Q0", state: "none" } },
    "GET /api/v1/builder/manifest-options": OPTIONS,
    [`POST /gw/v1/handovers/${HANDOVER}:open`]: open,
    "POST /gw/v1/build-requests": request,
  };
}

describe("landing page without build right", () => {
  it("shows STUDIO-BUILD-001 with the request and the way back, and creates nothing", async () => {
    const { calls, container } = renderApp(`/handover/${HANDOVER}?from=${encodeURIComponent(FROM)}`, { routes: routes(REFUSED) });
    const alert = await screen.findByRole("alert");
    expect(within(alert).getByText("You may not build apps in Studio yet. Nothing was saved.")).toBeTruthy();
    const back = within(alert).getByRole("link", { name: /Back to Data/u });
    expect(back.getAttribute("href")).toBe(RETURN);
    // The landing check named where the person came from.
    const open = calls.find((c) => c.url.includes(":open"));
    expect(new URL(open?.url ?? "", "https://x").searchParams.get("from")).toBe(FROM);
    expect(calls.some((c) => c.url.includes(":draft"))).toBe(false);
    expect(await axe(container)).toHaveNoViolations();

    await userEvent.click(within(alert).getByRole("button", { name: "Request build right" }));
    expect(await screen.findByText("Your request is with the administration. As soon as you have the build right, you can build apps here.")).toBeTruthy();
    expect(calls.filter((c) => c.method === "POST" && c.url.includes("/gw/v1/build-requests"))).toHaveLength(1);
    expect(screen.queryByRole("button", { name: "Request build right" })).toBeNull();
  });

  it("offers no way back without an https address", async () => {
    renderApp(`/handover/${HANDOVER}`, {
      routes: routes(json({ title: "Forbidden", status: 403, code: "STUDIO-BUILD-001", error: "forbidden_or_not_found" }, 403)),
    });
    const alert = await screen.findByRole("alert");
    expect(within(alert).queryByRole("link")).toBeNull();
    expect(within(alert).getByRole("button", { name: "Request build right" })).toBeTruthy();
  });

  it("keeps the button when the request fails", async () => {
    const { calls } = renderApp(`/handover/${HANDOVER}`, {
      routes: routes(REFUSED, json({ title: "Unavailable", status: 503, code: "upstream_unavailable" }, 503)),
    });
    const alert = await screen.findByRole("alert");
    await userEvent.click(within(alert).getByRole("button", { name: "Request build right" }));
    await waitFor(() => {
      expect(calls.some((c) => c.url.includes("/gw/v1/build-requests"))).toBe(true);
    });
    expect(await screen.findByRole("button", { name: "Request build right" })).toBeTruthy();
  });
});

const BUILD_TASK = {
  id: "studio:build-request:br-1",
  source: "studio",
  source_label: "Studio",
  kind: "build_request",
  title: { de: "Baurecht für Anna Beispiel", en: "Build right for Anna Beispiel" },
  subject: "Anna Beispiel",
  folder: null,
  created_at: "2026-11-23T10:00:00Z",
  due_at: null,
  risk_level: null,
  // The gateway turns `open_in` (module "manager") into this link kind.
  link: { kind: "manager" },
};

function inboxRoutes(rolesUrl: string | null): Record<string, unknown> {
  return {
    "GET /gw/v1/me/tasks": { tasks: [BUILD_TASK], count: 1, overdue: 0, unavailable: [], hints: { de: [], en: [] } },
    "GET /api/v1/build-requests/manager": { roles_url: rolesUrl },
  };
}

describe("build request task", () => {
  it("links to the Manager where roles are assigned", async () => {
    const { container } = renderApp("/tasks", {
      routes: inboxRoutes(MANAGER),
      session: sessionWith([PLATFORM_ROLES.platformAdmin], 2),
    });
    expect(await screen.findByText("Build right for Anna Beispiel")).toBeTruthy();
    const link = await screen.findByRole("link", { name: /Assign roles \(in Manager\)/u });
    expect(link).toHaveAttribute("href", MANAGER);
    expect(link).toHaveAttribute("target", "_blank");
    expect(link).toHaveAttribute("rel", "noopener noreferrer");
    expect(screen.getByText("Build right")).toBeTruthy();
    expect(await axe(container)).toHaveNoViolations();
  });

  it("shows the title without a link when no Manager page is configured", async () => {
    const { calls } = renderApp("/tasks", {
      routes: inboxRoutes(null),
      session: sessionWith([PLATFORM_ROLES.platformAdmin], 2),
    });
    expect(await screen.findByText("Build right for Anna Beispiel")).toBeTruthy();
    await waitFor(() => {
      expect(calls.some((c) => c.url.includes("/api/v1/build-requests/manager"))).toBe(true);
    });
    expect(screen.queryByRole("link", { name: /Assign roles/u })).toBeNull();
  });

  it("offers only https links", () => {
    expect(managerLink(MANAGER)).toBe(MANAGER);
    expect(managerLink("http://manager.example.com")).toBeNull();
    expect(managerLink("javascript:alert(1)")).toBeNull();
    expect(managerLink("not a url")).toBeNull();
    expect(managerLink(null)).toBeNull();
    expect(managerLink(undefined)).toBeNull();
  });
});
