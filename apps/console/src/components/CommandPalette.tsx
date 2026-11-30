/**
 * Command palette (Ctrl/Cmd+K): jump to any page the user may open and run
 * global actions, by keyboard.
 *
 * A modal native <dialog> containing a combobox: focus stays in the search
 * field, ArrowUp/ArrowDown move the highlighted option
 * (`aria-activedescendant`), Enter runs it, Escape closes and focus returns
 * to where it was. Results are ranked with a forgiving fuzzy match on label,
 * group and keywords.
 */
import { classes } from "@papaia/kit";
import { type KeyboardEvent, type ReactNode, useEffect, useId, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router";

import { useI18n } from "../i18n";
import { type Command, useCommands } from "../lib/commands";
import { cx } from "../lib/cx";
import { fuzzyFilter } from "../lib/fuzzy";
import { isApplePlatform, useHotkey } from "../lib/hooks";
import { Icon } from "./Icon";
import { Kbd } from "./Kbd";

export function shortcutLabel(key: string): string {
  return isApplePlatform() ? `⌘ ${key}` : `Ctrl ${key}`;
}

export function CommandPalette(): ReactNode {
  const { t } = useI18n();
  const { commands, open, setOpen } = useCommands();
  const navigate = useNavigate();
  const id = useId();
  const dialog = useRef<HTMLDialogElement>(null);
  const input = useRef<HTMLInputElement>(null);
  const opener = useRef<HTMLElement | null>(null);
  const [query, setQuery] = useState("");
  const [active, setActive] = useState(0);

  useHotkey("k", () => {
    setOpen(!open);
  }, { mod: true });

  useEffect(() => {
    const el = dialog.current;
    if (el === null) return;
    if (open && !el.open) {
      opener.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
      setQuery("");
      setActive(0);
      el.showModal();
      input.current?.focus();
    } else if (!open && el.open) {
      el.close();
      opener.current?.focus();
    }
  }, [open]);

  useEffect(() => {
    const el = dialog.current;
    if (el === null) return undefined;
    const onCancel = (event: Event): void => {
      event.preventDefault();
      setOpen(false);
    };
    el.addEventListener("cancel", onCancel);
    return () => {
      el.removeEventListener("cancel", onCancel);
    };
  }, [setOpen]);

  const results = useMemo(
    () => fuzzyFilter(commands, query, (c) => [c.label, `${c.group} ${c.label}`, ...(c.keywords ?? [])]).slice(0, 40),
    [commands, query],
  );
  const groups = useMemo(() => {
    const map = new Map<string, Command[]>();
    for (const c of results) map.set(c.group, [...(map.get(c.group) ?? []), c]);
    return [...map.entries()];
  }, [results]);
  // Keep the visual (grouped) order for keyboard movement.
  const ordered = groups.flatMap(([, list]) => list);
  const activeIndex = Math.min(active, ordered.length - 1);
  const current = ordered[activeIndex];

  const run = (command: Command): void => {
    setOpen(false);
    if (command.to !== undefined) void navigate(command.to);
    command.run?.();
  };

  const onKeyDown = (event: KeyboardEvent<HTMLInputElement>): void => {
    if (event.key === "ArrowDown") {
      event.preventDefault();
      setActive((a) => (ordered.length === 0 ? 0 : (a + 1) % ordered.length));
    } else if (event.key === "ArrowUp") {
      event.preventDefault();
      setActive((a) => (ordered.length === 0 ? 0 : (a - 1 + ordered.length) % ordered.length));
    } else if (event.key === "Enter" && current !== undefined) {
      event.preventDefault();
      run(current);
    }
  };

  useEffect(() => {
    const option = document.getElementById(`${id}-opt-${String(activeIndex)}`);
    // jsdom (tests) does not implement scrollIntoView.
    if (option !== null && typeof option.scrollIntoView === "function") option.scrollIntoView({ block: "nearest" });
  }, [activeIndex, id]);

  return (
    // eslint-disable-next-line jsx-a11y/click-events-have-key-events, jsx-a11y/no-noninteractive-element-interactions
    <dialog
      ref={dialog}
      className="dialog dialog--palette"
      aria-label={t("ui.command.title")}
      onClick={(e) => {
        if (e.target === dialog.current) setOpen(false);
      }}
    >
      {open ? (
        <div className="palette">
          <div className="palette__search">
            <Icon name="search" className="palette__search-icon" />
            <input
              ref={input}
              className="palette__input"
              role="combobox"
              aria-expanded="true"
              aria-controls={`${id}-list`}
              aria-autocomplete="list"
              aria-activedescendant={current === undefined ? undefined : `${id}-opt-${String(activeIndex)}`}
              aria-label={t("ui.command.title")}
              placeholder={t("ui.command.placeholder")}
              autoComplete="off"
              spellCheck={false}
              value={query}
              onChange={(e) => {
                setQuery(e.target.value);
                setActive(0);
              }}
              onKeyDown={onKeyDown}
            />
            <Kbd>Esc</Kbd>
          </div>
          <div id={`${id}-list`} role="listbox" aria-label={t("ui.command.results")} className="palette__list">
            {ordered.length === 0 ? (
              <p className="palette__empty" role="presentation">
                {t("ui.command.empty")}
              </p>
            ) : (
              groups.map(([group, list], gi) => (
                <div key={group} role="group" aria-labelledby={`${id}-g-${String(gi)}`} className="palette__group">
                  <div id={`${id}-g-${String(gi)}`} className="palette__group-label" role="presentation">
                    {group}
                  </div>
                  {list.map((c) => {
                    const index = ordered.indexOf(c);
                    return (
                      // Options are not focusable by design: focus stays in the search field
                      // (aria-activedescendant), which handles the keyboard.
                      // eslint-disable-next-line jsx-a11y/click-events-have-key-events, jsx-a11y/interactive-supports-focus
                      <div
                        key={c.id}
                        id={`${id}-opt-${String(index)}`}
                        role="option"
                        aria-selected={index === activeIndex}
                        className={cx("palette__option", index === activeIndex && "is-active")}
                        onMouseDown={(e) => {
                          e.preventDefault();
                        }}
                        onClick={() => {
                          run(c);
                        }}
                        onPointerMove={() => {
                          if (index !== activeIndex) setActive(index);
                        }}
                      >
                        <Icon name={c.icon ?? (c.to === undefined ? "command" : "arrow-right")} className="palette__option-icon" />
                        <span className="palette__option-label">{c.label}</span>
                        {c.count === undefined || c.count.value <= 0 ? null : (
                          <>
                            <span className="palette__count" aria-hidden="true">{c.count.value > 99 ? "99+" : c.count.value}</span>
                            <span className={classes.srOnly}>{`, ${c.count.label}`}</span>
                          </>
                        )}
                        {c.shortcut === undefined ? null : <Kbd>{c.shortcut}</Kbd>}
                      </div>
                    );
                  })}
                </div>
              ))
            )}
          </div>
          <div className="palette__footer" aria-hidden="true">
            <span>
              <Kbd>↑ ↓</Kbd> {t("ui.command.navigate")}
            </span>
            <span>
              <Kbd>↵</Kbd> {t("ui.command.open")}
            </span>
            <span>
              <Kbd>Esc</Kbd> {t("ui.command.close")}
            </span>
          </div>
        </div>
      ) : null}
    </dialog>
  );
}
