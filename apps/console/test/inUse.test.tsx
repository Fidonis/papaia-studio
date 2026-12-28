/** A page that is merely open marks what it asks, so that its session can end (ADR-0111). */
import { act, fireEvent, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { BACKGROUND_HEADER } from "../src/api/http";
import { HALT_POLL_MS } from "../src/layout/PlatformHaltNotice";
import { RunnerView } from "../src/features/runner/RunnerPage";
import { IN_USE_MS, isInUse, noteUse } from "../src/lib/inUse";
import { FakeWindow, json, LAUNCH, nextMessage, renderApp, renderWithProviders, SESSION, sessionWith } from "./utils";

const FLAGS = { active: false, message_key: "gateway.platform_halt", app_stopped: false };
const HEADER = BACKGROUND_HEADER.toLowerCase();

beforeEach(() => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  noteUse();
});
afterEach(() => {
  vi.useRealTimers();
});

const wait = (ms: number): Promise<unknown> => act(() => vi.advanceTimersByTimeAsync(ms));

async function open(path: string, session = SESSION) {
  const view = renderApp(path, {
    session,
    routes: { "GET /gw/v1/halt": () => json(FLAGS), "GET /api/v1/apps/purchase-requests/launch": LAUNCH, "GET /api/v1/me": { tenant: "default" }, "GET /api/v1/killswitches": { items: [], next_page_token: null } },
  });
  /** Marks of the reads sent during `ms`, by path. */
  const during = async (ms: number): Promise<Map<string, (string | undefined)[]>> => {
    const from = view.calls.length;
    await wait(ms);
    const found = new Map<string, (string | undefined)[]>();
    for (const call of view.calls.slice(from).filter((c) => c.method === "GET")) {
      const route = call.url.split("?")[0] ?? "";
      found.set(route, [...(found.get(route) ?? []), call.headers[HEADER]]);
    }
    return found;
  };
  return { ...view, during };
}

describe("a page nobody uses", () => {
  it("asks for the halt less often than input counts", () => {
    expect(HALT_POLL_MS).toBeGreaterThanOrEqual(9_000);
    expect(HALT_POLL_MS).toBeLessThan(11_000);
    expect(IN_USE_MS).toBeGreaterThan(HALT_POLL_MS + 2_000);
  });

  it("marks every read it sends by itself, and none after input", async () => {
    const { during } = await open("/a/purchase-requests");
    await screen.findByTitle("App: Purchase requests");
    await wait(IN_USE_MS + 1_000);
    const idle = await during(5 * HALT_POLL_MS);
    expect(idle.get("/gw/v1/halt")?.length).toBeGreaterThanOrEqual(4);
    expect([...idle.values()].flat().every((mark) => mark === "1")).toBe(true);
    fireEvent.keyDown(document.body, { key: "a" });
    const used = await during(HALT_POLL_MS + 500);
    expect(used.get("/gw/v1/halt")).toContain(undefined);
  });

  it("marks the lists that refresh in the administration too", async () => {
    const { during } = await open("/admin/emergency-stop", sessionWith(["killswitch"], 0));
    await screen.findByText("No emergency stops");
    await wait(IN_USE_MS + 1_000);
    const idle = await during(65_000);
    expect(idle.get("/api/v1/killswitches")?.length).toBeGreaterThanOrEqual(3);
    expect([...idle.values()].flat().every((mark) => mark === "1")).toBe(true);
  });

  it("is never what a display is", async () => {
    const { during } = await open("/a/purchase-requests?view=display");
    await screen.findByRole("region", { name: "Display" });
    await wait(10 * IN_USE_MS);
    const marks = (await during(3 * HALT_POLL_MS)).get("/gw/v1/halt") ?? [];
    expect(marks.length).toBeGreaterThanOrEqual(2);
    expect(marks.every((mark) => mark === undefined)).toBe(true);
  });

  it("is what an untouched kiosk is, so that the server ends it too", async () => {
    const kiosk = { ...SESSION, kiosk: { device_name: "Hall 3", idle_seconds: 600, max_session_minutes: 60 } };
    const { during } = await open("/a/purchase-requests?view=display", kiosk);
    await screen.findByTitle("App: Purchase requests");
    await wait(IN_USE_MS + 1_000);
    const marks = (await during(3 * HALT_POLL_MS)).get("/gw/v1/halt") ?? [];
    expect(marks.length).toBeGreaterThanOrEqual(2);
    expect(marks.every((mark) => mark === "1")).toBe(true);
  });

  it("is not one whose app reports input", async () => {
    const shell = new FakeWindow();
    renderWithProviders(<RunnerView launch={LAUNCH} messageTarget={shell} />, { pattern: "/run/:appId/*", path: "/run/app-123", routes: { "GET /gw/v1/halt": () => json(FLAGS) } });
    const iframe = await screen.findByTitle<HTMLIFrameElement>("App: Purchase requests");
    const { port1, port2 } = new MessageChannel();
    const welcome = nextMessage(port1);
    shell.deliver({ data: { ns: "papaia-studio", type: "hello", protocols: [1], sdk: "test", nonce: iframe.name.slice(3) }, source: iframe.contentWindow, ports: [port2] });
    await welcome;
    await wait(IN_USE_MS + 1_000);
    expect(isInUse()).toBe(false);
    port1.postMessage({ ns: "papaia-studio", type: "activity" });
    await vi.waitFor(() => { expect(isInUse()).toBe(true); });
    port1.close();
  });
});
