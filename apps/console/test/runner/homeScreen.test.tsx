/** One app on the home screen (ADR-0105): links of the document, the browser's offer, the guides and the QR code. */
import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, onTestFinished, vi } from "vitest";

import type { AppLaunch } from "../../src/api/types";
import { qrPath } from "../../src/components/QrCode";
import { COMPACT_QUERY } from "../../src/features/runner/FrameBar";
import { withViewportFit } from "../../src/features/runner/displayView";
import { HOME_SCREEN_GROUNDS, homeScreenWay } from "../../src/features/runner/homeScreen";
import { RunnerView } from "../../src/features/runner/RunnerPage";
import { axe, FakeWindow, inKitFrame, LAUNCH, renderWithProviders } from "../utils";

const IPHONE = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_7 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/26.0 Mobile/15E148 Safari/604.1";
const IPHONE_CHAT = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_7 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Mobile/15E148";
const IPAD = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/26.0 Safari/605.1.15";
const PIXEL = "Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/143.0.0.0 Mobile Safari/537.36";
const PIXEL_CHAT = "Mozilla/5.0 (Linux; Android 16; Pixel 7; wv) AppleWebKit/537.36 (KHTML, like Gecko) Version/4.0 Chrome/143.0.0.0 Mobile Safari/537.36";

function open(launch: AppLaunch = LAUNCH) {
  return renderWithProviders(<RunnerView launch={launch} messageTarget={new FakeWindow()} />, { pattern: "/a/:slug/*", path: "/a/purchase-requests" });
}

function phone(): void {
  vi.stubGlobal("matchMedia", (query: string) => ({ matches: query === COMPACT_QUERY, media: query, addEventListener: () => undefined, removeEventListener: () => undefined }));
}

function browser(userAgent: string): void {
  vi.spyOn(navigator, "userAgent", "get").mockReturnValue(userAgent);
}

const manifestLinks = () => [...document.head.querySelectorAll('link[rel="manifest"]')];

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("links of the document", () => {
  it("name the app only while it is open, and the manifest's address says what it holds", async () => {
    const page = document.createElement("link");
    page.rel = "manifest";
    page.href = "/manifest.webmanifest";
    document.head.append(page);
    const { unmount } = open();
    await screen.findByTitle("App: Purchase requests");
    const [link, ...more] = manifestLinks();
    expect(more).toEqual([]);
    const href = new URL(link?.getAttribute("href") ?? "", "https://studio.example.com");
    expect(href.pathname).toBe("/gw/v1/home-screen-manifest");
    expect(Object.fromEntries(href.searchParams)).toEqual({ app: "app-123", slug: LAUNCH.slug, name: "Purchases", icon: "inbox", color: "teal" });
    // WebKit reads it without the session anyway (ADR-0115); the answer is the same for everyone.
    expect(link?.hasAttribute("crossorigin")).toBe(false);
    expect(document.head.querySelector('link[rel="apple-touch-icon"]')?.getAttribute("href")).toBe("/gw/v1/home-screen-icons/inbox-teal-180.png");
    expect(document.head.querySelector('meta[name="apple-mobile-web-app-title"]')?.getAttribute("content")).toBe("Purchases");
    expect(document.head.querySelector('meta[name="apple-mobile-web-app-capable"]')?.getAttribute("content")).toBe("yes");
    expect(document.head.querySelector('meta[name="mobile-web-app-capable"]')?.getAttribute("content")).toBe("yes");
    expect(document.head.querySelector('meta[name="apple-mobile-web-app-status-bar-style"]')?.getAttribute("content")).toBe("default");
    // The bar above the app has the colour of its symbol, as the manifest's theme colour.
    expect([...document.head.querySelectorAll('meta[name="theme-color"]')].map((meta) => meta.getAttribute("content"))).toEqual([HOME_SCREEN_GROUNDS["teal"]]);
    unmount();
    expect(document.head.querySelector('meta[name="mobile-web-app-capable"]')).toBeNull();
    expect(document.head.querySelector('meta[name="theme-color"]')).toBeNull();
    expect(manifestLinks()).toEqual([page]);
    expect(document.head.querySelector('meta[name="apple-mobile-web-app-title"]')).toBeNull();
    page.remove();
  });

  it("are missing for a stopped app", async () => {
    open({ ...LAUNCH, killed: { level: "app", support_code: "KS-1", since: "2026-12-01T00:00:00Z" } });
    await screen.findByText(/KS-1/u);
    expect(manifestLinks()).toEqual([]);
    expect(screen.queryByRole("button", { name: "Save as an app on the phone" })).toBeNull();
  });
});

describe("the screen of a phone", () => {
  it("is used up to its edges only while the phone view hides the frame's header", async () => {
    const viewport = document.createElement("meta");
    viewport.name = "viewport";
    viewport.content = "width=device-width, initial-scale=1";
    document.head.append(viewport);
    onTestFinished(() => {
      viewport.remove();
    });
    phone();
    const { unmount } = open();
    await screen.findByTitle("App: Purchase requests");
    await waitFor(() => {
      expect(viewport.content).toBe("width=device-width, initial-scale=1, viewport-fit=cover");
    });
    expect(document.head.querySelectorAll('meta[name="viewport"]')).toHaveLength(1);
    unmount();
    expect(viewport.content).toBe("width=device-width, initial-scale=1");
  });

  it("keeps every other value of the viewport", () => {
    expect(withViewportFit("width=device-width,initial-scale=1,viewport-fit=contain")).toBe("width=device-width, initial-scale=1, viewport-fit=cover");
    expect(withViewportFit("")).toBe("viewport-fit=cover");
  });
});

describe("the way to the home screen", () => {
  it.each([
    [IPHONE, 5, "ios"],
    [IPHONE_CHAT, 5, "embedded"],
    [IPAD, 5, "ios"],
    [IPAD, 0, "desktop"],
    [PIXEL, 5, "android"],
    [PIXEL_CHAT, 5, "embedded"],
  ])("is judged by the browser (%#)", (name, touch, way) => {
    expect(homeScreenWay(name, touch)).toBe(way);
  });

  it("shows a QR code and the address on a computer", async () => {
    open();
    await userEvent.click(await screen.findByRole("button", { name: "Save as an app on the phone" }));
    const dialog = await screen.findByRole("dialog", { name: "App on the phone" });
    const address = `${window.location.origin}/a/purchase-requests/`;
    expect(within(dialog).getByRole("img", { name: `QR code with the address ${address}` })).toBeInTheDocument();
    expect(within(dialog).getByText(address)).toBeInTheDocument();
    expect(within(dialog).getByText(/does not open offline/u)).toBeInTheDocument();
    expect(await axe(dialog)).toHaveNoViolations();
  });

  it("explains the steps on an iPhone and says that one signs in again", async () => {
    phone();
    browser(IPHONE);
    open();
    await userEvent.click(await screen.findByRole("button", { name: /^Details/u }));
    await userEvent.click(await screen.findByRole("button", { name: "Save as an app on the phone" }));
    const dialog = await screen.findByRole("dialog", { name: "App on the phone" });
    expect(within(dialog).getAllByRole("listitem")).toHaveLength(3);
    expect(within(dialog).getByText(/you sign in once more/u)).toBeInTheDocument();
    expect(within(dialog).queryByRole("button", { name: "Install" })).toBeNull();
  });

  it("says plainly that it does not work inside another app", async () => {
    phone();
    browser(IPHONE_CHAT);
    open();
    await userEvent.click(await screen.findByRole("button", { name: /^Details/u }));
    await userEvent.click(await screen.findByRole("button", { name: "Save as an app on the phone" }));
    expect(await screen.findByText(/It does not work from here/u)).toBeInTheDocument();
    expect(screen.queryByRole("list", { name: "" })).toBeNull();
  });

  it("uses the browser's own offer once, and falls back to the menu when it was declined", async () => {
    phone();
    browser(PIXEL);
    open();
    await userEvent.click(await screen.findByRole("button", { name: /^Details/u }));
    const prompt = vi.fn(() => Promise.resolve());
    const event = Object.assign(new Event("beforeinstallprompt", { cancelable: true }), { prompt, userChoice: Promise.resolve({ outcome: "dismissed" as const }) });
    act(() => {
      window.dispatchEvent(event);
    });
    expect(event.defaultPrevented).toBe(true);
    await userEvent.click(await screen.findByRole("button", { name: "Save as an app on the phone" }));
    await userEvent.click(await screen.findByRole("button", { name: "Install" }));
    expect(prompt).toHaveBeenCalledOnce();
    expect(await screen.findByText(/The app was not added/u)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Install" })).toBeNull();
    act(() => {
      window.dispatchEvent(new Event("appinstalled"));
    });
    expect(await screen.findByText(/“Purchases” is installed/u)).toBeInTheDocument();
  });

  it("offers nothing when the app already runs from the home screen", async () => {
    vi.stubGlobal("matchMedia", (query: string) => ({ matches: query === "(display-mode: standalone)", media: query, addEventListener: () => undefined, removeEventListener: () => undefined }));
    open();
    await screen.findByTitle("App: Purchase requests");
    expect(screen.queryByRole("button", { name: "Save as an app on the phone" })).toBeNull();
  });
});

describe("the page on a phone", () => {
  it("gives the app the whole page; its name is then the heading of the bar", async () => {
    phone();
    const restore = inKitFrame({ lang: "en", theme: null });
    const { unmount } = open();
    await waitFor(() => {
      expect(document.documentElement.getAttribute("data-studio-view")).toBe("phone");
    });
    expect(await screen.findByRole("heading", { level: 1, name: "Purchase requests" })).toBeInTheDocument();
    unmount();
    expect(document.documentElement.hasAttribute("data-studio-view")).toBe(false);
    restore();
  });
});

describe("QR code", () => {
  it("has the three finder patterns and a quiet zone of four modules", () => {
    const { path, side } = qrPath("https://studio.example/a/orders/");
    const dark = new Set<string>();
    for (const [, x, y, width] of path.matchAll(/M(\d+) (\d+)h(\d+)v1/gu)) for (let i = 0; i < Number(width); i += 1) dark.add(`${String(Number(x) + i)},${String(y)}`);
    const row = (y: number, x: number) => Array.from({ length: 7 }, (_, i) => (dark.has(`${String(x + i)},${String(y)}`) ? "#" : ".")).join("");
    for (const [x, y] of [[4, 4], [side - 11, 4], [4, side - 11]] as const) {
      expect(row(y, x)).toBe("#######");
      expect(row(y + 1, x)).toBe("#.....#");
      expect(row(y + 3, x)).toBe("#.###.#");
    }
    expect([...dark].every((m) => m.split(",").every((n) => Number(n) >= 4 && Number(n) < side - 4))).toBe(true);
  });
});
