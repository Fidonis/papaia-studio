/**
 * Small, dependency-free hooks shared by components and the shell.
 */
import { type RefObject, useCallback, useEffect, useRef, useState, useSyncExternalStore } from "react";

import { readPreference, writePreference } from "./storage";

/** Tracks a media query; `false` where `matchMedia` is unavailable (tests, old engines). */
export function useMediaQuery(query: string): boolean {
  const subscribe = useCallback(
    (notify: () => void) => {
      if (typeof window.matchMedia !== "function") return () => undefined;
      const list = window.matchMedia(query);
      list.addEventListener("change", notify);
      return () => {
        list.removeEventListener("change", notify);
      };
    },
    [query],
  );
  return useSyncExternalStore(
    subscribe,
    () => (typeof window.matchMedia === "function" ? window.matchMedia(query).matches : false),
    () => false,
  );
}

/** True when the platform's primary modifier is Command (Apple) rather than Control. */
export function isApplePlatform(): boolean {
  const platform = (navigator as Navigator & { userAgentData?: { platform?: string } }).userAgentData?.platform ?? navigator.platform;
  return /mac|iphone|ipad|ipod/iu.test(platform);
}

export interface HotkeyOptions {
  /** Requires Ctrl (or Cmd on Apple platforms). */
  readonly mod?: boolean;
  readonly shift?: boolean;
  /** Also fire while focus is in a text field (default: only with `mod`). */
  readonly inInputs?: boolean;
  readonly enabled?: boolean;
}

function isTextInput(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false;
  return target.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(target.tagName);
}

/**
 * Global keyboard shortcut. Single-key shortcuts never fire inside text fields
 * (WCAG 2.1.4: character key shortcuts must not hijack typing).
 */
export function useHotkey(key: string, handler: (event: KeyboardEvent) => void, options: HotkeyOptions = {}): void {
  const saved = useRef(handler);
  useEffect(() => {
    saved.current = handler;
  });
  const { mod = false, shift = false, enabled = true } = options;
  const inInputs = options.inInputs ?? mod;
  useEffect(() => {
    if (!enabled) return undefined;
    const onKey = (event: KeyboardEvent): void => {
      if (event.key.toLowerCase() !== key.toLowerCase()) return;
      const modPressed = event.metaKey || event.ctrlKey;
      if (mod !== modPressed || shift !== event.shiftKey || event.altKey) return;
      if (!inInputs && isTextInput(event.target)) return;
      event.preventDefault();
      saved.current(event);
    };
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("keydown", onKey);
    };
  }, [key, mod, shift, inInputs, enabled]);
}

/** Calls `handler` on a pointer press outside every given element. */
export function useOnClickOutside(refs: readonly RefObject<HTMLElement | null>[], handler: () => void, enabled = true): void {
  const saved = useRef(handler);
  useEffect(() => {
    saved.current = handler;
  });
  useEffect(() => {
    if (!enabled) return undefined;
    const onDown = (event: PointerEvent | MouseEvent): void => {
      const target = event.target;
      if (!(target instanceof Node)) return;
      if (refs.some((r) => r.current?.contains(target) === true)) return;
      saved.current();
    };
    document.addEventListener("mousedown", onDown);
    return () => {
      document.removeEventListener("mousedown", onDown);
    };
    // The ref objects are stable; their identity does not change between renders.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [enabled]);
}

/** State remembered in browser storage under `key` (a per-viewer convenience). */
export function usePreference<T extends string>(key: string, fallback: T, parse: (raw: string) => T | undefined): [T, (value: T) => void] {
  const [value, setValue] = useState<T>(() => {
    const raw = readPreference(key);
    return raw === undefined ? fallback : (parse(raw) ?? fallback);
  });
  const update = useCallback(
    (next: T) => {
      writePreference(key, next);
      setValue(next);
    },
    [key],
  );
  return [value, update];
}

function subscribeOnline(notify: () => void): () => void {
  window.addEventListener("online", notify);
  window.addEventListener("offline", notify);
  return () => {
    window.removeEventListener("online", notify);
    window.removeEventListener("offline", notify);
  };
}

/**
 * Whether the browser reports a connection. Independent of the offline queue,
 * so kiosk sessions and pages outside the queue can say "no connection" too.
 */
export function useOnline(): boolean {
  return useSyncExternalStore(
    subscribeOnline,
    () => typeof navigator === "undefined" || navigator.onLine,
    () => true,
  );
}
