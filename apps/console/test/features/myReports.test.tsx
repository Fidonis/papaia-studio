/**
 * After "Report problem": what happens now, and the reporter's own list (ADR-0063).
 */
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { ReportProblemDialog } from "../../src/features/runner/ReportProblemDialog";
import { axe, renderApp, renderWithProviders } from "../utils";

const REPORTS = [
  { id: "r1", app_name: "Purchase requests", category: "not_working", status: "open", support_code: "TY-ABCDEFGH", created_at: "2026-11-01T10:00:00Z", resolved_at: null },
  { id: "r2", app_name: null, category: "access", status: "resolved", support_code: "TY-HJKMNPQR", created_at: "2026-10-01T10:00:00Z", resolved_at: "2026-10-02T10:00:00Z" },
];

describe("report problem: what happens now", () => {
  it("says who gets the report, where to follow it and what to do when urgent", async () => {
    const { calls } = renderWithProviders(<ReportProblemDialog open appId="app-1" innerPath="/x" onClose={() => undefined} initialCategory="suspicious" />, {
      routes: { "POST /api/v1/apps/app-1/problem-reports": { id: "p1", support_code: "TY-ABCDEFGH" } },
    });
    await userEvent.type(await screen.findByRole("textbox", { name: /Description/u }), "Shows other data");
    await userEvent.click(screen.getByRole("button", { name: "Send report" }));
    const dialog = await screen.findByRole("dialog");
    expect(await within(dialog).findByRole("heading", { name: "What happens now?" })).toBeInTheDocument();
    expect(within(dialog).getByText(/They see that someone reported, not who/u)).toBeInTheDocument();
    expect(within(dialog).getByText(/security team was informed/u)).toBeInTheDocument();
    expect(within(dialog).getByRole("link", { name: "View my reports" })).toHaveAttribute("href", "/me/reports");
    expect(calls.some((c) => c.method === "POST")).toBe(true);
    expect(await axe(dialog)).toHaveNoViolations();
  });
});

describe("my reports", () => {
  it("lists only status, app and support code, and hides apps the person lost", async () => {
    const { container } = renderApp("/me/reports", { routes: { "GET /api/v1/me/problem-reports": REPORTS } });
    expect(await screen.findByRole("heading", { level: 1, name: "My reports" })).toBeInTheDocument();
    const table = await screen.findByRole("table");
    expect(within(table).getByRole("rowheader", { name: "Purchase requests" })).toBeInTheDocument();
    expect(within(table).getByText("App no longer available")).toBeInTheDocument();
    expect(within(table).getByText("Being handled")).toBeInTheDocument();
    expect(within(table).getByText("Resolved")).toBeInTheDocument();
    expect(within(table).getByText("TY-HJKMNPQR")).toBeInTheDocument();
    expect(await axe(container)).toHaveNoViolations();
  });

  it("explains how to report when there is nothing yet", async () => {
    renderApp("/me/reports", { routes: { "GET /api/v1/me/problem-reports": [] } });
    expect(await screen.findByText("No reports")).toBeInTheDocument();
  });
});
