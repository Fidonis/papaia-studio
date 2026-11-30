/**
 * Menu button (WAI-ARIA menu button pattern).
 *
 * Trigger: Enter, Space or ArrowDown open the menu on the first item, ArrowUp
 * on the last. Inside: arrows move (wrapping), Home/End jump, typing a letter
 * jumps to the next item starting with it, Escape closes and returns focus to
 * the trigger, Tab closes. Checkbox items keep the menu open so several can
 * be toggled (column visibility); radio items close it like actions.
 */
import { type KeyboardEvent, type ReactNode, useEffect, useId, useRef, useState } from "react";
import { useNavigate } from "react-router";

import { cx } from "../lib/cx";
import { useOnClickOutside } from "../lib/hooks";
import { type ButtonVariant } from "./Button";
import { Icon, type IconName } from "./Icon";
import { Kbd } from "./Kbd";

export type MenuEntry =
  | {
      readonly type?: "item";
      readonly id: string;
      readonly label: string;
      readonly icon?: IconName;
      readonly onSelect?: () => void;
      /** Router path to navigate to. */
      readonly to?: string;
      readonly danger?: boolean;
      readonly disabled?: boolean;
      readonly shortcut?: string;
      readonly description?: string;
    }
  | { readonly type: "checkbox"; readonly id: string; readonly label: string; readonly checked: boolean; readonly onChange: (checked: boolean) => void; readonly disabled?: boolean }
  | { readonly type: "radio"; readonly id: string; readonly label: string; readonly checked: boolean; readonly onSelect: () => void; readonly icon?: IconName }
  | { readonly type: "separator"; readonly id: string }
  | { readonly type: "label"; readonly id: string; readonly label: string };

export interface DropdownMenuProps {
  /** Accessible name of the trigger (and the menu). */
  readonly label: string;
  readonly items: readonly MenuEntry[];
  /** Visible trigger text; omit for an icon-only trigger. */
  readonly triggerText?: string;
  readonly triggerIcon?: IconName;
  readonly triggerVariant?: ButtonVariant;
  readonly triggerSize?: "sm" | "md";
  /** Custom trigger content (avatar + name in the user menu). */
  readonly triggerContent?: ReactNode;
  readonly triggerClassName?: string;
  /**
   * Accessible name of a trigger with custom content, when its visible text
   * may be hidden (the collapsed sidebar shows only icons).
   */
  readonly triggerLabel?: string | undefined;
  readonly align?: "start" | "end";
  /** Where the menu opens; "above" for triggers at the bottom of the screen. */
  readonly placement?: "below" | "above";
  /** Header content above the items (e.g. the signed-in user). */
  readonly header?: ReactNode;
}

type Actionable = Exclude<MenuEntry, { type: "separator" } | { type: "label" }>;

function isActionable(entry: MenuEntry): entry is Actionable {
  return entry.type !== "separator" && entry.type !== "label" && !("disabled" in entry && entry.disabled);
}

export function DropdownMenu({
  label, items, triggerText, triggerIcon = "ellipsis", triggerVariant = "ghost", triggerSize = "md", triggerContent, triggerClassName, triggerLabel, align = "end", placement = "below", header,
}: DropdownMenuProps): ReactNode {
  const id = useId();
  const navigate = useNavigate();
  const [open, setOpen] = useState(false);
  const [focusIndex, setFocusIndex] = useState(0);
  const trigger = useRef<HTMLButtonElement>(null);
  const anchor = useRef<HTMLSpanElement>(null);
  const itemRefs = useRef<(HTMLElement | null)[]>([]);
  const actionable = items.filter(isActionable);

  useOnClickOutside([anchor], () => {
    setOpen(false);
  }, open);

  useEffect(() => {
    if (open) itemRefs.current[focusIndex]?.focus();
  }, [open, focusIndex]);

  const openAt = (index: number): void => {
    setFocusIndex(index);
    setOpen(true);
  };
  const close = (refocus: boolean): void => {
    setOpen(false);
    if (refocus) trigger.current?.focus();
  };

  const activate = (entry: Actionable): void => {
    if (entry.type === "checkbox") {
      entry.onChange(!entry.checked);
      return;
    }
    if (entry.type === "radio") {
      close(true);
      entry.onSelect();
      return;
    }
    close(true);
    if (entry.to !== undefined) void navigate(entry.to);
    entry.onSelect?.();
  };

  const onTriggerKey = (event: KeyboardEvent<HTMLButtonElement>): void => {
    if (event.key === "ArrowDown" || event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      openAt(0);
    } else if (event.key === "ArrowUp") {
      event.preventDefault();
      openAt(actionable.length - 1);
    }
  };

  const onMenuKey = (event: KeyboardEvent<HTMLDivElement>): void => {
    const count = actionable.length;
    switch (event.key) {
      case "ArrowDown":
        event.preventDefault();
        setFocusIndex((i) => (i + 1) % count);
        break;
      case "ArrowUp":
        event.preventDefault();
        setFocusIndex((i) => (i - 1 + count) % count);
        break;
      case "Home":
        event.preventDefault();
        setFocusIndex(0);
        break;
      case "End":
        event.preventDefault();
        setFocusIndex(count - 1);
        break;
      case "Escape":
        event.preventDefault();
        event.stopPropagation();
        close(true);
        break;
      case "Tab":
        close(false);
        break;
      default:
        if (event.key.length === 1 && /\S/u.test(event.key)) {
          const key = event.key.toLowerCase();
          for (let step = 1; step <= count; step++) {
            const index = (focusIndex + step) % count;
            if (actionable[index]?.label.toLowerCase().startsWith(key) === true) {
              setFocusIndex(index);
              break;
            }
          }
        }
    }
  };

  let actionIndex = -1;
  return (
    <span ref={anchor} className="menu-anchor">
      <button
        ref={trigger}
        type="button"
        className={cx("btn", `btn--${triggerVariant === "default" ? "secondary" : triggerVariant}`, triggerSize === "sm" && "btn--sm", triggerText === undefined && triggerContent === undefined && "btn--icon", triggerClassName)}
        aria-haspopup="menu"
        aria-expanded={open}
        aria-controls={open ? id : undefined}
        aria-label={triggerLabel ?? (triggerText === undefined && triggerContent === undefined ? label : undefined)}
        onClick={() => {
          if (open) close(false);
          else openAt(0);
        }}
        onKeyDown={onTriggerKey}
      >
        {triggerContent ?? (
          <>
            <Icon name={triggerIcon} />
            {triggerText}
            {triggerText === undefined ? null : <Icon name="chevron-down" size={14} />}
          </>
        )}
      </button>
      {open ? (
        <div className={cx("menu", `menu--${align}`, placement === "above" && "menu--above")}>
          {header === undefined ? null : <div className="menu__header">{header}</div>}
          <div id={id} role="menu" aria-label={label} className="menu__list" tabIndex={-1} onKeyDown={onMenuKey}>
            {items.map((entry) => {
              if (entry.type === "separator") return <div key={entry.id} role="separator" className="menu__separator" />;
              if (entry.type === "label") return <div key={entry.id} role="presentation" className="menu__label">{entry.label}</div>;
              const disabled = "disabled" in entry && entry.disabled;
              const index = disabled ? -1 : ++actionIndex;
              const role = entry.type === "checkbox" ? "menuitemcheckbox" : entry.type === "radio" ? "menuitemradio" : "menuitem";
              const checked = entry.type === "checkbox" || entry.type === "radio" ? entry.checked : undefined;
              const icon = entry.type === "checkbox" ? undefined : entry.icon;
              return (
                // `role` is menuitem, menuitemcheckbox or menuitemradio (computed above), all interactive.
                // eslint-disable-next-line jsx-a11y/no-static-element-interactions
                <div
                  key={entry.id}
                  ref={(el) => {
                    if (index >= 0) itemRefs.current[index] = el;
                  }}
                  role={role}
                  tabIndex={-1}
                  aria-checked={checked}
                  aria-disabled={disabled || undefined}
                  className={cx("menu__item", entry.type !== "checkbox" && entry.type !== "radio" && entry.danger === true && "menu__item--danger")}
                  onClick={() => {
                    if (!disabled) activate(entry);
                  }}
                  onKeyDown={(event) => {
                    if (!disabled && (event.key === "Enter" || event.key === " ")) {
                      event.preventDefault();
                      activate(entry);
                    }
                  }}
                  onPointerMove={() => {
                    if (index >= 0 && index !== focusIndex) setFocusIndex(index);
                  }}
                >
                  <span className="menu__check" aria-hidden="true">
                    {checked === true ? <Icon name="check" size={14} /> : icon === undefined ? null : <Icon name={icon} size={14} />}
                  </span>
                  <span className="menu__text">
                    {entry.label}
                    {entry.type === undefined || entry.type === "item" ? (
                      entry.description === undefined ? null : <span className="menu__description">{entry.description}</span>
                    ) : null}
                  </span>
                  {(entry.type === undefined || entry.type === "item") && entry.shortcut !== undefined ? <Kbd>{entry.shortcut}</Kbd> : null}
                </div>
              );
            })}
          </div>
        </div>
      ) : null}
    </span>
  );
}
