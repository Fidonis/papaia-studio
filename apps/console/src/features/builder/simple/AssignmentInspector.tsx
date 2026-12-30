/**
 * Inspector of "Assigned entries" (ADR-0104): which table, whose view, what
 * is shown, and the steps the person confirms. The steps belong to the table,
 * so both views and the manifest follow them. Who may assign is a right and is
 * chosen with the rights of the table, not here.
 */
import { type ReactNode, useId } from "react";

import { Button, IconButton } from "../../../components/Button";
import { Checkbox, SelectField, TextField } from "../../../components/Form";
import { useI18n } from "../../../i18n";
import { useEditor } from "./context";
import { usePatch } from "./fields";
import { addStep, type AssignmentsBlock, assignTable, findTable, isChecklistTable, isDateType, MAX_STEPS, removeStep, setStepPhoto, type Table, tables, updateStep } from "./model";
import { fieldId, RequiredText } from "./RequiredText";

const optional = (value: string): string | undefined => (value.trim() === "" ? undefined : value);

function Steps({ table }: { readonly table: Table }): ReactNode {
  const { t } = useI18n();
  const { change } = useEditor();
  const id = useId();
  const steps = table.assignment?.steps ?? [];
  const step = t("simple.history.changedField", { name: table.label ?? table.name, field: t("simple.assign.steps") });
  return (
    <fieldset className="simple-fieldset" aria-describedby={`${id}-hint`}>
      <legend>{t("simple.assign.steps")}</legend>
      <p id={`${id}-hint`} className="meta">
        {t("simple.assign.stepsHint")}
      </p>
      {steps.map((s, index) => (
        <div key={s.column} className="stack-sm">
          <RequiredText
            id={fieldId("table", table.name, "step", s.column)}
            label={t("simple.assign.step", { number: index + 1 })}
            value={s.label}
            onCommit={(label) => {
              change(step, (x) => updateStep(x, table.name, index, label));
            }}
          />
          <Checkbox
            label={t("simple.assign.photo", { step: s.label })}
            checked={s.photo !== undefined}
            onChange={(on) => {
              change(step, (x) => setStepPhoto(x, table.name, index, on ? t("simple.assign.photoColumn", { step: s.label }) : undefined));
            }}
          />
          <IconButton
            icon="trash-2"
            size="sm"
            label={t("simple.assign.removeStep", { step: s.label })}
            disabled={steps.length <= 1}
            onClick={() => {
              change(step, (x) => removeStep(x, table.name, index));
            }}
          />
        </div>
      ))}
      {steps.length < MAX_STEPS ? (
        <Button
          size="sm"
          icon="plus"
          onClick={() => {
            change(step, (x) => addStep(x, table.name, t("simple.assign.newStep")));
          }}
        >
          {t("simple.assign.addStep")}
        </Button>
      ) : null}
    </fieldset>
  );
}

export function AssignmentsInspector({ block }: { readonly block: AssignmentsBlock }): ReactNode {
  const { t } = useI18n();
  const { screens, change } = useEditor();
  const patch = usePatch(block);
  const table = findTable(screens, block.table);
  const choices = tables(screens).filter((x) => x.name === block.table || !isChecklistTable(x));
  const label = table?.columns.find((c) => c.name === block.labelColumn) ?? table?.columns.find((c) => c.type !== "photo" && c.type !== "file");
  const steps = new Set((table?.assignment?.steps ?? []).flatMap((s) => [s.column, s.photo]));
  const own = (table?.columns ?? []).filter((c) => !steps.has(c.name));
  const facts = own.filter((c) => c.name !== label?.name);
  const shown = (name: string): boolean => block.columns?.includes(name) ?? true;
  return (
    <>
      <SelectField
        id={fieldId(block.id, "table")}
        label={t("simple.assign.table")}
        value={block.table}
        options={choices.map((x) => ({ value: x.name, label: x.label ?? x.name }))}
        onChange={(value) => {
          change(t("simple.history.changedField", { name: t("simple.blocks.assignments"), field: t("simple.assign.table") }), (s) =>
            assignTable(s, block.id, value, { accepted: t("simple.assign.accepted"), done: t("simple.assign.done") }),
          );
        }}
      />
      <SelectField
        label={t("simple.assign.view")}
        hint={t("simple.assign.viewHint")}
        value={block.view}
        options={[
          { value: "mine", label: t("simple.assign.mine") },
          { value: "all", label: t("simple.assign.all") },
        ]}
        onChange={(value) => {
          patch(t("simple.assign.view"), { view: value === "all" ? "all" : "mine" });
        }}
      />
      <TextField label={t("simple.inspector.title")} value={block.title ?? ""} maxLength={120} onChange={(v) => { patch(t("simple.inspector.title"), { title: optional(v) }); }} />
      <SelectField
        id={fieldId(block.id, "labelColumn")}
        label={t("simple.handOver.labelColumn")}
        value={label?.name ?? ""}
        options={own.filter((c) => c.type !== "photo" && c.type !== "file").map((c) => ({ value: c.name, label: c.label ?? c.name }))}
        onChange={(value) => {
          patch(t("simple.handOver.labelColumn"), { labelColumn: value });
        }}
      />
      <SelectField
        id={fieldId(block.id, "dateColumn")}
        label={t("simple.assign.date")}
        hint={t("simple.assign.dateHint")}
        value={block.dateColumn ?? ""}
        emptyLabel={t("simple.assign.noDate")}
        options={own.filter((c) => isDateType(c.type)).map((c) => ({ value: c.name, label: c.label ?? c.name }))}
        onChange={(value) => {
          patch(t("simple.assign.date"), { dateColumn: optional(value) });
        }}
      />
      {facts.length === 0 ? null : (
        <fieldset className="simple-fieldset">
          <legend>{t("simple.inspector.columns")}</legend>
          {facts.map((c) => (
            <Checkbox
              key={c.name}
              label={c.label ?? c.name}
              checked={shown(c.name)}
              disabled={shown(c.name) && facts.filter((x) => shown(x.name)).length === 1}
              onChange={(on) => {
                patch(t("simple.inspector.columns"), { columns: facts.filter((x) => (x.name === c.name ? on : shown(x.name))).map((x) => x.name) });
              }}
            />
          ))}
        </fieldset>
      )}
      {table === undefined ? null : <Steps table={table} />}
      <p className="meta">{t("simple.assign.rights")}</p>
    </>
  );
}
