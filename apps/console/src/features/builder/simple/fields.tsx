/** Fields that several inspectors share: the data source, a column of it, numbers and required choices. */
import { type ReactNode, useState } from "react";

import { type Option, SelectField, TextField } from "../../../components/Form";
import { useI18n } from "../../../i18n";
import { DataBinding, useHandoverOrigin } from "../../handover/DataOrigin";
import { useDefaultTexts, useEditor } from "./context";
import { type Block, type ChartBlock, answerLists, ensureTableSource, ensureToolSource, ensureViewSource, findBlock, findTable, isDateType, isNumberType, type KpiBlock, rulesFor, sourceFields, sources, type StatusBlock, type TableBlock, tables, updateBlock } from "./model";

/** Some settings of a block; `undefined` clears one. */
export type Patch = Readonly<Record<string, unknown>>;

/** Change one block (found again inside the update, so the step never uses a stale copy). */
export function usePatch(block: Block): (field: string, patch: Patch) => void {
  const { t } = useI18n();
  const { change } = useEditor();
  return (field, patch) => {
    change(t("simple.history.changedField", { name: t(`simple.blocks.${block.type}`), field }), (s) => {
      const found = findBlock(s, block.id);
      return found === undefined ? s : updateBlock(s, { ...found.block, ...patch });
    });
  };
}

export function SourceField({ block, label }: { readonly block: KpiBlock | ChartBlock | TableBlock | StatusBlock; readonly label: string }): ReactNode {
  const { t } = useI18n();
  const { screens, change, options, appId, viewFields } = useEditor();
  const texts = useDefaultTexts();
  const current = sources(screens);
  const origin = useHandoverOrigin(appId ?? "", Object.values(current).some((s) => s.kind === "data"));
  const sourceLabel = (id: string): string => {
    const s = current[id];
    if (s === undefined) return id;
    if (s.kind === "table") return t("simple.inspector.tableSource", { name: findTable(screens, s.table)?.label ?? s.table });
    if (s.kind === "tool") return t("simple.inspector.toolSource", { name: `${s.connector}/${s.tool}` });
    if (s.kind === "data") return t("handover.binding.value", { metric: s.metric.id, version: s.metric.version });
    return t("simple.inspector.viewSource", { name: s.view });
  };
  // A metric version of papaia Data is bound read-only; it is changed in Data (S-15).
  const bound = current[block.source];
  if (bound?.kind === "data") return <DataBinding metric={bound.metric} origin={origin} />;
  const used = new Set(
    Object.values(current).map((s) =>
      s.kind === "table" ? `table:${s.table}` : s.kind === "view" ? `view:${s.view}` : s.kind === "tool" ? `tool:${s.connector}/${s.tool}` : `data:${s.metric.id}`,
    ),
  );
  const newTables: Option[] = tables(screens)
    .filter((tb) => !used.has(`table:${tb.name}`))
    .map((tb) => ({ value: `table:${tb.name}`, label: t("simple.inspector.tableSource", { name: tb.label ?? tb.name }) }));
  const views = options?.views ?? [];
  const newViews: Option[] = views
    .filter((v) => !used.has(`view:${v.name}`))
    .map((v) => ({ value: `view:${v.name}`, label: v.decision.allowed ? v.name : t("simple.inspector.viewNotAllowed", { name: v.name }), disabled: !v.decision.allowed }));
  const newTools: Option[] = (options?.connectors ?? []).flatMap((c) =>
    c.tools.filter((x) => x.max_access === "read" && !used.has(`tool:${c.name}/${x.name}`)).map((x) => ({ value: `tool:${c.name}/${x.name}`, label: t("simple.inspector.toolSource", { name: `${c.name}/${x.name}` }) })),
  );
  const kind = t(`simple.blocks.${block.type}`);
  return (
    <SelectField
      label={label}
      value={block.source}
      options={Object.keys(current).map((id) => ({ value: id, label: sourceLabel(id) }))}
      groups={[
        ...(newTables.length > 0 ? [{ label: t("simple.inspector.moreTables"), options: newTables }] : []),
        ...(newViews.length > 0 ? [{ label: t("simple.inspector.moreViews"), options: newViews }] : []),
        ...(newTools.length > 0 ? [{ label: t("simple.inspector.moreTools"), options: newTools }] : []),
      ]}
      hint={views.length === 0 && (options?.connectors ?? []).length === 0 ? t("simple.inspector.noViewsHint") : undefined}
      onChange={(value) => {
        change(t("simple.history.changedField", { name: kind, field: label }), (s) => {
          let next = s;
          let id = value;
          if (value.startsWith("table:")) ({ screens: next, id } = ensureTableSource(s, value.slice(6)));
          else if (value.startsWith("view:")) ({ screens: next, id } = ensureViewSource(s, value.slice(5)));
          else if (value.startsWith("tool:")) {
            const [connector = "", tool = ""] = value.slice(5).split("/");
            const lists = answerLists(options, connector, tool);
            ({ screens: next, id } = ensureToolSource(s, connector, tool, lists.length === 1 ? lists[0]?.path : undefined));
          }
          const found = findBlock(next, block.id);
          if (found === undefined) return s;
          // Field choices belong to the old source; keep only what the new one still has.
          const fields = new Set(sourceFields(next, id, viewFields).map((f) => f.name));
          const keep = (name: string | undefined): string | undefined => (name !== undefined && (fields.size === 0 || fields.has(name)) ? name : undefined);
          const b = found.block;
          if (b.type === "kpi") return updateBlock(next, { ...b, source: id, field: keep(b.field), compare: keep(b.compare?.field) === undefined ? undefined : b.compare, spark: keep(b.spark?.field) === undefined ? undefined : b.spark });
          if (b.type === "chart") return updateBlock(next, { ...b, source: id, x: keep(b.x) ?? [...fields][0] ?? b.x, y: keep(b.y), series: keep(b.series), dateGroup: keep(b.x) === undefined ? undefined : b.dateGroup });
          if (b.type === "table") return updateBlock(next, { ...b, source: id, columns: undefined });
          if (b.type === "status") {
            const known = sourceFields(next, id, viewFields);
            const label = known.find((x) => x.name === keep(b.labelField)) ?? known.find((x) => x.type === "text") ?? known[0];
            const value = known.find((x) => x.name === keep(b.valueField)) ?? known.find((x) => x.type === "choice") ?? known[0];
            return updateBlock(next, { ...b, source: id, labelField: label?.name ?? b.labelField, valueField: value?.name ?? b.valueField, rules: rulesFor(value, b.rules, texts) });
          }
          return s;
        });
      }}
    />
  );
}

/** A field of the block's source: a select when the columns are known, else short text. */
export function FieldPicker({ id, sourceId, label, value, onChange, emptyLabel, hint, only, exclude }: {
  readonly id?: string;
  readonly sourceId: string;
  readonly label: string;
  readonly value: string | undefined;
  readonly onChange: (value: string | undefined) => void;
  readonly emptyLabel?: string;
  readonly hint?: string;
  /** Only columns of this kind; fields of unknown type stay. */
  readonly only?: "number" | "date";
  /** A column not to offer, such as the value column itself for its plan. */
  readonly exclude?: string | undefined;
}): ReactNode {
  const { t } = useI18n();
  const { screens, viewFields } = useEditor();
  const fields = sourceFields(screens, sourceId, viewFields).filter(
    (f) => f.name !== exclude && (only === undefined || f.type === undefined || (only === "number" ? isNumberType(f.type) : isDateType(f.type))),
  );
  if (fields.length === 0) {
    return (
      <TextField
        {...(id === undefined ? {} : { id })}
        label={label}
        value={value ?? ""}
        maxLength={128}
        hint={hint ?? t("simple.inspector.fieldNameHint")}
        onChange={(v) => {
          onChange(v.trim() === "" ? undefined : v.trim());
        }}
      />
    );
  }
  const known = value === undefined || fields.some((f) => f.name === value);
  return (
    <SelectField
      {...(id === undefined ? {} : { id })}
      label={label}
      value={value ?? ""}
      {...(emptyLabel === undefined ? {} : { emptyLabel })}
      {...(hint === undefined ? {} : { hint })}
      options={[...fields.map((f) => ({ value: f.name, label: f.label })), ...(known ? [] : [{ value, label: t("simple.inspector.unknownField", { name: value }) }])]}
      onChange={(v) => {
        onChange(v === "" ? undefined : v);
      }}
    />
  );
}

/** "1.250,5" and "1250.5" as a number; `undefined` when the text is none. */
export function parseNumber(text: string, locale: "de" | "en"): number | undefined {
  const compact = text.replace(/\s/gu, "");
  // "1.250" is a thousand in German, "1.25" a point typed out of habit.
  const plain = locale === "de" && (compact.includes(",") || /^[+-]?\d{1,3}(?:\.\d{3})+$/u.test(compact)) ? compact.replace(/\./gu, "").replace(",", ".") : locale === "en" ? compact.replace(/,/gu, "") : compact;
  return /^[+-]?\d+(?:\.\d+)?$/u.test(plain) ? Number(plain) : undefined;
}

export function numberText(value: number, locale: "de" | "en"): string {
  return locale === "de" ? String(value).replace(".", ",") : String(value);
}

/** A number typed as text: only a readable one reaches the app; empty clears it unless it is required. */
export function NumberText({ id, label, hint, value, required = false, onCommit }: {
  readonly id?: string;
  readonly label: string;
  readonly hint?: string;
  readonly value: number | undefined;
  readonly required?: boolean;
  readonly onCommit: (value: number | undefined) => void;
}): ReactNode {
  const { t, locale } = useI18n();
  const shown = value === undefined ? "" : numberText(value, locale);
  const [text, setText] = useState(shown);
  const [synced, setSynced] = useState(value);
  // Changed from elsewhere (undo, the build helper): show the new value.
  if (value !== synced) {
    setSynced(value);
    setText(shown);
  }
  const empty = text.trim() === "";
  const wrong = empty ? required : parseNumber(text, locale) === undefined;
  return (
    <TextField
      {...(id === undefined ? {} : { id })}
      label={label}
      inputMode="decimal"
      value={text}
      maxLength={24}
      required={required}
      {...(hint === undefined ? {} : { hint })}
      {...(wrong ? { error: t("simple.validation.number") } : {})}
      onChange={(next) => {
        setText(next);
        const parsed = parseNumber(next, locale);
        if (parsed === undefined && (required || next.trim() !== "")) return;
        setSynced(parsed);
        onCommit(parsed);
      }}
      onBlur={() => {
        if (wrong) setText(shown);
      }}
    />
  );
}
