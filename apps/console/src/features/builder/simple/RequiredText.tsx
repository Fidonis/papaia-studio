/**
 * A required short text that never leaves the app invalid (M3).
 *
 * The field shows exactly what the person types, but only a valid value
 * (not blank) reaches the app: while the field is empty the last valid
 * value stays in force, the field says so inline, and the preview and the
 * save keep working. A change from outside (undo, the assistant) replaces
 * what is shown.
 */
import { type ReactNode, useState } from "react";

import { TextField } from "../../../components/Form";
import { useI18n } from "../../../i18n";

export interface RequiredTextProps {
  readonly label: string;
  /** The value in the app (always valid). */
  readonly value: string;
  /** Called with valid values only. */
  readonly onCommit: (value: string) => void;
  readonly id?: string;
  readonly hint?: string;
  readonly maxLength?: number;
  readonly hideLabel?: boolean;
  /** Called when the field loses focus while it is blank (lists remove such entries). */
  readonly onBlurBlank?: () => void;
  /** Called with the value in force when the field loses focus (typing is done). */
  readonly onSettle?: (value: string) => void;
}

/** Stable id of a field in the simple workspace, so the problem list can lead to it. */
export function fieldId(...parts: readonly (string | number)[]): string {
  return `simple-f-${parts.map((p) => String(p).replace(/[^A-Za-z0-9_-]/gu, "_")).join("-")}`;
}

export function RequiredText({ label, value, onCommit, id, hint, maxLength = 120, hideLabel = false, onBlurBlank, onSettle }: RequiredTextProps): ReactNode {
  const { t } = useI18n();
  const [text, setText] = useState(value);
  const [synced, setSynced] = useState(value);
  // The app changed from elsewhere (undo, assistant): show the new value.
  if (value !== synced) {
    setSynced(value);
    setText(value);
  }
  const blank = text.trim() === "";
  return (
    <TextField
      label={label}
      value={text}
      required
      maxLength={maxLength}
      hideLabel={hideLabel}
      {...(id === undefined ? {} : { id })}
      {...(hint === undefined ? {} : { hint })}
      {...(blank ? { error: t("simple.validation.required", { kept: value }) } : {})}
      onChange={(next) => {
        setText(next);
        if (next.trim() === "") return;
        setSynced(next);
        onCommit(next);
      }}
      onBlur={() => {
        if (!blank) {
          onSettle?.(text.trim());
          return;
        }
        if (onBlurBlank === undefined) setText(value);
        else onBlurBlank();
      }}
    />
  );
}
