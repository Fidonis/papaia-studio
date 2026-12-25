/**
 * Inspectors of the filter and the status block (ADR-0088): choices from
 * what the page and its tables hold, and rules written as short sentences.
 */
import { type ReactNode, useRef } from "react";

import { Button, IconButton } from "../../../components/Button";
import { SelectField, TextField } from "../../../components/Form";
import { useI18n } from "../../../i18n";
import { focusEntry, useBlockName, useDefaultTexts, useEditor } from "./context";
import { FieldPicker, NumberText, SourceField, usePatch } from "./fields";
import { FieldFormatChoice } from "./FormatFields";
import {
  type ColumnType,
  compact,
  controlFor,
  DATE_RANGES,
  FILTER_CONTROLS,
  type FilterBlock,
  type FilterControl,
  type FilterField,
  findBlock,
  isDateType,
  isNumberType,
  type KnownField,
  MAX_FILTER_FIELDS,
  MAX_RULES,
  rulesFor,
  type Scalar,
  screenFields,
  sourceFields,
  STATUS_OPS,
  STATUS_TONES,
  type StatusBlock,
  type StatusOp,
  type StatusRule,
  type StatusTone,
  updateFilterField,
} from "./model";
import { fieldId, RequiredText } from "./RequiredText";

/** Controls that fit a field: a period only for dates, everything for a field of unknown type. */
function controlsFor(type: ColumnType | undefined): readonly FilterControl[] {
  if (type === undefined) return FILTER_CONTROLS;
  if (isDateType(type)) return ["daterange"];
  if (type === "boolean") return ["select"];
  return ["select", "multi", "search"];
}

/** What the filter starts with: nothing, a named period, one of the choices, or a text. */
function StartValue({ field, known, onChange }: { readonly field: FilterField; readonly known: KnownField | undefined; readonly onChange: (field: FilterField) => void }): ReactNode {
  const { t } = useI18n();
  const label = t("simple.inspector.filterStart");
  const { default: start, ...rest } = field;
  const set = (value: Scalar | undefined): void => {
    onChange(value === undefined ? rest : { ...rest, default: value });
  };
  if (field.control === "daterange") {
    // A fixed period can only be written in the code view; it stays until another one is chosen.
    const own = typeof start === "object";
    return (
      <SelectField
        label={label}
        value={own ? "own" : String(start ?? "")}
        emptyLabel={t("simple.inspector.filterAll")}
        options={[...DATE_RANGES.map((r) => ({ value: r, label: t(`simple.inspector.ranges.${r}`) })), ...(own ? [{ value: "own", label: t("simple.inspector.rangeOwn") }] : [])]}
        onChange={(v) => {
          if (v !== "own") set(v === "" ? undefined : v);
        }}
      />
    );
  }
  if (field.control === "select" && (known?.options ?? []).length > 0) {
    return <SelectField label={label} value={typeof start === "object" ? "" : String(start ?? "")} emptyLabel={t("simple.inspector.filterAll")} options={(known?.options ?? []).map((o) => ({ value: o, label: o }))} onChange={(v) => { set(v === "" ? undefined : v); }} />;
  }
  if (field.control === "search") {
    return <TextField label={label} value={typeof start === "string" ? start : ""} maxLength={120} onChange={(v) => { set(v === "" ? undefined : v); }} />;
  }
  return null;
}

export function FilterInspector({ block }: { readonly block: FilterBlock }): ReactNode {
  const { t } = useI18n();
  const { screens, change, viewFields, announce } = useEditor();
  const blockName = useBlockName();
  const patch = usePatch(block);
  const page = findBlock(screens, block.id)?.screen;
  const known = page === undefined ? [] : screenFields(screens, page, viewFields);
  // A page is filtered by a field only once, also across two filters.
  const taken = new Set((page?.blocks ?? []).flatMap((b) => (b.type === "filter" ? b.fields.map((f) => f.field) : [])));
  const free = known.filter((f) => !taken.has(f.name));
  const what = t("simple.inspector.filterFields");
  const list = useRef<HTMLOListElement>(null);
  const adder = useRef<HTMLButtonElement>(null);
  const update = (index: number, field: FilterField): void => {
    change(t("simple.history.changedField", { name: t("simple.blocks.filter"), field: what }), (s) => updateFilterField(s, block.id, index, field));
  };
  const untouched = (page?.blocks ?? []).filter((b) => {
    if (!("source" in b)) return false;
    const fields = sourceFields(screens, b.source, viewFields);
    return fields.length > 0 && !block.fields.some((f) => fields.some((x) => x.name === f.field));
  });
  return (
    <>
      <TextField label={t("simple.inspector.title")} value={block.title ?? ""} maxLength={120} onChange={(v) => { patch(t("simple.inspector.title"), { title: v === "" ? undefined : v }); }} />
      <fieldset className="simple-fieldset">
        <legend>{what}</legend>
        <p className="meta">{t("simple.inspector.filterHint")}</p>
        <ol ref={list} className="simple-rules">
          {block.fields.map((field, i) => {
            const info = known.find((f) => f.name === field.field);
            const name = field.label ?? info?.label ?? field.field;
            const controls = controlsFor(info?.type);
            return (
              <li key={i} className="simple-rule" aria-label={t("simple.inspector.filterFieldN", { n: i + 1, name })}>
                {known.length === 0 ? (
                  <RequiredText id={fieldId(block.id, "fields", i)} label={t("simple.inspector.filterBy")} hint={t("simple.inspector.fieldNameHint")} value={field.field} maxLength={128} onCommit={(v) => { update(i, { ...field, field: v.trim() }); }} />
                ) : (
                  <SelectField
                    id={fieldId(block.id, "fields", i)}
                    label={t("simple.inspector.filterBy")}
                    value={field.field}
                    options={[
                      ...known.filter((f) => f.name === field.field || !taken.has(f.name)).map((f) => ({ value: f.name, label: f.label })),
                      ...(info === undefined ? [{ value: field.field, label: t("simple.inspector.unknownField", { name: field.field }) }] : []),
                    ]}
                    onChange={(v) => { update(i, { field: v, control: controlFor(known.find((f) => f.name === v)?.type) }); }}
                  />
                )}
                {controls.length > 1 ? (
                  <SelectField
                    label={t("simple.inspector.filterControl")}
                    value={field.control}
                    options={controls.map((c) => ({ value: c, label: t(`simple.inspector.filterControls.${c}`) }))}
                    onChange={(v) => { update(i, { field: field.field, ...(field.label === undefined ? {} : { label: field.label }), control: v as FilterControl }); }}
                  />
                ) : null}
                <TextField label={t("simple.inspector.filterLabel")} value={field.label ?? ""} maxLength={120} placeholder={info?.label ?? field.field} onChange={(v) => { update(i, compact({ ...field, label: v === "" ? undefined : v })); }} />
                <StartValue field={field} known={info} onChange={(next) => { update(i, next); }} />
                <IconButton
                  icon="trash-2"
                  size="sm"
                  label={t("simple.inspector.filterRemove", { name })}
                  disabled={block.fields.length <= 1}
                  onClick={() => {
                    patch(what, { fields: block.fields.filter((_, j) => j !== i) });
                    announce?.(t("simple.removedAnnounce", { name }));
                    focusEntry(() => list.current, i, () => adder.current);
                  }}
                />
              </li>
            );
          })}
        </ol>
        {known.length > 0 && free.length === 0 ? null : (
          <Button
            ref={adder}
            size="sm"
            icon="plus"
            disabled={block.fields.length >= MAX_FILTER_FIELDS}
            onClick={() => {
              const next = free[0];
              const field = next?.name ?? `field_${String(block.fields.length + 1)}`;
              patch(what, { fields: [...block.fields, { field, control: controlFor(next?.type) }] });
            }}
          >
            {t("simple.inspector.filterAdd")}
          </Button>
        )}
      </fieldset>
      {untouched.length === 0 ? null : <p className="meta">{t("simple.inspector.filterUntouched", { names: untouched.map(blockName).join(", ") })}</p>}
    </>
  );
}

/** Conditions that make sense for a field: sizes are only compared for numbers. */
export function opsFor(type: ColumnType | undefined): readonly StatusOp[] {
  return type === undefined || isNumberType(type) ? STATUS_OPS : ["eq"];
}

export function RuleValue({ id, rule, field, onChange }: { readonly id: string; readonly rule: Pick<StatusRule, "op" | "value">; readonly field: KnownField | undefined; readonly onChange: (value: Scalar) => void }): ReactNode {
  const { t } = useI18n();
  const label = t("simple.inspector.ruleValue");
  if (field?.type === "boolean") {
    return <SelectField id={id} label={label} value={String(rule.value)} options={[{ value: "true", label: t("common.yes") }, { value: "false", label: t("common.no") }]} onChange={(v) => { onChange(v === "true"); }} />;
  }
  const options = field?.options ?? [];
  if (options.length > 0) {
    const current = String(rule.value);
    return <SelectField id={id} label={label} value={current} options={[...options.map((o) => ({ value: o, label: o })), ...(options.includes(current) ? [] : [{ value: current, label: t("simple.inspector.unknownField", { name: current }) }])]} onChange={onChange} />;
  }
  if (rule.op !== "eq" || isNumberType(field?.type)) {
    return (
      <NumberText
        id={id}
        label={label}
        required
        value={typeof rule.value === "number" ? rule.value : undefined}
        onCommit={(v) => {
          if (v !== undefined) onChange(v);
        }}
      />
    );
  }
  return <RequiredText id={id} label={label} value={String(rule.value)} maxLength={120} onCommit={onChange} />;
}

export function StatusInspector({ block }: { readonly block: StatusBlock }): ReactNode {
  const { t } = useI18n();
  const { screens, viewFields, announce } = useEditor();
  const texts = useDefaultTexts();
  const patch = usePatch(block);
  const fields = sourceFields(screens, block.source, viewFields);
  const field = fields.find((f) => f.name === block.valueField);
  const what = t("simple.inspector.rules");
  const list = useRef<HTMLOListElement>(null);
  const adder = useRef<HTMLButtonElement>(null);
  const setRules = (rules: readonly StatusRule[]): void => {
    patch(what, { rules });
  };
  const update = (index: number, change: Partial<StatusRule>): void => {
    setRules(block.rules.map((r, i) => (i === index ? { ...r, ...change } : r)));
  };
  const swap = (from: number, to: number): void => {
    const rules = [...block.rules];
    const [moved] = rules.splice(from, 1);
    if (moved === undefined) return;
    rules.splice(to, 0, moved);
    setRules(rules);
  };
  const limit = String(block.limit ?? 20);
  return (
    <>
      <TextField label={t("simple.inspector.title")} value={block.title ?? ""} maxLength={120} onChange={(v) => { patch(t("simple.inspector.title"), { title: v === "" ? undefined : v }); }} />
      <SourceField block={block} label={t("simple.inspector.source")} />
      <FieldPicker id={fieldId(block.id, "labelField")} sourceId={block.source} label={t("simple.inspector.labelField")} value={block.labelField} onChange={(v) => { if (v !== undefined) patch(t("simple.inspector.labelField"), { labelField: v }); }} />
      <FieldPicker
        id={fieldId(block.id, "valueField")}
        sourceId={block.source}
        label={t("simple.inspector.statusField")}
        hint={t("simple.inspector.statusFieldHint")}
        value={block.valueField}
        onChange={(v) => {
          if (v !== undefined) patch(t("simple.inspector.statusField"), { valueField: v, rules: rulesFor(fields.find((f) => f.name === v), block.rules, texts) });
        }}
      />
      <FieldFormatChoice name={block.valueField} />
      <fieldset className="simple-fieldset">
        <legend>{what}</legend>
        <p className="meta">{t("simple.inspector.rulesHint")}</p>
        <ol ref={list} className="simple-rules">
          {block.rules.map((rule, i) => (
            <li key={i} className={`simple-rule simple-rule--${rule.tone}`} aria-label={t("simple.inspector.ruleN", { n: i + 1, text: rule.text })}>
              {opsFor(field?.type).length > 1 ? (
                <SelectField
                  label={t("simple.inspector.ruleWhen")}
                  value={rule.op}
                  options={opsFor(field?.type).map((op) => ({ value: op, label: t(`simple.inspector.ops.${op}`) }))}
                  onChange={(v) => { update(i, { op: v as StatusOp, ...(v !== "eq" && typeof rule.value !== "number" ? { value: 0 } : {}) }); }}
                />
              ) : null}
              <RuleValue id={fieldId(block.id, "rules", i)} rule={rule} field={field} onChange={(value) => { update(i, { value }); }} />
              <SelectField label={t("simple.inspector.ruleTone")} value={rule.tone} options={STATUS_TONES.map((tone) => ({ value: tone, label: t(`simple.inspector.tones.${tone}`) }))} onChange={(v) => { update(i, { tone: v as StatusTone }); }} />
              <RequiredText label={t("simple.inspector.ruleText")} value={rule.text} maxLength={60} onCommit={(text) => { update(i, { text }); }} />
              <span className="simple-rule__actions">
                <IconButton icon="arrow-up" size="sm" label={t("simple.inspector.ruleUp", { text: rule.text })} disabled={i === 0} onClick={() => { swap(i, i - 1); }} />
                <IconButton icon="arrow-down" size="sm" label={t("simple.inspector.ruleDown", { text: rule.text })} disabled={i === block.rules.length - 1} onClick={() => { swap(i, i + 1); }} />
                <IconButton icon="trash-2" size="sm" label={t("simple.inspector.ruleRemove", { text: rule.text })} disabled={block.rules.length <= 1} onClick={() => {
                  setRules(block.rules.filter((_, j) => j !== i));
                  announce?.(t("simple.removedAnnounce", { name: rule.text }));
                  focusEntry(() => list.current, i, () => adder.current);
                }} />
              </span>
            </li>
          ))}
        </ol>
        <Button
          ref={adder}
          size="sm"
          icon="plus"
          disabled={block.rules.length >= MAX_RULES}
          onClick={() => {
            const last = block.rules[block.rules.length - 1];
            // The next choice nobody has a rule for, else a copy of the last condition.
            const option = (field?.options ?? []).find((o) => !block.rules.some((r) => r.value === o));
            setRules([...block.rules, { op: option === undefined ? (last?.op ?? "eq") : "eq", value: option ?? last?.value ?? 0, tone: "neutral", text: option?.slice(0, 60) ?? texts.statusOther }]);
          }}
        >
          {t("simple.inspector.ruleAdd")}
        </Button>
      </fieldset>
      <SelectField
        label={t("simple.inspector.statusLimit")}
        value={limit}
        options={[...new Set(["5", "10", "20", "50", "100", limit])].sort((a, b) => Number(a) - Number(b)).map((n) => ({ value: n, label: n }))}
        onChange={(v) => { patch(t("simple.inspector.statusLimit"), { limit: Number(v) }); }}
      />
    </>
  );
}
