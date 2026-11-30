import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { KillNotice } from "../src/features/runner/KillNotice";
import { RunnerView } from "../src/features/runner/RunnerPage";
import { axe, present, FakeWindow, LAUNCH, renderWithProviders } from "./utils";

describe("KillNotice", () => {
  it("explains in plain language, shows the support code and takes focus", async () => {
    renderWithProviders(<KillNotice appName="Purchase requests" supportCode="KS-42" onReportProblem={() => undefined} />);
    const heading = await screen.findByRole("heading", { name: "Purchase requests is paused" });
    expect(heading).toHaveFocus();
    expect(screen.getByRole("alert")).toHaveTextContent(/switched off by the administrators/u);
    expect(screen.getByText("Support code: KS-42")).toBeInTheDocument();
    expect(screen.getByText("Entries you saved so far are kept.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Back to the app catalog" })).toHaveAttribute("href", "/catalog");
  });

  it("never names the switched-off resource", async () => {
    renderWithProviders(<KillNotice appName="Purchase requests" supportCode={null} onReportProblem={() => undefined} />);
    const alert = await screen.findByRole("alert");
    expect(alert.textContent).not.toMatch(/ERP|connector|scope/iu);
    expect(screen.queryByText(/Support code/u)).toBeNull();
  });

  it("offers report problem", async () => {
    const onReport = vi.fn();
    renderWithProviders(<KillNotice appName="X" supportCode={null} onReportProblem={onReport} />);
    await userEvent.click(await screen.findByRole("button", { name: "Report problem" }));
    expect(onReport).toHaveBeenCalledOnce();
  });

  it("replaces the app when the launch answer already reports a kill switch", async () => {
    renderWithProviders(
      <RunnerView
        launch={{ ...LAUNCH, killed: { level: "connector", support_code: "KS-1", since: "2026-11-14T08:00:00Z" } }}
        messageTarget={new FakeWindow()}
      />,
      { pattern: "/a/:slug/*", path: "/a/purchase-requests" },
    );
    expect(await screen.findByRole("heading", { name: "Purchase requests is paused" })).toBeInTheDocument();
    expect(screen.getByText("Support code: KS-1")).toBeInTheDocument();
    expect(document.querySelector("iframe")).toBeNull();
    // The frame bar stays: the user still sees which app this is.
    expect(screen.getByRole("region", { name: "Purchase requests" })).toBeInTheDocument();
  });

  it("opens the report dialog from the notice and sends a report without app data", async () => {
    const { calls } = renderWithProviders(
      <RunnerView
        launch={{ ...LAUNCH, killed: { level: "app", support_code: null, since: "2026-11-14T08:00:00Z" } }}
        messageTarget={new FakeWindow()}
      />,
      {
        pattern: "/a/:slug/*",
        path: "/a/purchase-requests/orders/1",
        routes: { "POST /api/v1/apps/app-123/problem-reports": { support_code: "PR-9" } },
      },
    );
    const notice = await screen.findByRole("alert");
    await userEvent.click(present(notice.querySelector("button")));
    const dialog = await screen.findByRole("dialog", { name: "Report problem" });
    await userEvent.click(screen.getByRole("button", { name: "Send report" }));
    expect(await screen.findByText("Please describe the problem.")).toBeInTheDocument();
    await userEvent.type(screen.getByRole("textbox", { name: /Description/u }), "Nothing loads");
    await userEvent.click(screen.getByRole("button", { name: "Send report" }));
    expect(await screen.findByText("Support code: PR-9")).toBeInTheDocument();
    const sent = calls.find((c) => c.url.endsWith("/problem-reports"));
    expect(sent?.body).toEqual({ category: "not_working", message: "Nothing loads", inner_path: "/orders/1" });
    expect(dialog).toBeInTheDocument();
  });

  it("has no axe violations", async () => {
    const { container } = renderWithProviders(<KillNotice appName="Purchase requests" supportCode="KS-42" onReportProblem={() => undefined} />);
    await screen.findByRole("alert");
    expect(await axe(container)).toHaveNoViolations();
  });
});
