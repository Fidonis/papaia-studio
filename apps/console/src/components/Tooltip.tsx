/**
 * Tooltip for supplementary text (WCAG 1.4.13 "content on hover or focus"):
 *
 * - appears on hover after a short delay and immediately on keyboard focus;
 * - stays while the pointer moves onto it (hoverable) and until the trigger
 *   loses hover/focus (persistent);
 * - Escape hides it without moving focus (dismissible).
 *
 * It never holds essential information or interactive content; use Popover
 * for that. Positioned with `position: fixed` from the trigger's rectangle so
 * scroll containers do not clip it. With `labelOnly`, the text repeats the
 * trigger's accessible name and is hidden from assistive technology to avoid
 * a double announcement.
 */
import { cloneElement, type FocusEvent, isValidElement, type ReactElement, type ReactNode, useEffect, useId, useRef, useState } from "react";

import { cx } from "../lib/cx";

export type TooltipSide = "top" | "bottom" | "left" | "right";

export interface TooltipProps {
  readonly content: ReactNode;
  readonly children: ReactElement;
  readonly side?: TooltipSide;
  /** The content repeats the trigger's accessible name (icon buttons). */
  readonly labelOnly?: boolean;
  readonly delayMs?: number;
}

interface Position {
  readonly top: number;
  readonly left: number;
}

const GAP = 6;

function place(rect: DOMRect, side: TooltipSide): Position {
  switch (side) {
    case "bottom":
      return { top: rect.bottom + GAP, left: rect.left + rect.width / 2 };
    case "left":
      return { top: rect.top + rect.height / 2, left: rect.left - GAP };
    case "right":
      return { top: rect.top + rect.height / 2, left: rect.right + GAP };
    default:
      return { top: rect.top - GAP, left: rect.left + rect.width / 2 };
  }
}

function focusVisible(el: HTMLElement): boolean {
  try {
    return el.matches(":focus-visible");
  } catch {
    return true;
  }
}

export function Tooltip({ content, children, side = "top", labelOnly = false, delayMs = 400 }: TooltipProps): ReactNode {
  const id = useId();
  const wrapper = useRef<HTMLSpanElement>(null);
  const timer = useRef<number | undefined>(undefined);
  const [open, setOpen] = useState(false);
  const [pos, setPos] = useState<Position>({ top: 0, left: 0 });

  const show = (immediate: boolean): void => {
    window.clearTimeout(timer.current);
    const run = (): void => {
      const target = wrapper.current?.firstElementChild;
      if (target instanceof HTMLElement) setPos(place(target.getBoundingClientRect(), side));
      setOpen(true);
    };
    if (immediate) run();
    else timer.current = window.setTimeout(run, delayMs);
  };
  const hide = (): void => {
    window.clearTimeout(timer.current);
    setOpen(false);
  };

  useEffect(() => {
    if (!open) return undefined;
    const onKey = (event: KeyboardEvent): void => {
      if (event.key === "Escape") setOpen(false);
    };
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);

  useEffect(() => () => {
    window.clearTimeout(timer.current);
  }, []);

  const trigger = isValidElement<{ "aria-describedby"?: string | undefined }>(children) && !labelOnly
    ? cloneElement(children, { "aria-describedby": cx(children.props["aria-describedby"], open && id) || undefined })
    : children;

  return (
    // The wrapper only observes hover and focus of the trigger it wraps; the trigger stays the interactive element.
    // eslint-disable-next-line jsx-a11y/no-static-element-interactions
    <span
      ref={wrapper}
      className="tooltip-anchor"
      onPointerEnter={() => {
        show(false);
      }}
      onPointerLeave={hide}
      onFocus={(event: FocusEvent) => {
        // Only keyboard focus shows the tooltip at once; a click focuses too.
        const target = event.target;
        show(!(target instanceof HTMLElement) || focusVisible(target));
      }}
      onBlur={hide}
    >
      {trigger}
      {open ? (
        <span
          id={id}
          role={labelOnly ? undefined : "tooltip"}
          aria-hidden={labelOnly || undefined}
          className={`tooltip tooltip--${side}`}
          style={{ top: pos.top, left: pos.left }}
        >
          {content}
        </span>
      ) : null}
    </span>
  );
}
