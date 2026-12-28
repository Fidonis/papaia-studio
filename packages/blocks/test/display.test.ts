/** Display apps: rotation, clock, refresh and a clear sign when figures are old (ADR-0089). */
import type { StudioClient } from "@papaia-studio/sdk";
import axe from "axe-core";
import { afterEach, beforeEach, describe, expect, it, vi, type MockInstance } from "vitest";

import { bootBlockApp, renderApp, sampleClient, type AppHandle, type Display, type ScreensV1 } from "../src/index.js";
import { flush } from "./helpers.js";

const APP: ScreensV1 = {
  version: 1,
  sources: { a: { kind: "view", view: "a" }, b: { kind: "view", view: "b" } },
  screens: [
    { id: "one", title: "One", blocks: [{ id: "k", type: "kpi", source: "a", label: "Orders" }] },
    { id: "two", title: "Two", blocks: [{ id: "t", type: "table", source: "b", title: "List", search: true }] },
    { id: "three", title: "Three", blocks: [{ id: "x", type: "text", text: "Hello" }] },
  ],
};
const START = new Date(2026, 4, 20, 9, 59, 30);

let root: HTMLElement;
let handle: AppHandle | undefined;
let client: StudioClient;
let hidden = false;
let online = true;
let down = false;

beforeEach(() => {
  hidden = false;
  online = true;
  down = false;
  vi.useFakeTimers({ now: START, toFake: ["setInterval", "clearInterval", "Date"] });
  vi.spyOn(document, "hidden", "get").mockImplementation(() => hidden);
  vi.spyOn(navigator, "onLine", "get").mockImplementation(() => online);
  root = document.createElement("div");
  document.body.replaceChildren(root);
});
afterEach(() => {
  handle?.destroy();
  handle = undefined;
  vi.useRealTimers();
  vi.unstubAllGlobals();
  delete document.documentElement.dataset["theme"];
});

async function mount(display: Display | undefined, app: ScreensV1 = APP): Promise<MockInstance<StudioClient["data"]["view"]>> {
  client = sampleClient(app);
  const view = vi.spyOn(client.data, "view").mockImplementation(() => (down ? Promise.reject(Object.assign(new Error("x"), { code: "transport_error" })) : Promise.resolve({ rows: [{ n: 1 }] } as never)));
  handle = renderApp(root, display === undefined ? app : { ...app, display }, { client, locale: "en" });
  await flush();
  return view;
}
async function pass(seconds: number): Promise<void> {
  for (let i = 0; i < seconds; i += 1) {
    vi.advanceTimersByTime(1000);
    if (i % 10 === 9) await flush(2);
  }
  await flush();
}
const title = (): string | undefined => root.querySelector(".pb-title")?.textContent;
const problem = (): string => root.querySelector(".pb-display-problem")?.textContent ?? "";
const button = (name: string): HTMLButtonElement => {
  const found = [...root.querySelectorAll("button")].find((b) => (b.getAttribute("aria-label") ?? b.textContent).trim() === name);
  if (found === undefined) throw new Error(`no button "${name}"`);
  return found;
};
async function key(name: string, target: EventTarget = document, init: KeyboardEventInit = {}): Promise<void> {
  target.dispatchEvent(new KeyboardEvent("keydown", { key: name, bubbles: true, cancelable: true, ...init }));
  await flush();
}

describe("rotation", () => {
  it("changes the screen after rotateSeconds, starts over at the end and can be stopped", async () => {
    await mount({ rotateSeconds: 10 });
    await pass(9);
    expect(title()).toBe("One");
    await pass(1);
    expect(title()).toBe("Two");
    await pass(20);
    expect(title()).toBe("One");
    button("Stop changing screens").click();
    await flush();
    await pass(30);
    expect(title()).toBe("One");
    button("Change screens automatically").click();
    await flush();
    await pass(10);
    expect(title()).toBe("Two");
  });

  it("arrow keys turn the page and give it its full time; not inside controls", async () => {
    await mount({ rotateSeconds: 10 });
    await pass(8);
    await key("ArrowRight");
    expect(title()).toBe("Two");
    await pass(8);
    expect(title()).toBe("Two");
    const search = root.querySelector("input");
    if (search === null) throw new Error("no search field");
    await key("ArrowRight", search);
    await key("ArrowRight", document, { altKey: true });
    await key("a");
    expect(title()).toBe("Two");
    await key("ArrowLeft");
    await key("ArrowLeft");
    expect(title()).toBe("Three");
    button("Next screen").click();
    await flush();
    expect(title()).toBe("One");
  });

  it("waits while someone uses the screen with the keyboard", async () => {
    await mount({ rotateSeconds: 10 });
    await key("ArrowRight");
    root.querySelector("input")?.focus();
    await pass(30);
    expect(title()).toBe("Two");
    (document.activeElement as HTMLElement).blur();
    await pass(1);
    expect(title()).toBe("Three");
  });

  it("does not start by itself for people who prefer less motion", async () => {
    vi.stubGlobal("matchMedia", () => ({ matches: true }));
    await mount({ rotateSeconds: 10 });
    await pass(30);
    expect(title()).toBe("One");
    button("Change screens automatically").click();
    await flush();
    await pass(10);
    expect(title()).toBe("Two");
  });

  it("has no rotation without rotateSeconds and no buttons for one screen", async () => {
    await mount({});
    await pass(60);
    expect(title()).toBe("One");
    expect(() => button("Stop changing screens")).toThrow();
    handle?.destroy();
    await mount({ rotateSeconds: 10 }, { ...APP, screens: APP.screens.slice(0, 1) });
    expect(root.querySelector(".pb-display-controls")).toBeNull();
  });
});

describe("clock and refresh", () => {
  it("shows the time of day and the time of the figures", async () => {
    const view = await mount({ refreshSeconds: 60 });
    expect(root.querySelector(".pb-display-time")?.textContent).toBe("09:59");
    expect(root.querySelector(".pb-display-as-of")?.textContent).toBe("As of: 09:59");
    await pass(31);
    expect(root.querySelector(".pb-display-time")?.textContent).toBe("10:00");
    expect(root.querySelector(".pb-display-as-of")?.textContent).toBe("As of: 09:59");
    expect(view).toHaveBeenCalledTimes(1);
    await pass(29);
    expect(view).toHaveBeenCalledTimes(2);
    expect(root.querySelector(".pb-display-as-of")?.textContent).toBe("As of: 10:00");
    expect(problem()).toBe("");
    handle?.destroy();
    await mount({ clock: false });
    expect(root.querySelector(".pb-display-clock")).toBeNull();
  });

  it("pauses while hidden and reads at once when it is shown again", async () => {
    const view = await mount({ refreshSeconds: 60 });
    hidden = true;
    await pass(200);
    expect(view).toHaveBeenCalledTimes(1);
    hidden = false;
    document.dispatchEvent(new Event("visibilitychange"));
    await flush();
    expect(view).toHaveBeenCalledTimes(2);
  });

  it("says that figures are old after a failure, tries sooner and recovers", async () => {
    const view = await mount({ refreshSeconds: 600 });
    down = true;
    await pass(600);
    expect(view).toHaveBeenCalledTimes(2);
    expect(problem()).toContain("These figures are not up to date. Last complete data: 09:59. The display keeps trying by itself.");
    expect(root.querySelector(".pb-kpi-value")).toBeNull();
    down = false;
    await pass(60);
    expect(view).toHaveBeenCalledTimes(3);
    expect(problem()).toBe("");
    expect(root.querySelector(".pb-kpi-value")?.textContent).toBe("1");
  });

  it("says so when the first load fails", async () => {
    down = true;
    await mount({});
    expect(problem()).toContain("could not be loaded completely yet");
    expect(root.querySelector(".pb-display-as-of")).toBeNull();
  });

  it("shows a lost network at once and reads again when it is back", async () => {
    const view = await mount({ refreshSeconds: 60 });
    online = false;
    window.dispatchEvent(new Event("offline"));
    await flush();
    expect(problem()).toContain("There is no network connection.");
    await pass(120);
    expect(view).toHaveBeenCalledTimes(1);
    online = true;
    window.dispatchEvent(new Event("online"));
    await flush();
    expect(view).toHaveBeenCalledTimes(2);
    expect(problem()).toBe("");
  });

  it("does not start a second refresh while one runs, and calls hanging figures old", async () => {
    const view = await mount({ refreshSeconds: 30 });
    view.mockImplementation(() => new Promise<never>(() => undefined));
    await pass(80);
    expect(view).toHaveBeenCalledTimes(2);
    expect(problem()).toBe("");
    await pass(20);
    expect(problem()).toContain("not up to date");
  });

  it("stops after the kill switch", async () => {
    const view = await mount({ refreshSeconds: 30, rotateSeconds: 10 });
    down = true;
    view.mockImplementation(() => Promise.reject(Object.assign(new Error("x"), { code: "killed" })));
    await pass(30);
    const calls = view.mock.calls.length;
    expect(root.querySelector(".pb-banner")?.textContent).toContain("switched off");
    const shown = title();
    await pass(60);
    expect([view.mock.calls.length, title()]).toEqual([calls, shown]);
  });
});

describe("look", () => {
  it("the builder shows the layout of the display, standing still", async () => {
    const screens: ScreensV1 = { ...APP, display: { rotateSeconds: 10 } };
    handle = renderApp(root, screens, { client: sampleClient(screens), locale: "en", editor: {} });
    await flush();
    expect(root.querySelector(".pb-app")?.className).toContain("pb-display");
    expect(root.querySelector(".pb-display-time")).not.toBeNull();
    expect(root.querySelector(".pb-display-problem p")).toBeNull();
    await pass(30);
    expect(title()).toBe("One");
    expect([...root.querySelectorAll(".pb-display-controls button")].map((b) => b.getAttribute("aria-label"))).toEqual(["Previous screen", "Next screen"]);
  });

  it("fills the screen, without navigation and refresh bar, and is accessible", async () => {
    await mount({ rotateSeconds: 30 });
    expect(root.querySelector(".pb-app")?.classList.contains("pb-display")).toBe(true);
    expect([root.querySelector(".pb-nav"), root.querySelector(".pb-data-bar")]).toEqual([null, null]);
    vi.useRealTimers();
    const { violations } = await axe.run(root, { rules: { "color-contrast": { enabled: false } } });
    expect(violations.map((v) => v.id)).toEqual([]);
  });

  it("takes the colours the app names", async () => {
    handle = await bootBlockApp({ root, client: sampleClient(APP), screens: { ...APP, display: { theme: "dark" } } });
    expect(document.documentElement.dataset["theme"]).toBe("dark");
    handle.destroy();
    delete document.documentElement.dataset["theme"];
    handle = await bootBlockApp({ root, client: sampleClient(APP), screens: { ...APP, display: {} } });
    expect(document.documentElement.dataset["theme"]).toBeUndefined();
  });
});

describe("refresh bar of other apps", () => {
  it("shows the time and what could not be refreshed, and pauses while hidden", async () => {
    const view = await mount(undefined);
    const bar = (): string => root.querySelector(".pb-data-bar")?.textContent ?? "";
    expect(bar()).toContain("As of: 20 May 2026, 09:59");
    const select = root.querySelector<HTMLSelectElement>(".pb-data-auto");
    if (select === null) throw new Error("no interval");
    select.value = "60";
    select.dispatchEvent(new Event("change", { bubbles: true }));
    await flush();
    hidden = true;
    await pass(180);
    expect(view).toHaveBeenCalledTimes(1);
    hidden = false;
    document.dispatchEvent(new Event("visibilitychange"));
    await flush();
    expect(view).toHaveBeenCalledTimes(2);
    down = true;
    button("Refresh").click();
    await flush();
    expect(bar()).toContain("Not everything could be refreshed.");
  });

  it("is missing where nothing is read", async () => {
    await mount(undefined, { version: 1, screens: APP.screens.slice(2) });
    expect(root.querySelector(".pb-data-bar")).toBeNull();
  });
});
