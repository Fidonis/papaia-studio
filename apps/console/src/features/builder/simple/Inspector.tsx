/**
 * Inspector for the selected block: only selects, toggles and short texts.
 *
 * Data bindings are chosen from what exists or what the author may use:
 * the app's own tables and the data views the manifest options allow.
 * Choosing a view that the app does not use yet adds it to `sources`; the
 * manifest permission follows from that automatically. Fields are picked
 * from the columns of the table or, where the catalog names them, of the
 * view.
 */
import { betterOf } from "@papaia-studio/blocks";
import { type ReactNode, useId, useState } from "react";

import { Button, IconButton } from "../../../components/Button";
import { Alert } from "../../../components/Feedback";
import { Checkbox, SelectField, Switch, TextArea, TextField } from "../../../components/Form";
import { useI18n } from "../../../i18n";
import { useBlockName, useEditor } from "./context";
import { FilterInspector, StatusInspector } from "./DashboardInspectors";
import { DocumentInspector } from "./DocumentInspector";
import { FieldPicker, NumberText, type Patch, SourceField, usePatch } from "./fields";
import { FieldFormatChoice, TableFormats } from "./FormatFields";
import { FormProcessSettings } from "./FormProcessSettings";
import { AssignmentsInspector } from "./AssignmentInspector";
import { RequestsInspector, WorkflowInspector } from "./ProcessInspectors";
import { fieldId, RequiredText } from "./RequiredText";
import {
  type AskBlock,
  type Block,
  CHART_KINDS,
  type ChartBlock,
  type ChecklistBlock,
  compact,
  type DocumentsBlock,
  duplicateBlock,
  findBlock,
  findTable,
  type FormBlock,
  isChecklistTable,
  isDateType,
  type KnownField,
  type KpiBlock,
  type PageBlock,
  type Period,
  type PeriodField,
  PERIODS,
  removeBlock,
  type Screen,
  sourceFields,
  sources,
  type TableBlock,
  type TableColumnRef,
  type TableRight,
  tables,
  updateBlock,
  updateScreen,
  WIDTHS,
} from "./model";
import { readableName } from "./startFromSource";

function WidthField({ block }: { readonly block: Block }): ReactNode {
  const { t } = useI18n();
  const patch = usePatch(block);
  return (
    <SelectField
      label={t("simple.inspector.width")}
      value={block.width ?? "full"}
      options={WIDTHS.map((w) => ({ value: w, label: t(`simple.inspector.widths.${w}`) }))}
      onChange={(v) => {
        patch(t("simple.inspector.width"), { width: v });
      }}
    />
  );
}

type ToolField = "title" | "label" | "titleField" | "textField" | "dateField" | "linkField" | "searchArg" | "field" | "questionArg" | "answerField" | "citationsField";

/** Documents, page and ask: a tool source and the names of the result fields. */
function ToolBlockInspector({ block }: { readonly block: DocumentsBlock | PageBlock | AskBlock }): ReactNode {
  const { t } = useI18n();
  const { screens } = useEditor();
  const patch = usePatch(block);
  const toolSources = Object.entries(sources(screens)).filter(([, s]) => s.kind === "tool");
  const text = (field: ToolField, value: string | undefined, apply: (v: string) => Patch, required = false): ReactNode =>
    required ? (
      <RequiredText
        id={fieldId(block.id, field)}
        label={t(`simple.inspector.toolFields.${field}`)}
        value={value ?? ""}
        maxLength={128}
        onCommit={(v) => {
          patch(t(`simple.inspector.toolFields.${field}`), apply(v));
        }}
      />
    ) : (
      <TextField
        id={fieldId(block.id, field)}
        label={t(`simple.inspector.toolFields.${field}`)}
        value={value ?? ""}
        maxLength={128}
        onChange={(v) => {
          patch(t(`simple.inspector.toolFields.${field}`), apply(v));
        }}
      />
    );
  const optional = (v: string): string | undefined => (v === "" ? undefined : v);
  return (
    <>
      <p className="meta">{t("simple.inspector.toolBlockNote")}</p>
      <SelectField
        label={t("simple.inspector.source")}
        value={block.source}
        options={toolSources.map(([id, s]) => ({ value: id, label: s.kind === "tool" ? `${s.connector}/${s.tool}` : id }))}
        hint={toolSources.length === 0 ? t("simple.inspector.noToolsHint") : undefined}
        onChange={(v) => { patch(t("simple.inspector.source"), { source: v }); }}
      />
      {block.type === "documents" ? (
        <>
          {text("title", block.title, (v) => ({ title: optional(v) }))}
          {text("titleField", block.titleField, (v) => ({ titleField: v }), true)}
          {text("textField", block.textField, (v) => ({ textField: optional(v) }))}
          {text("dateField", block.dateField, (v) => ({ dateField: optional(v) }))}
          {text("linkField", block.linkField, (v) => ({ linkField: optional(v) }))}
          {text("searchArg", block.searchArg, (v) => ({ searchArg: optional(v) }))}
        </>
      ) : null}
      {block.type === "page" ? (
        <>
          {text("title", block.title, (v) => ({ title: optional(v) }))}
          {text("field", block.field, (v) => ({ field: v }), true)}
          {text("titleField", block.titleField, (v) => ({ titleField: optional(v) }))}
        </>
      ) : null}
      {block.type === "ask" ? (
        <>
          {text("label", block.label, (v) => ({ label: optional(v) }))}
          {text("questionArg", block.questionArg, (v) => ({ questionArg: v }), true)}
          {text("answerField", block.answerField, (v) => ({ answerField: v }), true)}
          {text("citationsField", block.citationsField, (v) => ({ citationsField: optional(v) }))}
        </>
      ) : null}
    </>
  );
}

/**
 * Whether the block reads a metric version of papaia Data (S-15). Its
 * calculation (aggregation, value field, grouping) is Data's and is changed
 * there; Studio only decides how it is shown (label, title, chart type, format).
 */
function useDataBound(sourceId: string): boolean {
  const { screens } = useEditor();
  return sources(screens)[sourceId]?.kind === "data";
}

function KpiInspector({ block }: { readonly block: KpiBlock }): ReactNode {
  const { t } = useI18n();
  const { screens } = useEditor();
  const patch = usePatch(block);
  const aggregate = block.aggregate ?? "count";
  const dataBound = useDataBound(block.source);
  // A count has no field whose format could apply.
  const hasField = !dataBound && aggregate !== "count" && block.field !== undefined;
  // With a unit of its own the key figure is written as a plain number, whatever the field says.
  const ofField = hasField && block.unit === undefined;
  return (
    <>
      <RequiredText id={fieldId(block.id, "label")} label={t("simple.inspector.label")} value={block.label} onCommit={(v) => { patch(t("simple.inspector.label"), { label: v }); }} />
      <SourceField block={block} label={t("simple.inspector.source")} />
      {dataBound ? null : (
        <>
          <SelectField
            label={t("simple.inspector.aggregate")}
            value={aggregate}
            options={(["count", "sum", "avg", "min", "max"] as const).map((a) => ({ value: a, label: t(`simple.inspector.aggregates.${a}`) }))}
            onChange={(v) => { patch(t("simple.inspector.aggregate"), { aggregate: v, ...(v === "count" ? { field: undefined } : {}) }); }}
          />
          {aggregate === "count" ? null : (
            <FieldPicker id={fieldId(block.id, "field")} sourceId={block.source} only="number" label={t("simple.inspector.field")} value={block.field} emptyLabel={t("simple.inspector.chooseField")} onChange={(v) => { patch(t("simple.inspector.field"), { field: v }); }} />
          )}
        </>
      )}
      <SelectField
        label={t("simple.inspector.format")}
        value={block.format ?? (ofField ? "" : "number")}
        {...(ofField ? { emptyLabel: t("simple.formats.asField") } : {})}
        options={(["number", "currency", "percent"] as const).map((f) => ({ value: f, label: t(`simple.inspector.formats.${f}`) }))}
        onChange={(v) => { patch(t("simple.inspector.format"), { format: v === "" ? undefined : v }); }}
      />
      {ofField && block.format === undefined ? <FieldFormatChoice name={block.field} /> : null}
      <TextField label={t("simple.inspector.unit")} value={block.unit ?? ""} maxLength={16} {...(hasField && block.unit !== undefined && block.format === undefined ? { hint: t("simple.inspector.unitWins") } : {})} onChange={(v) => { patch(t("simple.inspector.unit"), { unit: v === "" ? undefined : v }); }} />
      <fieldset className="simple-fieldset">
        <legend>{t("simple.inspector.targetTitle")}</legend>
        <NumberText id={fieldId(block.id, "target")} label={t("simple.inspector.target")} hint={t("simple.inspector.targetHint")} value={block.target} onCommit={(v) => { patch(t("simple.inspector.target"), { target: v }); }} />
        {block.target === undefined && block.compare === undefined ? null : (
          <SelectField
            label={t("simple.inspector.better")}
            value={block.better ?? betterOf(block, sourceFields(screens, block.source).find((f) => f.name === block.field)?.label)}
            options={(["up", "down", "neutral"] as const).map((b) => ({ value: b, label: t(`simple.inspector.betterOptions.${b}`) }))}
            onChange={(v) => { patch(t("simple.inspector.better"), { better: v }); }}
          />
        )}
      </fieldset>
      {dataBound ? null : (
        <>
          <PeriodChoice block={block} name="compare" value={block.compare} hint={t("simple.inspector.compareHint")} />
          <PeriodChoice block={block} name="spark" value={block.spark} hint={t("simple.inspector.sparkHint")} />
        </>
      )}
    </>
  );
}

/**
 * Comparison or trend line of a key figure: one choice ("by month"); the date
 * column is only asked when there is more than one.
 */
function PeriodChoice({ block, name, value, hint }: { readonly block: KpiBlock; readonly name: "compare" | "spark"; readonly value: PeriodField | undefined; readonly hint: string }): ReactNode {
  const { t } = useI18n();
  const { screens, viewFields } = useEditor();
  const patch = usePatch(block);
  const label = t(`simple.inspector.${name}`);
  const fields = sourceFields(screens, block.source, viewFields);
  const dates = fields.filter((f) => f.type === undefined || isDateType(f.type));
  // The columns of the table are known and none is a date: say what is missing instead of offering it.
  const impossible = fields.length > 0 && dates.length === 0 && value === undefined;
  return (
    <>
      <SelectField
        id={fieldId(block.id, name)}
        label={label}
        hint={impossible ? t("simple.inspector.needsDate") : hint}
        disabled={impossible}
        value={value?.period ?? "none"}
        options={[{ value: "none", label: t(`simple.inspector.${name}None`) }, ...PERIODS.map((p) => ({ value: p, label: t(`simple.inspector.${name}Periods.${p}`) }))]}
        onChange={(v) => {
          patch(label, { [name]: v === "none" ? undefined : { field: value?.field ?? dates[0]?.name ?? "date", period: v as Period } });
        }}
      />
      {value === undefined || dates.length === 1 ? null : (
        <FieldPicker sourceId={block.source} only="date" label={t("simple.inspector.dateField", { setting: label })} value={value.field} onChange={(v) => { if (v !== undefined) patch(label, { [name]: { ...value, field: v } }); }} />
      )}
    </>
  );
}

function ChartInspector({ block }: { readonly block: ChartBlock }): ReactNode {
  const { t } = useI18n();
  const { screens, viewFields } = useEditor();
  const patch = usePatch(block);
  const aggregate = block.aggregate ?? "count";
  const dataBound = useDataBound(block.source);
  const chart = block.chart ?? "bar";
  const round = chart === "pie" || chart === "donut";
  const fields = sourceFields(screens, block.source, viewFields);
  const xType = fields.find((f) => f.name === block.x)?.type;
  const byDate = isDateType(xType) || fields.length === 0 || (block.dateGroup !== undefined && xType === undefined);
  const limit = String(block.limit ?? 12);
  return (
    <>
      <TextField label={t("simple.inspector.title")} value={block.title ?? ""} maxLength={120} onChange={(v) => { patch(t("simple.inspector.title"), { title: v === "" ? undefined : v }); }} />
      <SourceField block={block} label={t("simple.inspector.source")} />
      <SelectField
        label={t("simple.inspector.chartType")}
        value={chart}
        options={CHART_KINDS.map((c) => ({ value: c, label: t(`simple.inspector.charts.${c}`) }))}
        onChange={(v) => {
          // Round charts show one data set; stacked bars need several, so they start with a choice column.
          const split = v === "stacked_bar" && block.series === undefined ? fields.find((f) => f.type === "choice" && f.name !== block.x)?.name : block.series;
          patch(t("simple.inspector.chartType"), { chart: v, series: v === "pie" || v === "donut" || dataBound ? undefined : split, ...(v === "stacked_bar" && block.aggregate === "avg" ? { aggregate: "sum" } : {}), ...(v === "pie" || v === "donut" || v === "stacked_bar" ? { plan: undefined, better: undefined } : {}) });
        }}
      />
      {dataBound ? null : (
        <>
          <FieldPicker
            id={fieldId(block.id, "x")}
            sourceId={block.source}
            label={t("simple.inspector.groupBy")}
            value={block.x}
            onChange={(v) => {
              if (v === undefined) return;
              const type = fields.find((f) => f.name === v)?.type;
              patch(t("simple.inspector.groupBy"), { x: v, dateGroup: isDateType(type) ? (block.dateGroup ?? "month") : type === undefined ? block.dateGroup : undefined });
            }}
          />
          {byDate ? (
            <SelectField
              id={fieldId(block.id, "dateGroup")}
              label={t("simple.inspector.dateGroup")}
              value={block.dateGroup ?? "none"}
              options={[{ value: "none", label: t("simple.inspector.dateGroupNone") }, ...PERIODS.map((p) => ({ value: p, label: t(`simple.inspector.periodNames.${p}`) }))]}
              onChange={(v) => { patch(t("simple.inspector.dateGroup"), { dateGroup: v === "none" ? undefined : v }); }}
            />
          ) : null}
          <SelectField
            label={t("simple.inspector.aggregate")}
            value={aggregate}
            options={(["count", "sum", "avg"] as const).filter((a) => a !== "avg" || chart !== "stacked_bar").map((a) => ({ value: a, label: t(`simple.inspector.aggregates.${a}`) }))}
            onChange={(v) => { patch(t("simple.inspector.aggregate"), { aggregate: v, ...(v === "count" ? { y: undefined, plan: undefined, better: undefined } : {}) }); }}
          />
          {aggregate === "count" ? null : (
            <FieldPicker id={fieldId(block.id, "y")} sourceId={block.source} only="number" label={t("simple.inspector.valueField")} value={block.y} emptyLabel={t("simple.inspector.chooseField")} onChange={(v) => { patch(t("simple.inspector.valueField"), { y: v }); }} />
          )}
          {aggregate === "count" ? null : <FieldFormatChoice name={block.y} />}
          {/* Plan beside actual, with the deviation (usability review): only without a split. */}
          {aggregate === "count" || round || chart === "stacked_bar" || block.series !== undefined ? null : (
            <FieldPicker id={fieldId(block.id, "plan")} sourceId={block.source} only="number" exclude={block.y} label={t("simple.inspector.planField")} hint={t("simple.inspector.planHint")} value={block.plan} emptyLabel={t("simple.inspector.planNone")} onChange={(v) => { patch(t("simple.inspector.planField"), { plan: v }); }} />
          )}
          {block.plan === undefined || aggregate === "count" || round ? null : (
            <SelectField
              label={t("simple.inspector.better")}
              value={block.better ?? betterOf({ field: block.y, label: block.title }, sourceFields(screens, block.source).find((f) => f.name === block.y)?.label)}
              options={(["up", "down", "neutral"] as const).map((b) => ({ value: b, label: t(`simple.inspector.betterOptions.${b}`) }))}
              onChange={(v) => { patch(t("simple.inspector.better"), { better: v }); }}
            />
          )}
          {round || block.plan !== undefined ? null : (
            <FieldPicker id={fieldId(block.id, "series")} sourceId={block.source} label={t("simple.inspector.series")} hint={t("simple.inspector.seriesHint")} value={block.series} emptyLabel={t("simple.inspector.seriesNone")} onChange={(v) => { patch(t("simple.inspector.series"), { series: v, ...(v === undefined ? {} : { plan: undefined, better: undefined }) }); }} />
          )}
          <SelectField
            label={t("simple.inspector.limit")}
            hint={t("simple.inspector.limitHint")}
            value={limit}
            options={[...new Set(["5", "8", "12", "20", "50", limit])].sort((a, b) => Number(a) - Number(b)).map((n) => ({ value: n, label: n }))}
            onChange={(v) => { patch(t("simple.inspector.limit"), { limit: Number(v) }); }}
          />
          {screens.display === undefined ? (
            <Switch label={t("simple.inspector.drill")} description={t("simple.inspector.drillHint")} checked={block.drill === true} onChange={(on) => { patch(t("simple.inspector.drill"), { drill: on ? true : undefined }); }} />
          ) : null}
          <p className="meta">{t("simple.inspector.chartTableNote")}</p>
        </>
      )}
    </>
  );
}

function TableInspector({ block }: { readonly block: TableBlock }): ReactNode {
  const { t } = useI18n();
  const { screens, viewFields } = useEditor();
  const patch = usePatch(block);
  const fields = sourceFields(screens, block.source, viewFields);
  const shown = block.columns?.map((c) => c.field);
  const isTable = sources(screens)[block.source]?.kind === "table";
  const id = useId();
  /** The column as it is shown now; a field of a company system without a heading gets a readable one. */
  const refOf = (f: KnownField): TableColumnRef => block.columns?.find((c) => c.field === f.name) ?? (isTable || f.label !== f.name ? { field: f.name } : { field: f.name, label: readableName(f.name).slice(0, 120) });
  const setColumns = (next: readonly TableColumnRef[]): void => {
    const all = next.length === fields.length && next.every((c) => c.label === undefined);
    patch(t("simple.inspector.columns"), { columns: next.length === 0 || all ? undefined : next });
  };
  return (
    <>
      <TextField label={t("simple.inspector.title")} value={block.title ?? ""} maxLength={120} onChange={(v) => { patch(t("simple.inspector.title"), { title: v === "" ? undefined : v }); }} />
      <SourceField block={block} label={t("simple.inspector.source")} />
      {fields.length === 0 ? null : (
        <fieldset className="simple-fieldset" aria-describedby={`${id}-hint`}>
          <legend>{t("simple.inspector.columns")}</legend>
          <p id={`${id}-hint`} className="meta">
            {t("simple.inspector.columnsHint")}
          </p>
          {fields.map((f) => (
            <Checkbox
              key={f.name}
              label={f.label}
              checked={shown === undefined || shown.includes(f.name)}
              onChange={(on) => {
                const base = shown ?? fields.map((x) => x.name);
                const next = fields.filter((x) => (x.name === f.name ? on : base.includes(x.name)));
                setColumns(next.length === 0 ? [] : next.map(refOf));
              }}
            />
          ))}
          {fields
            .filter((f) => shown === undefined || shown.includes(f.name))
            .map((f) => (
              <TextField
                key={f.name}
                label={t("simple.inspector.columnHeading", { name: f.name })}
                value={block.columns?.find((c) => c.field === f.name)?.label ?? ""}
                maxLength={120}
                placeholder={refOf(f).label ?? f.label}
                onChange={(v) => {
                  setColumns(fields.filter((x) => shown === undefined || shown.includes(x.name)).map((x) => (x.name === f.name ? compact({ field: x.name, label: v === "" ? undefined : v }) : refOf(x))));
                }}
              />
            ))}
        </fieldset>
      )}
      <TableFormats names={shown ?? fields.map((f) => f.name)} />
      <Switch label={t("simple.inspector.search")} checked={block.search ?? true} onChange={(on) => { patch(t("simple.inspector.search"), { search: on }); }} />
      {screens.display === undefined ? (
        <>
          <Switch
            label={t("simple.inspector.editable")}
            description={isTable ? t("simple.inspector.editableHint") : t("simple.inspector.editableOnlyTables")}
            checked={isTable && block.editable === true}
            disabled={!isTable}
            onChange={(on) => { patch(t("simple.inspector.editable"), { editable: on }); }}
          />
          <Switch label={t("simple.inspector.export")} description={t("simple.inspector.exportHint")} checked={block.export === true} onChange={(on) => { patch(t("simple.inspector.export"), { export: on }); }} />
        </>
      ) : null}
      <SelectField
        label={t("simple.inspector.pageSize")}
        value={String(block.pageSize ?? 25)}
        options={["10", "25", "50", "100"].map((n) => ({ value: n, label: n }))}
        onChange={(v) => { patch(t("simple.inspector.pageSize"), { pageSize: Number(v) }); }}
      />
    </>
  );
}

function FormInspector({ block }: { readonly block: FormBlock }): ReactNode {
  const { t } = useI18n();
  const { screens } = useEditor();
  const patch = usePatch(block);
  const table = findTable(screens, block.table);
  const columns = table?.columns ?? [];
  const id = useId();
  return (
    <>
      <TextField label={t("simple.inspector.title")} value={block.title ?? ""} maxLength={120} onChange={(v) => { patch(t("simple.inspector.title"), { title: v === "" ? undefined : v }); }} />
      <SelectField
        label={t("simple.inspector.saveInto")}
        hint={t("simple.inspector.saveIntoHint")}
        value={block.table}
        options={tables(screens).map((tb) => ({ value: tb.name, label: tb.label ?? tb.name }))}
        onChange={(v) => {
          const next = findTable(screens, v);
          patch(t("simple.inspector.saveInto"), { table: v, fields: (next?.columns ?? []).map((c) => ({ column: c.name })) });
        }}
      />
      <fieldset className="simple-fieldset" aria-describedby={`${id}-hint`}>
        <legend>{t("simple.inspector.formFields")}</legend>
        <p id={`${id}-hint`} className="meta">
          {t("simple.inspector.formFieldsHint")}
        </p>
        {columns.map((c) => {
          const on = block.fields.some((f) => f.column === c.name);
          return (
            <Checkbox
              key={c.name}
              label={c.label ?? c.name}
              {...(c.required === true ? { description: t("simple.inspector.requiredColumn") } : {})}
              checked={on}
              disabled={on && block.fields.length === 1}
              onChange={(checked) => {
                const kept = columns.filter((x) => (x.name === c.name ? checked : block.fields.some((f) => f.column === x.name)));
                patch(t("simple.inspector.formFields"), { fields: kept.map((x) => block.fields.find((f) => f.column === x.name) ?? { column: x.name }) });
              }}
            />
          );
        })}
      </fieldset>
      <TextField label={t("simple.inspector.submitLabel")} value={block.submitLabel ?? ""} maxLength={40} onChange={(v) => { patch(t("simple.inspector.submitLabel"), { submitLabel: v === "" ? undefined : v }); }} />
      <TextField label={t("simple.inspector.successMessage")} value={block.successMessage ?? ""} maxLength={240} onChange={(v) => { patch(t("simple.inspector.successMessage"), { successMessage: v === "" ? undefined : v }); }} />
      <Switch label={t("simple.inspector.clearAfterSubmit")} checked={block.clearAfterSubmit ?? true} onChange={(on) => { patch(t("simple.inspector.clearAfterSubmit"), { clearAfterSubmit: on }); }} />
      <FormProcessSettings block={block} />
    </>
  );
}

function ChecklistInspector({ block }: { readonly block: ChecklistBlock }): ReactNode {
  const { t } = useI18n();
  const { screens } = useEditor();
  const patch = usePatch(block);
  const [draft, setDraft] = useState("");
  const id = useId();
  const checklistTables = tables(screens).filter(isChecklistTable);
  const setItems = (items: readonly string[]): void => {
    patch(t("simple.inspector.items"), { items });
  };
  return (
    <>
      <TextField label={t("simple.inspector.title")} value={block.title ?? ""} maxLength={120} onChange={(v) => { patch(t("simple.inspector.title"), { title: v === "" ? undefined : v }); }} />
      <fieldset className="simple-fieldset">
        <legend>{t("simple.inspector.items")}</legend>
        <ol className="simple-items">
          {block.items.map((item, i) => (
            // Items are plain strings and may repeat while typing; the position is their identity.
            <li key={i}>
              <RequiredText
                id={fieldId(block.id, "items", i)}
                label={t("simple.inspector.itemN", { n: i + 1 })}
                hideLabel
                value={item}
                maxLength={200}
                onCommit={(v) => {
                  setItems(block.items.map((x, j) => (j === i ? v : x)));
                }}
                {...(block.items.length > 1
                  ? {
                      onBlurBlank: () => {
                        setItems(block.items.filter((_, j) => j !== i));
                      },
                    }
                  : {})}
              />
              <IconButton
                icon="trash-2"
                size="sm"
                label={t("simple.inspector.removeItem", { item: item === "" ? String(i + 1) : item })}
                disabled={block.items.length <= 1}
                onClick={() => {
                  setItems(block.items.filter((_, j) => j !== i));
                }}
              />
            </li>
          ))}
        </ol>
        <form
          className="simple-inline-form"
          aria-labelledby={`${id}-add`}
          onSubmit={(e) => {
            e.preventDefault();
            const text = draft.trim();
            if (text === "" || block.items.length >= 60) return;
            setItems([...block.items, text]);
            setDraft("");
          }}
        >
          <TextField label={t("simple.inspector.newItem")} value={draft} maxLength={200} onChange={setDraft} />
          <Button type="submit" size="sm" icon="plus" id={`${id}-add`}>
            {t("simple.inspector.addItem")}
          </Button>
        </form>
      </fieldset>
      <SelectField
        label={t("simple.inspector.period")}
        value={block.period ?? "day"}
        options={(["day", "shift", "none"] as const).map((p) => ({ value: p, label: t(`simple.inspector.periods.${p}`) }))}
        onChange={(v) => { patch(t("simple.inspector.period"), { period: v }); }}
      />
      <Switch label={t("simple.inspector.notes")} checked={block.notes ?? true} onChange={(on) => { patch(t("simple.inspector.notes"), { notes: on }); }} />
      {checklistTables.length > 1 ? (
        <SelectField
          label={t("simple.inspector.saveInto")}
          value={block.table}
          options={checklistTables.map((tb) => ({ value: tb.name, label: tb.label ?? tb.name }))}
          onChange={(v) => { patch(t("simple.inspector.saveInto"), { table: v }); }}
        />
      ) : null}
    </>
  );
}

/** Settings of the selected block, plus duplicate and remove. */
export function BlockInspector({ blockId, onOpenCode }: { readonly blockId: string; readonly onOpenCode: () => void }): ReactNode {
  const { t } = useI18n();
  const { screens, change, select } = useEditor();
  const blockName = useBlockName();
  const found = findBlock(screens, blockId);
  if (found === undefined) return null;
  const { block } = found;
  const kind = t(`simple.blocks.${block.type}`);
  const patch = (field: string, p: Patch): void => {
    change(t("simple.history.changedField", { name: kind, field }), (s) => {
      const f = findBlock(s, block.id);
      return f === undefined ? s : updateBlock(s, { ...f.block, ...p });
    });
  };
  let body: ReactNode;
  switch (block.type) {
    case "heading":
      body = (
        <>
          <RequiredText id={fieldId(block.id, "text")} label={t("simple.inspector.text")} value={block.text} onCommit={(v) => { patch(t("simple.inspector.text"), { text: v }); }} />
          <SelectField
            label={t("simple.inspector.level")}
            value={String(block.level ?? 2)}
            options={[{ value: "1", label: t("simple.inspector.levels.1") }, { value: "2", label: t("simple.inspector.levels.2") }]}
            onChange={(v) => { patch(t("simple.inspector.level"), { level: Number(v) }); }}
          />
        </>
      );
      break;
    case "text":
      body = <TextArea id={fieldId(block.id, "text")} label={t("simple.inspector.text")} hint={t("simple.inspector.textHint")} value={block.text} rows={5} maxLength={4000} onChange={(v) => { patch(t("simple.inspector.text"), { text: v }); }} />;
      break;
    case "kpi":
      body = <KpiInspector block={block} />;
      break;
    case "chart":
      body = <ChartInspector block={block} />;
      break;
    case "table":
      body = <TableInspector block={block} />;
      break;
    case "form":
      body = <FormInspector block={block} />;
      break;
    case "checklist":
      body = <ChecklistInspector block={block} />;
      break;
    case "filter":
      body = <FilterInspector block={block} />;
      break;
    case "status":
      body = <StatusInspector block={block} />;
      break;
    case "documents":
    case "page":
    case "ask":
      body = <ToolBlockInspector block={block} />;
      break;
    case "workflow":
      body = <WorkflowInspector block={block} />;
      break;
    case "assignments":
      body = <AssignmentsInspector block={block} />;
      break;
    case "requests":
      body = <RequestsInspector block={block} />;
      break;
    case "document":
      body = <DocumentInspector block={block} />;
      break;
    case "custom":
      body = (
        <Alert tone="info" actions={<Button size="sm" icon="file-code" onClick={onOpenCode}>{t("simple.inspector.openCode")}</Button>}>
          <p>{t("simple.inspector.customNote", { module: block.module })}</p>
        </Alert>
      );
      break;
  }
  return (
    <div className="simple-inspector" aria-label={t("simple.inspector.groupLabel", { name: blockName(block) })} role="group">
      <h3 className="simple-inspector__title">{blockName(block)}</h3>
      {body}
      <WidthField block={block} />
      <div className="btn-row">
        <Button
          size="sm"
          icon="copy"
          onClick={() => {
            let copy: string | undefined;
            change(t("simple.history.duplicated", { name: kind }), (s) => {
              const r = duplicateBlock(s, block.id);
              copy = r?.id;
              return r?.screens ?? s;
            });
            if (copy !== undefined) select(copy);
          }}
        >
          {t("simple.inspector.duplicate")}
        </Button>
        <Button
          size="sm"
          variant="danger"
          icon="trash-2"
          onClick={() => {
            change(t("simple.history.removed", { name: kind }), (s) => removeBlock(s, block.id));
            select(undefined);
          }}
        >
          {t("simple.inspector.remove")}
        </Button>
      </div>
    </div>
  );
}

/** Settings of the current screen when no block is selected. */
export function ScreenInspector({ screen }: { readonly screen: Screen }): ReactNode {
  const { t } = useI18n();
  const { change, screens } = useEditor();
  // Only what the app has: a page to assign from, or one for people who may write into a table.
  const rights = tables(screens).flatMap((table) => [
    { value: `insert:${table.name}`, label: t("simple.inspector.onlyForInsert", { table: table.label ?? table.name }) },
    ...(table.assignment === undefined ? [] : [{ value: `assign:${table.name}`, label: t("simple.inspector.onlyForAssign", { table: table.label ?? table.name }) }]),
  ]);
  const only = screen.onlyFor === undefined ? "" : `${screen.onlyFor.right}:${screen.onlyFor.table}`;
  const alone = screens.screens.every((s) => s.id === screen.id || s.onlyFor !== undefined);
  return (
    <div className="simple-inspector" role="group" aria-label={t("simple.inspector.screenTitle", { screen: screen.title })}>
      <p className="meta">{t("simple.inspector.nothingSelected")}</p>
      <h3 className="simple-inspector__title">{t("simple.inspector.screenTitle", { screen: screen.title })}</h3>
      <RequiredText
        id={fieldId("screen", screen.id, "title")}
        label={t("simple.inspector.screenName")}
        value={screen.title}
        onCommit={(v) => {
          change(t("simple.history.screenRenamed"), (s) => updateScreen(s, { ...(s.screens.find((x) => x.id === screen.id) ?? screen), title: v }));
        }}
      />
      <Switch
        label={t("simple.inspector.floorMode")}
        description={t("simple.inspector.floorModeHint")}
        checked={screen.mode === "floor"}
        onChange={(on) => {
          change(t("simple.history.floorMode"), (s) => updateScreen(s, { ...(s.screens.find((x) => x.id === screen.id) ?? screen), mode: on ? "floor" : "normal" }));
        }}
      />
      {screens.display !== undefined || rights.length === 0 ? null : (
        <SelectField
          id={fieldId("screen", screen.id, "onlyFor")}
          label={t("simple.inspector.onlyFor")}
          hint={t(alone ? "simple.inspector.onlyForLast" : "simple.inspector.onlyForHint")}
          value={only}
          disabled={alone && only === ""}
          emptyLabel={t("simple.inspector.onlyForAll")}
          options={only === "" || rights.some((r) => r.value === only) ? rights : [...rights, { value: only, label: only }]}
          onChange={(value) => {
            const [right, table] = value.split(":") as [TableRight, string | undefined];
            change(t("simple.history.screenOnlyFor"), (s) => updateScreen(s, compact({ ...(s.screens.find((x) => x.id === screen.id) ?? screen), onlyFor: table === undefined ? undefined : { table, right } })));
          }}
        />
      )}
    </div>
  );
}
