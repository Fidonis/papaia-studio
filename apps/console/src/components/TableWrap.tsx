/**
 * Horizontal scroll container for plain `<table>` markup (`.table-wrap`).
 *
 * A scrollable region must be reachable and named for keyboard and screen
 * reader users (axe: scrollable-region-focusable, WCAG 2.1.1). The wrapper
 * is therefore a focusable, labelled region; pass the table's caption as
 * `label`. Lists with sorting, filters or paging use `DataTable`, which does
 * the same for its own scroll area.
 */
import type { ReactNode } from "react";

import { cx } from "../lib/cx";

export interface TableWrapProps {
  /** Accessible name of the scroll region, normally the table caption. */
  readonly label: string;
  readonly className?: string;
  readonly children: ReactNode;
}

export function TableWrap({ label, className, children }: TableWrapProps): ReactNode {
  return (
    // eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex
    <div className={cx("table-wrap", className)} tabIndex={0} role="region" aria-label={label}>
      {children}
    </div>
  );
}
