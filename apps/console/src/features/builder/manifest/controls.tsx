/**
 * Small controls of the manifest form that the shared form library does not
 * have: a list of short texts (labels, groups, test users) and the inline
 * governance note that says what a choice means for the review.
 */
import { type KeyboardEvent, type ReactNode, useId, useState } from "react";

import { Button } from "../../../components/Button";
import { Badge } from "../../../components/Feedback";
import { describedBy, FieldMessages, Input } from "../../../components/Form";
import { TierBadge } from "../../../components/Governance";
import { useI18n } from "../../../i18n";
import type { Path } from "./yamlDoc";
import { pathKey } from "./model";

/** Marks the field of a manifest path so the issue summary can move focus to it. */
export function At({ path, children, className }: { readonly path: Path; readonly children: ReactNode; readonly className?: string }): ReactNode {
  return (
    <div data-manifest-path={pathKey(path)} className={className}>
      {children}
    </div>
  );
}

export interface Decision {
  readonly allowed: boolean;
  readonly reason_code: string;
  readonly required_level: string;
  readonly tier: string;
}

/** "Raises the review to tier H" and, when the author lacks it, the qualification needed. */
export function DecisionNote({ decision }: { readonly decision: Decision | undefined }): ReactNode {
  const { t } = useI18n();
  if (decision === undefined) return null;
  const raises = decision.tier !== "G";
  if (!raises && decision.allowed) return null;
  return (
    <span className="manifest-note">
      {raises ? (
        <span className="manifest-note__item">
          <TierBadge tier={decision.tier} compact /> {t("manifestForm.tierNote", { tier: decision.tier })}
        </span>
      ) : null}
      {decision.allowed ? null : (
        <span className="manifest-note__item">
          <Badge tone="warning" icon="lock">
            {t("manifestForm.needsLevel", { level: decision.required_level })}
          </Badge>
        </span>
      )}
    </span>
  );
}

/** Plain-language governance note under a field or a section. */
export function GovNote({ children, tone = "info" }: { readonly children: ReactNode; readonly tone?: "info" | "warning" }): ReactNode {
  return <p className={`manifest-gov manifest-gov--${tone}`}>{children}</p>;
}

export interface TagListFieldProps {
  readonly label: string;
  readonly values: readonly string[];
  readonly onChange: (values: string[]) => void;
  readonly hint?: string | undefined;
  readonly error?: string | undefined;
  /** Each item must match; invalid input is not added and explained. */
  readonly pattern?: RegExp | undefined;
  readonly patternHint?: string | undefined;
  readonly suggestions?: readonly string[];
  readonly max?: number;
  readonly disabled?: boolean;
}

/** A list of short texts: type and press Enter (or "Add"); each item has its own remove button. */
export function TagListField({ label, values, onChange, hint, error, pattern, patternHint, suggestions = [], max, disabled = false }: TagListFieldProps): ReactNode {
  const { t } = useI18n();
  const id = useId();
  const [draft, setDraft] = useState("");
  const [local, setLocal] = useState<string | undefined>();
  const full = max !== undefined && values.length >= max;
  const add = (): void => {
    const value = draft.trim();
    if (value === "") return;
    if (pattern !== undefined && !pattern.test(value)) {
      setLocal(patternHint ?? t("manifestForm.issue.pattern"));
      return;
    }
    setLocal(undefined);
    if (!values.includes(value)) onChange([...values, value]);
    setDraft("");
  };
  const shown = local ?? error;
  return (
    <div className="field">
      <label className="field__label" htmlFor={id}>
        {label}
      </label>
      {values.length === 0 ? null : (
        <ul className="manifest-tags" aria-label={label}>
          {values.map((value) => (
            <li key={value} className="manifest-tags__item">
              <span>{value}</span>
              <button
                type="button"
                className="manifest-tags__remove"
                disabled={disabled}
                aria-label={`${t("manifestForm.remove")}: ${value}`}
                onClick={() => {
                  onChange(values.filter((v) => v !== value));
                }}
              >
                ×
              </button>
            </li>
          ))}
        </ul>
      )}
      <div className="manifest-inline">
        <Input
          id={id}
          value={draft}
          disabled={disabled || full}
          list={suggestions.length > 0 ? `${id}-list` : undefined}
          invalid={shown !== undefined}
          aria-describedby={describedBy(id, hint, shown)}
          onChange={(e) => {
            setDraft(e.target.value);
            setLocal(undefined);
          }}
          onKeyDown={(e: KeyboardEvent<HTMLInputElement>) => {
            if (e.key === "Enter") {
              e.preventDefault();
              add();
            }
          }}
        />
        <Button size="sm" icon="plus" disabled={disabled || full || draft.trim() === ""} onClick={add}>
          {t("manifestForm.add")}
        </Button>
      </div>
      {suggestions.length > 0 ? (
        <datalist id={`${id}-list`}>
          {suggestions.map((s) => (
            <option key={s} value={s} />
          ))}
        </datalist>
      ) : null}
      <FieldMessages id={id} hint={hint} error={shown} />
    </div>
  );
}
