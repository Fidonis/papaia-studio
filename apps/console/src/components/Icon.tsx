/**
 * Inline SVG icons (vendored Lucide subset, see icons/lucide.ts).
 *
 * Icons are decorative by default (`aria-hidden`), because the text next to
 * them carries the meaning. A standalone icon needs `label`, which turns it
 * into `role="img"` with an accessible name. Inline SVG instead of an icon
 * font or sprite request: nothing extra to load, nothing the CSP must allow.
 */
import { createElement, type ReactNode } from "react";

import { cx } from "../lib/cx";
import { ICON_NODES, type IconName } from "./icons/lucide";

export type { IconName } from "./icons/lucide";

export interface IconProps {
  readonly name: IconName;
  /** Pixel size; defaults to 16 (1em of the base text size is too small for 14 px text). */
  readonly size?: number;
  /** Accessible name; omit for decorative icons. */
  readonly label?: string;
  readonly className?: string;
  readonly strokeWidth?: number;
}

export function Icon({ name, size = 16, label, className, strokeWidth = 2 }: IconProps): ReactNode {
  const nodes = ICON_NODES[name];
  return (
    <svg
      xmlns="http://www.w3.org/2000/svg"
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={strokeWidth}
      strokeLinecap="round"
      strokeLinejoin="round"
      className={cx("icon", className)}
      focusable="false"
      {...(label === undefined ? { "aria-hidden": true } : { role: "img", "aria-label": label })}
    >
      {nodes.map(([tag, attrs], index) => createElement(tag, { key: index, ...attrs }))}
    </svg>
  );
}

/** Animated spinner, decorative; pair it with a live status text. */
export function Spinner({ size = 16, className }: { readonly size?: number; readonly className?: string }): ReactNode {
  return <Icon name="loader-circle" size={size} className={cx("spinner", className)} />;
}
