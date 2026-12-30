/**
 * Test setup: DOM matchers, axe matcher, and a minimal `<dialog>` polyfill
 * (jsdom does not implement `showModal`). The polyfill mirrors the parts of
 * the HTML spec the console relies on: `open`, `showModal`, `close` and the
 * `cancel` event on Escape.
 */
import "@testing-library/jest-dom/vitest";

import { cleanup } from "@testing-library/react";
import { afterEach, beforeEach, expect } from "vitest";
import * as axeMatchers from "vitest-axe/matchers";

expect.extend(axeMatchers);

// jsdom 31.2 answers media queries for a window of 1024 px. The tests are written for a
// window that answers none; a test that needs an answer stubs `matchMedia` itself.
Reflect.deleteProperty(window, "matchMedia");

// vitest-axe 0.1 augments the legacy `Vi` namespace; augment the current module instead.
declare module "vitest" {
  // The type parameters must match vitest's own declaration.
  // eslint-disable-next-line @typescript-eslint/no-unused-vars
  interface Matchers<R extends void | Promise<void> = void | Promise<void>, T = unknown> {
    toHaveNoViolations: () => R;
  }
}

// The guided tour starts by itself on a first visit of the catalog; page
// tests are not about the tour, so it stays off unless a test turns it on
// (test/features/tour.test.tsx).
beforeEach(() => {
  try {
    window.localStorage.setItem("papaia-studio.tour.autostart", "off");
  } catch {
    // Storage may be unavailable; nothing to turn off then.
  }
});

afterEach(() => {
  cleanup();
  document.cookie.split(";").forEach((c) => {
    const name = c.split("=")[0]?.trim();
    if (name !== undefined && name !== "") document.cookie = `${name}=; expires=Thu, 01 Jan 1970 00:00:00 GMT; path=/`;
  });
  try {
    window.localStorage.clear();
  } catch {
    // Storage may be unavailable; nothing to clean.
  }
});

const proto = HTMLDialogElement.prototype as HTMLDialogElement & { __polyfilled?: boolean };
if (typeof proto.showModal !== "function") {
  Object.defineProperty(proto, "__polyfilled", { value: true });
  proto.showModal = function showModal(this: HTMLDialogElement): void {
    this.setAttribute("open", "");
    this.setAttribute("aria-modal", "true");
  };
  proto.show = function show(this: HTMLDialogElement): void {
    this.setAttribute("open", "");
  };
  proto.close = function close(this: HTMLDialogElement): void {
    this.removeAttribute("open");
    this.removeAttribute("aria-modal");
    this.dispatchEvent(new Event("close"));
  };
  Object.defineProperty(proto, "open", {
    configurable: true,
    get(this: HTMLDialogElement): boolean {
      return this.hasAttribute("open");
    },
  });
  document.addEventListener("keydown", (event) => {
    if (event.key !== "Escape") return;
    const dialog = document.querySelector("dialog[aria-modal='true']");
    if (dialog !== null) {
      const cancel = new Event("cancel", { cancelable: true });
      if (dialog.dispatchEvent(cancel)) (dialog as HTMLDialogElement).close();
    }
  });
}
