/**
 * Tabs following the WAI-ARIA Authoring Practices pattern: arrow keys, Home and
 * End move between tabs; only the selected tab is in the tab order.
 */
import { type KeyboardEvent, type ReactNode, useId, useLayoutEffect, useRef, useState } from "react";

import { cx } from "../lib/cx";
import { Icon, type IconName } from "./Icon";

/** Elements that take keyboard focus on their own. */
const FOCUSABLE =
  'a[href], button:not([disabled]), input:not([type="hidden"]):not([disabled]), select:not([disabled]), textarea:not([disabled]), summary, [tabindex]:not([tabindex="-1"])';

export interface TabItem {
  readonly id: string;
  readonly label: string;
  readonly content: ReactNode;
  readonly icon?: IconName;
  /** Count shown next to the label (e.g. open items). */
  readonly count?: number;
}

export interface TabsProps {
  readonly label: string;
  readonly items: readonly TabItem[];
  readonly selected: string;
  readonly onSelect: (id: string) => void;
  /** `line` (page sections, default) or `segmented` (compact view switches). */
  readonly variant?: "line" | "segmented";
}

export function Tabs({ label, items, selected, onSelect, variant = "line" }: TabsProps): ReactNode {
  const base = useId();
  const refs = useRef(new Map<string, HTMLButtonElement>());
  const current = items.find((i) => i.id === selected) ?? items[0];
  const panelRef = useRef<HTMLDivElement>(null);
  // APG: the panel itself takes focus only while its content has nothing focusable, so
  // keyboard users still reach a panel of plain text; a panel with controls is not a
  // second, overlapping target around them (kit design check target-gap).
  const [panelFocusable, setPanelFocusable] = useState(true);
  useLayoutEffect(() => {
    const panel = panelRef.current;
    if (panel === null) return undefined;
    const update = (): void => {
      setPanelFocusable(panel.querySelector(FOCUSABLE) === null);
    };
    update();
    const observer = new MutationObserver(update);
    observer.observe(panel, { childList: true, subtree: true, attributes: true, attributeFilter: ["tabindex", "disabled", "href"] });
    return () => {
      observer.disconnect();
    };
  }, [current?.id]);

  const onKeyDown = (event: KeyboardEvent<HTMLButtonElement>, index: number): void => {
    let next: number | undefined;
    if (event.key === "ArrowRight") next = (index + 1) % items.length;
    else if (event.key === "ArrowLeft") next = (index - 1 + items.length) % items.length;
    else if (event.key === "Home") next = 0;
    else if (event.key === "End") next = items.length - 1;
    const target = next === undefined ? undefined : items[next];
    if (target !== undefined) {
      event.preventDefault();
      onSelect(target.id);
      refs.current.get(target.id)?.focus();
    }
  };

  return (
    <div className={cx("tabs", `tabs--${variant}`)}>
      <div role="tablist" aria-label={label} className="tabs__list">
        {items.map((item, index) => {
          const active = item.id === current?.id;
          return (
            <button
              key={item.id}
              ref={(el) => {
                if (el === null) refs.current.delete(item.id);
                else refs.current.set(item.id, el);
              }}
              type="button"
              role="tab"
              id={`${base}-tab-${item.id}`}
              aria-selected={active}
              aria-controls={`${base}-panel-${item.id}`}
              tabIndex={active ? 0 : -1}
              onClick={() => {
                onSelect(item.id);
              }}
              onKeyDown={(e) => {
                onKeyDown(e, index);
              }}
            >
              {item.icon === undefined ? null : <Icon name={item.icon} />}
              {item.label}
              {item.count === undefined ? null : <span className="tabs__count">{item.count}</span>}
            </button>
          );
        })}
      </div>
      {current === undefined ? null : (
        // eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex -- APG: see panelFocusable
        <div ref={panelRef} role="tabpanel" className="tabs__panel" tabIndex={panelFocusable ? 0 : undefined} id={`${base}-panel-${current.id}`} aria-labelledby={`${base}-tab-${current.id}`}>
          {current.content}
        </div>
      )}
    </div>
  );
}
