/**
 * Released versions on the versions page (STU-10, spec S-12): compare a
 * version with the running one, restore it as a new version, download it,
 * and the note when a restored version needs more rights than the running
 * one (STU-10-A3). Only owners download and restore; other readers of the
 * history (compliance, inventory) see why the actions are missing.
 */
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import type { Release } from "../../src/api/types";
import { APP, page } from "../fixtures";
import { axe, present, renderApp } from "../utils";

const release = (id: string, number: number, day: number, extra: Partial<Release> = {}): Release =>
  ({
    id,
    app_id: "app-1",
    number,
    commit_sha: `c${String(number)}`,
    digest: "a".repeat(64),
    status: "approved",
    tier: "T",
    data_class: "internal",
    reviewed: true,
    sampled: false,
    approved_scopes: [],
    risk: {},
    diff: [],
    created_at: `2026-11-${String(day).padStart(2, "0")}T11:00:00Z`,
    promoted_at: `2026-11-${String(day).padStart(2, "0")}T12:00:00Z`,
    restored_from_release_id: null,
    ...extra,
  });

const RELEASES = [release("r3", 3, 12, { restored_from_release_id: "r1" }), release("r2", 2, 11), release("r1", 1, 10)];

const ME = { sub: "u-owner", tenant: "default", roles: ["creator"], groups: [], qualification: { level: "Q2", maintenance_level: "Q2", state: "valid" }, deputy_max_days: 1095 };

const ROUTES = {
  "GET /api/v1/me": ME,
  "GET /api/v1/apps/app-1/owners": { accountable: "u-owner", deputy: "u-deputy" },
  "GET /api/v1/apps/app-1": { ...APP, current_release_id: "r3" },
  "GET /api/v1/apps/app-1/commits": page([]),
  "GET /api/v1/apps/app-1/releases": page(RELEASES),
  "GET /api/v1/apps/app-1/releases/r2/compare/r3": {
    from_release_id: "r2",
    from_number: 2,
    to_release_id: "r3",
    to_number: 3,
    changes: [{ kind: "permission", op: "removed", subject: "view:open-orders", tier: "G", before: null, after: null }],
    files: [{ path: "README.md", op: "removed" }],
  },
};

describe("released versions", () => {
  it("lists versions with their state and where a restored version came from", async () => {
    const { container } = renderApp("/apps/app-1/versions", { routes: ROUTES });
    const region = await screen.findByRole("region", { name: "Released versions" });
    const rows = within(region).getAllByRole("row");
    expect(rows).toHaveLength(4);
    expect(within(present(rows[1])).getByText("Version 3")).toBeInTheDocument();
    expect(within(present(rows[1])).getByText("Running")).toBeInTheDocument();
    expect(within(present(rows[1])).getByText("restored from version 1")).toBeInTheDocument();
    // The running version cannot be restored; the others can, and each can be downloaded.
    expect(within(present(rows[1])).queryByRole("button", { name: /Restore version/u })).toBeNull();
    expect(within(present(rows[2])).getByRole("link", { name: "Download version 2" })).toHaveAttribute(
      "href",
      "/api/v1/apps/app-1/releases/r2/archive",
    );
    expect(await axe(container)).toHaveNoViolations();
  });

  it("compares a version with the running one", async () => {
    const { calls } = renderApp("/apps/app-1/versions", { routes: ROUTES });
    const region = await screen.findByRole("region", { name: "Released versions" });
    await userEvent.click(within(region).getByRole("button", { name: "Compare version 2 with the running version" }));
    const dialog = await screen.findByRole("dialog", { name: "Version 2 and version 3" });
    const changes = within(dialog).getByRole("list", { name: "Changed permissions and tables" });
    expect(within(changes).getByText("view:open-orders")).toBeInTheDocument();
    expect(within(changes).getByText("Removed")).toBeInTheDocument();
    const files = within(dialog).getByRole("list", { name: "Changed files" });
    expect(within(files).getByText("README.md")).toBeInTheDocument();
    expect(within(files).getByText("Removed")).toBeInTheDocument();
    expect(calls.some((c) => c.url.endsWith("/releases/r2/compare/r3"))).toBe(true);
  });

  it("restores without more rights and says so", async () => {
    const { calls } = renderApp("/apps/app-1/versions", {
      routes: { ...ROUTES, "POST /api/v1/apps/app-1/releases/r2:restore": release("r4", 4, 13, { restored_from_release_id: "r2" }) },
    });
    const region = await screen.findByRole("region", { name: "Released versions" });
    await userEvent.click(within(region).getByRole("button", { name: "Restore version 2" }));
    const dialog = await screen.findByRole("dialog", { name: "Restore version 2?" });
    expect(within(dialog).getByText(/affects everyone the app is shared with/u)).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("button", { name: "Restore" }));
    expect(await screen.findByText("Version 2 is running again as version 4.")).toBeInTheDocument();
    expect(calls.some((c) => c.method === "POST" && c.url.endsWith("/releases/r2:restore"))).toBe(true);
  });

  it("explains that a version with more rights waits for the review", async () => {
    renderApp("/apps/app-1/versions", {
      routes: {
        ...ROUTES,
        "POST /api/v1/apps/app-1/releases/r1:restore": release("r4", 4, 13, { restored_from_release_id: "r1", status: "pending_review", promoted_at: null }),
      },
    });
    const region = await screen.findByRole("region", { name: "Released versions" });
    await userEvent.click(within(region).getByRole("button", { name: "Restore version 1" }));
    const dialog = await screen.findByRole("dialog", { name: "Restore version 1?" });
    await userEvent.click(within(dialog).getByRole("button", { name: "Restore" }));
    expect(await screen.findByText("This version needs more rights than the running one. It only runs after the review.")).toBeInTheDocument();
  });

  it("shows download and restore only to owners and tells other readers why", async () => {
    const { container } = renderApp("/apps/app-1/versions", {
      routes: { ...ROUTES, "GET /api/v1/me": { ...ME, sub: "u-compliance", roles: ["compliance_reader"] } },
    });
    const region = await screen.findByRole("region", { name: "Released versions" });
    expect(await screen.findByText("Only the owners of the app can download or restore a version.")).toBeInTheDocument();
    expect(within(region).queryByRole("link", { name: /Download version/u })).toBeNull();
    expect(within(region).queryByRole("button", { name: /Restore version/u })).toBeNull();
    // Comparing stays open to every reader of the history.
    expect(within(region).getByRole("button", { name: "Compare version 2 with the running version" })).toBeInTheDocument();
    expect(await axe(container)).toHaveNoViolations();
  });
});
