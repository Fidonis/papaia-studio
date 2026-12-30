/** The shell's display view (ADR-0089): `?view=display`, the way out, wake lock, full screen, session end. */
import { act, renderHook, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi, onTestFinished } from "vitest";

import type { Session } from "../../src/api/types";
import { useSelfRetry, VIEW_ATTRIBUTE } from "../../src/features/runner/displayView";
import { readView, withView } from "../../src/features/runner/frame";
import { RunnerView } from "../../src/features/runner/RunnerPage";
import { axe, FakeWindow, json, LAUNCH, nextMessage, renderApp, renderWithProviders, SESSION } from "../utils";

const HALT = { "GET /gw/v1/halt": { active: false, message_key: "gateway.platform_halt" } };
const LAUNCH_ROUTE = Object.fromEntries(["app-123", "purchase-requests"].flatMap((ref) => [[`GET /api/v1/apps/${ref}/launch`, LAUNCH], [`GET /gw/v1/apps/${ref}/launch`, LAUNCH]]));

class Lock extends EventTarget {
  release = vi.fn(() => {
    this.dispatchEvent(new Event("release"));
    return Promise.resolve();
  });
}
let locks: Lock[] = [];
const exitFullscreen = vi.fn();
let fullscreen: Element | null = null;
let visibility: DocumentVisibilityState = "visible";

beforeEach(() => {
  locks = [];
  fullscreen = null;
  visibility = "visible";
  vi.spyOn(document, "visibilityState", "get").mockImplementation(() => visibility);
  Object.defineProperty(navigator, "wakeLock", {
    configurable: true,
    value: {
      request: () => {
        const lock = new Lock();
        locks.push(lock);
        return Promise.resolve(lock);
      },
    },
  });
  Object.defineProperty(document, "fullscreenEnabled", { configurable: true, value: true });
  Object.defineProperty(document, "fullscreenElement", { configurable: true, get: () => fullscreen });
  const change = (element: Element | null) => () => {
    fullscreen = element;
    document.dispatchEvent(new Event("fullscreenchange"));
    return Promise.resolve();
  };
  document.documentElement.requestFullscreen = vi.fn(change(document.documentElement));
  exitFullscreen.mockReset().mockImplementation(change(null));
  document.exitFullscreen = exitFullscreen;
});

afterEach(() => {
  for (const [target, name] of [[navigator, "wakeLock"], [document, "fullscreenEnabled"], [document, "fullscreenElement"], [document, "exitFullscreen"], [document.documentElement, "requestFullscreen"]] as const) {
    Reflect.deleteProperty(target, name);
  }
  vi.restoreAllMocks();
});

function mount(path: string, session?: Session) {
  const shell = new FakeWindow();
  return {
    shell,
    ...renderWithProviders(<RunnerView launch={LAUNCH} messageTarget={shell} />, { pattern: "/run/:appId/*", path, routes: HALT, ...(session === undefined ? {} : { session }) }),
  };
}

describe("address of the display view", () => {
  it("reads and removes only the shell's own marker", () => {
    expect(readView("?view=display")).toEqual({ display: true, search: "" });
    expect(readView("?tab=a&view=display")).toEqual({ display: true, search: "?tab=a" });
    expect(readView("?view=list")).toEqual({ display: false, search: "?view=list" });
    expect(readView("")).toEqual({ display: false, search: "" });
  });

  it("adds it for the shell and drops one the app tried to set", () => {
    expect(withView("/", true)).toBe("/?view=display");
    expect(withView("/x?a=1#b?c", true)).toBe("/x?a=1&view=display#b?c");
    expect(withView("/x?view=display&a=1#b", false)).toBe("/x?a=1#b");
  });
});

describe("display view", () => {
  it("replaces the frame bar, marks the document and keeps the marker from the app", async () => {
    mount("/run/app-123?view=display");
    const bar = await screen.findByRole("region", { name: "Display" });
    expect(within(bar).getByRole("heading", { level: 1, name: "Purchase requests" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Report a problem" })).toBeNull();
    // The mark is set by an effect, which can run after the screen is already there.
    await waitFor(() => {
      expect(document.documentElement).toHaveAttribute(VIEW_ATTRIBUTE, "display");
    });
    const iframe = screen.getByTitle<HTMLIFrameElement>("App: Purchase requests");
    expect(new URL(iframe.src).hash).toBe("");
    // The frame itself gets nothing new.
    for (const feature of ["fullscreen", "screen-wake-lock", "microphone", "camera"]) {
      expect(iframe.getAttribute("allow")).toContain(`${feature} 'none'`);
    }
    expect(await axe(bar)).toHaveNoViolations();
  });

  it("opens and ends by button without reloading the app", async () => {
    mount("/run/app-123");
    const iframe = await screen.findByTitle("App: Purchase requests");
    await userEvent.click(screen.getByRole("button", { name: "Show on screen" }));
    expect(await screen.findByRole("region", { name: "Display" })).toBeInTheDocument();
    await waitFor(() => {
      expect(locks).toHaveLength(1);
    });
    await userEvent.click(screen.getByRole("button", { name: "Full screen" }));
    expect(await screen.findByRole("button", { name: "Leave full screen" })).toBeInTheDocument();

    screen.getByRole("button", { name: "Exit display" }).focus();
    await userEvent.keyboard("{Enter}");
    expect(await screen.findByRole("button", { name: "Show on screen" })).toBeInTheDocument();
    expect(screen.getByTitle("App: Purchase requests")).toBe(iframe);
    await waitFor(() => {
      expect(document.documentElement).not.toHaveAttribute(VIEW_ATTRIBUTE);
    });
    expect(exitFullscreen).toHaveBeenCalled();
    expect(locks[0]?.release).toHaveBeenCalled();
  });

  it("gives the arrow keys to the app, but takes the focus from no control", async () => {
    mount("/run/app-123?view=display");
    const iframe = await screen.findByTitle("App: Purchase requests");
    await waitFor(() => {
      expect(document.activeElement).toBe(iframe);
    });
    const exit = screen.getByRole("button", { name: "Exit display" });
    exit.focus();
    iframe.dispatchEvent(new Event("load"));
    expect(document.activeElement).toBe(exit);
    exit.blur();
    iframe.dispatchEvent(new Event("load"));
    expect(document.activeElement).toBe(iframe);
  });

  it("asks again on its own when it cannot be opened, but not after a refusal", () => {
    vi.useFakeTimers();
    try {
      const retry = vi.fn();
      const { rerender, unmount } = renderHook(({ active }) => { useSelfRetry(active, retry); }, { initialProps: { active: true } });
      vi.advanceTimersByTime(61_000);
      expect(retry).toHaveBeenCalledTimes(2);
      rerender({ active: false });
      vi.advanceTimersByTime(61_000);
      expect(retry).toHaveBeenCalledTimes(2);
      unmount();
    } finally {
      vi.useRealTimers();
    }
  });

  it("does not let an app switch the view through its address", async () => {
    const { shell } = mount("/run/app-123");
    const iframe = await screen.findByTitle<HTMLIFrameElement>("App: Purchase requests");
    const { port1, port2 } = new MessageChannel();
    const welcome = nextMessage(port1);
    shell.deliver({ data: { ns: "papaia-studio", type: "hello", protocols: [1], sdk: "test", nonce: iframe.name.slice(3) }, source: iframe.contentWindow, ports: [port2] });
    await welcome;
    const answer = nextMessage(port1);
    port1.postMessage({ ns: "papaia-studio", type: "request", id: "n1", method: "ui.navigate", params: { path: "/list?view=display" } });
    expect(await answer).toMatchObject({ id: "n1", ok: true });
    expect(screen.getByRole("button", { name: "Show on screen" })).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Display" })).toBeNull();
    port1.close();
  });

  it("requests the wake lock again when the page is back, and says when the screen may turn off", async () => {
    mount("/run/app-123?view=display");
    await waitFor(() => {
      expect(locks).toHaveLength(1);
    });
    await waitFor(() => {
      expect(screen.queryByText("The screen may turn off.")).toBeNull();
    });
    visibility = "hidden";
    await act(async () => {
      await locks[0]?.release();
    });
    expect(screen.getByText("The screen may turn off.")).toBeInTheDocument();
    visibility = "visible";
    act(() => {
      document.dispatchEvent(new Event("visibilitychange"));
    });
    await waitFor(() => {
      expect(locks).toHaveLength(2);
    });
  });

  it("says that the figures may be old while there is no connection", async () => {
    let online = true;
    vi.spyOn(navigator, "onLine", "get").mockImplementation(() => online);
    mount("/run/app-123?view=display");
    await screen.findByRole("region", { name: "Display" });
    expect(screen.queryByText(/out of date/u)).toBeNull();
    online = false;
    act(() => {
      window.dispatchEvent(new Event("offline"));
    });
    expect(screen.getByText("No connection. The figures may be out of date.")).toBeInTheDocument();
    online = true;
    act(() => {
      window.dispatchEvent(new Event("online"));
    });
    expect(screen.queryByText(/out of date/u)).toBeNull();
  });

  it("is not offered on a shared terminal", async () => {
    const session = { ...SESSION, kiosk: { device_name: "Hall 1", idle_seconds: 300, max_session_minutes: 60 } } as unknown as Session;
    mount("/run/app-123?view=display", session);
    expect(await screen.findByRole("button", { name: "Switch person" })).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Display" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Show on screen" })).toBeNull();
  });

  it("removes the figures and asks to sign in once the session has ended", async () => {
    // The sign-in screen stands outside the router and reads the address of the page.
    window.history.pushState({}, "", "/run/app-123?view=display");
    onTestFinished(() => {
      window.history.pushState({}, "", "/");
    });
    renderApp("/run/app-123?view=display", { routes: { ...LAUNCH_ROUTE, "GET /gw/v1/halt": () => json({ title: "Unauthorized" }, 401) } });
    expect(await screen.findByRole("link", { name: "Sign in" })).toBeInTheDocument();
    expect(screen.queryByTitle("App: Purchase requests")).toBeNull();
    // Large and alone on the screen, with its own words: a display has no entries to lose.
    expect(screen.getByRole("heading", { name: "Display stopped" })).toBeInTheDocument();
    expect(screen.getByText("Display: app-123")).toBeInTheDocument();
    expect(screen.queryByText(/Entries in apps/u)).toBeNull();
    await waitFor(() => {
      expect(document.documentElement).toHaveAttribute(VIEW_ATTRIBUTE);
    });
  });
});
