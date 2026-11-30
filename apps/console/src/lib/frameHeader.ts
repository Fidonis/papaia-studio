/**
 * The page header of the kit frame (UXB-P11, interface spec 3.4).
 *
 * The frame owns the page's one `h1`, the `<title>` and the breadcrumb; the
 * gateway renders them into the first byte from `routes.json`. On every route
 * change the console hands the new title to the kit's `pkShell.update` (from
 * `shell.js`), writes the breadcrumb into the frame and puts the page's
 * primary action into the frame's `.pk-actions` by portal. No console page
 * renders its own `h1` inside the frame.
 */
import { useEffect, useState } from "react";

import { inFrame } from "./frame";

/** What the kit's `shell.js` offers a React console (`window.pkShell`). */
export interface PkShell {
  readonly update: (state: { readonly title?: string; readonly navCurrent?: string; readonly focus?: boolean }) => void;
}

declare global {
  interface Window {
    pkShell?: PkShell;
  }
}

/** The frame's page heading (`.pk-page-header h1`), when the document is the frame. */
export function frameHeading(doc: Document = document): HTMLElement | null {
  return inFrame(doc) ? doc.querySelector<HTMLElement>(".pk-page-header h1") : null;
}

/** The frame's action area beside the heading, when the document is the frame. */
export function frameActions(doc: Document = document): HTMLElement | null {
  return inFrame(doc) ? doc.querySelector<HTMLElement>(".pk-page-header .pk-actions") : null;
}

const SLOT = "data-console-breadcrumb";

/**
 * The element above the frame's `h1` the console renders the breadcrumb into.
 * The first call replaces the breadcrumb of the first byte (the console renders
 * the same trail with client-side links) and keeps its accessible name.
 */
export function frameBreadcrumbSlot(doc: Document = document): { readonly slot: HTMLElement; readonly label: string | null } | null {
  const heading = frameHeading(doc);
  const parent = heading?.parentElement;
  if (heading === null || parent === null || parent === undefined) return null;
  let slot = parent.querySelector<HTMLElement>(`[${SLOT}]`);
  if (slot === null) {
    slot = doc.createElement("div");
    slot.setAttribute(SLOT, "");
    slot.style.display = "contents";
    parent.insertBefore(slot, heading);
  }
  const served = parent.querySelector<HTMLElement>(":scope > nav.pk-breadcrumb");
  if (served !== null) {
    slot.dataset["label"] = served.getAttribute("aria-label") ?? "";
    served.remove();
  }
  const label = slot.dataset["label"];
  return { slot, label: label === undefined || label === "" ? null : label };
}

/** Hands `title` to the frame: `h1` and `<title>` through `pkShell.update`, focus stays with the console. */
export function updateFrameTitle(title: string, doc: Document = document): void {
  const heading = frameHeading(doc);
  if (heading === null) return;
  const shell = doc.defaultView?.pkShell;
  if (shell === undefined) {
    // shell.js did not load: keep at least the heading right.
    heading.textContent = title;
    return;
  }
  shell.update({ title, focus: false });
}

/**
 * Whether the frame owns the page heading, and the title handed to it on
 * every change. Outside the frame (the Vite dev entry), or in a frame without
 * a page heading, the caller renders its own `h1`, so the page always has one.
 */
export function useFrameTitle(title: string): boolean {
  const [framed] = useState(() => frameHeading() !== null);
  // The breadcrumb of the first byte gives way to the console's (none, unless the page renders one).
  useState(() => (framed ? frameBreadcrumbSlot() : null));
  useEffect(() => {
    if (framed) updateFrameTitle(title);
  }, [framed, title]);
  return framed;
}

/** Moves focus to the frame's heading (as `pkShell.update` does); `false` outside the frame. */
export function focusFrameHeading(doc: Document = document): boolean {
  const heading = frameHeading(doc);
  if (heading === null) return false;
  if (!heading.hasAttribute("tabindex")) heading.tabIndex = -1;
  heading.focus();
  return true;
}
