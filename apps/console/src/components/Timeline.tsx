/**
 * Vertical timeline, e.g. the governance trail of an app or the history of a
 * review. An ordered list with real time elements; the marker icon and tone
 * are decorative, the title states what happened.
 */
import type { ReactNode } from "react";

import { useI18n } from "../i18n";
import { cx } from "../lib/cx";
import { Icon, type IconName } from "./Icon";

export interface TimelineItem {
  readonly id: string;
  readonly title: ReactNode;
  /** ISO 8601 timestamp. */
  readonly at: string;
  readonly actor?: string;
  readonly description?: ReactNode;
  readonly icon?: IconName;
  readonly tone?: "neutral" | "info" | "success" | "warning" | "danger";
}

export function Timeline({ items, label }: { readonly items: readonly TimelineItem[]; readonly label: string }): ReactNode {
  const { dateTime, relativeTime } = useI18n();
  return (
    <ol className="timeline" aria-label={label}>
      {items.map((item) => (
        <li key={item.id} className={cx("timeline__item", `timeline__item--${item.tone ?? "neutral"}`)}>
          <span className="timeline__marker" aria-hidden="true">
            <Icon name={item.icon ?? "circle-dot"} size={14} />
          </span>
          <div className="timeline__content">
            <p className="timeline__title">{item.title}</p>
            <p className="timeline__meta">
              {item.actor === undefined ? null : <span className="timeline__actor">{item.actor}</span>}
              <time dateTime={item.at} title={dateTime(item.at)}>
                {relativeTime(item.at)}
              </time>
            </p>
            {item.description === undefined ? null : <div className="timeline__description">{item.description}</div>}
          </div>
        </li>
      ))}
    </ol>
  );
}
