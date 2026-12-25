/** An open app learns of its stop without a call of its own, and never of one that is not there. */
import { act, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { APP_STOP_POLL_MS } from "../../src/features/runner/appStop";
import { json, LAUNCH, renderApp } from "../utils";

const FLAGS = { active: false, message_key: "gateway.platform_halt", update: false, update_message_key: "gateway.platform_update" };
const STOPPED_LAUNCH = { ...LAUNCH, bundle_path: null, killed: { level: "app", support_code: "KS-1", since: "2026-12-26T08:00:00Z" } };
const FRAME = "App: Purchase requests";
const NOTICE = "Purchase requests is paused";

let stopped: boolean | null | undefined;
let answer: () => Response | Promise<Response>;
let launch: unknown;
let visibility: DocumentVisibilityState;

beforeEach(() => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  stopped = false;
  launch = LAUNCH;
  visibility = "visible";
  answer = () => json({ ...FLAGS, ...(stopped === undefined ? {} : { app_stopped: stopped }) });
  vi.spyOn(document, "visibilityState", "get").mockImplementation(() => visibility);
});
afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
});

async function open(path = "/a/purchase-requests") {
  const view = renderApp(path, {
    routes: {
      "GET /gw/v1/halt": (request: { url: string }) => (request.url.includes("?") ? answer() : json(FLAGS)),
      "GET /api/v1/apps/purchase-requests/launch": () => json(launch),
    },
  });
  await screen.findByTitle(FRAME);
  const asked = (): string[] => view.calls.filter((c) => c.url.startsWith("/gw/v1/halt")).map((c) => c.url);
  await waitFor(() => { expect(asked().some((url) => url.includes("?"))).toBe(true); });
  return { ...view, asked };
}

const wait = (ms: number): Promise<unknown> => act(() => vi.advanceTimersByTimeAsync(ms));

describe("stop of an open app", () => {
  it.each(["/a/purchase-requests", "/a/purchase-requests?view=display"])("replaces the app within one interval: %s", async (path) => {
    const { asked, calls } = await open(path);
    expect(asked()).toContain("/gw/v1/halt?app_id=app-123&app_slug=purchase-requests&version=rel-7");
    stopped = true;
    await wait(APP_STOP_POLL_MS);
    expect(await screen.findByRole("heading", { name: NOTICE })).toHaveFocus();
    expect(screen.queryByTitle(FRAME)).toBeNull();
    // The app itself called nothing.
    expect(calls.some((c) => c.url.endsWith("/rpc"))).toBe(false);
  });

  it("asks once per interval, also for the notice of the platform", async () => {
    const { asked } = await open();
    await wait(100);
    const before = asked().length;
    await wait(12 * APP_STOP_POLL_MS);
    const later = asked().slice(before);
    expect(later.length).toBeGreaterThanOrEqual(11);
    expect(later.length).toBeLessThanOrEqual(12);
    expect(later.every((url) => url.includes("?"))).toBe(true);
  });

  it("still shows the platform halt through its own question", async () => {
    await open();
    answer = () => json({ ...FLAGS, active: true, app_stopped: false });
    await wait(APP_STOP_POLL_MS);
    expect(await screen.findByText("Platform emergency halt")).toBeInTheDocument();
    expect(screen.getByTitle(FRAME)).toBeInTheDocument();
  });

  it("claims no stop when the question fails or the gateway does not know", async () => {
    await open();
    const frame = screen.getByTitle(FRAME);
    for (const failure of [
      () => Promise.reject(new TypeError("network")),
      () => json({ title: "Bad gateway" }, 502),
      () => json({ error: { code: "rate_limited" } }, 429),
      () => json({ ...FLAGS, app_stopped: null }),
      () => json(FLAGS),
    ]) {
      answer = failure;
      await wait(3 * APP_STOP_POLL_MS);
      expect(screen.queryByRole("heading", { name: NOTICE })).toBeNull();
      expect(screen.getByTitle(FRAME)).toBe(frame);
    }
    // The next good answer counts again.
    answer = () => json({ ...FLAGS, app_stopped: true });
    await wait(4 * APP_STOP_POLL_MS);
    expect(await screen.findByRole("heading", { name: NOTICE })).toBeInTheDocument();
  });

  it("asks nothing in a hidden tab and at once when it is back", async () => {
    const { asked } = await open();
    visibility = "hidden";
    act(() => { window.dispatchEvent(new Event("visibilitychange")); });
    await wait(100);
    const before = asked().length;
    stopped = true;
    await wait(10 * APP_STOP_POLL_MS);
    expect(asked()).toHaveLength(before);
    visibility = "visible";
    act(() => { window.dispatchEvent(new Event("visibilitychange")); });
    await wait(100);
    expect(await screen.findByRole("heading", { name: NOTICE })).toBeInTheDocument();
  });

  it("opens the app again on a display once the stop is lifted", async () => {
    await open("/a/purchase-requests?view=display");
    stopped = true;
    launch = STOPPED_LAUNCH;
    await wait(APP_STOP_POLL_MS);
    await screen.findByRole("heading", { name: NOTICE });
    // Lifted at the gateway while the launch still refuses: tried again, not given up.
    stopped = false;
    await wait(APP_STOP_POLL_MS);
    expect(screen.getByRole("heading", { name: NOTICE })).toBeInTheDocument();
    launch = LAUNCH;
    await wait(31_000);
    expect(await screen.findByTitle(FRAME)).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: NOTICE })).toBeNull();
  });

  it("leaves the notice where a person reads it and stops asking for the app", async () => {
    const { asked } = await open();
    stopped = true;
    await wait(APP_STOP_POLL_MS);
    await screen.findByRole("heading", { name: NOTICE });
    const before = asked().filter((url) => url.includes("?")).length;
    stopped = false;
    await wait(6 * APP_STOP_POLL_MS);
    expect(asked().filter((url) => url.includes("?"))).toHaveLength(before);
    expect(screen.getByRole("heading", { name: NOTICE })).toBeInTheDocument();
  });
});
