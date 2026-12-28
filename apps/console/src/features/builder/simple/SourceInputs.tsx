/**
 * Values a company source needs: fixed arguments of a function, parameters of a
 * data view (a fixed value or an attribute of the signed-in person). Used by the
 * start page and the Data tab, so that both ask in the same way.
 */
import { type ReactNode, useState } from "react";

import { SelectField, TextField } from "../../../components/Form";
import { useI18n } from "../../../i18n";
import { numberText, parseNumber } from "./fields";
import type { ParamBinding, Scalar } from "./model";
import type { InputSpec } from "./startFromSource";

/** Longest text the file holds as an argument. */
const MAX_TEXT = 500;

export interface FixedValueProps {
  readonly label: string;
  readonly spec: InputSpec;
  readonly value: Scalar | undefined;
  /** Called with a value that fits the type, or `undefined` while there is none. */
  readonly onChange: (value: Scalar | undefined) => void;
  /** Says at the field that a value is missing (after an attempt to go on). */
  readonly missing?: boolean;
  /** View parameters take whole numbers only (schema of the file). */
  readonly whole?: boolean;
}

export function FixedValue({ label, spec, value, onChange, missing = false, whole = false }: FixedValueProps): ReactNode {
  const { t, locale } = useI18n();
  const shown = (v: Scalar | undefined): string => (v === undefined ? "" : typeof v === "number" ? numberText(v, locale) : String(v));
  const [text, setText] = useState(() => shown(value));
  const [synced, setSynced] = useState(value);
  // Changed from elsewhere (undo): show the new value.
  if (value !== synced) {
    setSynced(value);
    setText(shown(value));
  }
  const required = missing && value === undefined ? t("simple.source.valueRequired") : undefined;
  const common = { label, required: true, ...(spec.description === undefined ? {} : { hint: spec.description }) };
  if (spec.type === "boolean" || spec.options !== undefined) {
    const options = spec.options === undefined ? [{ value: true, label: t("common.yes") }, { value: false, label: t("common.no") }] : spec.options.map((o) => ({ value: o, label: String(o) }));
    return (
      <SelectField
        {...common}
        value={options.some((o) => o.value === value) ? JSON.stringify(value) : ""}
        emptyLabel={t("simple.data.toolListNone")}
        options={options.map((o) => ({ value: JSON.stringify(o.value), label: o.label }))}
        {...(required === undefined ? {} : { error: required })}
        onChange={(v) => {
          onChange(options.find((o) => JSON.stringify(o.value) === v)?.value);
        }}
      />
    );
  }
  const isNumber = spec.type === "number" || spec.type === "integer";
  const integer = spec.type === "integer" || whole;
  const read = (input: string): Scalar | undefined => {
    if (!isNumber) return input.trim() === "" ? undefined : input;
    const parsed = parseNumber(input, locale);
    return parsed === undefined || (integer && !Number.isSafeInteger(parsed)) ? undefined : parsed;
  };
  const unreadable = isNumber && text.trim() !== "" && read(text) === undefined ? t(integer ? "simple.source.wholeNumber" : "simple.source.number") : undefined;
  const error = unreadable ?? required;
  return (
    <TextField
      {...common}
      type={spec.type === "date" ? "date" : "text"}
      {...(isNumber ? { inputMode: "decimal" as const } : {})}
      value={text}
      maxLength={MAX_TEXT}
      {...(error === undefined ? {} : { error })}
      onChange={(input) => {
        const next = read(input);
        setText(input);
        setSynced(next);
        onChange(next);
      }}
    />
  );
}

/** Whether an attribute of the person can stand in a parameter: attributes are words, not numbers. */
const takesClaim = (spec: InputSpec): boolean => spec.type === "text";

export interface ParamInputProps {
  readonly spec: InputSpec;
  readonly claims: readonly string[];
  readonly binding: ParamBinding | undefined;
  readonly onChange: (binding: ParamBinding | undefined) => void;
  readonly required: boolean;
  readonly missing?: boolean;
}

/** A parameter of a data view: nothing (when optional), a fixed value, or an attribute of the person. */
export function ParamInput({ spec, claims, binding, onChange, required, missing = false }: ParamInputProps): ReactNode {
  const { t } = useI18n();
  const claim = binding !== undefined && "from_claim" in binding ? binding.from_claim : undefined;
  const value = binding !== undefined && "value" in binding ? binding.value : undefined;
  // "Fixed value" is chosen before there is a value.
  const [fixed, setFixed] = useState(false);
  const mode = claim !== undefined ? `claim:${claim}` : value !== undefined || fixed ? "value" : "";
  const offered = [...new Set([...(takesClaim(spec) ? claims : []), ...(claim === undefined ? [] : [claim])])];
  return (
    <div className="simple-param">
      <SelectField
        label={t("simple.data.param", { param: spec.name })}
        required={required}
        value={mode}
        emptyLabel={required ? t("simple.data.toolListNone") : t("simple.data.paramNone")}
        options={[{ value: "value", label: t("simple.data.paramValue") }, ...offered.map((c) => ({ value: `claim:${c}`, label: t("simple.data.paramClaim", { claim: c }) }))]}
        {...(missing && mode === "" ? { error: t("simple.source.paramRequired") } : {})}
        onChange={(v) => {
          setFixed(v === "value");
          if (v !== mode) onChange(v.startsWith("claim:") ? { from_claim: v.slice(6) } : undefined);
        }}
      />
      {mode === "value" ? (
        <FixedValue
          label={t("simple.data.paramValueOf", { param: spec.name })}
          spec={spec}
          value={value}
          whole
          missing={missing}
          onChange={(v) => {
            setFixed(true);
            onChange(v === undefined ? undefined : { value: v });
          }}
        />
      ) : null}
    </div>
  );
}
