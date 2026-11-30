/**
 * Lists over page-token endpoints: histories are read newest first, and every
 * screen reaches the rows after the first page (load more or a pager) instead
 * of silently showing the first 50 rows.
 */
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import type { Commit, KillSwitch, PolicyChange, Release, SecurityEvent } from "../../src/api/types";
import { ROLES } from "../../src/api/types";
import { nextFeedPosition } from "../../src/features/compliance/WorksCouncilPage";
import { APP, CATALOG_APP, KILLS, page, POLICIES, PRESETS } from "../fixtures";
import { json, present, type Recorded, renderApp, sessionWith } from "../utils";

const ALL_ROLES = sessionWith(Object.values(ROLES), 4);

function query(call: Recorded): URLSearchParams {
  return new URL(call.url, "https://console.test").searchParams;
}

/** Answers page 1 without a token and page 2 for the token `next`. */
function twoPages<T>(first: readonly T[], second: readonly T[]): (req: Recorded) => Response {
  return (req) => (query(req).get("page_token") === "next" ? json({ items: second, next_page_token: null }) : json({ items: first, next_page_token: "next" }));
}

function callsTo(calls: readonly Recorded[], path: string): Recorded[] {
  return calls.filter((c) => c.method === "GET" && c.url.split("?")[0] === path);
}

const commit = (sha: string, day: number, message: string): Commit => ({
  sha,
  created_at: `2026-11-${String(day).padStart(2, "0")}T10:00:00Z`,
  message,
  via: "ui",
  draft: "main",
  parent_sha: null,
});

const release = (id: string, number: number, sha: string, day: number): Release =>
  ({
    id,
    app_id: "app-1",
    number,
    commit_sha: sha,
    status: "approved",
    data_class: "internal",
    approved_scopes: [],
    created_at: `2026-11-${String(day).padStart(2, "0")}T11:00:00Z`,
    promoted_at: `2026-11-${String(day).padStart(2, "0")}T12:00:00Z`,
  }) as unknown as Release;

describe("version history", () => {
  it("asks for commits newest first, marks the newest as current and loads older ones", async () => {
    const newer = [commit("c9", 20, "Newest change"), commit("c8", 19, "Earlier change")];
    const older = [commit("c1", 1, "First version")];
    const { calls } = renderApp("/apps/app-1/versions", {
      routes: {
        "GET /api/v1/apps/app-1": APP,
        "GET /api/v1/apps/app-1/commits": twoPages(newer, older),
        // Releases newest first; the second page reaches back to the first commit.
        "GET /api/v1/apps/app-1/releases": twoPages([release("r9", 9, "c9", 20)], [release("r1", 1, "c1", 1)]),
      },
    });
    const first = await screen.findByText("Newest change");
    expect(within(first.closest("tr") as HTMLElement).getByText("Current")).toBeInTheDocument();
    for (const call of callsTo(calls, "/api/v1/apps/app-1/commits")) expect(query(call).get("order")).toBe("desc");
    expect(screen.queryByText("First version")).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "Load more" }));
    expect(await screen.findByText("First version")).toBeInTheDocument();
    expect(callsTo(calls, "/api/v1/apps/app-1/commits").some((c) => query(c).get("page_token") === "next")).toBe(true);
    // The release list is followed until it covers the oldest loaded commit.
    await waitFor(() => {
      expect(callsTo(calls, "/api/v1/apps/app-1/releases").some((c) => query(c).get("page_token") === "next" && query(c).get("order") === "desc")).toBe(true);
    });
    expect(screen.queryByRole("button", { name: "Load more" })).not.toBeInTheDocument();
  });
});

describe("policy history", () => {
  it("reads decided versions newest first and loads more on request", async () => {
    const proposed = POLICIES.filter((p) => p.status === "proposed");
    const decided: PolicyChange = { id: "p-old", kind: "preset", name: "baseline", status: "superseded", version: 1, content_hash: "f".repeat(64), created_at: "2026-01-01T10:00:00Z", decided_at: "2026-01-02T10:00:00Z", is_own: false };
    const { calls } = renderApp("/admin/policies", {
      session: ALL_ROLES,
      routes: {
        "GET /api/v1/presets": PRESETS,
        "GET /api/v1/policies": (req: Recorded) => {
          const params = query(req);
          if (params.get("status") === "proposed") return json(page(proposed));
          return params.get("page_token") === "next"
            ? json({ items: [decided], next_page_token: null })
            : json({ items: POLICIES.filter((p) => p.status !== "proposed"), next_page_token: "next" });
        },
      },
    });
    const history = await screen.findByRole("region", { name: "History" });
    expect(within(history).getByText(/midsize v4/u)).toBeInTheDocument();
    const historyCalls = callsTo(calls, "/api/v1/policies").filter((c) => query(c).get("status") === null);
    expect(historyCalls.every((c) => query(c).get("order") === "desc")).toBe(true);
    await userEvent.click(within(history).getByRole("button", { name: "Load more: History" }));
    expect(await within(history).findByText(/baseline v1/u)).toBeInTheDocument();
    // Open proposals keep their own request by state.
    expect(callsTo(calls, "/api/v1/policies").some((c) => query(c).get("status") === "proposed")).toBe(true);
  });
});

describe("configuration changes", () => {
  it("asks for decided changes too when 'pending only' is cleared", async () => {
    const { calls } = renderApp("/admin/policies?tab=changes", {
      session: sessionWith(["platform_admin"]),
      routes: { "GET /api/v1/config-changes": page([]) },
    });
    const box = await screen.findByRole("checkbox");
    await waitFor(() => {
      expect(callsTo(calls, "/api/v1/config-changes").some((c) => query(c).get("pending") === "true")).toBe(true);
    });
    await userEvent.click(box);
    await waitFor(() => {
      expect(callsTo(calls, "/api/v1/config-changes").some((c) => query(c).get("pending") === "false" && query(c).get("order") === "desc")).toBe(true);
    });
  });
});

describe("kill switches", () => {
  it("pages through switches newest first", async () => {
    const older: KillSwitch = { ...present(KILLS[0]), id: "k-0", target: "app-old", reason: "Old incident", created_at: "2026-01-01T08:00:00Z" };
    const { calls } = renderApp("/admin/emergency-stop", {
      session: sessionWith([ROLES.killswitch], 0),
      routes: { "GET /api/v1/killswitches": twoPages(KILLS, [older]) },
    });
    expect(await screen.findByText("Data leak suspected")).toBeInTheDocument();
    expect(callsTo(calls, "/api/v1/killswitches").every((c) => query(c).get("order") === "desc")).toBe(true);
    await userEvent.click(screen.getByRole("button", { name: /Next/u }));
    expect(await screen.findByText("Old incident")).toBeInTheDocument();
    expect(callsTo(calls, "/api/v1/killswitches").some((c) => query(c).get("page_token") === "next")).toBe(true);
  });
});

const ANOMALY: SecurityEvent = {
  id: "e-1",
  occurred_at: "2026-11-14T10:00:00Z",
  kind: "anomaly.volume",
  severity: "high",
  source: "gateway",
  count: 1,
  app_id: "app-1",
  release_id: null,
  scope: null,
  sink: null,
  data_class: null,
  reason_code: null,
  actor_pseudonym: null,
  response: null,
  details: { rows_today: 900, baseline: 100 },
  acknowledged_at: null,
} as unknown as SecurityEvent;

describe("security center", () => {
  it("reads events and anomalies newest first and the anomaly history per app from the server", async () => {
    const admin = sessionWith(["platform_admin"], 4);
    const { calls } = renderApp("/admin/security-events", {
      session: admin,
      routes: {
        "GET /api/v1/admin/security-events": page([ANOMALY]),
        "GET /api/v1/admin/anomalies": page([ANOMALY]),
      },
    });
    const events = await screen.findAllByRole("button", { name: /data volume|anomaly/iu });
    await waitFor(() => {
      expect(callsTo(calls, "/api/v1/admin/security-events").length).toBeGreaterThan(0);
    });
    expect(callsTo(calls, "/api/v1/admin/security-events").every((c) => query(c).get("order") === "desc")).toBe(true);
    await userEvent.click(present(events[0]));
    await waitFor(() => {
      const history = callsTo(calls, "/api/v1/admin/security-events").find((c) => query(c).get("kind") === "anomaly.*");
      expect(history === undefined ? null : Object.fromEntries(query(history))).toMatchObject({ kind: "anomaly.*", app_id: "app-1", order: "desc" });
    });
  });
});

describe("kiosk", () => {
  it("shows every page of the device's apps", async () => {
    const second = { ...CATALOG_APP, id: "app-2", slug: "time-sheets", name: "Time sheets" };
    renderApp("/kiosk", { routes: { "GET /api/v1/apps/catalog": twoPages([CATALOG_APP], [second]) } });
    expect(await screen.findByText(CATALOG_APP.name)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Load more" }));
    expect(await screen.findByText("Time sheets")).toBeInTheDocument();
  });
});

describe("works council feed with two statuses", () => {
  it("pages both statuses together and stops a status that ran out", () => {
    expect(nextFeedPosition("a", null)).toEqual({ primary: "a", secondary: null });
    expect(nextFeedPosition(undefined, "b")).toEqual({ primary: null, secondary: "b" });
    expect(nextFeedPosition(null, undefined)).toBeNull();
  });
});
