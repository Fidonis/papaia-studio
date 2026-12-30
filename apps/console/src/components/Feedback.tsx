/**
 * Feedback: callouts, badges, loading and error states, empty states,
 * skeletons. Colour is never the only signal (WCAG 1.4.1): every tone comes
 * with text and, for callouts, an icon.
 */
import { classes } from "@papaia/kit";
import { type ReactNode, useEffect, useState } from "react";

import { describeState, LoadTimeoutError, type Target } from "../api/codeList";
import { errorText } from "../api/errors";
import { type Translator, useI18n } from "../i18n";
import { contactDefault, KIT_TIMING, kitPattern, kitState, referenceLabel } from "../i18n/kit";
import { cx } from "../lib/cx";
import { useFrameTitle } from "../lib/frameHeader";
import { Icon, type IconName, Spinner } from "./Icon";
import { Illustration, type IllustrationName } from "./Illustration";

export type Tone = "info" | "success" | "warning" | "danger";

const TONE_ICON: Readonly<Record<Tone, IconName>> = {
  info: "info",
  success: "circle-check",
  warning: "triangle-alert",
  danger: "circle-alert",
};

export interface AlertProps {
  readonly tone: Tone;
  readonly title?: string;
  readonly children?: ReactNode;
  /** `alert` interrupts screen readers; use it only for problems that need attention now. */
  readonly live?: "polite" | "assertive" | "off";
  /** Buttons or links shown at the end. */
  readonly actions?: ReactNode;
  readonly className?: string;
}

/** The kit's tone of a console tone (patterns badge and alert: neutral, info, success, warning, error). */
const KIT_TONE: Readonly<Record<Tone | BadgeTone, "neutral" | "info" | "success" | "warning" | "error">> = {
  neutral: "neutral",
  info: "info",
  primary: "info",
  success: "success",
  warning: "warning",
  danger: "error",
};

/** Inline message box ("callout"): the kit's inline alert with the symbol of its tone. */
export function Alert({ tone, title, children, live = "off", actions, className }: AlertProps): ReactNode {
  const role = live === "assertive" ? "alert" : live === "polite" ? "status" : undefined;
  return (
    <div className={cx(classes.alert, "alert", `alert--${tone}`, className)} data-pk-tone={KIT_TONE[tone]} role={role}>
      <Icon name={TONE_ICON[tone]} className={cx(classes.icon, "alert__icon")} />
      <div className="alert__body">
        {title === undefined ? null : <p className="alert__title">{title}</p>}
        {children}
        {actions === undefined ? null : <div className="alert__actions">{actions}</div>}
      </div>
    </div>
  );
}

/** Alias with the design-system name. */
export const Callout = Alert;

export type BadgeTone = "neutral" | "info" | "success" | "warning" | "danger" | "primary";

export interface BadgeProps {
  readonly tone: BadgeTone;
  readonly children: ReactNode;
  /** Leading status dot (decorative). */
  readonly dot?: boolean;
  readonly icon?: IconName | undefined;
  readonly className?: string;
}

/** Small status label, the kit's badge. Colour is never the only signal: the text says it. */
export function Badge({ tone, children, dot = false, icon, className }: BadgeProps): ReactNode {
  return (
    <span className={cx(classes.badge, "badge", `badge--${tone}`, className)} data-pk-tone={KIT_TONE[tone]}>
      {dot ? <span className="badge__dot" aria-hidden="true" /> : null}
      {icon === undefined ? null : <Icon name={icon} size={16} className={classes.icon} />}
      {children}
    </span>
  );
}

/** Loading indicator announced politely, with the stages of pattern 7 (see {@link LoadingState}). */
export function Loading({ label, inline = false }: { readonly label?: string; readonly inline?: boolean }): ReactNode {
  return <LoadingState {...(label === undefined ? {} : { label })} inline={inline} />;
}

/** Plain-language message for any error thrown by the API layer (see `api/errors.ts`). */
export function errorMessage(tr: Translator, error: unknown): string {
  return errorText(tr, error);
}

/** Step-up sign-in link that returns to the current page. */
function stepUpHref(stepUpUrl: string): string {
  const here = `${window.location.pathname}${window.location.search}${window.location.hash}`;
  return `${stepUpUrl}${stepUpUrl.includes("?") ? "&" : "?"}return_to=${encodeURIComponent(here)}`;
}

/** Part 3 of a message: the reference and a button that copies it. */
export function ReferenceLine({ reference }: { readonly reference: string }): ReactNode {
  const { locale } = useI18n();
  return (
    <p data-pk-part="id">
      {referenceLabel(locale)}: <code>{reference}</code>{" "}
      <button
        type="button"
        className={classes.btn}
        data-pk-variant="ghost"
        data-pk-size="sm"
        onClick={() => {
          void navigator.clipboard.writeText(reference).catch(() => undefined);
        }}
      >
        <Icon name="copy" className={classes.icon} />
        {kitPattern(locale, "copy_reference")}
      </button>
    </p>
  );
}

export interface ErrorStateProps {
  readonly error: unknown;
  /** Offered as the one action when a retry may succeed. */
  readonly onRetry?: () => void;
  /** The module a page reads from; an unreachable answer then names it. */
  readonly target?: Target;
  /** True when the person triggered the failed action (adds the consequence sentence). */
  readonly triggered?: boolean;
}

/**
 * Error message of pattern 8 (`.pk-error`): what happened with its
 * consequence, exactly one action, and the reference the operators find in
 * the logs. Server text is never shown; codes map to kit texts
 * (`api/codeList.ts`).
 */
export function ErrorState({ error, onRetry, target, triggered = false }: ErrorStateProps): ReactNode {
  const tr = useI18n();
  const [ownReference] = useState(() => crypto.randomUUID());
  const message = describeState(tr, error, {
    ...(target === undefined ? {} : { target }),
    triggered,
    fallbackReference: ownReference,
  });
  let todo: ReactNode = message.todo;
  if (message.stepUpUrl !== null) {
    todo = (
      <a className={classes.btn} data-pk-variant="primary" href={stepUpHref(message.stepUpUrl)}>
        {tr.t("errors.stepUpAction")}
      </a>
    );
  } else if (onRetry !== undefined && message.retryable) {
    todo = (
      <button type="button" className={classes.btn} data-pk-variant="secondary" onClick={onRetry}>
        {kitPattern(tr.locale, "retry")}
      </button>
    );
  }
  return (
    <div className={classes.error} role="alert" data-pk-code={message.kitCode} data-pk-class={message.errorClass}>
      <Icon name="circle-x" className={classes.icon} />
      <p data-pk-part="what">
        {message.what}
        {message.consequence === null ? null : (
          <>
            {" "}
            <span data-pk-part="consequence">{message.consequence}</span>
          </>
        )}
      </p>
      <p data-pk-part="todo">{todo}</p>
      <ReferenceLine reference={message.reference} />
    </div>
  );
}

export interface LoadingStateProps {
  /** The one action of the message after the load was given up (default: reload the page). */
  readonly onRetry?: () => void;
  /** Skeleton lines instead of the turning symbol (lists and cards). */
  readonly lines?: number;
  /** A more specific text than "Wird geladen …" ("App wird gestartet …"). */
  readonly label?: string;
  /** Inside a line of text instead of a block of its own. */
  readonly inline?: boolean;
}

/**
 * Loading of pattern 7: nothing for the first 0.3 s, then the turning symbol
 * and "Wird geladen …", after 10 s "Das dauert länger als üblich.", after 30 s
 * a pattern 8 message with "Erneut versuchen" instead of an endless spinner.
 */
export type LoadStage = "wait" | "loading" | "slow" | "failed";

/**
 * The stage of pattern 7 a load has reached since it started. A new value of
 * `restart` (a retry) starts the stages anew while the load stays active.
 */
export function useLoadStage(active = true, restart: unknown = 0): LoadStage {
  const [stage, setStage] = useState<LoadStage>("wait");
  useEffect(() => {
    if (!active) {
      return undefined;
    }
    const after = (next: LoadStage, ms: number): number =>
      window.setTimeout(() => {
        setStage(next);
      }, ms);
    const timers = [
      after("loading", KIT_TIMING.indicatorDelayMs),
      after("slow", KIT_TIMING.slowAfterMs),
      after("failed", KIT_TIMING.abortAfterMs),
    ];
    return () => {
      timers.forEach((t) => {
        window.clearTimeout(t);
      });
      setStage("wait");
    };
  }, [active, restart]);
  return active ? stage : "wait";
}

/**
 * Pattern 7 for a load the page draws itself (cards, table rows): the stage
 * and a retry that asks again and starts the stages anew.
 */
export function useLoadStages(active: boolean, refetch: (() => unknown) | undefined): { readonly stage: LoadStage; readonly retry: (() => void) | undefined } {
  const [attempt, setAttempt] = useState(0);
  const stage = useLoadStage(active, attempt);
  const retry =
    refetch === undefined
      ? undefined
      : (): void => {
          setAttempt((n) => n + 1);
          void refetch();
        };
  return { stage, retry };
}

/** The pattern 8 message of a load given up after the kit's abort time. */
export function LoadTimeout({ onRetry }: { readonly onRetry?: () => void }): ReactNode {
  const reload = (): void => {
    window.location.reload();
  };
  return <ErrorState error={new LoadTimeoutError()} onRetry={onRetry ?? reload} />;
}

export function LoadingState({ onRetry, lines, label, inline = false }: LoadingStateProps): ReactNode {
  const { locale } = useI18n();
  const stage = useLoadStage();
  if (stage === "failed") {
    return <LoadTimeout {...(onRetry === undefined ? {} : { onRetry })} />;
  }
  const text = label ?? kitPattern(locale, "loading");
  if (stage === "wait") {
    return <div data-pk-state="loading" aria-busy="true" role="status" />;
  }
  const slow = stage === "slow" ? <p>{kitPattern(locale, "loading_slow")}</p> : null;
  if (lines !== undefined) {
    return (
      <div className="loading-block" data-pk-state="loading" aria-busy="true" role="status">
        <span className={classes.srOnly}>{text}</span>
        <SkeletonText lines={lines} />
        {slow}
      </div>
    );
  }
  if (inline) {
    return (
      <span className="loading loading--inline" data-pk-state="loading" aria-busy="true" role="status">
        <Spinner />
        <span>{text}</span>
      </span>
    );
  }
  return (
    <div className={cx(classes.loading, "loading")} data-pk-state="loading" aria-busy="true" role="status">
      <Spinner />
      <p>{text}</p>
      {slow}
    </div>
  );
}

export interface EmptyViewProps {
  /** One sentence: what appears here. */
  readonly sentence: string;
  /** At most one action, a secondary button or link. */
  readonly action?: ReactNode;
  readonly icon?: IconName;
}

/** Empty state of pattern 6 (`.pk-empty`): a symbol, one sentence, at most one action. */
export function EmptyView({ sentence, action, icon = "inbox" }: EmptyViewProps): ReactNode {
  return (
    <div className={classes.empty} data-pk-state="empty">
      <Icon name={icon} size={24} className={classes.icon} />
      <p>{sentence}</p>
      {action ?? null}
    </div>
  );
}

/**
 * State page inside the frame (pattern 8): "Kein Zugang" (HTTP 403) or "Nicht
 * gefunden oder nicht erlaubt" (HTTP 404), with the kit's fixed texts and the
 * reference line. Shows nothing of the object asked for.
 */
export function StatePage({ kind, reference }: { readonly kind: "no_access" | "not_found"; readonly reference?: string }): ReactNode {
  const { locale, t } = useI18n();
  const [ownReference] = useState(() => crypto.randomUUID());
  const [title, text, todo] =
    kind === "no_access"
      ? [
          kitState(locale, "no_access.title"),
          kitState(locale, "no_access.text", { module: "Studio" }),
          kitState(locale, "no_access.todo", { contact: contactDefault(locale) }),
        ]
      : [kitState(locale, "not_found.title"), kitState(locale, "not_found.text"), kitState(locale, "not_found.todo")];
  // Inside the kit frame the frame's heading carries the state's title (UXB-P11).
  const framed = useFrameTitle(title);
  useEffect(() => {
    if (!framed) document.title = `${title} – ${t("app.name")}`;
  }, [framed, title, t]);
  return (
    <div className={classes.statePage} data-pk-state={kind}>
      {framed ? null : <h1>{title}</h1>}
      <p>{text}</p>
      <p>{todo}</p>
      <ReferenceLine reference={reference ?? ownReference} />
    </div>
  );
}

export interface EmptyStateProps {
  /** Short sentence. Used alone, the empty state renders compact (inside lists and tables). */
  readonly children?: ReactNode;
  readonly title?: string;
  readonly illustration?: IllustrationName;
  readonly action?: ReactNode;
  readonly className?: string;
}

/**
 * Message for an empty list or area. With a title it becomes a centred panel
 * with an illustration and an optional call to action.
 */
export function EmptyState({ children, title, illustration, action, className }: EmptyStateProps): ReactNode {
  if (title === undefined) {
    return <p className={cx("meta", "empty-inline", className)}>{children}</p>;
  }
  return (
    <div className={cx("empty", className)}>
      <Illustration name={illustration ?? "empty"} />
      <p className="empty__title">{title}</p>
      {children === undefined ? null : <div className="empty__text">{children}</div>}
      {action === undefined ? null : <div className="empty__action">{action}</div>}
    </div>
  );
}

/** Placeholder block while content loads. Decorative; announce loading separately. */
export function Skeleton({ width, height, className, circle = false }: {
  readonly width?: string;
  readonly height?: string;
  readonly className?: string;
  readonly circle?: boolean;
}): ReactNode {
  return (
    <span
      aria-hidden="true"
      className={cx("skeleton", circle && "skeleton--circle", className)}
      style={width === undefined && height === undefined ? undefined : { width, height }}
    />
  );
}

/** Several skeleton lines of text, the last one shorter. */
export function SkeletonText({ lines = 3 }: { readonly lines?: number }): ReactNode {
  return (
    <span className="skeleton-text" aria-hidden="true">
      {Array.from({ length: lines }, (_, i) => (
        <Skeleton key={i} width={i === lines - 1 && lines > 1 ? "60%" : "100%"} />
      ))}
    </span>
  );
}

/** Loading placeholder for a block: skeletons plus a polite status, with the stages of pattern 7. */
export function LoadingBlock({ lines = 3, label }: { readonly lines?: number; readonly label?: string }): ReactNode {
  return <LoadingState lines={lines} {...(label === undefined ? {} : { label })} />;
}
