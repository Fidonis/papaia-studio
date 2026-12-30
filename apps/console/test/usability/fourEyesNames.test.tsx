/**
 * Four eyes with names (usability review 0.4.0): the list of waiting changes
 * names the requester, and a requester sees who rejected her proposal and why.
 */
import { screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { ClearancesPage } from "../../src/features/admin/clearances/ClearancesPage";
import { PoliciesPage } from "../../src/features/admin/policies/PoliciesPage";
import { axe, renderWithProviders, type Rendered, sessionWith } from "../utils";

const recent = new Date(Date.now() - 86_400_000).toISOString();
const change = (id: string, name: string, extra: Record<string, unknown> = {}): Record<string, unknown> => ({
  id,
  collection: "clearances",
  name,
  diff: `+++ clearances/${name}\n+max_class: personal\n`,
  status: "pending",
  is_own: false,
  removal: false,
  proposed_at: "2026-12-21T09:00:00Z",
  decided_at: null,
  waiting_for: [],
  proposed_by_name: "Petra Admin",
  decided_by_name: null,
  decision_reason: null,
  ...extra,
});
const PENDING = change("c-1", "service-staff");
const REJECTED = change("c-2", "it-staff", { is_own: true, status: "rejected", decided_at: recent, decided_by_name: "Paul Zweit", decision_reason: "Group too broad" });

function open(page: "clearances" | "policies"): Rendered {
  return renderWithProviders(page === "clearances" ? <ClearancesPage /> : <PoliciesPage />, {
    session: sessionWith(["platform_admin"]),
    path: page === "clearances" ? "/admin/clearances" : "/admin/policies?tab=changes",
    pattern: page === "clearances" ? "/admin/clearances" : "/admin/policies",
    routes: {
      "GET /api/v1/me": { four_eyes: "on" },
      "GET /api/v1/config/clearances": [],
      "GET /api/v1/presets": [],
      "GET /api/v1/config-changes": { items: [PENDING, REJECTED], next_page_token: null },
    },
  });
}

describe("four eyes with names", () => {
  it("names the requester of a waiting clearance", async () => {
    const { container } = open("clearances");
    const waiting = await screen.findByRole("table", { name: "Proposed changes to clearances" });
    const row = await within(waiting).findByRole("row", { name: /service-staff/u });
    expect(row).toHaveTextContent("Petra Admin");
    // A clearance that is not in force yet is new, not a change.
    expect(row).toHaveTextContent("New");
    expect(await axe(container)).toHaveNoViolations();
  });

  it("tells the requester who rejected her proposal and why", async () => {
    open("clearances");
    const alert = await screen.findByText(/“it-staff” was rejected by Paul Zweit/u);
    expect(alert.closest("li")).toHaveTextContent("Reason: Group too broad");
  });

  it("shows proposer, decider and reason in the list of changes", async () => {
    open("policies");
    const table = await screen.findByRole("table", { name: "Configuration changes" });
    expect(await within(table).findByRole("row", { name: /service-staff/u })).toHaveTextContent("Petra Admin");
    const rejected = within(table).getByRole("row", { name: /it-staff/u });
    expect(rejected).toHaveTextContent("Paul Zweit");
    expect(rejected).toHaveTextContent("Reason: Group too broad");
  });
});
