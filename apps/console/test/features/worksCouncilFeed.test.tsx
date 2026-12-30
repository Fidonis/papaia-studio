/**
 * Works-council feed (contract §4 M8): tabs by status, the item drawer with
 * the facts a works council needs, objection with a reason, read-only access
 * for readers, and the author's view of the state.
 */
import { cleanup, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import type { WcFeedItem } from "../../src/api/contract02";
import { PLATFORM_ROLES } from "../../src/features/admin/permissions";
import { purposeLabel, TAB_STATUSES } from "../../src/features/compliance/WorksCouncilPage";
import { hiddenItemIds, visibleNavigation } from "../../src/layout/navigation";
import { WorksCouncilReleaseNote } from "../../src/features/workscouncil/ReleaseNote";
import { axe, renderApp, renderWithProviders, sessionWith } from "../utils";

const ITEM: WcFeedItem = {
  id: "wc-1",
  app: { id: "app-1", slug: "shift-plan", name: "Shift plan", team: "ops" },
  release_number: 3,
  category: "case_by_case",
  purpose_category: "performance",
  summary: { classes: ["personal"], reach: "department", audience_size: 40, sources: ["HR system"], aggregating_only: true, k_min: 5 },
  status: "open",
  objection_deadline: "2026-11-29T00:00:00Z",
  days_left: 14,
  published_at: "2026-11-15T08:00:00Z",
  decided_at: null,
  agreement_ref: null,
  can_object: true,
  objections: [],
};

const OFF = { available: false, address_known: false, address_hint: null, address_refused: false, enabled: true, cadence: "weekly", immediate: true, locale: null, effective_locale: "en", last_sent_at: null };

const ROUTES = {
  "GET /api/v1/works-council/digest": OFF,
  "GET /api/v1/works-council/feed": { items: [ITEM], next_page_token: null },
  "GET /api/v1/works-council/feed/wc-1": ITEM,
  "POST /api/v1/works-council/feed/wc-1:object": { ...ITEM, status: "objected" },
};

describe("works-council feed", () => {
  it("maps tabs to feed statuses", () => {
    expect(TAB_STATUSES.decided).toEqual(["deemed_consented", "agreed"]);
  });

  it("lets a member object with a reason and shows what the objection does", async () => {
    const { calls, container } = renderApp("/compliance/works-council", { routes: ROUTES, session: sessionWith([PLATFORM_ROLES.worksCouncil]) });
    const open = await screen.findByRole("button", { name: "Shift plan" });
    expect(await axe(container)).toHaveNoViolations();
    await userEvent.click(open);
    const drawer = await screen.findByRole("dialog", { name: "Shift plan" });
    expect(within(drawer).getByText(/aggregated figures of at least 5 people/u)).toBeInTheDocument();
    expect(within(drawer).getByText("HR system")).toBeInTheDocument();
    await userEvent.click(within(drawer).getByRole("button", { name: "Raise objection" }));
    const dialog = await screen.findByRole("dialog", { name: "Objection to Shift plan" });
    await userEvent.type(within(dialog).getByRole("textbox", { name: /Reason/u }), "short");
    await userEvent.click(within(dialog).getByRole("button", { name: "Raise objection" }));
    expect(await within(dialog).findByText("Please give a reason of at least 10 characters.")).toBeInTheDocument();
    await userEvent.type(within(dialog).getByRole("textbox", { name: /Reason/u }), " because individual output is compared");
    await userEvent.click(within(dialog).getByRole("button", { name: "Raise objection" }));
    expect(await screen.findByText("Objection raised.")).toBeInTheDocument();
    expect(calls.find((c) => c.url.endsWith(":object"))?.body).toEqual({ reason: "short because individual output is compared" });
  });

  it("offers withdrawal only to the member who raised an objection (RT-16)", async () => {
    const objected = (own: boolean): WcFeedItem => ({
      ...ITEM,
      status: "objected",
      can_object: false,
      objections: [{ id: "o-1", reason: "individual output compared", raised_at: "2026-11-15T09:00:00Z", withdrawn_at: null, is_own: own }],
    });
    const other = renderApp("/compliance/works-council?item=wc-1", {
      routes: { ...ROUTES, "GET /api/v1/works-council/feed/wc-1": objected(false) },
      session: sessionWith([PLATFORM_ROLES.worksCouncil]),
    });
    const drawer = await screen.findByRole("dialog", { name: "Shift plan" });
    expect(await within(drawer).findByText("individual output compared")).toBeInTheDocument();
    expect(within(drawer).queryByRole("button", { name: "Withdraw my objection" })).not.toBeInTheDocument();
    other.unmount();
    renderApp("/compliance/works-council?item=wc-1", {
      routes: { ...ROUTES, "GET /api/v1/works-council/feed/wc-1": objected(true) },
      session: sessionWith([PLATFORM_ROLES.worksCouncil]),
    });
    const mine = await screen.findByRole("dialog", { name: "Shift plan" });
    expect(await within(mine).findByRole("button", { name: "Withdraw my objection" })).toBeInTheDocument();
  });

  it("shows readers the same facts without decisions", async () => {
    renderApp("/compliance/works-council?item=wc-1", { routes: ROUTES, session: sessionWith([PLATFORM_ROLES.worksCouncilReader]) });
    const drawer = await screen.findByRole("dialog", { name: "Shift plan" });
    expect(await within(drawer).findByText(/You have read access/u)).toBeInTheDocument();
    expect(within(drawer).queryByRole("button", { name: "Raise objection" })).not.toBeInTheDocument();
  });

  it("says what really happens next: a missing approval, an explicit decision, a dead version", async () => {
    const open = async (item: Partial<WcFeedItem>): Promise<HTMLElement> => {
      renderApp("/compliance/works-council?item=wc-1", { routes: { ...ROUTES, "GET /api/v1/works-council/feed/wc-1": { ...ITEM, ...item } }, session: sessionWith([PLATFORM_ROLES.worksCouncil]) });
      const drawer = await screen.findByRole("dialog", { name: "Shift plan" });
      await within(drawer).findByText("HR system");
      return drawer;
    };
    let drawer = await open({ release_status: "pending_review", review_waiting: "rv-7" });
    expect(within(drawer).getByText(/Even afterwards it goes live only when the review is finished/u)).toBeInTheDocument();
    expect(within(drawer).getByRole("link", { name: "Go to the review" })).toHaveAttribute("href", "/reviews/rv-7");
    cleanup();
    drawer = await open({ status: "awaiting_decision", objection_deadline: null });
    expect(within(drawer).getByText(/needs your explicit consent/u)).toBeInTheDocument();
    expect(within(drawer).queryByText("This presentation is decided.")).toBeNull();
    cleanup();
    drawer = await open({ release_status: "rejected", can_object: false });
    expect(within(drawer).getByText(/there is nothing for you to decide/u)).toBeInTheDocument();
    expect(within(drawer).queryByRole("button", { name: "Record agreement" })).toBeNull();
  });

  it("tells the author about a pending period or an objection, without names", async () => {
    renderWithProviders(
      <>
        <WorksCouncilReleaseNote subject={{ works_council: { status: "open", objection_deadline: "2026-11-29T00:00:00Z" } }} />
        <WorksCouncilReleaseNote subject={{ works_council: { status: "objected", objection_deadline: null } }} />
        <WorksCouncilReleaseNote subject={{ works_council: null }} />
      </>,
    );
    expect(await screen.findByText(/Waiting for the works council until/u)).toBeInTheDocument();
    expect(screen.getByText("Objection raised by the works council")).toBeInTheDocument();
  });

  it("names purpose, sources and the users of the app instead of raw identifiers (UI-08, UI-09)", async () => {
    const item: WcFeedItem = {
      ...ITEM,
      category: "allowed",
      purpose_category: "absence_statistics_aggregated",
      purpose: "Shows absence days per team so shift leads can plan cover.",
      summary: { ...ITEM.summary, sources: ["absence-mwicaarhsr", "erp"], k_min: 7 },
      sources: [
        { name: "absence-mwicaarhsr", kind: "view", purpose: "Absence days per team", aggregating: true, k_min: 7 },
        { name: "erp", kind: "connector", purpose: null },
      ],
      feed_mode: "hold_until_deadline",
    };
    const { container } = renderApp("/compliance/works-council?item=wc-1", {
      routes: { ...ROUTES, "GET /api/v1/works-council/feed": { items: [item], next_page_token: null }, "GET /api/v1/works-council/feed/wc-1": item },
      session: sessionWith([PLATFORM_ROLES.worksCouncil]),
    });
    const drawer = await screen.findByRole("dialog", { name: "Shift plan" });
    expect(await within(drawer).findByText("Shows absence days per team so shift leads can plan cover.")).toBeInTheDocument();
    expect(within(drawer).getAllByText("Absence statistics (aggregated)").length).toBeGreaterThan(0);
    expect(within(drawer).queryByText("absence_statistics_aggregated")).not.toBeInTheDocument();
    expect(within(drawer).getByText("Absence days per team")).toBeInTheDocument();
    expect(within(drawer).getByText(/Connected system/u)).toBeInTheDocument();
    expect(within(drawer).getByText("Users of the app")).toBeInTheDocument();
    expect(within(drawer).queryByText("People affected")).not.toBeInTheDocument();
    expect(within(drawer).getByText("at least 7 people")).toBeInTheDocument();
    expect(within(drawer).getByText(/the version is not switched live/u)).toBeInTheDocument();
    expect(await axe(container)).toHaveNoViolations();
  });

  it("labels unknown purpose categories readably", () => {
    const label = (_: string, v: string): string => v;
    expect(purposeLabel(label, "shift_swap")).toBe("Shift swap");
    expect(purposeLabel(label, "")).toBe("–");
  });

  it("says the version may already be live in live_during_period mode (UI-16)", async () => {
    renderApp("/compliance/works-council?item=wc-1", {
      routes: { ...ROUTES, "GET /api/v1/works-council/feed/wc-1": { ...ITEM, feed_mode: "live_during_period" } },
      session: sessionWith([PLATFORM_ROLES.worksCouncil]),
    });
    const drawer = await screen.findByRole("dialog", { name: "Shift plan" });
    expect(await within(drawer).findByText(/may already be in use while the period runs/u)).toBeInTheDocument();
    expect(within(drawer).queryByText(/the version is not switched live/u)).not.toBeInTheDocument();
  });

  it("withdraws all objections only with a works-council resolution (UI-11)", async () => {
    const objected: WcFeedItem = {
      ...ITEM,
      status: "objected",
      can_object: false,
      objections: [
        { id: "o-1", reason: "individual output compared", raised_at: "2026-11-15T09:00:00Z", withdrawn_at: null, is_own: false },
        { id: "o-2", reason: "no agreement yet on this", raised_at: "2026-11-15T10:00:00Z", withdrawn_at: null, is_own: true },
      ],
    };
    const { calls } = renderApp("/compliance/works-council?item=wc-1", {
      routes: {
        ...ROUTES,
        "GET /api/v1/works-council/feed/wc-1": objected,
        "POST /api/v1/works-council/feed/wc-1:withdraw-objection": { ...objected, status: "open" },
      },
      session: sessionWith([PLATFORM_ROLES.worksCouncil]),
    });
    const drawer = await screen.findByRole("dialog", { name: "Shift plan" });
    expect(await within(drawer).findByRole("button", { name: "Withdraw my objection" })).toBeInTheDocument();
    await userEvent.click(within(drawer).getByRole("button", { name: "Withdraw all objections (2) by works-council resolution" }));
    const dialog = await screen.findByRole("dialog", { name: "Withdraw all objections to Shift plan" });
    expect(within(dialog).getByText(/including those of other members/u)).toBeInTheDocument();
    await userEvent.type(within(dialog).getByRole("textbox", { name: /Works-council resolution/u }), "x");
    await userEvent.click(within(dialog).getByRole("button", { name: "Withdraw all" }));
    expect(await within(dialog).findByText("Please name the resolution (at least 3 characters).")).toBeInTheDocument();
    await userEvent.type(within(dialog).getByRole("textbox", { name: /Works-council resolution/u }), "BR 2026-11/3");
    await userEvent.click(within(dialog).getByRole("button", { name: "Withdraw all" }));
    expect(await screen.findByText("All objections withdrawn.")).toBeInTheDocument();
    expect(calls.find((c) => c.url.endsWith(":withdraw-objection"))?.body).toEqual({ note: "", resolution_ref: "xBR 2026-11/3" });
  });

  it("keeps the feed in the menu while items still hold releases (UI-10)", () => {
    const off = { size_profile: "small" as const, hidden_areas: [], works_council_features: false };
    const ids = (pending: number): string[] =>
      visibleNavigation([PLATFORM_ROLES.worksCouncil], 0, undefined, hiddenItemIds({ ...off, works_council_pending: pending })).flatMap((s) => s.items.map((i) => i.id));
    expect(ids(2)).toContain("works-council");
    expect(ids(0)).not.toContain("works-council");
  });

  it("shows the profile link on a hidden page only to platform administrators (UI-10)", async () => {
    renderApp("/compliance/works-council", {
      session: sessionWith([PLATFORM_ROLES.worksCouncil]),
      routes: {
        ...ROUTES,
        "GET /api/v1/me": { groups: [], ui_profile: { size_profile: "small", hidden_areas: [], works_council_features: false, works_council_pending: 0 } },
      },
    });
    expect(await screen.findByText(/hidden in the menu by the current size profile/u)).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "View the profile" })).not.toBeInTheDocument();
  });
});
