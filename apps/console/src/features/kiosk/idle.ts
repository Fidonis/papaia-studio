/**
 * Idle countdown of a kiosk session (contract §5 S9).
 *
 * The server ends an idle kiosk session on its own; this hook only warns the
 * person 20 seconds before, so they can keep working, and signs them out at
 * the end so the next person never sees their screen. Activity is any
 * pointer, key or touch event on the shell. Events inside the sandboxed app
 * frame do not reach the shell, so the frame reports them through the bridge:
 * the platform prelude sends a bare `activity` message on input (at most every
 * five seconds) and every SDK call counts too; the runner passes them in
 * through an {@link ActivitySignal} (UI-02).
 */
import { useCallback, useEffect, useRef, useState } from "react";

/**
 * Sent on `window` right before a kiosk session ends ("Switch person" or the
 * idle end): whatever the shell holds for the person, such as an open
 * recording, a pending recognition or speech, is dropped before the sign-out
 * goes out, so nothing of it reaches the next person (ADR-0115).
 */
export const SESSION_ENDING = "papaia-studio:session-ending";

/** How often an open recording counts as activity: well inside the shortest idle time of 30 s. */
export const RECORDING_ACTIVITY_MS = 5000;

/** Seconds before the end at which the warning appears. */
export const WARNING_SECONDS = 20;

const EVENTS = ["pointerdown", "keydown", "touchstart", "wheel"] as const;

/** A source of activity outside the shell document (the app frame's bridge). */
export interface ActivitySignal {
  /** Registers a listener; returns the function that removes it. */
  subscribe(listener: () => void): () => void;
}

/** An {@link ActivitySignal} plus the function the bridge host calls on activity. */
export interface ActivitySource extends ActivitySignal {
  emit(): void;
}

export function createActivitySource(): ActivitySource {
  const listeners = new Set<() => void>();
  return {
    subscribe(listener) {
      listeners.add(listener);
      return () => {
        listeners.delete(listener);
      };
    },
    emit() {
      for (const listener of listeners) listener();
    },
  };
}

export interface IdleState {
  /** Seconds left while the warning shows, else `null`. */
  readonly secondsLeft: number | null;
  /** Restarts the idle period (activity or "Continue"). */
  readonly touch: () => void;
}

/** Remaining seconds of a period of `idleSeconds` that began at `since`. */
export function secondsLeftAt(idleSeconds: number, since: number, now: number): number {
  return Math.max(0, Math.ceil(idleSeconds - (now - since) / 1000));
}

/**
 * Throttled server keep-alive for activity the gateway cannot see (UI-02).
 * The server ends a kiosk session after `idle_seconds` without a gateway
 * request; input on the shell or inside the app frame is not a request. One
 * cheap authenticated read refreshes the session's `last_seen`, at most once
 * per `intervalMs`.
 */
export function throttled(action: () => void, intervalMs: number, now: () => number = Date.now): () => void {
  let last = Number.NEGATIVE_INFINITY;
  return () => {
    const current = now();
    if (current - last < intervalMs) return;
    last = current;
    action();
  };
}

/** How often activity refreshes the server session: a third of the idle time, at least every 10 s apart. */
export function keepAliveInterval(idleSeconds: number): number {
  return Math.max(10, Math.floor(idleSeconds / 3)) * 1000;
}

export function useIdleCountdown(
  idleSeconds: number | null,
  onExpire: () => void,
  now: () => number = Date.now,
  activity?: ActivitySignal,
  onActive?: () => void,
): IdleState {
  const since = useRef(now());
  const [secondsLeft, setSecondsLeft] = useState<number | null>(null);
  const expire = useRef(onExpire);
  useEffect(() => {
    expire.current = onExpire;
  }, [onExpire]);
  const warning = useRef(false);
  const active = useRef(onActive);
  useEffect(() => {
    active.current = onActive;
  }, [onActive]);

  const touch = useCallback(() => {
    since.current = now();
    warning.current = false;
    setSecondsLeft(null);
    active.current?.();
  }, [now]);

  useEffect(() => {
    if (idleSeconds === null) return undefined;
    since.current = now();
    // Activity outside the warning restarts the period; during the warning
    // only the explicit "Continue" does, so a stray touch cannot hide it.
    const onActivity = (): void => {
      if (warning.current) return;
      since.current = now();
      active.current?.();
    };
    for (const name of EVENTS) window.addEventListener(name, onActivity, { passive: true, capture: true });
    // Input inside the app frame counts like input on the shell.
    const unsubscribe = activity?.subscribe(onActivity);
    const timer = window.setInterval(() => {
      const left = secondsLeftAt(idleSeconds, since.current, now());
      if (left <= 0) {
        window.clearInterval(timer);
        expire.current();
        return;
      }
      if (left <= WARNING_SECONDS) {
        warning.current = true;
        setSecondsLeft(left);
      }
    }, 1000);
    return () => {
      window.clearInterval(timer);
      unsubscribe?.();
      for (const name of EVENTS) window.removeEventListener(name, onActivity, { capture: true });
    };
  }, [idleSeconds, now, activity]);

  return { secondsLeft, touch };
}
