import { screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import type { SecuritySheet } from "../../src/api/types";
import { FrameBar } from "../../src/features/runner/FrameBar";
import { SecuritySheetPage } from "../../src/features/security/SecuritySheetPage";
import { axe, LAUNCH, renderWithProviders } from "../utils";

const BASE: SecuritySheet = {
  view: "user",
  app_id: "app-123",
  app_name: "Visitor log",
  team: "facility",
  release_number: 4,
  released_at: "2026-12-01T09:00:00Z",
  purpose: "Who is in the building",
  data_class: "personal",
  personal_data: true,
  reach: "team",
  groups: [],
  data_sheet: {
    retention_days: 30,
    tables: [
      {
        name: "visits",
        data_class: "personal",
        columns: 3,
        personal_columns: ["name"],
        grants: [{ who: "audience", operations: ["read", "insert"], rows: "own", assign: false }],
        not_personal: [],
      },
    ],
  },
  models: [{ alias: "summary", with_data: true, locations: ["local"], hosts: ["llm.internal"], max_class: "personal" }],
  data_leaves_infrastructure: false,
  connectors: [],
  connector_count: 2,
  egress: [{ channel: "mail", count: 1, targets: [] }],
  exports: ["csv"],
  offline_tables: ["visits"],
  media: [],
  approvals: [{ release_number: 4, role: "dpo", decided_at: "2026-12-01T08:00:00Z", approver: null, self_approval: false }],
  generated_at: "2026-12-30T12:00:00Z",
};

function render(sheet: SecuritySheet | null) {
  return renderWithProviders(<SecuritySheetPage />, {
    pattern: "/apps/:appId/security",
    path: "/apps/app-123/security",
    routes: {
      "GET /api/v1/apps/app-123/security-sheet": sheet ?? new Response(JSON.stringify({ title: "Not found", status: 404, code: "not_found" }), { status: 404, headers: { "Content-Type": "application/problem+json" } }),
    },
  });
}

describe("SecuritySheetPage", () => {
  it("shows the user view in plain words, without names, and passes axe", async () => {
    const { container } = render(BASE);
    expect(await screen.findByRole("heading", { level: 1, name: /Visitor log/u })).toBeInTheDocument();
    expect(screen.getByText("The app processes personal data.")).toBeInTheDocument();
    expect(screen.getByText("The models run in your own infrastructure.")).toBeInTheDocument();
    expect(screen.getByText("2 connected sources")).toBeInTheDocument();
    expect(screen.getByText(/Email to fixed recipients: 1/u)).toBeInTheDocument();
    expect(screen.getByText(/can wait encrypted on the device/u)).toBeInTheDocument();
    expect(screen.queryByText(/Targets:/u)).toBeNull();
    expect(screen.queryByRole("button", { name: "Save as file" })).toBeNull();
    expect(screen.getByRole("button", { name: "Print" })).toBeInTheDocument();
    expect(await axe(container)).toHaveNoViolations();
  });

  it("shows targets, sources and approvers in the full view", async () => {
    const { container } = render({
      ...BASE,
      view: "full",
      groups: ["facility"],
      connectors: ["view:badges", "tool:hr/list"],
      egress: [{ channel: "mail", count: 1, targets: ["reception"] }],
      approvals: BASE.approvals.map((a) => ({ ...a, approver: "Dana Reviewer" })),
      data_leaves_infrastructure: true,
    });
    expect(await screen.findByText("view:badges")).toBeInTheDocument();
    expect(screen.getByText(/Targets: reception/u)).toBeInTheDocument();
    expect(screen.getByText(/by Dana Reviewer/u)).toBeInTheDocument();
    expect(screen.getByText(/runs outside your own infrastructure/u)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Save as file" })).toBeInTheDocument();
    expect(await axe(container)).toHaveNoViolations();
  });

  it("names no inside or outside without models", async () => {
    render({ ...BASE, models: [] });
    expect(await screen.findByText("The app uses no language model.")).toBeInTheDocument();
    expect(screen.queryByText(/your own infrastructure/u)).toBeNull();
  });

  it("says so when there is no sheet to show", async () => {
    render(null);
    expect(await screen.findByText(/no approved version yet/u)).toBeInTheDocument();
  });
});

describe("FrameBar entry", () => {
  it("offers Security & data protection in the app menu, not on shared terminals", async () => {
    const { container, unmount } = renderWithProviders(<FrameBar app={LAUNCH} onReportProblem={() => undefined} securityPath="/apps/app-123/security" />);
    expect(await screen.findByRole("link", { name: "Security & data protection" })).toHaveAttribute("href", "/apps/app-123/security");
    expect(await axe(container)).toHaveNoViolations();
    unmount();
    renderWithProviders(<FrameBar app={LAUNCH} onReportProblem={() => undefined} onSwitchPerson={() => undefined} />);
    await screen.findByRole("region", { name: "Purchase requests" });
    expect(screen.queryByRole("link", { name: "Security & data protection" })).toBeNull();
  });
});
