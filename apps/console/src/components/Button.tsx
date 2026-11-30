/**
 * Buttons.
 *
 * Variants follow emphasis, not colour names: `primary` (one per view),
 * `secondary` (default), `ghost` (toolbars, low emphasis), `danger`
 * (destructive) and `link`. `default` is kept as an alias of `secondary`.
 * Busy buttons stay in the tab order and announce `aria-busy`, so focus is not
 * lost while an action runs.
 */
import { type ButtonHTMLAttributes, forwardRef, type ReactNode } from "react";
import { Link, type LinkProps } from "react-router";

import { cx } from "../lib/cx";
import { Icon, type IconName, Spinner } from "./Icon";
import { Tooltip } from "./Tooltip";

export type ButtonVariant = "default" | "primary" | "secondary" | "ghost" | "danger" | "link";
/** `kiosk` is the glove-size control of shared terminals (56 px, UI-12). */
export type ButtonSize = "sm" | "md" | "lg" | "kiosk";

function classes(variant: ButtonVariant, size: ButtonSize, extra: string | undefined, block: boolean): string {
  const v = variant === "default" ? "secondary" : variant;
  return cx("btn", `btn--${v}`, size !== "md" && `btn--${size}`, block && "btn--block", extra);
}

export interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  readonly variant?: ButtonVariant;
  readonly size?: ButtonSize;
  /** Shorthand for `size="sm"` (kept for existing callers). */
  readonly small?: boolean;
  /** Shows a busy state; the button stays focusable and announces `aria-busy`. */
  readonly busy?: boolean;
  readonly icon?: IconName;
  readonly iconEnd?: IconName;
  /** Full width. */
  readonly block?: boolean;
  /** Trailing arrow of a call to action, as on the website (decorative). */
  readonly arrow?: boolean;
}

function Arrow(): ReactNode {
  return (
    <span className="btn__arrow" aria-hidden="true">
      →
    </span>
  );
}

/** Button with `type="button"` by default, so it never submits a form by accident. */
export const Button = forwardRef<HTMLButtonElement, ButtonProps>(function Button(
  { variant = "default", size, small = false, busy = false, icon, iconEnd, block = false, arrow = false, className, type, children, disabled, ...rest },
  ref,
) {
  const s = size ?? (small ? "sm" : "md");
  return (
    <button
      {...rest}
      ref={ref}
      type={type ?? "button"}
      className={classes(variant, s, className, block)}
      disabled={disabled === true || busy}
      aria-busy={busy || undefined}
    >
      {busy ? <Spinner /> : icon === undefined ? null : <Icon name={icon} />}
      {children}
      {iconEnd === undefined ? null : <Icon name={iconEnd} />}
      {arrow ? <Arrow /> : null}
    </button>
  );
});

export interface LinkButtonProps extends LinkProps {
  readonly variant?: ButtonVariant;
  readonly size?: ButtonSize;
  readonly small?: boolean;
  readonly icon?: IconName;
  readonly iconEnd?: IconName;
  /** Trailing arrow of a call to action. */
  readonly arrow?: boolean;
}

/** Router link styled as a button. */
export function LinkButton({ variant = "default", size, small = false, icon, iconEnd, arrow = false, className, children, ...rest }: LinkButtonProps): ReactNode {
  return (
    <Link {...rest} className={classes(variant, size ?? (small ? "sm" : "md"), className, false)}>
      {icon === undefined ? null : <Icon name={icon} />}
      {children}
      {iconEnd === undefined ? null : <Icon name={iconEnd} />}
      {arrow ? <Arrow /> : null}
    </Link>
  );
}

export interface IconButtonProps extends Omit<ButtonHTMLAttributes<HTMLButtonElement>, "children" | "aria-label"> {
  readonly icon: IconName;
  /** Accessible name, also shown as tooltip. Required: an icon alone has no name. */
  readonly label: string;
  readonly variant?: Exclude<ButtonVariant, "link">;
  readonly size?: ButtonSize;
  readonly busy?: boolean;
  /** Hide the tooltip (e.g. when a visible label sits next to the button). */
  readonly noTooltip?: boolean;
}

/** Square icon-only button with an accessible name and a tooltip. */
export const IconButton = forwardRef<HTMLButtonElement, IconButtonProps>(function IconButton(
  { icon, label, variant = "ghost", size = "md", busy = false, noTooltip = false, className, type, disabled, ...rest },
  ref,
) {
  const button = (
    <button
      {...rest}
      ref={ref}
      type={type ?? "button"}
      aria-label={label}
      className={cx(classes(variant, size, className, false), "btn--icon")}
      disabled={disabled === true || busy}
      aria-busy={busy || undefined}
    >
      {busy ? <Spinner /> : <Icon name={icon} size={size === "sm" ? 14 : 16} />}
    </button>
  );
  return noTooltip ? button : <Tooltip content={label} labelOnly>{button}</Tooltip>;
});
