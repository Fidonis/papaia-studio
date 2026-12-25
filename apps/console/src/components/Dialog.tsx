/**
 * Modal dialog, drawer and sheet on the native `<dialog>` element.
 *
 * `showModal()` gives a real modal: the rest of the page becomes inert, focus
 * is trapped and Escape fires `cancel`, without a focus-trap library. React
 * state stays the source of truth: Escape calls `onClose` instead of closing
 * the element behind React's back. Focus moves to the title when the dialog
 * opens (so screen readers announce it) unless `initialFocus` names a field
 * or `focusClose` puts it on the footer's close button (the kit's destructive
 * dialog, pattern 5: Enter cancels), and returns to the opener on close. The
 * element is the kit's dialog (`pk-dialog`, actions in `pk-dialog-actions`). A pointer press on the backdrop closes
 * non-critical dialogs; `dismissible={false}` turns that off for dialogs that
 * would lose input.
 */
import { classes } from "@papaia/kit";
import { type MouseEvent, type ReactNode, type RefObject, useEffect, useId, useRef, useState } from "react";

import { describeError } from "../api/errors";
import { useI18n } from "../i18n";
import { cx } from "../lib/cx";
import { Button } from "./Button";
import { Alert, ErrorState } from "./Feedback";
import { Icon } from "./Icon";

export type DialogVariant = "dialog" | "drawer" | "drawer-left" | "sheet";
export type DialogSize = "sm" | "md" | "lg" | "xl";

export interface DialogProps {
  readonly open: boolean;
  readonly title: string;
  readonly onClose: () => void;
  readonly children: ReactNode;
  /** Buttons for the footer. */
  readonly footer?: ReactNode;
  /** Optional description shown under the title and linked as `aria-describedby`. */
  readonly description?: string;
  readonly variant?: DialogVariant;
  readonly size?: DialogSize;
  /** Text of the footer's close button; `null` hides it (the footer then owns cancelling). */
  readonly closeLabel?: string | null;
  /** Close on a backdrop press. Default: true. */
  readonly dismissible?: boolean;
  /** Element to focus on open instead of the title. */
  readonly initialFocus?: RefObject<HTMLElement | null>;
  /** Focus the footer's close button on open (destructive confirmation, kit pattern 5). */
  readonly focusClose?: boolean;
  /**
   * `alertdialog` for urgent interruptions that need an answer (a kiosk
   * session about to end); screen readers announce them immediately.
   */
  readonly role?: "dialog" | "alertdialog";
}

export function Dialog({
  open, title, onClose, children, footer, description, variant = "dialog", size = "md", closeLabel, dismissible = true, initialFocus, focusClose = false, role,
}: DialogProps): ReactNode {
  const { t } = useI18n();
  const ref = useRef<HTMLDialogElement>(null);
  const titleRef = useRef<HTMLHeadingElement>(null);
  const closeRef = useRef<HTMLButtonElement>(null);
  const opener = useRef<HTMLElement | null>(null);
  const id = useId();

  useEffect(() => {
    const dialog = ref.current;
    if (dialog === null) {
      return;
    }
    if (open && !dialog.open) {
      opener.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
      dialog.showModal();
      (initialFocus?.current ?? (focusClose ? closeRef.current : null) ?? titleRef.current)?.focus();
    } else if (!open && dialog.open) {
      dialog.close();
      opener.current?.focus();
    }
  }, [open, initialFocus, focusClose]);

  useEffect(() => {
    const dialog = ref.current;
    if (dialog === null) {
      return undefined;
    }
    const onCancel = (event: Event): void => {
      // A file input fires its own `cancel` (bubbling) when its picker closes
      // without a file; only the dialog's own Escape cancel closes it.
      if (event.target !== dialog) return;
      event.preventDefault();
      onClose();
    };
    dialog.addEventListener("cancel", onCancel);
    return () => {
      dialog.removeEventListener("cancel", onCancel);
    };
  }, [onClose]);

  const onBackdrop = (event: MouseEvent<HTMLDialogElement>): void => {
    // A click on the <dialog> element itself (not its content) is a click on the backdrop.
    if (dismissible && event.target === ref.current) onClose();
  };

  return (
    // The backdrop click is a pointer convenience; Escape and the close buttons are the keyboard path.
    // eslint-disable-next-line jsx-a11y/click-events-have-key-events, jsx-a11y/no-noninteractive-element-interactions
    <dialog
      ref={ref}
      className={cx(classes.dialog, "dialog", `dialog--${variant}`, `dialog--${size}`)}
      role={role}
      aria-labelledby={`${id}-title`}
      aria-describedby={description === undefined ? undefined : `${id}-desc`}
      onClick={onBackdrop}
    >
      {open ? (
        <div className="dialog__panel">
          <div className="dialog__header">
            <div className="dialog__heading">
              <h2 id={`${id}-title`} ref={titleRef} tabIndex={-1} className="dialog__title">
                {title}
              </h2>
              {description === undefined ? null : (
                <p id={`${id}-desc`} className="dialog__description">
                  {description}
                </p>
              )}
            </div>
            <button type="button" className="btn btn--ghost btn--icon btn--sm dialog__x" aria-label={t("ui.dialog.close")} onClick={onClose}>
              <Icon name="x" />
            </button>
          </div>
          <div className="dialog__body">{children}</div>
          {footer === undefined && closeLabel === null ? null : (
            <div className={cx(classes.dialogActions, "dialog__footer")}>
              {closeLabel === null ? null : (
                <button ref={closeRef} type="button" className="btn btn--secondary" onClick={onClose}>
                  {closeLabel ?? t("common.close")}
                </button>
              )}
              {footer}
            </div>
          )}
        </div>
      ) : null}
    </dialog>
  );
}

/** Side panel for details and editing without leaving the list. */
export function Drawer(props: Omit<DialogProps, "variant"> & { readonly side?: "right" | "left" }): ReactNode {
  const { side = "right", ...rest } = props;
  return <Dialog {...rest} variant={side === "left" ? "drawer-left" : "drawer"} />;
}

type SheetProps = Omit<DialogProps, "variant">;

/** Bottom sheet, mainly for small screens. */
export function Sheet(props: SheetProps): ReactNode {
  return <Dialog {...props} variant="sheet" />;
}

export interface ConfirmDialogProps {
  readonly open: boolean;
  readonly title: string;
  readonly description?: string;
  /** Consequences, impact preview or other details. */
  readonly children?: ReactNode;
  readonly confirmLabel: string;
  readonly onConfirm: () => void;
  readonly onCancel: () => void;
  readonly tone?: "danger" | "primary";
  /**
   * Phrase the user must type before confirming (e.g. the app slug for a kill
   * switch). Typing forces a deliberate decision and prevents a reflexive
   * Enter from switching off production apps.
   */
  readonly confirmPhrase?: string;
  /**
   * The phrase is a name people read off the screen: upper and lower case,
   * spacing and the kind of dash or quote do not matter.
   */
  readonly confirmByName?: boolean;
  readonly busy?: boolean;
  /**
   * What the last attempt threw, shown inside the dialog. When the action needs a
   * fresh sign-in, the message comes with the button for it.
   */
  readonly failure?: unknown;
  /** A problem with what was entered, shown inside the dialog. */
  readonly error?: string;
}

/** A name as somebody types it: without case, invisible characters and typographic variants. */
function plainName(name: string): string {
  return name
    .normalize("NFKC")
    .replace(/\p{Cf}/gu, "")
    .replace(/\p{Pd}/gu, "-")
    .replace(/["'„“”‚‘’«»‹›]/gu, "'")
    .replace(/\s+/gu, " ")
    .trim()
    .toLowerCase();
}

/** Confirmation for consequential actions, with optional typed confirmation. */
export function ConfirmDialog({
  open, title, description, children, confirmLabel, onConfirm, onCancel, tone = "danger", confirmPhrase, confirmByName = false, busy = false, failure, error,
}: ConfirmDialogProps): ReactNode {
  const tr = useI18n();
  const { t } = tr;
  const described = failure === undefined || failure === null ? undefined : describeError(tr, failure);
  const message = error ?? described?.text;
  const [typed, setTyped] = useState("");
  const [wasOpen, setWasOpen] = useState(open);
  const inputId = useId();
  const input = useRef<HTMLInputElement>(null);
  const matches = confirmPhrase === undefined || (confirmByName ? plainName(typed) === plainName(confirmPhrase) : typed.trim() === confirmPhrase);

  // Reset the typed phrase whenever the dialog closes (state derived during render, no effect).
  if (wasOpen !== open) {
    setWasOpen(open);
    if (!open) setTyped("");
  }

  return (
    <Dialog
      open={open}
      title={title}
      {...(description === undefined ? {} : { description })}
      onClose={onCancel}
      size="sm"
      dismissible={!busy}
      closeLabel={t("ui.confirm.cancel")}
      {...(confirmPhrase === undefined ? { focusClose: true } : { initialFocus: input })}
      footer={
        <Button
          variant={tone}
          busy={busy}
          disabled={!matches}
          onClick={() => {
            if (matches) onConfirm();
          }}
        >
          {confirmLabel}
        </Button>
      }
    >
      <form
        className="confirm"
        onSubmit={(e) => {
          e.preventDefault();
          if (matches && !busy) onConfirm();
        }}
      >
        {children}
        {confirmPhrase === undefined ? null : (
          <div className="field">
            <label htmlFor={inputId} className="field__label">
              {t("ui.confirm.typeToConfirm", { phrase: confirmPhrase })}
            </label>
            <input
              ref={input}
              id={inputId}
              className="input input--mono"
              value={typed}
              autoComplete="off"
              spellCheck={false}
              aria-describedby={`${inputId}-hint`}
              onChange={(e) => {
                setTyped(e.target.value);
              }}
            />
            <span id={`${inputId}-hint`} className="field__hint">
              {typed === "" ? t(confirmByName ? "ui.confirm.anyCase" : "ui.confirm.caseSensitive") : matches ? t("ui.confirm.matches") : t("ui.confirm.mismatch")}
            </span>
          </div>
        )}
        {described !== undefined && described.stepUpUrl !== null ? (
          <ErrorState error={failure} triggered />
        ) : message === undefined ? null : (
          <Alert tone="danger" live="assertive">
            <p>{message}</p>
          </Alert>
        )}
      </form>
    </Dialog>
  );
}
