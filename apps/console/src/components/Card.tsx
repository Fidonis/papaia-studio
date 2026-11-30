/**
 * Cards group related content on a raised surface. A card with a title is a
 * labelled region only when `landmark` is set, to avoid flooding screen
 * reader landmark lists on dashboards.
 */
import { type ReactNode, useId } from "react";

import { cx } from "../lib/cx";
import { Icon, type IconName } from "./Icon";

export interface CardProps {
  readonly title?: string;
  readonly description?: string;
  readonly icon?: IconName;
  /** Controls in the card header (buttons, menus). */
  readonly actions?: ReactNode;
  readonly footer?: ReactNode;
  readonly children?: ReactNode;
  /** Heading level of the title (default 2). */
  readonly level?: 2 | 3 | 4;
  readonly padding?: "none" | "sm" | "md";
  readonly landmark?: boolean;
  readonly className?: string;
  /** Highlight state, e.g. danger zone. */
  readonly tone?: "default" | "danger" | "muted";
}

export function Card({ title, description, icon, actions, footer, children, level = 2, padding = "md", landmark = false, className, tone = "default" }: CardProps): ReactNode {
  const id = useId();
  const Heading = `h${String(level)}` as "h2" | "h3" | "h4";
  const Root = landmark && title !== undefined ? "section" : "div";
  return (
    <Root className={cx("card", `card--pad-${padding}`, tone !== "default" && `card--${tone}`, className)} aria-labelledby={Root === "section" ? id : undefined}>
      {title === undefined && actions === undefined ? null : (
        <div className="card__header">
          {icon === undefined ? null : (
            <span className="card__icon">
              <Icon name={icon} />
            </span>
          )}
          <div className="card__heading">
            {title === undefined ? null : (
              <Heading id={id} className="card__title">
                {title}
              </Heading>
            )}
            {description === undefined ? null : <p className="card__description">{description}</p>}
          </div>
          {actions === undefined ? null : <div className="card__actions">{actions}</div>}
        </div>
      )}
      {children === undefined ? null : <div className="card__body">{children}</div>}
      {footer === undefined ? null : <div className="card__footer">{footer}</div>}
    </Root>
  );
}

/** Responsive grid for cards and KPI tiles. */
export function Grid({ children, min = "16rem", className }: { readonly children: ReactNode; readonly min?: string; readonly className?: string }): ReactNode {
  return (
    <div className={cx("grid", className)} style={{ gridTemplateColumns: `repeat(auto-fill, minmax(min(${min}, 100%), 1fr))` }}>
      {children}
    </div>
  );
}

/** Definition list for key/value details. */
export function DescriptionList({ items, columns = 1 }: {
  readonly items: readonly { readonly term: string; readonly value: ReactNode }[];
  readonly columns?: 1 | 2;
}): ReactNode {
  return (
    <dl className={cx("dl", columns === 2 && "dl--2")}>
      {items.map((i) => (
        <div key={i.term} className="dl__row">
          <dt>{i.term}</dt>
          <dd>{i.value}</dd>
        </div>
      ))}
    </dl>
  );
}
