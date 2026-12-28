/** Input controls for table columns, shared by the form block and inline edit. */
import type { ComponentChild } from "preact";

import type { Column } from "../types.js";
import { html } from "./env.js";
import { editableNumber, parseNumber, toNumber, type DataRow, type Value } from "./format.js";
import type { Locale, Translate } from "./i18n.js";

/** Value of a control while editing: text for inputs, a flag for checkboxes. */
export type Draft = string | boolean;

export interface InputProps {
  readonly id: string;
  readonly column: Column;
  readonly value: Draft;
  readonly invalid: boolean;
  readonly describedBy: string | undefined;
  readonly label?: string;
  readonly t: Translate;
  readonly disabled?: boolean;
  onChange(value: Draft): void;
}

function pad(n: number): string {
  return String(n).padStart(2, "0");
}

/** Draft value for a stored cell; numbers are written as the person would type them. */
export function toDraft(column: Column, value: Value, locale: Locale): Draft {
  if (column.type === "boolean") return value === true;
  if (value === null || value === undefined) return "";
  if (column.type === "decimal" || column.type === "integer") {
    const number = toNumber(value);
    if (number !== undefined) return editableNumber(number, locale);
  }
  if (column.type === "datetime" && typeof value === "string") {
    const date = new Date(value);
    if (!Number.isNaN(date.getTime())) {
      return `${String(date.getFullYear())}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`;
    }
  }
  return typeof value === "object" ? JSON.stringify(value) : String(value);
}

/** Draft value for a form field default. */
export function defaultDraft(column: Column, value: string | number | boolean | undefined, locale: Locale): Draft {
  return toDraft(column, value, locale);
}

export type Parsed = { ok: true; value: string | number | boolean | null } | { ok: false; error: "missing" | "number" | "integer" };

/** Converts a draft into the stored value, checking required and number input. */
export function parseDraft(column: Column, draft: Draft, locale: Locale): Parsed {
  if (column.type === "boolean") {
    return column.required === true && draft !== true ? { ok: false, error: "missing" } : { ok: true, value: draft === true };
  }
  const text = typeof draft === "string" ? draft.trim() : "";
  if (text === "") {
    return column.required === true ? { ok: false, error: "missing" } : { ok: true, value: null };
  }
  switch (column.type) {
    case "integer": {
      const n = parseNumber(text, locale);
      return n !== undefined && Number.isSafeInteger(n) ? { ok: true, value: n } : { ok: false, error: "integer" };
    }
    case "decimal": {
      const n = parseNumber(text, locale);
      return n !== undefined ? { ok: true, value: n } : { ok: false, error: "number" };
    }
    case "datetime": {
      const date = new Date(text);
      return Number.isNaN(date.getTime()) ? { ok: false, error: "missing" } : { ok: true, value: date.toISOString() };
    }
    default:
      return { ok: true, value: text };
  }
}

/** Builds the row to write from drafts; returns errors per column instead when invalid. */
export function rowFromDrafts(columns: readonly Column[], drafts: Readonly<Record<string, Draft>>, locale: Locale): { row: Record<string, string | number | boolean | null>; errors: Record<string, "missing" | "number" | "integer"> } {
  const row: Record<string, string | number | boolean | null> = {};
  const errors: Record<string, "missing" | "number" | "integer"> = {};
  for (const column of columns) {
    const parsed = parseDraft(column, drafts[column.name] ?? (column.type === "boolean" ? false : ""), locale);
    if (parsed.ok) {
      row[column.name] = parsed.value;
    } else {
      errors[column.name] = parsed.error;
    }
  }
  return { row, errors };
}

export function draftsOf(columns: readonly Column[], row: DataRow, locale: Locale): Record<string, Draft> {
  return Object.fromEntries(columns.map((c) => [c.name, toDraft(c, row[c.name], locale)]));
}

/** The control for one column (photo columns are handled by the form itself). */
export function columnInput(props: InputProps): ComponentChild {
  const { id, column, value, invalid, describedBy, t } = props;
  const common = {
    id,
    name: column.name,
    disabled: props.disabled === true,
    "aria-invalid": invalid ? "true" : undefined,
    "aria-describedby": describedBy,
    "aria-required": column.required === true ? "true" : undefined,
    "aria-label": props.label,
  };
  const onText = (event: Event): void => {
    props.onChange((event.currentTarget as HTMLInputElement).value);
  };
  switch (column.type) {
    case "boolean":
      return html`<input ...${common} type="checkbox" class="pb-check" checked=${value === true} onChange=${(e: Event) => {
        props.onChange((e.currentTarget as HTMLInputElement).checked);
      }} />`;
    case "longtext":
      return html`<textarea ...${common} class="pb-input" rows="4" maxlength="4000" value=${value} onInput=${onText}></textarea>`;
    case "choice": {
      const options = column.options ?? [];
      return html`<select ...${common} class="pb-input" value=${value} onChange=${onText}>
        <option value="">${t("form.choose")}</option>
        ${options.map((o) => html`<option value=${o}>${o}</option>`)}
      </select>`;
    }
    case "integer":
      return html`<input ...${common} class="pb-input" type="text" inputmode="numeric" autocomplete="off" value=${value} onInput=${onText} />`;
    case "decimal":
      return html`<input ...${common} class="pb-input" type="text" inputmode="decimal" autocomplete="off" value=${value} onInput=${onText} />`;
    case "date":
      return html`<input ...${common} class="pb-input" type="date" value=${value} onInput=${onText} />`;
    case "datetime":
      return html`<input ...${common} class="pb-input" type="datetime-local" value=${value} onInput=${onText} />`;
    default:
      return html`<input ...${common} class="pb-input" type="text" maxlength="4000" autocomplete="off" value=${value} onInput=${onText} />`;
  }
}
