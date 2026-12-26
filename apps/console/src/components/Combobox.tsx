/**
 * Single-select combobox with list autocomplete (WAI-ARIA 1.2 combobox
 * pattern): focus stays in the text field and the highlighted option is
 * exposed with `aria-activedescendant`.
 *
 * Keys: ArrowDown/ArrowUp open and move, Enter selects, Escape closes (a
 * second Escape clears the text), Tab closes and keeps the selection. Leaving
 * the field restores the selected option's label, so the visible text never
 * pretends a value that is not selected. Use it for long lists (users,
 * connectors, views); short lists are better served by SelectField.
 */
import { type KeyboardEvent, type ReactNode, useId, useMemo, useRef, useState } from "react";

import { useI18n } from "../i18n";
import { cx } from "../lib/cx";
import { fuzzyFilter } from "../lib/fuzzy";
import { describedBy, FieldLabel, FieldMessages, type Option } from "./Form";
import { Icon } from "./Icon";

export interface ComboboxProps {
  readonly label: string;
  readonly options: readonly Option[];
  readonly value: string | null;
  readonly onChange: (value: string | null) => void;
  readonly hint?: string;
  readonly error?: string;
  readonly placeholder?: string;
  readonly required?: boolean;
  readonly disabled?: boolean;
  /** Show a clear button when a value is selected. */
  readonly clearable?: boolean;
  /** Maximum options rendered at once; the rest is reachable by typing. */
  readonly limit?: number;
  /**
   * Set when the server searches: called with the typed text (empty when the
   * list closes), and `options` are shown as given instead of filtered here.
   */
  readonly onQuery?: (text: string) => void;
  /** Options for the current text are on their way. */
  readonly loading?: boolean;
}

export function Combobox({ label, options, value, onChange, hint, error, placeholder, required, disabled, clearable = true, limit = 50, onQuery, loading = false }: ComboboxProps): ReactNode {
  const { t } = useI18n();
  const id = useId();
  const listId = `${id}-list`;
  const input = useRef<HTMLInputElement>(null);
  const selected = options.find((o) => o.value === value);
  const [text, setTextState] = useState<string | null>(null);
  const setText = (next: string | null): void => {
    setTextState(next);
    onQuery?.(next ?? "");
  };
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(0);

  const query = text ?? "";
  const searched = onQuery !== undefined;
  const filtered = useMemo(
    () => (searched ? options : fuzzyFilter(options, query, (o) => [o.label, o.description ?? ""])).filter((o) => o.disabled !== true).slice(0, limit),
    [options, query, limit, searched],
  );
  const activeIndex = Math.min(active, filtered.length - 1);
  const activeOption = open ? filtered[activeIndex] : undefined;

  const choose = (option: Option): void => {
    onChange(option.value);
    setText(null);
    setOpen(false);
  };

  const onKeyDown = (event: KeyboardEvent<HTMLInputElement>): void => {
    switch (event.key) {
      case "ArrowDown":
        event.preventDefault();
        if (!open) {
          setOpen(true);
          setActive(Math.max(0, filtered.findIndex((o) => o.value === value)));
        } else setActive((a) => Math.min(a + 1, filtered.length - 1));
        break;
      case "ArrowUp":
        event.preventDefault();
        if (!open) setOpen(true);
        setActive((a) => Math.max(a - 1, 0));
        break;
      case "Enter":
        if (open && activeOption !== undefined) {
          event.preventDefault();
          choose(activeOption);
        }
        break;
      case "Escape":
        if (open) {
          event.preventDefault();
          setOpen(false);
        } else if (query !== "") {
          event.preventDefault();
          setText(null);
        }
        break;
      case "Tab":
        setOpen(false);
        break;
      default:
        break;
    }
  };

  return (
    <div className="field combobox">
      <FieldLabel htmlFor={id} required={required}>
        {label}
      </FieldLabel>
      <span className="combobox__control">
        <input
          ref={input}
          id={id}
          className="input combobox__input"
          role="combobox"
          aria-expanded={open}
          aria-controls={listId}
          aria-autocomplete="list"
          aria-activedescendant={activeOption === undefined ? undefined : `${id}-opt-${String(activeIndex)}`}
          aria-invalid={error === undefined ? undefined : true}
          aria-describedby={describedBy(id, hint, error)}
          autoComplete="off"
          spellCheck={false}
          placeholder={placeholder}
          disabled={disabled}
          required={required}
          value={text ?? selected?.label ?? ""}
          onChange={(e) => {
            setText(e.target.value);
            setActive(0);
            setOpen(true);
          }}
          onClick={() => {
            setOpen(true);
          }}
          onBlur={() => {
            setOpen(false);
            setText(null);
          }}
          onKeyDown={onKeyDown}
        />
        {clearable && selected !== undefined && disabled !== true ? (
          <button
            type="button"
            className="combobox__clear"
            aria-label={t("ui.combobox.clear")}
            onClick={() => {
              onChange(null);
              setText(null);
              input.current?.focus();
            }}
          >
            <Icon name="x" size={14} />
          </button>
        ) : null}
        <Icon name="chevrons-up-down" className="combobox__chevron" size={14} />
      </span>
      <div id={listId} role="listbox" aria-label={label} className={cx("listbox", "combobox__list", !open && "is-hidden")} hidden={!open}>
        {filtered.length === 0 ? (
          <div className="listbox__empty" role="presentation">
            {t(loading ? "common.loading" : "ui.combobox.noResults")}
          </div>
        ) : (
          filtered.map((o, index) => (
            // Keyboard selection happens in the input (aria-activedescendant); the click is the pointer path.
            // eslint-disable-next-line jsx-a11y/click-events-have-key-events, jsx-a11y/interactive-supports-focus
            <div
              key={o.value}
              id={`${id}-opt-${String(index)}`}
              role="option"
              aria-selected={o.value === value}
              className={cx("listbox__option", o === activeOption && "is-active")}
              onMouseDown={(e) => {
                // Keep focus in the input; selection happens on click.
                e.preventDefault();
              }}
              onClick={() => {
                choose(o);
              }}
            >
              <span className="listbox__label">{o.label}</span>
              {o.description === undefined ? null : <span className="listbox__description">{o.description}</span>}
              {o.value === value ? <Icon name="check" className="listbox__check" size={14} /> : null}
            </div>
          ))
        )}
      </div>
      <FieldMessages id={id} hint={hint} error={error} />
    </div>
  );
}
