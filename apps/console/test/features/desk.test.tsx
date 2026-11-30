/**
 * Review queue filters (browser-side narrowing of what the server returned).
 */
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { ROLES } from "../../src/api/types";
import { claimable, filterReviews, statusOfTab } from "../../src/features/reviews/ReviewQueuePage";
import { page, REVIEWS } from "../fixtures";
import { axe, present, renderApp, sessionWith } from "../utils";

const BASE = present(REVIEWS[0]);
const ROWS = [
  { ...BASE, release_number: 3, team: "purchasing", data_class: "personal", requested_by_name: "Sam Special", my_roles: ["data_owner"] },
  { ...BASE, id: "rv-2", app_name: "Holiday planner", tier: "T", kind: "sample", claimed_by_me: true, claimed_by: "u-me", due_at: "2099-01-01T00:00:00Z" },
];
const NOW = new Date("2026-11-14T10:00:00Z");
const NONE = { q: "", tier: "", kind: "", sla: "" } as const;

describe("filterReviews", () => {
  it("narrows by tab, tier, kind, deadline and search", () => {
    expect(statusOfTab("mine")).toBe("open");
    expect(filterReviews(ROWS, "open", NONE, NOW)).toHaveLength(2);
    expect(filterReviews(ROWS, "mine", NONE, NOW).map((r) => r.id)).toEqual(["rv-2"]);
    expect(filterReviews(ROWS, "open", { ...NONE, tier: "H" }, NOW).map((r) => r.id)).toEqual(["rv-1"]);
    expect(filterReviews(ROWS, "open", { ...NONE, kind: "sample" }, NOW).map((r) => r.id)).toEqual(["rv-2"]);
    expect(filterReviews(ROWS, "open", { ...NONE, sla: "overdue" }, NOW).map((r) => r.id)).toEqual(["rv-1"]);
    expect(filterReviews(ROWS, "open", { ...NONE, q: "holiday" }, NOW).map((r) => r.id)).toEqual(["rv-2"]);
    expect(filterReviews(ROWS, "open", { ...NONE, q: "purchasing" }, NOW).map((r) => r.id)).toEqual(["rv-1"]);
    expect(filterReviews(ROWS, "open", { ...NONE, q: "sam" }, NOW).map((r) => r.id)).toEqual(["rv-1"]);
  });

  it("claims only unclaimed open reviews the caller has a role for", () => {
    expect(claimable(ROWS)).toEqual([{ id: "rv-1", role: "data_owner" }]);
  });
});

describe("review queue page", () => {
  const session = sessionWith(Object.values(ROLES), 4);

  it("filters through the URL and explains an empty result", async () => {
    const { container } = renderApp("/reviews?tier=K", { routes: { "GET /api/v1/reviews": page(ROWS) }, session });
    expect(await screen.findByText("No matching request")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Reset filters" }));
    const table = await screen.findByRole("table");
    expect(within(table).getByRole("link", { name: "Purchase requests" })).toBeInTheDocument();
    expect(within(table).getByRole("link", { name: "Holiday planner" })).toBeInTheDocument();
    expect(await axe(container)).toHaveNoViolations();
  });

  it("tells equal names apart and sorts overdue first", async () => {
    const twin = { ...present(ROWS[0]), id: "rv-3", release_number: 5, team: "sales", due_at: "2099-02-01T00:00:00Z", my_roles: [] };
    renderApp("/reviews", { routes: { "GET /api/v1/reviews": page([twin, present(ROWS[0])]) }, session });
    const links = await screen.findAllByRole("link", { name: "Purchase requests" });
    const table = screen.getByRole("table");
    expect(links.map((l) => l.getAttribute("href"))).toEqual(["/reviews/rv-1", "/reviews/rv-3"]);
    expect(within(table).getByRole("checkbox", { name: /Purchase requests, Version 3 · purchasing/u })).toBeInTheDocument();
    expect(within(table).getByRole("checkbox", { name: /Purchase requests, Version 5 · sales/u })).toBeInTheDocument();
    expect(within(table).getAllByText("Sam Special").length).toBe(2);
    expect(within(table).getAllByText("Personal data").length).toBeGreaterThan(0);
  });

  it("labels closed tabs and their empty state for what they hold", async () => {
    renderApp("/reviews?tab=rejected", { routes: { "GET /api/v1/reviews": page([]) }, session });
    expect(await screen.findByText("Nothing rejected")).toBeInTheDocument();
    renderApp("/reviews?tab=approved", { routes: { "GET /api/v1/reviews": page([{ ...present(ROWS[0]), status: "approved", closed_at: "2026-11-12T09:00:00Z" }]) }, session });
    await screen.findByRole("link", { name: "Purchase requests" });
    const table = screen.getByRole("table", { name: "Approved" });
    expect(within(table).getByRole("columnheader", { name: /Closed/u })).toBeInTheDocument();
    expect(within(table).queryByRole("columnheader", { name: /Deadline/u })).toBeNull();
    expect(within(table).queryByRole("columnheader", { name: /^Claimed/u })).toBeNull();
  });

  it("claims several selected reviews at once under the caller's role", async () => {
    const { calls } = renderApp("/reviews", {
      routes: { "GET /api/v1/reviews": page(ROWS), "POST /api/v1/reviews/rv-1:claim": { ...present(ROWS[0]), claimed_by_me: true } },
      session,
    });
    await screen.findByRole("link", { name: "Holiday planner" });
    const table = screen.getByRole("table");
    await userEvent.click(within(table).getByRole("checkbox", { name: /Purchase requests/u }));
    await userEvent.click(within(table).getByRole("checkbox", { name: /Holiday planner/u }));
    await userEvent.click(await screen.findByRole("button", { name: "Claim 1 review" }));
    await waitFor(() => {
      expect(calls.filter((c) => c.url.endsWith(":claim")).map((c) => [c.url, c.body])).toEqual([["/api/v1/reviews/rv-1:claim", { role: "data_owner" }]]);
    });
    expect(await screen.findByText(/1 claimed, 1 skipped/u)).toBeInTheDocument();
  });
});
