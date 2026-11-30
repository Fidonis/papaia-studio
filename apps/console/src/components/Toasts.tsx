/**
 * Transient notifications (for example `studio.ui.notify` from an app, or
 * "saved"). Rendered in a polite live region; errors use an assertive one.
 *
 * Timing (WCAG 2.2.1): informational toasts disappear after 8 seconds, but
 * the timer pauses while the pointer or keyboard focus is inside the toast
 * region; error toasts stay until dismissed. At most four are shown.
 */
import { createContext, type ReactNode, useCallback, useContext, useMemo, useRef, useState } from "react";

import { useI18n } from "../i18n";
import { cx } from "../lib/cx";
import type { Tone } from "./Feedback";
import { Icon, type IconName } from "./Icon";

export interface ToastOptions {
  readonly title?: string;
  readonly action?: { readonly label: string; readonly onClick: () => void };
  /** Override the timeout; `null` keeps the toast until dismissed. */
  readonly durationMs?: number | null;
}

interface Toast extends ToastOptions {
  readonly id: number;
  readonly tone: Tone;
  readonly message: string;
}

interface ToastApi {
  readonly show: (message: string, tone?: Tone, options?: ToastOptions) => void;
}

const ToastContext = createContext<ToastApi | undefined>(undefined);

const TIMEOUT_MS = 8000;
const MAX_TOASTS = 4;
const ICONS: Readonly<Record<Tone, IconName>> = { info: "info", success: "circle-check", warning: "triangle-alert", danger: "circle-alert" };

export function ToastProvider({ children }: { readonly children: ReactNode }): ReactNode {
  const { t } = useI18n();
  const [toasts, setToasts] = useState<readonly Toast[]>([]);
  const next = useRef(1);
  const paused = useRef(false);

  const dismiss = useCallback((id: number) => {
    setToasts((list) => list.filter((toast) => toast.id !== id));
  }, []);


  const show = useCallback(
    (message: string, tone: Tone = "info", options: ToastOptions = {}) => {
      const id = next.current++;
      setToasts((list) => [...list.slice(-(MAX_TOASTS - 1)), { id, tone, message, ...options }]);
      const duration = options.durationMs === undefined ? (tone === "danger" ? null : TIMEOUT_MS) : options.durationMs;
      if (duration !== null) {
        // While the pointer or focus is in the region, check again later instead of dismissing.
        const tick = (): void => {
          if (paused.current) window.setTimeout(tick, 2000);
          else dismiss(id);
        };
        window.setTimeout(tick, duration);
      }
    },
    [dismiss],
  );

  const api = useMemo(() => ({ show }), [show]);
  const polite = toasts.filter((x) => x.tone !== "danger");
  const urgent = toasts.filter((x) => x.tone === "danger");

  const render = (list: readonly Toast[]): ReactNode =>
    list.map((toast) => (
      <li key={toast.id} className={cx("toast", `toast--${toast.tone}`)}>
        <Icon name={ICONS[toast.tone]} className="toast__icon" />
        <div className="toast__body">
          {toast.title === undefined ? null : <p className="toast__title">{toast.title}</p>}
          <p className="toast__message">{toast.message}</p>
          {toast.action === undefined ? null : (
            <button
              type="button"
              className="btn btn--link btn--sm toast__action"
              onClick={() => {
                toast.action?.onClick();
                dismiss(toast.id);
              }}
            >
              {toast.action.label}
            </button>
          )}
        </div>
        <button
          type="button"
          className="btn btn--ghost btn--icon btn--sm toast__close"
          aria-label={t("common.dismiss")}
          onClick={() => {
            dismiss(toast.id);
          }}
        >
          <Icon name="x" size={14} />
        </button>
      </li>
    ));

  const pause = (): void => {
    paused.current = true;
  };
  const resume = (): void => {
    paused.current = false;
  };

  return (
    <ToastContext.Provider value={api}>
      {children}
      {/* Pausing the timers on hover and focus is not an interaction of its own. */}
      {/* eslint-disable-next-line jsx-a11y/no-noninteractive-element-interactions */}
      <section className="toasts" aria-label={t("common.notifications")} onPointerEnter={pause} onPointerLeave={resume} onFocus={pause} onBlur={resume}>
        <ul className="toasts__list" aria-live="polite" aria-label={t("common.notifications")}>
          {render(polite)}
        </ul>
        <ul className="toasts__list" aria-live="assertive" aria-label={t("common.alerts")}>
          {render(urgent)}
        </ul>
      </section>
    </ToastContext.Provider>
  );
}

export function useToast(): ToastApi {
  const value = useContext(ToastContext);
  if (value === undefined) {
    throw new Error("useToast must be used inside <ToastProvider>");
  }
  return value;
}
