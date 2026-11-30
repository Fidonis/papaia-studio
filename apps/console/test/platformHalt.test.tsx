import { screen, waitFor } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { PlatformHaltNotice } from "../src/layout/PlatformHaltNotice";
import { axe, LAUNCH, renderApp, renderWithProviders, SESSION } from "./utils";

describe("PlatformHaltNotice", () => {
  it("shows the gateway's fixed notice while the platform halt is active", async () => {
    const { container, calls } = renderWithProviders(<PlatformHaltNotice />, {
      routes: { "GET /gw/v1/halt": { active: true, message_key: "gateway.platform_halt" } },
    });
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Platform emergency halt");
    expect(alert).toHaveTextContent(/^Platform emergency haltThe platform is stopped by an emergency halt\./u);
    expect(calls.some((c) => c.url.endsWith("/gw/v1/halt"))).toBe(true);
    expect(await axe(container)).toHaveNoViolations();
  });

  it("shows nothing without a halt or when the flag cannot be read", async () => {
    const inactive = renderWithProviders(<PlatformHaltNotice />, {
      routes: { "GET /gw/v1/halt": { active: false, message_key: "gateway.platform_halt" } },
    });
    await waitFor(() => { expect(inactive.calls.some((c) => c.url.endsWith("/gw/v1/halt"))).toBe(true); });
    expect(screen.queryByRole("alert")).toBeNull();
    inactive.unmount();
    // No answer (older gateway, outage): no notice; the gateway still enforces the halt.
    const missing = renderWithProviders(<PlatformHaltNotice />);
    await waitFor(() => { expect(missing.calls.some((c) => c.url.endsWith("/gw/v1/halt"))).toBe(true); });
    expect(screen.queryByRole("alert")).toBeNull();
  });
});

/** The routes outside the shell layout, where people run apps (PLT-61-A1, Ä-39). */
describe("platform halt notice outside the shell", () => {
  const HALT = { "GET /gw/v1/halt": { active: true, message_key: "gateway.platform_halt" } };
  const KIOSK_SESSION = { ...SESSION, kiosk: { device_name: "Hall 3", idle_seconds: 300, max_session_minutes: 60 } };

  async function expectNotice(): Promise<void> {
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent(/^Platform emergency haltThe platform is stopped by an emergency halt\./u);
  }

  it("shows the notice above a running app and keeps the app frame", async () => {
    renderApp("/a/purchase-requests", { routes: { ...HALT, "GET /api/v1/apps/purchase-requests/launch": LAUNCH } });
    await expectNotice();
    expect(await screen.findByTitle("App: Purchase requests")).toBeInTheDocument();
  });

  it("shows the notice on a Flow task served by an app", async () => {
    renderApp("/tasks/7", {
      routes: {
        ...HALT,
        "GET /gw/v1/tasks/7": { task_id: "7", kind: "approval", state: "open", app_slug: "purchase-requests", min_release: 2 },
        "GET /api/v1/apps/purchase-requests/launch": LAUNCH,
      },
    });
    await expectNotice();
    expect(await screen.findByTitle("App: Purchase requests")).toBeInTheDocument();
  });

  it("shows the notice on the kiosk start page", async () => {
    const { container } = renderApp("/kiosk", {
      session: KIOSK_SESSION,
      routes: { ...HALT, "GET /api/v1/apps/catalog": { items: [], next_page_token: null } },
    });
    await expectNotice();
    expect(screen.getByRole("heading", { level: 1, name: "Hall 3" })).toBeInTheDocument();
    expect(await axe(container)).toHaveNoViolations();
  });

  it("does not show the notice on the runner without a halt", async () => {
    const { calls } = renderApp("/a/purchase-requests", {
      routes: { "GET /gw/v1/halt": { active: false, message_key: "gateway.platform_halt" }, "GET /api/v1/apps/purchase-requests/launch": LAUNCH },
    });
    expect(await screen.findByTitle("App: Purchase requests")).toBeInTheDocument();
    await waitFor(() => { expect(calls.some((c) => c.url.endsWith("/gw/v1/halt"))).toBe(true); });
    expect(screen.queryByRole("alert")).toBeNull();
  });
});
