/**
 * Labelled form controls. Every control has a visible label, hints and errors
 * are linked with `aria-describedby`, invalid fields set `aria-invalid`, and
 * required fields say so in text, not only with an asterisk (WCAG 1.3.1,
 * 3.3.1, 3.3.2). Layout helpers (FormSection, FormGrid, FormActions) keep
 * forms consistent across the console.
 */
import { classes } from "@papaia/kit";
import { type ChangeEvent, forwardRef, type InputHTMLAttributes, type ReactNode, useEffect, useId, useRef } from "react";

import { useI18n } from "../i18n";
import { cx } from "../lib/cx";
import { Icon, type IconName } from "./Icon";

interface FieldBase {
  readonly label: string;
  readonly hint?: string | undefined;
  readonly error?: string | undefined;
  readonly required?: boolean | undefined;
  readonly disabled?: boolean | undefined;
  /** Visually hide the label (it stays the accessible name), e.g. in filter bars. */
  readonly hideLabel?: boolean | undefined;
  /** Element id of the control, for an `ErrorSummary` link; generated when omitted. */
  readonly id?: string | undefined;
}

export function describedBy(id: string, hint: string | undefined, error: string | undefined): string | undefined {
  const ids = [hint === undefined ? "" : `${id}-hint`, error === undefined ? "" : `${id}-error`].filter((x) => x !== "");
  return ids.length === 0 ? undefined : ids.join(" ");
}

export function FieldMessages({ id, hint, error }: { readonly id: string; readonly hint?: string | undefined; readonly error?: string | undefined }): ReactNode {
  return (
    <>
      {hint === undefined ? null : (
        <span id={`${id}-hint`} className="field__hint">
          {hint}
        </span>
      )}
      {error === undefined ? null : (
        <span id={`${id}-error`} className="field__error">
          <Icon name="circle-alert" size={14} />
          {error}
        </span>
      )}
    </>
  );
}

/** Label with a textual "required" marker. */
export function FieldLabel({ htmlFor, children, required, hidden = false }: {
  readonly htmlFor: string;
  readonly children: ReactNode;
  readonly required?: boolean | undefined;
  readonly hidden?: boolean | undefined;
}): ReactNode {
  const { t } = useI18n();
  return (
    <label htmlFor={htmlFor} className={cx("field__label", hidden && classes.srOnly)}>
      {children}
      {required === true ? (
        <span className="field__required">
          <span aria-hidden="true"> *</span>
          <span className={classes.srOnly}> ({t("ui.form.required")})</span>
        </span>
      ) : null}
    </label>
  );
}

export interface InputProps extends Omit<InputHTMLAttributes<HTMLInputElement>, "size"> {
  /** Leading decorative icon, e.g. `search`. */
  readonly icon?: IconName;
  readonly invalid?: boolean;
}

/** Bare text input with the console look; prefer TextField, which adds the label. */
export const Input = forwardRef<HTMLInputElement, InputProps>(function Input({ icon, invalid, className, ...rest }, ref) {
  const input = (
    <input
      ref={ref}
      autoComplete="off"
      {...rest}
      className={cx("input", icon !== undefined && "input--with-icon", className)}
      aria-invalid={invalid === true ? true : rest["aria-invalid"]}
    />
  );
  if (icon === undefined) return input;
  return (
    <span className="input-wrap">
      <Icon name={icon} className="input-wrap__icon" />
      {input}
    </span>
  );
});

export interface TextFieldProps extends FieldBase {
  readonly value: string;
  readonly onChange: (value: string) => void;
  readonly type?: "text" | "search" | "number" | "date" | "email" | "url" | "datetime-local";
  readonly autoComplete?: string;
  /** Lower bound: a number, or an ISO date (`YYYY-MM-DD`) for `type="date"`. */
  readonly min?: number | string;
  /** Upper bound: a number, or an ISO date (`YYYY-MM-DD`) for `type="date"`. */
  readonly max?: number | string;
  readonly name?: string;
  readonly placeholder?: string;
  readonly icon?: IconName;
  readonly maxLength?: number;
  readonly readOnly?: boolean;
  readonly inputMode?: InputHTMLAttributes<HTMLInputElement>["inputMode"];
  readonly onBlur?: () => void;
  readonly className?: string;
}

export function TextField({
  label, hint, error, required, disabled, hideLabel, value, onChange, type = "text", autoComplete, min, max, name,
  placeholder, icon, maxLength, readOnly, inputMode, onBlur, className, id: fixedId,
}: TextFieldProps): ReactNode {
  const generated = useId();
  const id = fixedId ?? generated;
  return (
    <div className={cx("field", className)}>
      <FieldLabel htmlFor={id} required={required} hidden={hideLabel}>
        {label}
      </FieldLabel>
      <Input
        id={id}
        name={name}
        type={type}
        value={value}
        required={required}
        disabled={disabled}
        readOnly={readOnly}
        min={min}
        max={max}
        maxLength={maxLength}
        placeholder={placeholder}
        inputMode={inputMode}
        {...(icon === undefined ? {} : { icon })}
        autoComplete={autoComplete ?? "off"}
        invalid={error !== undefined}
        aria-describedby={describedBy(id, hint, error)}
        onBlur={onBlur}
        onChange={(e: ChangeEvent<HTMLInputElement>) => {
          onChange(e.target.value);
        }}
      />
      <FieldMessages id={id} hint={hint} error={error} />
    </div>
  );
}

export interface TextAreaProps extends FieldBase {
  readonly value: string;
  readonly onChange: (value: string) => void;
  readonly rows?: number;
  readonly maxLength?: number;
  readonly placeholder?: string;
  /** Shows "n / max" under the field when `maxLength` is set. */
  readonly showCount?: boolean;
  readonly mono?: boolean;
}

export function TextArea({ label, hint, error, required, disabled, hideLabel, value, onChange, rows = 4, maxLength, placeholder, showCount = false, mono = false, id: fixedId }: TextAreaProps): ReactNode {
  const generated = useId();
  const id = fixedId ?? generated;
  const { number } = useI18n();
  return (
    <div className="field">
      <FieldLabel htmlFor={id} required={required} hidden={hideLabel}>
        {label}
      </FieldLabel>
      <textarea
        id={id}
        className={cx("textarea", mono && "textarea--mono")}
        rows={rows}
        value={value}
        required={required}
        disabled={disabled}
        maxLength={maxLength}
        placeholder={placeholder}
        aria-invalid={error === undefined ? undefined : true}
        aria-describedby={describedBy(id, hint, error)}
        onChange={(e) => {
          onChange(e.target.value);
        }}
      />
      <FieldMessages id={id} hint={hint} error={error} />
      {showCount && maxLength !== undefined ? (
        <span className="field__count" aria-hidden="true">
          {number(value.length)} / {number(maxLength)}
        </span>
      ) : null}
    </div>
  );
}

export interface Option {
  readonly value: string;
  readonly label: string;
  /** Secondary text (radio cards, comboboxes). */
  readonly description?: string;
  readonly disabled?: boolean;
}

export interface SelectFieldProps extends FieldBase {
  readonly value: string;
  readonly onChange: (value: string) => void;
  readonly options: readonly Option[];
  /** Label of an empty first option, e.g. "All departments". */
  readonly emptyLabel?: string;
  readonly className?: string;
  /** Further options in labelled groups (`<optgroup>`), after `options`. */
  readonly groups?: readonly { readonly label: string; readonly options: readonly Option[] }[];
}

/** Native select: best keyboard and screen reader support for short lists. */
export function SelectField({ label, hint, error, required, disabled, hideLabel, value, onChange, options, emptyLabel, className, groups, id: fixedId }: SelectFieldProps): ReactNode {
  const generated = useId();
  const id = fixedId ?? generated;
  return (
    <div className={cx("field", className)}>
      <FieldLabel htmlFor={id} required={required} hidden={hideLabel}>
        {label}
      </FieldLabel>
      <span className="select-wrap">
        <select
          id={id}
          className="select"
          value={value}
          required={required}
          disabled={disabled}
          aria-invalid={error === undefined ? undefined : true}
          aria-describedby={describedBy(id, hint, error)}
          onChange={(e) => {
            onChange(e.target.value);
          }}
        >
          {emptyLabel === undefined ? null : <option value="">{emptyLabel}</option>}
          {options.map((o) => (
            <option key={o.value} value={o.value} disabled={o.disabled}>
              {o.label}
            </option>
          ))}
          {groups?.map((g) => (
            <optgroup key={g.label} label={g.label}>
              {g.options.map((o) => (
                <option key={o.value} value={o.value} disabled={o.disabled}>
                  {o.label}
                </option>
              ))}
            </optgroup>
          ))}
        </select>
        <Icon name="chevrons-up-down" className="select-wrap__icon" size={14} />
      </span>
      <FieldMessages id={id} hint={hint} error={error} />
    </div>
  );
}

export interface ChoiceGroupProps extends FieldBase {
  readonly options: readonly Option[];
  readonly selected: readonly string[];
  readonly onChange: (selected: string[]) => void;
  /** Radio buttons (single choice) or checkboxes (multiple). */
  readonly multiple: boolean;
  /** Bordered cards with descriptions instead of a plain list. */
  readonly variant?: "list" | "cards" | "inline";
}

export function ChoiceGroup({ label, hint, error, disabled, options, selected, onChange, multiple, variant = "list", required, id: fixedId }: ChoiceGroupProps): ReactNode {
  const generated = useId();
  const id = fixedId ?? generated;
  const { t } = useI18n();
  return (
    <fieldset
      id={fixedId}
      className={cx("field", "choice-group", `choice-group--${variant}`)}
      aria-describedby={describedBy(id, hint, error)}
      aria-invalid={error === undefined ? undefined : true}
      disabled={disabled}
    >
      <legend className="field__label">
        {label}
        {required === true ? <span className={classes.srOnly}> ({t("ui.form.required")})</span> : null}
      </legend>
      <div className="choice-group__options">
        {options.map((o) => {
          const optionId = `${id}-${o.value}`;
          const checked = selected.includes(o.value);
          return (
            <div className={cx("choice", checked && "is-checked")} key={o.value}>
              <input
                id={optionId}
                className={multiple ? "checkbox" : "radio"}
                type={multiple ? "checkbox" : "radio"}
                name={id}
                value={o.value}
                checked={checked}
                disabled={o.disabled}
                // Named by its label element explicitly as well: some assistive
                // tools resolve only aria-labelledby and otherwise fall back to the id.
                aria-labelledby={`${optionId}-label`}
                aria-describedby={o.description === undefined ? undefined : `${optionId}-desc`}
                onChange={() => {
                  if (!multiple) {
                    onChange([o.value]);
                  } else {
                    onChange(checked ? selected.filter((v) => v !== o.value) : [...selected, o.value]);
                  }
                }}
              />
              <span className="choice__text">
                <label id={`${optionId}-label`} htmlFor={optionId}>
                  {o.label}
                </label>
                {o.description === undefined ? null : (
                  <span id={`${optionId}-desc`} className="choice__description">
                    {o.description}
                  </span>
                )}
              </span>
            </div>
          );
        })}
      </div>
      <FieldMessages id={id} hint={hint} error={error} />
    </fieldset>
  );
}

export interface RadioGroupProps extends Omit<ChoiceGroupProps, "multiple" | "selected" | "onChange"> {
  readonly value: string;
  readonly onChange: (value: string) => void;
}

/** Single choice; a thin wrapper over ChoiceGroup with a scalar value. */
export function RadioGroup({ value, onChange, ...rest }: RadioGroupProps): ReactNode {
  return (
    <ChoiceGroup
      {...rest}
      multiple={false}
      selected={[value]}
      onChange={(values) => {
        onChange(values[0] ?? "");
      }}
    />
  );
}

export interface CheckboxProps {
  readonly label: ReactNode;
  readonly checked: boolean;
  readonly onChange: (checked: boolean) => void;
  readonly description?: string;
  /** Mixed state, e.g. "some rows selected". */
  readonly indeterminate?: boolean;
  readonly disabled?: boolean;
  /** Hide the visible label (tables); it stays the accessible name. */
  readonly hideLabel?: boolean;
  readonly error?: string;
  readonly name?: string;
}

export function Checkbox({ label, checked, onChange, description, indeterminate = false, disabled, hideLabel = false, error, name }: CheckboxProps): ReactNode {
  const id = useId();
  const ref = useRef<HTMLInputElement>(null);
  useEffect(() => {
    if (ref.current !== null) ref.current.indeterminate = indeterminate;
  }, [indeterminate]);
  return (
    <div className={cx("choice", "checkbox-field")}>
      <input
        ref={ref}
        id={id}
        name={name}
        type="checkbox"
        className="checkbox"
        checked={checked}
        disabled={disabled}
        aria-checked={indeterminate ? "mixed" : undefined}
        aria-invalid={error === undefined ? undefined : true}
        aria-describedby={cx(description !== undefined && `${id}-desc`, error !== undefined && `${id}-error`) || undefined}
        onChange={(e) => {
          onChange(e.target.checked);
        }}
      />
      <span className={cx("choice__text", hideLabel && classes.srOnly)}>
        <label htmlFor={id}>{label}</label>
        {description === undefined ? null : (
          <span id={`${id}-desc`} className="choice__description">
            {description}
          </span>
        )}
        {error === undefined ? null : (
          <span id={`${id}-error`} className="field__error">
            {error}
          </span>
        )}
      </span>
    </div>
  );
}

export interface SwitchProps {
  readonly label: string;
  readonly checked: boolean;
  readonly onChange: (checked: boolean) => void;
  readonly description?: string;
  readonly disabled?: boolean;
  readonly busy?: boolean;
}

/**
 * On/off switch for settings that apply immediately (`role="switch"`).
 * For values submitted with a form, use Checkbox.
 */
export function Switch({ label, checked, onChange, description, disabled = false, busy = false }: SwitchProps): ReactNode {
  const id = useId();
  return (
    <div className="switch-field">
      <button
        id={id}
        type="button"
        role="switch"
        aria-checked={checked}
        aria-labelledby={`${id}-label`}
        aria-describedby={description === undefined ? undefined : `${id}-desc`}
        aria-busy={busy || undefined}
        disabled={disabled || busy}
        className="switch"
        onClick={() => {
          onChange(!checked);
        }}
      >
        <span className="switch__thumb" aria-hidden="true" />
      </button>
      <span className="choice__text">
        <span id={`${id}-label`} className="switch-field__label">
          {label}
        </span>
        {description === undefined ? null : (
          <span id={`${id}-desc`} className="choice__description">
            {description}
          </span>
        )}
      </span>
    </div>
  );
}

/** A titled group of fields, with the description in a side column on wide screens. */
export interface FormError {
  /** Id of the control the error belongs to. */
  readonly field: string;
  /** The same message the field shows. */
  readonly message: string;
}

export interface ErrorSummaryProps {
  readonly errors: readonly FormError[];
  /**
   * Increases with every failed submit; the summary takes focus each time, so
   * screen readers announce it and keyboard users start from it.
   */
  readonly attempt: number;
  readonly title?: string;
}

/**
 * The form's errors at the top, each a link to its field (ADR-0064). Shown
 * only while there are errors; the fields keep their inline messages.
 */
export function ErrorSummary({ errors, attempt, title }: ErrorSummaryProps): ReactNode {
  const { t, tp } = useI18n();
  const box = useRef<HTMLDivElement>(null);
  const titleId = useId();
  useEffect(() => {
    if (attempt > 0) box.current?.focus();
  }, [attempt]);
  if (errors.length === 0) return null;
  return (
    <div ref={box} className="error-summary" role="alert" aria-labelledby={titleId} tabIndex={-1}>
      <h2 id={titleId} className="error-summary__title">
        {title ?? tp("ui.form.errorSummary", errors.length)}
      </h2>
      <ul className="error-summary__list">
        {errors.map((error) => (
          <li key={error.field}>
            <a
              href={`#${error.field}`}
              onClick={(event) => {
                event.preventDefault();
                const element = document.getElementById(error.field);
                // A group of choices (fieldset) is reached through its first control.
                const field = element?.matches("input, select, textarea, button") === true ? element : (element?.querySelector<HTMLElement>("input, select, textarea, button") ?? element);
                if (typeof field?.scrollIntoView === "function") field.scrollIntoView({ block: "center" });
                field?.focus();
              }}
            >
              {error.message}
            </a>
          </li>
        ))}
      </ul>
      <p className={classes.srOnly}>{t("ui.form.errorSummaryHint")}</p>
    </div>
  );
}

export function FormSection({ title, description, children }: { readonly title: string; readonly description?: string; readonly children: ReactNode }): ReactNode {
  const id = useId();
  return (
    <section className="form-section" aria-labelledby={id}>
      <div className="form-section__intro">
        <h2 id={id} className="form-section__title">
          {title}
        </h2>
        {description === undefined ? null : <p className="form-section__description">{description}</p>}
      </div>
      <div className="form-section__fields">{children}</div>
    </section>
  );
}

/** Responsive grid of fields (one column on small screens). */
export function FormGrid({ children, columns = 2 }: { readonly children: ReactNode; readonly columns?: 2 | 3 }): ReactNode {
  return <div className={`form-grid form-grid--${String(columns)}`}>{children}</div>;
}

/** Footer with the form's buttons, primary action last. */
export function FormActions({ children, sticky = false }: { readonly children: ReactNode; readonly sticky?: boolean }): ReactNode {
  return <div className={cx("form-actions", sticky && "form-actions--sticky")}>{children}</div>;
}
