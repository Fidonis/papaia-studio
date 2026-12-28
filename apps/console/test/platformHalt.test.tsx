import { act, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { describeState } from "../src/api/codeList";
import { ApiError } from "../src/api/http";
import { createTranslator } from "../src/i18n";
import { HALT_POLL_MS, PlatformHaltNotice } from "../src/layout/PlatformHaltNotice";
import { axe, json, LAUNCH, renderApp, renderWithProviders, SESSION } from "./utils";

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

const FREE = { active: false, message_key: "gateway.platform_halt", update: false, update_message_key: "gateway.platform_update" };
const UPDATE = { ...FREE, update: true };
const UPDATE_TEXT = "The platform is being updated. You can go on reading; saving will be possible again shortly.";
const UPDATE_TEXT_DE = "Die Plattform wird gerade aktualisiert. Lesen geht weiter; Speichern ist in Kürze wieder möglich.";

describe("notice of a platform update (ADR-0100)", () => {
  it("is quiet: one polite line without a title", async () => {
    const { container } = renderWithProviders(<PlatformHaltNotice />, { routes: { "GET /gw/v1/halt": UPDATE } });
    const notice = (await screen.findByText(UPDATE_TEXT)).closest(".alert");
    expect(notice).toHaveAttribute("role", "status");
    expect(notice).toHaveTextContent(new RegExp(`^${UPDATE_TEXT}$`, "u"));
    expect(notice).toHaveAttribute("data-pk-tone", "info");
    expect(screen.queryByRole("alert")).toBeNull();
    expect(await axe(container)).toHaveNoViolations();
  });

  it("gives way to the halt", async () => {
    renderWithProviders(<PlatformHaltNotice />, { routes: { "GET /gw/v1/halt": { ...UPDATE, active: true } } });
    expect(await screen.findByRole("alert")).toHaveTextContent("Platform emergency halt");
    expect(screen.queryByText(UPDATE_TEXT)).toBeNull();
  });

  it("tells a refused write in the same words, in both languages", () => {
    const refused = new ApiError(503, { status: 503, code: "platform_update", module_code: "STUDIO-HALT-003", message_key: "gateway.platform_update" });
    for (const [locale, text] of [["en", UPDATE_TEXT], ["de", UPDATE_TEXT_DE]] as const) {
      const shown = describeState(createTranslator(locale), refused, { triggered: true, fallbackReference: "ref" });
      expect(shown).toMatchObject({ what: text, stateCase: "maintenance", retryable: true });
    }
  });

  describe("around a running app", () => {
    beforeEach(() => {
      vi.useFakeTimers({ shouldAdvanceTime: true });
    });
    afterEach(() => {
      vi.useRealTimers();
    });

    it("comes and goes with the next question and keeps the app's frame", async () => {
      let flags = FREE;
      renderApp("/a/purchase-requests", { routes: { "GET /gw/v1/halt": () => json(flags), "GET /api/v1/apps/purchase-requests/launch": LAUNCH } });
      const frame = await screen.findByTitle("App: Purchase requests");
      expect(screen.queryByText(UPDATE_TEXT)).toBeNull();
      for (const [next, shown] of [[UPDATE, true], [FREE, false]] as const) {
        flags = next;
        await act(() => vi.advanceTimersByTimeAsync(HALT_POLL_MS));
        await waitFor(() => {
          expect(screen.queryByText(UPDATE_TEXT) !== null).toBe(shown);
        });
        expect(screen.getByTitle("App: Purchase requests")).toBe(frame);
      }
    });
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
