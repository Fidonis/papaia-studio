/**
 * A Flow step served by a Studio app (S-18): `/tasks/:taskId` asks the
 * gateway whether the person is an assignee and which app serves the step,
 * then starts that app with a frame bound to the task.
 */
import { screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { frameSource } from "../../src/features/runner/frameToken";
import { TaskPage } from "../../src/features/runner/TaskPage";
import { axe, json, LAUNCH, renderWithProviders } from "../utils";

const TASK = { task_id: "7", kind: "approval", state: "open", app_slug: "purchase-requests", min_release: 2 };
const PATTERN = "/tasks/:taskId";

describe("TaskPage", () => {
  it("starts the app that serves the task", async () => {
    const { calls } = renderWithProviders(<TaskPage />, {
      pattern: PATTERN,
      path: "/tasks/7",
      routes: {
        "GET /gw/v1/tasks/7": TASK,
        "GET /api/v1/apps/purchase-requests/launch": LAUNCH,
      },
    });
    expect(await screen.findByRole("region", { name: "Purchase requests" })).toBeInTheDocument();
    expect(calls.map((c) => `${c.method} ${c.url.split("?")[0] ?? ""}`)).toEqual(
      expect.arrayContaining(["GET /gw/v1/tasks/7", "GET /api/v1/apps/purchase-requests/launch"]),
    );
  });

  it("starts the app Flow names by its id, and the way back leads to the tasks", async () => {
    const { calls } = renderWithProviders(<TaskPage />, {
      pattern: PATTERN,
      path: "/tasks/7",
      routes: { "GET /gw/v1/tasks/7": { ...TASK, app_slug: null, app_ref: LAUNCH.app_id }, [`GET /api/v1/apps/${LAUNCH.app_id}/launch`]: LAUNCH },
    });
    expect(await screen.findByRole("region", { name: "Purchase requests" })).toBeInTheDocument();
    expect(calls.some((c) => c.url.endsWith(`/apps/${LAUNCH.app_id}/launch`))).toBe(true);
    expect(screen.getByRole("link", { name: "Back to my tasks" })).toHaveAttribute("href", "/tasks");
  });

  it("tells a deputy that the app cannot decide yet, and shows nothing of the step", async () => {
    const refusal = json({ ok: false, error: { code: "user_forbidden", reason_codes: ["flow_task_not_assigned"] } }, 403);
    const { calls } = renderWithProviders(<TaskPage />, { pattern: PATTERN, path: "/tasks/7?deputy=1", routes: { "GET /gw/v1/tasks/7": refusal } });
    expect(await screen.findByText("You are deputising for someone else. This task cannot yet be decided in the app.")).toBeInTheDocument();
    expect(screen.queryByText(/not assigned to you/u)).toBeNull();
    expect(calls.some((c) => c.url.includes("/launch"))).toBe(false);
  });

  it("starts nothing when Flow names no app", async () => {
    const { calls } = renderWithProviders(<TaskPage />, { pattern: PATTERN, path: "/tasks/7", routes: { "GET /gw/v1/tasks/7": { ...TASK, app_slug: null } } });
    expect(await screen.findByRole("heading", { name: "This task cannot be opened" })).toBeInTheDocument();
    expect(calls.some((c) => c.url.includes("/launch"))).toBe(false);
  });

  it("refuses a person who is not assigned without showing anything of the step", async () => {
    const refusal = json(
      { ok: false, error: { code: "user_forbidden", message_key: "gateway.flow_task_not_assigned", reason_codes: ["flow_task_not_assigned"] } },
      403,
    );
    const { calls, container } = renderWithProviders(<TaskPage />, { pattern: PATTERN, path: "/tasks/7", routes: { "GET /gw/v1/tasks/7": refusal } });
    const heading = await screen.findByRole("heading", { name: "This task cannot be opened" });
    expect(heading).toHaveFocus();
    expect(screen.getByText(/not assigned to you/u)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Back to my tasks" })).toHaveAttribute("href", "/tasks");
    expect(calls.some((c) => c.url.includes("/launch"))).toBe(false);
    expect(await axe(container)).toHaveNoViolations();
  });

  it("says a decided task is done and an unreachable Flow keeps it open", async () => {
    renderWithProviders(<TaskPage />, { pattern: PATTERN, path: "/tasks/7", routes: { "GET /gw/v1/tasks/7": { ...TASK, state: "decided" } } });
    expect(await screen.findByText(/already done/u)).toBeInTheDocument();
    renderWithProviders(<TaskPage />, { pattern: PATTERN, path: "/tasks/8", routes: { "GET /gw/v1/tasks/8": json({ ok: false, error: { code: "unavailable" } }, 503) } });
    // Pattern 8 names the module the page reads from (kit `states.stopped`).
    const alert = await screen.findByRole("alert");
    expect(alert.querySelector("[data-pk-part=what]")?.textContent).toBe("Flow is currently not reachable.");
  });

  it.each([
    ["", "a person"],
    ["?deputy=1", "a deputy"],
  ])("does not call a task foreign when Flow is missing or refused the sign-in (%s, %s)", async (query) => {
    const refused = (code: string, reason: string, status: number): Response => json({ ok: false, error: { code, message_key: `gateway.${reason}`, reason_codes: [reason] } }, status);
    const signIn = renderWithProviders(<TaskPage />, { pattern: PATTERN, path: `/tasks/7${query}`, routes: { "GET /gw/v1/tasks/7": refused("downstream_denied", "flow_sign_in_again", 403) } });
    expect(await screen.findByText(/Please sign out and in again/u)).toBeInTheDocument();
    expect(screen.queryByText(/not assigned to you|deputising/u)).toBeNull();
    signIn.unmount();
    renderWithProviders(<TaskPage />, { pattern: PATTERN, path: `/tasks/7${query}`, routes: { "GET /gw/v1/tasks/7": refused("unavailable", "flow_not_connected", 503) } });
    expect(await screen.findByRole("alert")).toHaveTextContent(/Flow/u);
    expect(screen.getByRole("button", { name: "Try again" })).toBeInTheDocument();
    expect(screen.queryByText(/not assigned to you|deputising/u)).toBeNull();
  });

  it("leads back to the module that opened a task which cannot be opened", async () => {
    const meta = document.createElement("meta");
    meta.name = "papaia-way-back";
    meta.content = JSON.stringify({ title: "Mein Bereich", url: "https://me.example.com/tasks" });
    document.head.append(meta);
    try {
      const refusal = json({ ok: false, error: { code: "user_forbidden", reason_codes: ["flow_task_not_assigned"] } }, 403);
      renderWithProviders(<TaskPage />, { pattern: PATTERN, path: "/tasks/7", routes: { "GET /gw/v1/tasks/7": refusal } });
      expect(await screen.findByRole("link", { name: "Back to Mein Bereich" })).toHaveAttribute("href", "https://me.example.com/tasks");
    } finally {
      meta.remove();
    }
  });

  it("asks nothing for a malformed task id", async () => {
    const { calls } = renderWithProviders(<TaskPage />, { pattern: PATTERN, path: "/tasks/x1" });
    expect(await screen.findByRole("heading", { name: "This task cannot be opened" })).toBeInTheDocument();
    expect(calls.some((c) => c.url.includes("/tasks/"))).toBe(false);
  });
});

describe("frameSource for a task", () => {
  it("binds the frame to the task", async () => {
    const createFrame = vi.fn(() => Promise.resolve({ frame: "f1", expires_at: "2026-11-14T12:00:00Z", label: { class: "public" as const, readers: [] } }));
    await frameSource({ createFrame }, "purchase-requests", "r1", "7")();
    expect(createFrame).toHaveBeenCalledWith("purchase-requests", "r1", "7");
  });
});
