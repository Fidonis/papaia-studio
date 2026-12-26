/**
 * Whether somebody uses this page, so that a page that is merely open reaches
 * the idle timeout of its session (ADR-0109).
 *
 * The gateway counts requests as use, but an open page also asks by itself:
 * the platform halt, the number of tasks, lists that refresh. The API client
 * marks its reads while nobody has done anything for a moment, and the gateway
 * does not count marked ones. One rule here instead of a mark at every
 * refreshing query covers the ones added later as well.
 *
 * Use is input on the shell, input inside the app frame (reported by the
 * bridge), coming back to the tab, and a display view: nobody touches a
 * display, and its session ends with the longest session time only (ADR-0089).
 */
import { useEffect } from "react";

const EVENTS = ["pointerdown", "keydown", "touchstart", "wheel"] as const;

/**
 * How long input counts. Longer than the interval of the halt question, so that the next
 * question after any input tells the gateway; the idle time grows by no more than this.
 */
export const IN_USE_MS = 15_000;

/** Opening the page is use, too. */
let lastUse = Date.now();
let displays = 0;

/** Somebody did something. */
export function noteUse(): void {
  lastUse = Date.now();
}

/** Whether what the page asks now is asked for somebody. */
export function isInUse(): boolean {
  return displays > 0 || Date.now() - lastUse <= IN_USE_MS;
}

/** Listens for input on the shell for as long as the console runs. */
export function useWatchUse(): void {
  useEffect(() => {
    const onVisible = (): void => {
      if (document.visibilityState === "visible") noteUse();
    };
    for (const name of EVENTS) window.addEventListener(name, noteUse, { passive: true, capture: true });
    document.addEventListener("visibilitychange", onVisible);
    return () => {
      for (const name of EVENTS) window.removeEventListener(name, noteUse, { capture: true });
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, []);
}

/** Counts the page as used while `active` (display view). */
export function useDisplayInUse(active: boolean): void {
  useEffect(() => {
    if (!active) return undefined;
    displays += 1;
    return () => {
      displays -= 1;
      noteUse();
    };
  }, [active]);
}
