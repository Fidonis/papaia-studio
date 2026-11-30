/**
 * Non-modal popover for small interactive panels (filters, column pickers,
 * details). The trigger exposes `aria-expanded` and `aria-controls`; on open,
 * focus moves to the first control in the panel; Escape or a press outside
 * closes it and Escape returns focus to the trigger. For menus of actions use
 * DropdownMenu, for read-only hints Tooltip.
 */
import { type ReactNode, type Ref, useEffect, useId, useRef, useState } from "react";

import { cx } from "../lib/cx";
import { focusableWithin } from "../lib/focus";
import { useOnClickOutside } from "../lib/hooks";

export interface PopoverTriggerProps {
  readonly ref: Ref<HTMLButtonElement>;
  readonly "aria-expanded": boolean;
  readonly "aria-controls": string;
  readonly onClick: () => void;
}

export interface PopoverProps {
  /** Accessible name of the panel. */
  readonly label: string;
  readonly trigger: (props: PopoverTriggerProps) => ReactNode;
  readonly children: ReactNode | ((close: () => void) => ReactNode);
  readonly align?: "start" | "end";
  readonly className?: string;
  /** Controlled open state (optional). */
  readonly open?: boolean;
  readonly onOpenChange?: (open: boolean) => void;
}

export function Popover({ label, trigger, children, align = "start", className, open: controlled, onOpenChange }: PopoverProps): ReactNode {
  const id = useId();
  const [internal, setInternal] = useState(false);
  const open = controlled ?? internal;
  const triggerRef = useRef<HTMLButtonElement>(null);
  const panel = useRef<HTMLDivElement>(null);
  const anchor = useRef<HTMLSpanElement>(null);

  const setOpen = (value: boolean): void => {
    if (controlled === undefined) setInternal(value);
    onOpenChange?.(value);
  };
  const close = (): void => {
    setOpen(false);
  };

  useOnClickOutside([anchor], close, open);

  useEffect(() => {
    if (!open || panel.current === null) return;
    const first = focusableWithin(panel.current)[0];
    (first ?? panel.current).focus();
  }, [open]);

  return (
    <span ref={anchor} className="popover-anchor">
      {trigger({
        ref: triggerRef,
        "aria-expanded": open,
        "aria-controls": id,
        onClick: () => {
          setOpen(!open);
        },
      })}
      {open ? (
        // The panel handles Escape for the whole popover, as the dialog pattern requires.
        // eslint-disable-next-line jsx-a11y/no-noninteractive-element-interactions
        <div
          ref={panel}
          id={id}
          role="dialog"
          aria-label={label}
          tabIndex={-1}
          className={cx("popover", `popover--${align}`, className)}
          onKeyDown={(event) => {
            if (event.key === "Escape") {
              event.stopPropagation();
              close();
              triggerRef.current?.focus();
            }
          }}
        >
          {typeof children === "function" ? children(close) : children}
        </div>
      ) : null}
    </span>
  );
}
