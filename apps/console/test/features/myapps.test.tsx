/**
 * My apps: management page tabs (overview with data flows, sharing,
 * ownership transfer, reports, lifecycle).
 */
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { builderPath, isRunnable, managePath, versionNote } from "../../src/features/myapps/MyAppsPage";
import { APP, page } from "../fixtures";
import { axe, json, present, renderApp } from "../utils";

const FLOWS = {
  app_id: "app-1",
  name: "Purchase requests",
  slug: "purchase-requests",
  release_id: "r1",
  label_ceiling: "personal",
  sources: [{ scope: "tool:erp/orders:read", kind: "tool", data_class: "internal" }],
  sinks: [
    { sink: "llm", target: "default", scope: "llm:default", max_class_in: "personal", allowed: false, reason_code: "ifc_llm", obligations: [], observed: { allowed: 3, denied: 2 }, status: "violation", note: null },
  ],
  warnings: ["llm:default:observed_above_policy"],
};

const ROUTES = {
  "GET /api/v1/apps/app-1": APP,
  "GET /api/v1/apps/app-1/data-flows": FLOWS,
  "GET /api/v1/apps/app-1/owners": { accountable: "u-max", deputy: null },
  "GET /api/v1/apps/app-1/releases": page([]),
  "GET /api/v1/apps/app-1/problem-reports": page([]),
  "GET /api/v1/me": { sub: "u-erika", tenant: "default", roles: [], groups: [], qualification: { level: "Q2", maintenance_level: "Q2", state: "valid" } },
};

describe("my apps helpers", () => {
  it("builds paths and knows runnable states", () => {
    expect(managePath("a/1", "owners")).toBe("/apps/a%2F1?tab=owners");
    expect(builderPath("app-1", "papaia-studio.yaml")).toBe("/build/app-1?file=papaia-studio.yaml");
    expect(isRunnable(APP)).toBe(true);
    expect(isRunnable({ ...APP, current_release_id: null })).toBe(false);
    // Live versus waiting version.
    expect(versionNote({ state: "in_review", current_release_id: "r-1" })).toBe("myApps.version.liveAndWaiting");
    expect(versionNote({ state: "in_review", current_release_id: null })).toBe("myApps.version.firstWaiting");
    expect(versionNote({ state: "released", current_release_id: "r-1" })).toBeUndefined();
  });
});

describe("app management", () => {
  it("shows usage counts per app, data flows and readable warnings", async () => {
    const { container } = renderApp("/apps/app-1", { routes: ROUTES });
    expect(await screen.findByRole("heading", { level: 1, name: "Purchase requests" })).toBeInTheDocument();
    expect(await screen.findByText(/Language model default: an attempt was made/u)).toBeInTheDocument();
    expect(screen.getByText("Above the allowed class")).toBeInTheDocument();
    expect(screen.getByText("Reads data from orders (erp)")).toHaveAttribute("title", "tool:erp/orders:read");
    expect(await axe(container)).toHaveNoViolations();
  });

  it("manages sharing on the page instead of in the manifest", async () => {
    renderApp("/apps/app-1?tab=sharing", { routes: { ...ROUTES, "GET /api/v1/apps/app-1/shares": { owner_active: true, shares: [] } } });
    expect(await screen.findByText("The app is not shared with anybody. Only its owners open it.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Share" })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Change reach in the manifest" })).not.toBeInTheDocument();
  });

  it("validates and confirms an ownership transfer with the app's short name and keeps the deputy", async () => {
    const { calls } = renderApp("/apps/app-1?tab=owners", {
      routes: {
        ...ROUTES,
        "GET /api/v1/apps/app-1/owners": { accountable: "u-max", deputy: "u-dep" },
        "PUT /api/v1/apps/app-1/owners": { accountable: "u-new", deputy: "u-dep" },
      },
    });
    // The identifier is the second way, behind a disclosure.
    await userEvent.click(await screen.findByText("Hand over by identifier"));
    expect(await screen.findByText("u-erika")).toBeInTheDocument();
    // No account id field for the deputy any more: it is chosen by name.
    expect(screen.queryByRole("textbox", { name: /^Deputy/u })).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Transfer" }));
    expect(await screen.findAllByText("Please enter a valid identifier.")).not.toHaveLength(0);
    await userEvent.type(screen.getByRole("textbox", { name: /^Accountable person/u }), "u-new");
    await userEvent.click(screen.getByRole("button", { name: "Transfer" }));
    const dialog = await screen.findByRole("dialog", { name: "Transfer ownership of Purchase requests?" });
    const confirm = within(dialog).getByRole("button", { name: "Transfer" });
    expect(confirm).toBeDisabled();
    await userEvent.type(within(dialog).getByRole("textbox"), "purchase-requests");
    await userEvent.click(confirm);
    await waitFor(() => {
      expect(calls.find((c) => c.method === "PUT")?.body).toEqual({ accountable: "u-new", deputy: "u-dep" });
    });
  });

  it("names the owners and hands the app over by name from the team (SK-6)", async () => {
    const people = {
      team: "purchasing",
      team_display_name: "Purchasing",
      current: null,
      truncated: false,
      items: [
        { handle: "c".repeat(22), display_name: "Clara Colleague", current: false },
        { handle: "d".repeat(22), display_name: "Dora Deputy", current: true },
      ],
    };
    const { calls, container } = renderApp("/apps/app-1?tab=owners", {
      routes: {
        ...ROUTES,
        "GET /api/v1/apps/app-1/owners": { accountable: "4f1c2a9e-0000-4000-8000-000000000001", deputy: "u-dep", accountable_name: "Erika Example", deputy_name: "Dora Deputy" },
        "GET /api/v1/apps/app-1/deputy-candidates": { ...people, current: "Dora Deputy" },
        "GET /api/v1/apps/app-1/accountable-candidates": people,
        "PUT /api/v1/apps/app-1/accountable": { accountable: "Clara Colleague" },
      },
    });
    expect(await screen.findByText("Erika Example")).toBeInTheDocument();
    expect(screen.queryByText("4f1c2a9e-0000-4000-8000-000000000001")).toBeNull();
    expect(await screen.findByText(/Choose the person from your team Purchasing who takes over/u)).toBeInTheDocument();
    expect(await axe(container)).toHaveNoViolations();
    const groups = await screen.findAllByRole("group", { name: /People of your team/u });
    const handover = present(groups[1]);
    expect(within(handover).getByRole("radio", { name: "Dora Deputy (deputy)" })).toBeInTheDocument();
    await userEvent.click(within(handover).getByRole("radio", { name: "Clara Colleague" }));
    await userEvent.click(screen.getByRole("button", { name: "Hand over" }));
    const dialog = await screen.findByRole("dialog", { name: "Transfer ownership of Purchase requests?" });
    await userEvent.type(within(dialog).getByRole("textbox"), "purchase-requests");
    await userEvent.click(within(dialog).getByRole("button", { name: "Hand over" }));
    expect(await screen.findByText("Clara Colleague is now accountable.")).toBeInTheDocument();
    const put = calls.find((c) => c.method === "PUT" && c.url.endsWith("/accountable"));
    expect(put?.body).toEqual({ handle: "c".repeat(22) });
  });

  it("chooses the deputy by name from the team, never by account id", async () => {
    const { calls } = renderApp("/apps/app-1?tab=owners", {
      routes: {
        ...ROUTES,
        "GET /api/v1/apps/app-1/deputy-candidates": {
          team: "purchasing",
          team_display_name: "Purchasing",
          current: null,
          truncated: false,
          items: [
            { handle: "a".repeat(22), display_name: "Dora Deputy", current: false },
            { handle: "b".repeat(22), display_name: "Erik Example", current: false },
          ],
        },
        "PUT /api/v1/apps/app-1/deputy": { deputy: "Dora Deputy" },
      },
    });
    const group = await screen.findByRole("group", { name: /People of your team/u });
    expect(screen.getByText(/Choose a person from your team Purchasing/u)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Make deputy" }));
    expect(await screen.findByText("Choose a person first.")).toBeInTheDocument();
    await userEvent.click(within(group).getByRole("radio", { name: "Dora Deputy" }));
    await userEvent.click(screen.getByRole("button", { name: "Make deputy" }));
    expect(await screen.findByText("Dora Deputy is now your deputy.")).toBeInTheDocument();
    const put = calls.find((c) => c.method === "PUT" && c.url.includes("/deputy"));
    expect(put?.body).toEqual({ handle: "a".repeat(22) });
  });

  it("explains why the deputy cannot be chosen instead of showing an error", async () => {
    renderApp("/apps/app-1?tab=owners", {
      routes: {
        ...ROUTES,
        "GET /api/v1/apps/app-1/deputy-candidates": json({ code: "deputy_not_needed", title: "x", status: 422 }, 422),
      },
    });
    expect(await screen.findByText("An app only for you needs no deputy.")).toBeInTheDocument();
  });

  it("says a private app needs no deputy without asking the server", async () => {
    const { calls } = renderApp("/apps/app-1?tab=owners", {
      routes: { ...ROUTES, "GET /api/v1/apps/app-1": { ...APP, reach: "private" } },
    });
    expect(await screen.findByText("An app only for you needs no deputy.")).toBeInTheDocument();
    expect(calls.some((c) => c.url.includes("/deputy-candidates"))).toBe(false);
  });

  it("shows empty states for releases and reports", async () => {
    renderApp("/apps/app-1?tab=releases", { routes: ROUTES });
    expect(await screen.findByText("No version yet")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("tab", { name: "Reports" }));
    expect(await screen.findByText("No reports")).toBeInTheDocument();
  });

  it.each([
    ["approved", "Version rolled back."],
    ["pending_review", "Under today's rules this version needs an approval first."],
  ])("says what a rollback did when the earlier version is %s", async (status, message) => {
    const version = { id: "r-2", app_id: "app-1", number: 2, commit_sha: "c", digest: "a".repeat(64), status: "approved", tier: "T", data_class: "internal", reviewed: true, sampled: false, approved_scopes: [], risk: {}, diff: [], created_at: "2026-11-11T11:00:00Z", promoted_at: "2026-11-11T12:00:00Z", restored_from_release_id: null };
    renderApp("/apps/app-1?tab=releases", {
      routes: {
        ...ROUTES,
        "GET /api/v1/apps/app-1": { ...APP, current_release_id: "r-2" },
        "GET /api/v1/apps/app-1/releases": page([version]),
        "POST /api/v1/apps/app-1/releases/r-2:rollback": { ...version, id: "r-1", number: 1, status },
      },
    });
    await userEvent.click(await screen.findByRole("button", { name: "Roll back version 2" }));
    await userEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Roll back" }));
    expect(await screen.findByText(new RegExp(message, "u"))).toBeInTheDocument();
  });

  it("archives only after typing the short name", async () => {
    const { calls } = renderApp("/apps/app-1?tab=lifecycle", { routes: { ...ROUTES, "POST /api/v1/apps/app-1:archive": { ...APP, state: "archived" } } });
    await userEvent.click(await screen.findByRole("button", { name: "Archive" }));
    const dialog = await screen.findByRole("dialog", { name: "Archive Purchase requests?" });
    await userEvent.type(within(dialog).getByRole("textbox"), "purchase-requests");
    await userEvent.click(within(dialog).getByRole("button", { name: "Archive" }));
    await waitFor(() => {
      expect(calls.some((c) => c.method === "POST" && c.url.includes(":archive"))).toBe(true);
    });
  });
});
