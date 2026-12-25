/**
 * The customer's own limits in a document block (ADR-0103): rules in the order
 * they are looked at, and for each number the field that holds its unit.
 */
import { type ReactNode, useRef } from "react";

import { Button, IconButton } from "../../../components/Button";
import { SelectField, TextField } from "../../../components/Form";
import { useI18n } from "../../../i18n";
import { focusEntry, useEditor } from "./context";
import { opsFor, RuleValue } from "./DashboardInspectors";
import { usePatch } from "./fields";
import { type Column, compact, type DocumentBlock, findTable, isNumberType, LIMIT_TONES, type LimitRule, type LimitTone, MAX_LIMITS, newLimit, type StatusOp, withUnit } from "./model";
import { fieldId, RequiredText } from "./RequiredText";

const nameOf = (column: Column): string => column.label ?? column.name;

/** Until the author names a unit no value fits: the result stays open instead of wrong. */
const NO_UNIT = "?";

function UnitFields({ block, columns }: { readonly block: DocumentBlock; readonly columns: readonly Column[] }): ReactNode {
  const { t } = useI18n();
  const patch = usePatch(block);
  const holders = columns.filter((c) => c.type === "text" || c.type === "choice");
  const numbers = columns.filter((c) => isNumberType(c.type) && block.limits?.rules.some((r) => r.field === c.name));
  return numbers.map((column) => {
    const field = nameOf(column);
    const holder = block.fields.find((f) => f.column === column.name)?.unitColumn;
    const unit = block.limits?.rules.find((r) => r.field === column.name)?.unit ?? NO_UNIT;
    return (
      <div key={column.name}>
        <SelectField
          label={t("simple.document.unitFor", { field })}
          hint={t("simple.document.unitHint")}
          value={holder ?? ""}
          emptyLabel={t("simple.document.unitNone")}
          options={holders.map((c) => ({ value: c.name, label: nameOf(c) }))}
          onChange={(v) => {
            patch(t("simple.document.unitFor", { field }), withUnit(block, column.name, v === "" ? undefined : v, unit));
          }}
        />
        {holder === undefined ? null : (
          <RequiredText
            label={t("simple.document.unitOf", { field })}
            hint={t("simple.document.unitOfHint")}
            value={unit}
            maxLength={20}
            onCommit={(v) => {
              patch(t("simple.document.unitOf", { field }), withUnit(block, column.name, holder, v));
            }}
          />
        )}
      </div>
    );
  });
}

export function LimitsInspector({ block }: { readonly block: DocumentBlock }): ReactNode {
  const { t } = useI18n();
  const { screens, announce } = useEditor();
  const patch = usePatch(block);
  const list = useRef<HTMLOListElement>(null);
  const adder = useRef<HTMLButtonElement>(null);
  const { limits } = block;
  if (limits === undefined) return null;
  const { rules } = limits;
  const columns = (findTable(screens, block.table)?.columns ?? []).filter((c) => block.fields.some((f) => f.column === c.name));
  const set = (next: readonly LimitRule[]): void => {
    patch(t("simple.document.limits"), { limits: { ...limits, rules: next } });
  };
  const update = (index: number, change: Partial<LimitRule>): void => {
    set(rules.map((r, i) => (i === index ? { ...r, ...change } : r)));
  };
  const swap = (from: number, to: number): void => {
    const next = [...rules];
    const [moved] = next.splice(from, 1);
    if (moved === undefined) return;
    next.splice(to, 0, moved);
    set(next);
  };
  /** A rule for another field starts anew and takes over the unit its limits already have. */
  const about = (column: Column, text: string): LimitRule => {
    const holder = block.fields.find((f) => f.column === column.name)?.unitColumn;
    return compact({ ...newLimit(column, text), unit: holder === undefined ? undefined : (rules.find((r) => r.field === column.name)?.unit ?? NO_UNIT) });
  };
  return (
    <fieldset className="simple-fieldset">
      <legend>{t("simple.document.limits")}</legend>
      <TextField label={t("simple.document.limitsTitle")} value={limits.title ?? ""} maxLength={120} onChange={(v) => { patch(t("simple.document.limitsTitle"), { limits: compact({ ...limits, title: v === "" ? undefined : v }) }); }} />
      <p className="meta">{t("simple.document.limitsOrder")}</p>
      {rules.length === 0 ? <p role="status">{t("simple.document.limitsEmpty")}</p> : null}
      <ol ref={list} className="simple-rules">
        {rules.map((rule, i) => {
          const column = columns.find((c) => c.name === rule.field);
          const ops = opsFor(column?.type);
          return (
            <li key={i} className={`simple-rule simple-rule--${rule.tone}`} aria-label={t("simple.inspector.ruleN", { n: i + 1, text: rule.text })}>
              <SelectField
                label={t("simple.document.limitField")}
                value={rule.field}
                options={[...columns.map((c) => ({ value: c.name, label: nameOf(c) })), ...(column === undefined ? [{ value: rule.field, label: t("simple.inspector.unknownField", { name: rule.field }) }] : [])]}
                onChange={(v) => {
                  const next = columns.find((c) => c.name === v);
                  if (next !== undefined) set(rules.map((r, j) => (j === i ? { ...about(next, r.text), tone: r.tone } : r)));
                }}
              />
              {ops.length > 1 ? (
                <SelectField label={t("simple.inspector.ruleWhen")} value={rule.op} options={ops.map((op) => ({ value: op, label: t(`simple.inspector.ops.${op}`) }))} onChange={(v) => { update(i, { op: v as StatusOp }); }} />
              ) : null}
              <RuleValue id={fieldId(block.id, "limits", i)} rule={rule} field={column === undefined ? undefined : { ...column, label: nameOf(column) }} onChange={(value) => { update(i, { value }); }} />
              <SelectField label={t("simple.inspector.ruleTone")} value={rule.tone} options={LIMIT_TONES.map((tone) => ({ value: tone, label: t(`simple.inspector.tones.${tone}`) }))} onChange={(v) => { update(i, { tone: v as LimitTone }); }} />
              <RequiredText label={t("simple.document.limitReason")} value={rule.text} maxLength={120} onCommit={(text) => { update(i, { text }); }} />
              <span className="simple-rule__actions">
                <IconButton icon="arrow-up" size="sm" label={t("simple.inspector.ruleUp", { text: rule.text })} disabled={i === 0} onClick={() => { swap(i, i - 1); }} />
                <IconButton icon="arrow-down" size="sm" label={t("simple.inspector.ruleDown", { text: rule.text })} disabled={i === rules.length - 1} onClick={() => { swap(i, i + 1); }} />
                <IconButton icon="trash-2" size="sm" label={t("simple.inspector.ruleRemove", { text: rule.text })} onClick={() => {
                  set(rules.filter((_, j) => j !== i));
                  announce?.(t("simple.removedAnnounce", { name: rule.text }));
                  focusEntry(() => list.current, i, () => adder.current);
                }} />
              </span>
            </li>
          );
        })}
      </ol>
      <Button
        ref={adder}
        size="sm"
        icon="plus"
        disabled={rules.length >= MAX_LIMITS || columns.length === 0}
        onClick={() => {
          const column = columns.find((c) => c.name === rules.at(-1)?.field) ?? columns[0];
          if (column !== undefined) set([...rules, about(column, t("simple.document.limitDefault"))]);
        }}
      >
        {t("simple.inspector.ruleAdd")}
      </Button>
      <UnitFields block={block} columns={columns} />
    </fieldset>
  );
}
