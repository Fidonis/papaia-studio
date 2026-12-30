/**
 * What happens to an entry after it was saved (ADR-0104): a form hands it over
 * to a process of papaia Flow, the author says which column fills which field
 * of the process, and a list of entries shows what became of each one. The
 * author may set this up before the process is enabled: until then every entry
 * is saved and waits in the list.
 */
import { type ReactNode, useId, useState } from "react";

import { Button } from "../../../components/Button";
import { Alert } from "../../../components/Feedback";
import { Checkbox, SelectField, Switch } from "../../../components/Form";
import { useI18n } from "../../../i18n";
import { type FlowProcess, fitsColumn, isUnfilled, mapFields, NO_PROCESSES, processOf, targetOf } from "../processes/api";
import { useDefaultTexts, useEditor } from "./context";
import { usePatch } from "./fields";
import { addBlock, compact, type DocumentBlock, findBlock, findTable, type FormBlock, type FormProcess, type RequestsBlock, type Screens, type Table, tables, updateBlock } from "./model";
import { Enabling } from "./ProcessEnabling";
import { fieldId } from "./RequiredText";

/** Value of the choice "the address of the entry" beside the columns. */
const LINK = "@link";

/** Whether entries of this table may wait on a device: nothing about people, nothing above "internal". */
export function mayWaitOnDevice(table: Table | undefined): boolean {
  return table !== undefined && (table.class === undefined || table.class === "public" || table.class === "internal") && !table.columns.some((c) => c.personal === true);
}

function FieldMapping({ block, process, table }: { readonly block: FormBlock | DocumentBlock; readonly process: FlowProcess; readonly table: Table }): ReactNode {
  const { t } = useI18n();
  const patch = usePatch(block);
  const id = useId();
  const current = block.process;
  if (current === undefined) return null;
  const set = (name: string, value: string): void => {
    const others = current.fields.filter((f) => f.name !== name);
    const link = current.link === name ? undefined : current.link;
    const next: FormProcess = compact({
      target: current.target,
      fields: value === "" || value === LINK ? others : process.fields.flatMap((f) => (f.name === name ? [{ name, column: value }] : (others.find((x) => x.name === f.name) ?? []))),
      link: value === LINK ? name : link,
    });
    patch(t("simple.handOver.fields"), { process: next });
  };
  return (
    <fieldset className="simple-fieldset" aria-describedby={`${id}-hint`}>
      <legend>{t("simple.handOver.fields")}</legend>
      <p id={`${id}-hint`} className="meta">
        {t("simple.handOver.fieldsHint")}
      </p>
      {process.fields.map((f) => {
        const label = f.label.trim() === "" ? f.name : f.label;
        const columns = table.columns.filter((c) => fitsColumn(f, c));
        const text = f.type === "text" || f.type === "longtext";
        return (
          <SelectField
            key={f.name}
            label={label}
            {...(isUnfilled(f, current) ? { error: t("simple.handOver.missing") } : {})}
            value={current.link === f.name ? LINK : (current.fields.find((x) => x.name === f.name)?.column ?? "")}
            options={[
              { value: "", label: t(f.required ? "simple.handOver.choose" : "simple.handOver.nothing") },
              ...columns.map((c) => ({ value: c.name, label: c.label ?? c.name })),
              ...(text ? [{ value: LINK, label: t("simple.handOver.link") }] : []),
            ]}
            onChange={(value) => {
              set(f.name, value);
            }}
          />
        );
      })}
      {table.columns.some((c) => c.type === "photo") ? <p className="meta">{t("simple.handOver.photo")}</p> : null}
      {table.columns.some((c) => c.type === "file") ? <p className="meta">{t("simple.handOver.file")}</p> : null}
    </fieldset>
  );
}

/** The list that shows what became of the entries, when the app has none yet. */
function OfferEntries({ block, target }: { readonly block: FormBlock | DocumentBlock; readonly target: string }): ReactNode {
  const { t } = useI18n();
  const { screens, change, added } = useEditor();
  const texts = useDefaultTexts();
  if (screens.screens.some((s) => s.blocks.some((b) => b.type === "requests" && b.table === block.table))) return null;
  const step = t("simple.history.added", { name: t("simple.blocks.requests") });
  return (
    <div className="stack-sm">
      <p className="meta">{t("simple.handOver.noList")}</p>
      <Button
        size="sm"
        icon="plus"
        onClick={() => {
          let id: string | undefined;
          change(
            step,
            (s) => {
              const here = findBlock(s, block.id);
              if (here === undefined) return s;
              const next = addBlock(s, here.screen.id, "requests", texts, here.index + 1, { target, title: "", fields: [] });
              const made = next.id === undefined ? undefined : findBlock(next.screens, next.id);
              id = next.id;
              return made?.block.type === "requests" ? updateBlock(next.screens, { ...made.block, target, table: block.table }) : next.screens;
            },
            { separate: true },
          );
          if (id !== undefined) added?.(id, step);
        }}
      >
        {t("simple.handOver.addList")}
      </Button>
    </div>
  );
}

/** "Afterwards": hand the entry over, and keep it while there is no connection. */
export function FormProcessSettings({ block }: { readonly block: FormBlock | DocumentBlock }): ReactNode {
  const { t, locale } = useI18n();
  const { screens, processes = NO_PROCESSES, change } = useEditor();
  const patch = usePatch(block);
  const { state, items } = processes;
  const table = findTable(screens, block.table);
  const chosen = block.process;
  const process = chosen === undefined ? undefined : processOf(items, chosen.target);
  const usable = items.filter((p) => p.unsupported.length === 0);
  const name = (p: FlowProcess): string => p.title[locale];
  const device = mayWaitOnDevice(table);
  // Switched on, nothing is chosen for the author: the form hands over once she picks a process (SK-7).
  const [choosing, setChoosing] = useState(false);

  /** The form and the lists of its entries follow a new process together. */
  const take = (next: FlowProcess): void => {
    change(t("simple.history.changedField", { name: t(`simple.blocks.${block.type}`), field: t("simple.process.historyChosen") }), (s): Screens => {
      const found = findBlock(s, block.id);
      const columns = findTable(s, block.table)?.columns ?? [];
      if (found?.block.type !== "form" && found?.block.type !== "document") return s;
      const before = found.block.process;
      const target = targetOf(next);
      const changed = updateBlock(s, { ...found.block, process: mapFields(next, columns, before) });
      return { ...changed, screens: changed.screens.map((x) => ({ ...x, blocks: x.blocks.map((b) => (b.type === "requests" && b.table === block.table && b.target === before?.target ? { ...b, target } : b)) })) };
    });
  };

  const reason = state !== "ready" ? t(`simple.process.reasons.${state}`) : usable.length === 0 ? t("simple.process.reasons.none") : undefined;
  return (
    <fieldset className="simple-fieldset">
      <legend>{t("simple.handOver.title")}</legend>
      <Switch
        label={t("simple.handOver.switch")}
        description={chosen === undefined && reason !== undefined ? reason : t("simple.handOver.switchHint")}
        checked={chosen !== undefined || choosing}
        disabled={chosen === undefined && reason !== undefined}
        onChange={(on) => {
          setChoosing(on);
          if (!on && chosen !== undefined) patch(t("simple.handOver.title"), { process: undefined });
        }}
      />
      {chosen === undefined && choosing && state === "ready" ? (
        <>
          <SelectField
            id={fieldId(block.id, "process")}
            label={t("simple.process.choose")}
            hint={t("simple.process.chooseHint")}
            value=""
            emptyLabel={t("simple.process.chooseEmpty")}
            options={items.map((p) => ({
              value: p.workflow,
              label: p.unsupported.length > 0 ? t("simple.process.unfit", { title: name(p) }) : p.target === null ? t("simple.process.notEnabled", { title: name(p) }) : name(p),
              disabled: p.unsupported.length > 0,
            }))}
            onChange={(workflow) => {
              const next = usable.find((p) => p.workflow === workflow);
              if (next !== undefined) take(next);
            }}
          />
          <p className="meta">{t("simple.process.missing")}</p>
        </>
      ) : null}
      {chosen === undefined ? null : (
        <>
          {state !== "ready" ? (
            <Alert tone="info">
              <p>{t(`simple.process.reasons.${state}`)}</p>
              <p>{t("simple.process.kept")}</p>
            </Alert>
          ) : (
            <SelectField
              id={fieldId(block.id, "process")}
              label={t("simple.process.choose")}
              hint={process === undefined ? t("simple.handOver.unknownTarget", { target: chosen.target }) : t("simple.process.chooseHint")}
              value={process?.workflow ?? ""}
              emptyLabel={t("simple.process.chooseEmpty")}
              options={items.map((p) => ({
                value: p.workflow,
                label: p.unsupported.length > 0 ? t("simple.process.unfit", { title: name(p) }) : p.target === null ? t("simple.process.notEnabled", { title: name(p) }) : name(p),
                disabled: p.unsupported.length > 0,
              }))}
              onChange={(workflow) => {
                const next = usable.find((p) => p.workflow === workflow);
                if (next !== undefined) take(next);
              }}
            />
          )}
          {state === "ready" ? <p className="meta">{t("simple.process.missing")}</p> : null}
          {process?.target === null ? <Enabling key={process.workflow} process={process} text={t("simple.handOver.enableText")} /> : null}
          {process !== undefined && table !== undefined ? <FieldMapping block={block} process={process} table={table} /> : null}
          <OfferEntries block={block} target={chosen.target} />
        </>
      )}
      {block.type === "document" ? null : (
      <Switch
        label={t("simple.handOver.offline")}
        description={t(device ? "simple.handOver.offlineHint" : "simple.handOver.offlineClass")}
        checked={device && block.offline === true}
        disabled={!device && block.offline !== true}
        onChange={(on) => {
          patch(t("simple.handOver.offline"), { offline: on && device });
        }}
      />
      )}
    </fieldset>
  );
}

/** What "My requests" shows: the runs alone, or the entries of a table with their state. */
export function EntriesSettings({ block }: { readonly block: RequestsBlock }): ReactNode {
  const { t } = useI18n();
  const { screens } = useEditor();
  const patch = usePatch(block);
  const table = findTable(screens, block.table ?? "");
  const id = useId();
  // Only tables a form hands over from; and what the file says already.
  const filled = tables(screens).filter((x) => x.name === block.table || screens.screens.some((s) => s.blocks.some((b) => (b.type === "form" || b.type === "document") && b.table === x.name && b.process !== undefined)));
  if (filled.length === 0) return null;
  const label = table?.columns.find((c) => c.name === block.labelColumn) ?? table?.columns.find((c) => c.type !== "photo" && c.type !== "file");
  const shown = (name: string): boolean => block.columns?.includes(name) ?? name !== label?.name;
  return (
    <>
      <SelectField
        id={fieldId(block.id, "table")}
        label={t("simple.handOver.entriesOf")}
        hint={t("simple.handOver.entriesHint")}
        value={block.table ?? ""}
        options={[{ value: "", label: t("simple.handOver.runsOnly") }, ...filled.map((x) => ({ value: x.name, label: x.label ?? x.name }))]}
        onChange={(value) => {
          patch(t("simple.handOver.entriesOf"), { table: value === "" ? undefined : value, labelColumn: undefined, columns: undefined });
        }}
      />
      {table === undefined ? null : (
        <>
          <SelectField
            id={fieldId(block.id, "labelColumn")}
            label={t("simple.handOver.labelColumn")}
            value={label?.name ?? ""}
            options={table.columns.filter((c) => c.type !== "photo" && c.type !== "file").map((c) => ({ value: c.name, label: c.label ?? c.name }))}
            onChange={(value) => {
              patch(t("simple.handOver.labelColumn"), { labelColumn: value });
            }}
          />
          <fieldset className="simple-fieldset" aria-describedby={`${id}-hint`}>
            <legend>{t("simple.inspector.columns")}</legend>
            <p id={`${id}-hint`} className="meta">
              {t("simple.handOver.columnsHint")}
            </p>
            {table.columns
              .filter((c) => c.name !== label?.name)
              .map((c) => {
                const others = table.columns.filter((x) => x.name !== label?.name && shown(x.name));
                return (
                  <Checkbox
                    key={c.name}
                    label={c.label ?? c.name}
                    checked={shown(c.name)}
                    disabled={shown(c.name) && others.length === 1}
                    onChange={(on) => {
                      patch(t("simple.inspector.columns"), { columns: table.columns.filter((x) => x.name !== label?.name && (x.name === c.name ? on : shown(x.name))).map((x) => x.name) });
                    }}
                  />
                );
              })}
          </fieldset>
        </>
      )}
    </>
  );
}
