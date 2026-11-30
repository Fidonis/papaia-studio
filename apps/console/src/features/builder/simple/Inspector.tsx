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
import { type ReactNode, useId, useState } from "react";

import { Button, IconButton } from "../../../components/Button";
import { Alert } from "../../../components/Feedback";
import { Checkbox, type Option, SelectField, Switch, TextArea, TextField } from "../../../components/Form";
import { useI18n } from "../../../i18n";
import { DataBinding, useHandoverOrigin } from "../../handover/DataOrigin";
import { useBlockName, useEditor } from "./context";
import { fieldId, RequiredText } from "./RequiredText";
import {
  type AskBlock,
  type Block,
  type ChartBlock,
  type ChecklistBlock,
  type DocumentsBlock,
  duplicateBlock,
  ensureTableSource,
  ensureViewSource,
  findBlock,
  findTable,
  type FormBlock,
  isChecklistTable,
  type KpiBlock,
  type PageBlock,
  removeBlock,
  type Screen,
  sourceFields,
  sources,
  type TableBlock,
  tables,
  updateBlock,
  updateScreen,
  WIDTHS,
} from "./model";

type Patch = Readonly<Record<string, unknown>>;

/** Change one block (found again inside the update, so the step never uses a stale copy). */
function usePatch(block: Block): (field: string, patch: Patch) => void {
  const { t } = useI18n();
  const { change } = useEditor();
  return (field, patch) => {
    change(t("simple.history.changedField", { name: t(`simple.blocks.${block.type}`), field }), (s) => {
      const found = findBlock(s, block.id);
      return found === undefined ? s : updateBlock(s, { ...found.block, ...patch });
    });
  };
}

function SourceField({ block, label }: { readonly block: KpiBlock | ChartBlock | TableBlock; readonly label: string }): ReactNode {
  const { t } = useI18n();
  const { screens, change, options, appId } = useEditor();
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
  const kind = t(`simple.blocks.${block.type}`);
  return (
    <SelectField
      label={label}
      value={block.source}
      options={Object.keys(current).map((id) => ({ value: id, label: sourceLabel(id) }))}
      groups={[
        ...(newTables.length > 0 ? [{ label: t("simple.inspector.moreTables"), options: newTables }] : []),
        ...(newViews.length > 0 ? [{ label: t("simple.inspector.moreViews"), options: newViews }] : []),
      ]}
      hint={views.length === 0 ? t("simple.inspector.noViewsHint") : undefined}
      onChange={(value) => {
        change(t("simple.history.changedField", { name: kind, field: label }), (s) => {
          let next = s;
          let id = value;
          if (value.startsWith("table:")) ({ screens: next, id } = ensureTableSource(s, value.slice(6)));
          else if (value.startsWith("view:")) ({ screens: next, id } = ensureViewSource(s, value.slice(5)));
          const found = findBlock(next, block.id);
          if (found === undefined) return s;
          // Field choices belong to the old source; keep only what the new one still has.
          const fields = new Set(sourceFields(next, id).map((f) => f.name));
          const keep = (name: string | undefined): string | undefined => (name !== undefined && (fields.size === 0 || fields.has(name)) ? name : undefined);
          const b = found.block;
          if (b.type === "kpi") return updateBlock(next, { ...b, source: id, field: keep(b.field) });
          if (b.type === "chart") return updateBlock(next, { ...b, source: id, x: keep(b.x) ?? [...fields][0] ?? b.x, y: keep(b.y) });
          if (b.type === "table") return updateBlock(next, { ...b, source: id, columns: undefined });
          return s;
        });
      }}
    />
  );
}

/** A field of the block's source: a select when the columns are known, else short text. */
function FieldPicker({ id, sourceId, label, value, onChange, emptyLabel, hint, numeric = false }: {
  readonly id?: string;
  readonly sourceId: string;
  readonly label: string;
  readonly value: string | undefined;
  readonly onChange: (value: string | undefined) => void;
  readonly emptyLabel?: string;
  readonly hint?: string;
  readonly numeric?: boolean;
}): ReactNode {
  const { t } = useI18n();
  const { screens, viewFields } = useEditor();
  const fields = sourceFields(screens, sourceId, viewFields).filter((f) => !numeric || f.type === undefined || f.type === "integer" || f.type === "decimal");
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
  const patch = usePatch(block);
  const aggregate = block.aggregate ?? "count";
  const dataBound = useDataBound(block.source);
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
            <FieldPicker id={fieldId(block.id, "field")} sourceId={block.source} numeric label={t("simple.inspector.field")} value={block.field} emptyLabel={t("simple.inspector.chooseField")} onChange={(v) => { patch(t("simple.inspector.field"), { field: v }); }} />
          )}
        </>
      )}
      <SelectField
        label={t("simple.inspector.format")}
        value={block.format ?? "number"}
        options={(["number", "currency", "percent"] as const).map((f) => ({ value: f, label: t(`simple.inspector.formats.${f}`) }))}
        onChange={(v) => { patch(t("simple.inspector.format"), { format: v }); }}
      />
      <TextField label={t("simple.inspector.unit")} value={block.unit ?? ""} maxLength={16} onChange={(v) => { patch(t("simple.inspector.unit"), { unit: v === "" ? undefined : v }); }} />
    </>
  );
}

function ChartInspector({ block }: { readonly block: ChartBlock }): ReactNode {
  const { t } = useI18n();
  const patch = usePatch(block);
  const aggregate = block.aggregate ?? "count";
  const dataBound = useDataBound(block.source);
  return (
    <>
      <TextField label={t("simple.inspector.title")} value={block.title ?? ""} maxLength={120} onChange={(v) => { patch(t("simple.inspector.title"), { title: v === "" ? undefined : v }); }} />
      <SourceField block={block} label={t("simple.inspector.source")} />
      <SelectField
        label={t("simple.inspector.chartType")}
        value={block.chart ?? "bar"}
        options={(["bar", "line", "pie"] as const).map((c) => ({ value: c, label: t(`simple.inspector.charts.${c}`) }))}
        onChange={(v) => { patch(t("simple.inspector.chartType"), { chart: v }); }}
      />
      {dataBound ? null : (
        <>
          <FieldPicker id={fieldId(block.id, "x")} sourceId={block.source} label={t("simple.inspector.groupBy")} value={block.x} onChange={(v) => { if (v !== undefined) patch(t("simple.inspector.groupBy"), { x: v }); }} />
          <SelectField
            label={t("simple.inspector.aggregate")}
            value={aggregate}
            options={(["count", "sum", "avg"] as const).map((a) => ({ value: a, label: t(`simple.inspector.aggregates.${a}`) }))}
            onChange={(v) => { patch(t("simple.inspector.aggregate"), { aggregate: v, ...(v === "count" ? { y: undefined } : {}) }); }}
          />
          {aggregate === "count" ? null : (
            <FieldPicker id={fieldId(block.id, "y")} sourceId={block.source} numeric label={t("simple.inspector.valueField")} value={block.y} emptyLabel={t("simple.inspector.chooseField")} onChange={(v) => { patch(t("simple.inspector.valueField"), { y: v }); }} />
          )}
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
                const next = fields.map((x) => x.name).filter((n) => (n === f.name ? on : base.includes(n)));
                patch(t("simple.inspector.columns"), { columns: next.length === fields.length || next.length === 0 ? undefined : next.map((field) => ({ field })) });
              }}
            />
          ))}
        </fieldset>
      )}
      <Switch label={t("simple.inspector.search")} checked={block.search ?? true} onChange={(on) => { patch(t("simple.inspector.search"), { search: on }); }} />
      <Switch
        label={t("simple.inspector.editable")}
        description={isTable ? t("simple.inspector.editableHint") : t("simple.inspector.editableOnlyTables")}
        checked={isTable && block.editable === true}
        disabled={!isTable}
        onChange={(on) => { patch(t("simple.inspector.editable"), { editable: on }); }}
      />
      <Switch label={t("simple.inspector.export")} description={t("simple.inspector.exportHint")} checked={block.export === true} onChange={(on) => { patch(t("simple.inspector.export"), { export: on }); }} />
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
    case "documents":
    case "page":
    case "ask":
      body = <ToolBlockInspector block={block} />;
      break;
    case "workflow":
      body = (
        <Alert tone="info">
          <p>{t("simple.inspector.workflowNote", { target: block.target })}</p>
        </Alert>
      );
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
  const { change } = useEditor();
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
    </div>
  );
}
