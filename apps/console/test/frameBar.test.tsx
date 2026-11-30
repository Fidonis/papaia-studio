import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { COMPACT_QUERY, distinctPageTitle, FrameBar } from "../src/features/runner/FrameBar";
import { axe, LAUNCH, present, renderWithProviders } from "./utils";

describe("FrameBar", () => {
  it("shows name, owner with team, status and a plain-language data summary", async () => {
    renderWithProviders(<FrameBar app={LAUNCH} onReportProblem={() => undefined} />);
    const region = await screen.findByRole("region", { name: "Purchase requests" });
    expect(within(region).getByRole("heading", { level: 1, name: "Purchase requests" })).toBeInTheDocument();
    expect(within(region).getByText("Accountable: Max Muster (Purchasing)")).toBeInTheDocument();
    // Status and version form one badge (B-BADGE): "Reviewed · Version 7".
    expect(within(region).getByText("Reviewed · Version 7")).toBeInTheDocument();
    expect(within(region).getByText("Data access: 2 areas, highest sensitivity: Personal data")).toBeInTheDocument();
    const summary = region.querySelector("details");
    if (summary === null) throw new Error("access summary missing");
    const items = within(summary).getAllByRole("listitem").map((li) => li.textContent);
    // Most sensitive first.
    expect(items).toEqual(["Stores entries in its own table (Personal data)", "Reads data from ERP (Internal)"]);
    expect(within(region).getByRole("link", { name: "Back to the app catalog" })).toHaveAttribute("href", "/catalog");
    // Version and data classes in use are visible in the bar itself.
    expect(within(region).getByText(/Version 7/u)).toBeInTheDocument();
    expect(within(region).getByRole("list", { name: "Available to you:" })).toBeInTheDocument();
  });

  it("opens the app information and names limited access in the button", async () => {
    const onInfo = vi.fn();
    const denied = { ...present(LAUNCH.data_access[0]), granted: false, outcome: "denied" as const, label: null };
    renderWithProviders(<FrameBar app={{ ...LAUNCH, data_access: [...LAUNCH.data_access, denied] }} onReportProblem={() => undefined} onOpenInfo={onInfo} />);
    await userEvent.click(await screen.findByRole("button", { name: "App info (1 limited)" }));
    expect(onInfo).toHaveBeenCalledOnce();
  });

  it("says when an app uses no company data and omits a missing team", async () => {
    // A server still on 0.1 sends "draft"; the 0.2 schema no longer lists it, so the
    // value is widened to string first to model that older wire format.
    const LEGACY_DRAFT = "draft" as string as typeof LAUNCH.status;
    renderWithProviders(<FrameBar app={{ ...LAUNCH, team: null, status: LEGACY_DRAFT, data_access: [] }} onReportProblem={() => undefined} />);
    expect(await screen.findByText("This app does not access company data.")).toBeInTheDocument();
    expect(screen.getByText("Accountable: Max Muster")).toBeInTheDocument();
    // The 0.1 status "draft" reads as the 0.2 release status "Private".
    expect(screen.getByText(/^Private/u)).toBeInTheDocument();
  });

  it("shows the app-set page title only as a subtitle next to the real name", async () => {
    renderWithProviders(<FrameBar app={LAUNCH} pageTitle="Sign in to Microsoft" onReportProblem={() => undefined} />);
    const heading = await screen.findByRole("heading", { level: 1 });
    expect(heading.textContent).toBe("Purchase requests · Sign in to Microsoft");
  });

  it("shows a screen title equal to the app name only once", async () => {
    renderWithProviders(<FrameBar app={LAUNCH} pageTitle=" purchase requests " onReportProblem={() => undefined} />);
    const heading = await screen.findByRole("heading", { level: 1 });
    expect(heading.textContent).toBe("Purchase requests");
    expect(distinctPageTitle("Mängelmeldung Lager", "Mängelmeldung Lager")).toBeUndefined();
    expect(distinctPageTitle("Mängelmeldung Lager", "Neue Meldung")).toBe("Neue Meldung");
  });

  it("flags frozen apps", async () => {
    renderWithProviders(<FrameBar app={{ ...LAUNCH, frozen: true }} onReportProblem={() => undefined} />);
    expect(await screen.findByText("Changes are currently paused.")).toBeInTheDocument();
  });

  it("offers report problem", async () => {
    const onReport = vi.fn();
    renderWithProviders(<FrameBar app={LAUNCH} onReportProblem={onReport} />);
    await userEvent.click(await screen.findByRole("button", { name: "Report problem" }));
    expect(onReport).toHaveBeenCalledOnce();
  });

  it("shows a visible automated-system notice only for apps with an llm permission (LLM-06)", async () => {
    const llm = { ...LAUNCH, data_access: [...LAUNCH.data_access, { kind: "llm" as const, access: null, data_class: "internal" as const, label: null, with_data: false, granted: true, outcome: "granted" as const, reason_code: "granted", message_key: "policy.granted", scope: null }] };
    const { unmount } = renderWithProviders(<FrameBar app={llm} onReportProblem={() => undefined} />);
    const notice = await screen.findByRole("note");
    expect(notice).toHaveTextContent("You are interacting with an automated system (language model).");
    // Not inside the collapsible summary: visible without expanding anything.
    expect(notice.closest("details")).toBeNull();
    unmount();
    renderWithProviders(<FrameBar app={LAUNCH} onReportProblem={() => undefined} />);
    await screen.findByRole("region");
    expect(screen.queryByRole("note")).toBeNull();
  });

  it("has no axe violations", async () => {
    const { container } = renderWithProviders(<FrameBar app={LAUNCH} onReportProblem={() => undefined} />);
    await screen.findByRole("region");
    expect(await axe(container)).toHaveNoViolations();
  });
});

describe("FrameBar on a phone", () => {
  /** Pretends a narrow viewport (iPhone 13: 390 px), where only the compact query matches. */
  function phone(): void {
    vi.stubGlobal("matchMedia", (query: string) => ({
      matches: query === COMPACT_QUERY,
      media: query,
      onchange: null,
      addEventListener: () => undefined,
      removeEventListener: () => undefined,
      addListener: () => undefined,
      removeListener: () => undefined,
      dispatchEvent: () => false,
    }));
  }
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("shows one line with the app name and opens the rest in a bottom sheet", async () => {
    phone();
    const onInfo = vi.fn();
    const onReport = vi.fn();
    const denied = { ...present(LAUNCH.data_access[0]), granted: false, outcome: "denied" as const, label: null };
    renderWithProviders(<FrameBar app={{ ...LAUNCH, data_access: [...LAUNCH.data_access, denied] }} onReportProblem={onReport} onOpenInfo={onInfo} />);
    const region = await screen.findByRole("region", { name: "Purchase requests" });
    expect(region).toHaveClass("frame-bar--compact");
    expect(within(region).getByRole("heading", { level: 1, name: "Purchase requests" })).toBeVisible();
    // The back link keeps its name for screen readers while showing only the icon.
    expect(within(region).getByRole("link", { name: "Back to the app catalog" })).toBeVisible();
    // Accountability, approval, data access and the actions are not on the line …
    expect(within(region).queryByText("Accountable: Max Muster (Purchasing)")).toBeNull();
    expect(within(region).queryByRole("button", { name: "Report problem" })).toBeNull();
    // … but behind a button that names the app and says that access is limited.
    const details = within(region).getByRole("button", { name: "Details (1 limited) about Purchase requests: accountability, approval, data access" });
    expect(details).toHaveAttribute("aria-haspopup", "dialog");
    expect(details).toHaveAttribute("aria-expanded", "false");
    await userEvent.click(details);
    const sheet = await screen.findByRole("dialog", { name: "Purchase requests" });
    expect(sheet).toHaveClass("dialog--sheet");
    expect(within(sheet).getByText("Accountable: Max Muster (Purchasing)")).toBeVisible();
    expect(within(sheet).getByText("Reviewed · Version 7")).toBeVisible();
    expect(within(sheet).getByText(/^Data access: \d+ areas/u)).toBeVisible();
    await userEvent.click(within(sheet).getByRole("button", { name: "App info (1 limited)" }));
    expect(onInfo).toHaveBeenCalledOnce();
    expect(screen.queryByRole("dialog")).toBeNull();
    await userEvent.click(details);
    await userEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Report problem" }));
    expect(onReport).toHaveBeenCalledOnce();
  });

  it("reaches the details button with the keyboard and closes the sheet with Escape", async () => {
    phone();
    renderWithProviders(<FrameBar app={LAUNCH} onReportProblem={() => undefined} />);
    const button = await screen.findByRole("button", { name: /^Details about Purchase requests/u });
    await userEvent.tab();
    expect(screen.getByRole("link", { name: "Back to the app catalog" })).toHaveFocus();
    await userEvent.tab();
    expect(button).toHaveFocus();
    await userEvent.keyboard("{Enter}");
    expect(await screen.findByRole("dialog")).toBeInTheDocument();
    expect(button).toHaveAttribute("aria-expanded", "true");
    await userEvent.keyboard("{Escape}");
    await waitFor(() => {
      expect(screen.queryByRole("dialog")).toBeNull();
    });
    expect(button).toHaveFocus();
  });

  it("keeps the automated-system notice and the kiosk switch on the line (LLM-06)", async () => {
    phone();
    const llm = { ...LAUNCH, data_access: [...LAUNCH.data_access, { kind: "llm" as const, access: null, data_class: "internal" as const, label: null, with_data: false, granted: true, outcome: "granted" as const, reason_code: "granted", message_key: "policy.granted", scope: null }] };
    renderWithProviders(<FrameBar app={llm} onReportProblem={() => undefined} onSwitchPerson={() => undefined} />);
    const notice = await screen.findByRole("note");
    expect(notice).toBeVisible();
    expect(notice).toHaveTextContent("You are interacting with an automated system (language model).");
    expect(notice.closest(".frame-bar__line")).not.toBeNull();
    expect(screen.getByRole("button", { name: "Switch person" })).toBeVisible();
  });

  it("offers the star with its label in the sheet (ADR-0063)", async () => {
    phone();
    const render = vi.fn((withLabel: boolean) => <button type="button">{withLabel ? "Favourite" : "star"}</button>);
    renderWithProviders(<FrameBar app={LAUNCH} onReportProblem={() => undefined} renderFavourite={render} />);
    await userEvent.click(await screen.findByRole("button", { name: /^Details about/u }));
    expect(within(await screen.findByRole("dialog")).getByRole("button", { name: "Favourite" })).toBeInTheDocument();
    expect(render).toHaveBeenCalledWith(true);
    expect(render).not.toHaveBeenCalledWith(false);
  });

  it("has no axe violations, collapsed and open", async () => {
    phone();
    const { container } = renderWithProviders(<FrameBar app={LAUNCH} onReportProblem={() => undefined} onOpenInfo={() => undefined} />);
    expect(await axe(container)).toHaveNoViolations();
    await userEvent.click(await screen.findByRole("button", { name: /^Details about/u }));
    expect(await axe(document.body)).toHaveNoViolations();
  });
});
