/**
 * Browser side of the display view (ADR-0089): keeping the screen on, full
 * screen, and the look of the document around the runner. All of it belongs to
 * the shell document; the app frame keeps `'none'` for every feature.
 */
import { type RefObject, useEffect, useRef, useState, useSyncExternalStore } from "react";

/** Marks the document while a runner shows the display view (`runner.css` hides the kit frame). */
export const VIEW_ATTRIBUTE = "data-studio-view";

/** Hides the console's frame as long as the display view is shown. */
export function useDisplayDocument(active: boolean): void {
  useViewDocument("display", active);
}

/**
 * On phones an open app takes the whole page (ADR-0105): the header of the kit
 * frame goes, notices of the platform and the frame bar stay.
 */
export function usePhoneDocument(active: boolean): void {
  useViewDocument("phone", active);
  useViewportFit(active);
}

/**
 * The page reaches under notch and home indicator only with `viewport-fit=cover`;
 * without it every `env(safe-area-inset-*)` is zero and `runner.css` keeps
 * nothing clear. The documents of the kit frame do not ask for it, and the
 * frame's header has no insets of its own, so it is asked for only while the
 * phone view hides that header (ADR-0105). WebKit reads a changed viewport.
 */
export function useViewportFit(active: boolean): void {
  useEffect(() => {
    if (!active) return undefined;
    const existing = document.head.querySelector<HTMLMetaElement>('meta[name="viewport"]');
    const meta = existing ?? document.createElement("meta");
    const before = existing?.getAttribute("content") ?? null;
    if (existing === null) {
      meta.setAttribute("name", "viewport");
      document.head.append(meta);
    }
    meta.setAttribute("content", withViewportFit(before ?? "width=device-width, initial-scale=1"));
    return () => {
      if (before === null) meta.remove();
      else meta.setAttribute("content", before);
    };
  }, [active]);
}

/** `content` of a viewport meta with `viewport-fit=cover`, every other value kept. */
export function withViewportFit(content: string): string {
  const parts = content
    .split(",")
    .map((part) => part.trim())
    .filter((part) => part !== "" && !/^viewport-fit\s*=/iu.test(part));
  return [...parts, "viewport-fit=cover"].join(", ");
}

function useViewDocument(view: "display" | "phone", active: boolean): void {
  useEffect(() => {
    if (!active) return undefined;
    const root = document.documentElement;
    root.setAttribute(VIEW_ATTRIBUTE, view);
    return () => {
      root.removeAttribute(VIEW_ATTRIBUTE);
    };
  }, [view, active]);
}

/** How long a display waits before it asks again on its own. */
const RETRY_MS = 30_000;

/** Nobody stands in front of a display to press "retry": while `active`, `retry` runs every 30 seconds. */
export function useSelfRetry(active: boolean, retry: () => void): void {
  const latest = useRef(retry);
  useEffect(() => {
    latest.current = retry;
  });
  useEffect(() => {
    if (!active) return undefined;
    const timer = setInterval(() => {
      latest.current();
    }, RETRY_MS);
    return () => {
      clearInterval(timer);
    };
  }, [active]);
}

/**
 * Gives the keyboard to the app frame of a display, so that the arrow keys
 * change the page without a click first. It takes the focus from nothing a
 * person works with: only from the document itself or the runner around the frame.
 */
export function useFrameFocus(active: boolean, runner: RefObject<HTMLElement | null>, src: string | undefined): void {
  useEffect(() => {
    const frame = active && src !== undefined ? runner.current?.querySelector("iframe") : null;
    if (frame === null || frame === undefined) return undefined;
    const focus = (): void => {
      const holder = document.activeElement;
      if (holder === null || holder === document.body || holder === runner.current) frame.focus();
    };
    focus();
    frame.addEventListener("load", focus);
    return () => {
      frame.removeEventListener("load", focus);
    };
  }, [active, runner, src]);
}

/**
 * Keeps the screen on while the component is mounted. Browsers release the
 * lock when the page is hidden, so it is requested again when the page is
 * back. Returns whether the lock is held.
 */
export function useWakeLock(): boolean {
  const [held, setHeld] = useState(false);
  useEffect(() => {
    const wakeLock = (navigator as Partial<Pick<Navigator, "wakeLock">>).wakeLock;
    if (wakeLock === undefined) return undefined;
    let over = false;
    let pending = false;
    let lock: WakeLockSentinel | null = null;
    const request = async (): Promise<void> => {
      if (over || pending || lock !== null || document.visibilityState !== "visible") return;
      pending = true;
      try {
        const got = await wakeLock.request("screen");
        // `over` changes while the request runs.
        if (over as boolean) {
          void got.release().catch(() => undefined);
          return;
        }
        lock = got;
        setHeld(true);
        got.addEventListener("release", () => {
          lock = null;
          if (!over) setHeld(false);
        });
      } catch {
        // Refused, for example with a low battery; the bar says so.
      } finally {
        pending = false;
      }
    };
    const onVisible = (): void => {
      void request();
    };
    void request();
    document.addEventListener("visibilitychange", onVisible);
    return () => {
      over = true;
      document.removeEventListener("visibilitychange", onVisible);
      void lock?.release().catch(() => undefined);
    };
  }, []);
  return held;
}

function subscribeFullscreen(notify: () => void): () => void {
  document.addEventListener("fullscreenchange", notify);
  return () => {
    document.removeEventListener("fullscreenchange", notify);
  };
}

function isFullscreen(): boolean {
  return ((document as Partial<Document>).fullscreenElement ?? null) !== null;
}

export async function leaveFullscreen(): Promise<void> {
  if (isFullscreen()) await document.exitFullscreen().catch(() => undefined);
}

export interface FullscreenState {
  /** Phones without the API get no button. */
  readonly supported: boolean;
  readonly active: boolean;
  readonly toggle: () => void;
}

/** Full screen of the whole shell document, so the bar with the exit stays visible. */
export function useFullscreen(): FullscreenState {
  const active = useSyncExternalStore(subscribeFullscreen, isFullscreen);
  return {
    supported: (document as Partial<Document>).fullscreenEnabled === true,
    active,
    toggle: () => {
      if (isFullscreen()) void leaveFullscreen();
      else void document.documentElement.requestFullscreen().catch(() => undefined);
    },
  };
}
