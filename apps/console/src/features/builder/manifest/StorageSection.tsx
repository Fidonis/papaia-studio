/**
 * "Storage": the app's own tables (`spec.store.tables`) and whether the app
 * may use them (`store` permissions). A table, its store permission and an
 * offline entry refer to each other by name, so renaming or removing a
 * table here updates every reference in the same edit.
 */
import { type ReactNode, useState } from "react";

import { Button } from "../../../components/Button";
import { Checkbox, FormSection, SelectField, TextField } from "../../../components/Form";
import { useI18n } from "../../../i18n";
import { At, GovNote } from "./controls";
import { AUDIENCE, type GrantChoices, grantChoices, grantsFor, OWNER, setAssign, setOwnRows, toggle } from "./grants";
import { type Data, isRecord, items, permissions, storeTables, strings, text, useForm } from "./model";
import { propertyPattern, schemaEnum } from "./schema";
import { classRank, errorProp, numberValue, tableClass } from "./sections";
import type { ManifestEditor, Path } from "./yamlDoc";

const TABLES: Path = ["spec", "store", "tables"];
const PERMISSIONS: Path = ["spec", "permissions"];
const MIN_BYTES = 1024;
const MAX_BYTES = 10 * 1024 * 1024;
const DEFAULT_BYTES = 5 * 1024 * 1024;

/** Gives the app access to `table` (adds it to the first store permission or creates one). */
export function grantTable(editor: ManifestEditor, data: unknown, table: string): void {
  const store = permissions(data, ["store"])[0];
  if (store === undefined) {
    editor.append(PERMISSIONS, { kind: "store", tables: [table] });
    return;
  }
  const tables = strings(store.value, ["tables"]);
  if (!tables.includes(table)) editor.set([...PERMISSIONS, store.index, "tables"], [...tables, table]);
}

/** Takes access to `table` away (and its offline entry, which needs the access). */
export function revokeTable(editor: ManifestEditor, data: unknown, table: string): void {
  for (const store of [...permissions(data, ["store"])].reverse()) {
    const tables = strings(store.value, ["tables"]);
    if (!tables.includes(table)) continue;
    const rest = tables.filter((t) => t !== table);
    if (rest.length === 0) editor.removeAt(PERMISSIONS, store.index);
    else editor.set([...PERMISSIONS, store.index, "tables"], rest);
  }
  const offline = strings(data, ["spec", "offline", "tables"]);
  if (offline.includes(table)) {
    const rest = offline.filter((t) => t !== table);
    editor.set(["spec", "offline", "tables"], rest.length === 0 ? undefined : rest);
  }
}

/** Renames a table and every reference to it. */
export function renameTable(editor: ManifestEditor, data: unknown, index: number, from: string, to: string): void {
  editor.set([...TABLES, index, "name"], to);
  if (from === "") return;
  for (const store of permissions(data, ["store"])) {
    const tables = strings(store.value, ["tables"]);
    if (tables.includes(from)) editor.set([...PERMISSIONS, store.index, "tables"], tables.map((t) => (t === from ? to : t)));
  }
  const offline = strings(data, ["spec", "offline", "tables"]);
  if (offline.includes(from)) editor.set(["spec", "offline", "tables"], offline.map((t) => (t === from ? to : t)));
}

function Column({ tableIndex, columnIndex, column }: { readonly tableIndex: number; readonly columnIndex: number; readonly column: Data }): ReactNode {
  const { edit, issue, readOnly } = useForm();
  const tr = useI18n();
  const { t } = tr;
  const base: Path = [...TABLES, tableIndex, "columns", columnIndex];
  const type = text(column, ["type"]);
  const name = text(column, ["name"]);
  return (
    <At path={base} className="manifest-column">
      <TextField label={t("manifestForm.storage.columnName")} hint={t("manifestForm.patternHint.sqlIdent")} required value={name} readOnly={readOnly} error={issue([...base, "name"])} onChange={(v) => { edit((e) => { e.set([...base, "name"], v); }); }} />
      <SelectField
        label={t("manifestForm.storage.columnType")}
        required
        value={type}
        options={schemaEnum("ColumnType").map((c) => ({ value: c, label: tr.label("manifestForm.storage.columnTypes", c) }))}
        disabled={readOnly}
        error={issue([...base, "type"])}
        onChange={(v) => {
          edit((e) => {
            e.set([...base, "type"], v);
            if (v !== "attachment") e.delete([...base, "max_bytes"], base.length);
          });
        }}
      />
      <SelectField
        label={t("manifestForm.storage.columnClass")}
        value={text(column, ["class"])}
        emptyLabel={t("manifestForm.storage.columnClassDefault")}
        options={schemaEnum("DataClass").map((c) => ({ value: c, label: tr.label("dataClass", c) }))}
        disabled={readOnly}
        error={issue([...base, "class"])}
        onChange={(v) => { edit((e) => { e.set([...base, "class"], v === "" ? undefined : v); }); }}
      />
      <Checkbox label={t("manifestForm.storage.columnPersonal")} checked={column["personal"] === true} disabled={readOnly} {...errorProp(issue([...base, "personal"]))} onChange={(v) => { edit((e) => { e.set([...base, "personal"], v ? true : undefined); }); }} />
      {type === "attachment" ? (
        <TextField
          label={t("manifestForm.storage.maxBytes")}
          hint={t("manifestForm.storage.maxBytesHint", { min: MIN_BYTES, max: MAX_BYTES, default: DEFAULT_BYTES })}
          type="number"
          min={MIN_BYTES}
          max={MAX_BYTES}
          value={text(column, ["max_bytes"])}
          readOnly={readOnly}
          error={issue([...base, "max_bytes"])}
          onChange={(v) => { edit((e) => { e.set([...base, "max_bytes"], numberValue(v)); }); }}
        />
      ) : null}
      <Button size="sm" variant="ghost" icon="trash-2" disabled={readOnly} aria-label={t("manifestForm.storage.removeColumn", { name: name || String(columnIndex + 1) })} onClick={() => { edit((e) => { e.removeAt([...TABLES, tableIndex, "columns"], columnIndex); }); }}>
        {t("manifestForm.remove")}
      </Button>
    </At>
  );
}

/** "Who may read / who may write": choices of the owners and directory groups (spec S-10, ADR-0093). */
function TableGrants({ index, table }: { readonly index: number; readonly table: Data }): ReactNode {
  const { edit, issue, options, otherGroups = [], readOnly } = useForm();
  const { t } = useI18n();
  const [added, setAdded] = useState<readonly string[]>([]);
  const path: Path = [...TABLES, index, "grants"];
  const choices = grantChoices(table);
  const teams = options?.teams ?? [];
  // Groups already granted stay choosable even when the directory no longer lists them.
  const known = new Set(teams.map((tm) => tm.name));
  const extra = [...new Set([...choices.read, ...choices.write])].filter((s) => s !== OWNER && s !== AUDIENCE && !known.has(s));
  const subjects = [
    { id: OWNER, label: t("manifestForm.storage.grants.owner") },
    { id: AUDIENCE, label: t("manifestForm.storage.grants.audience") },
    ...teams.map((tm) => ({ id: tm.name, label: tm.display_name })),
    ...extra.map((id) => ({ id, label: choices.labels[id] ?? id })),
    ...otherGroups.filter((group) => added.includes(group.id) && !extra.includes(group.id)),
  ];
  const more = otherGroups.filter((group) => !subjects.some((subject) => subject.id === group.id));
  const write = (next: GrantChoices): void => {
    edit((e) => { e.set(path, grantsFor(next), { flowMaps: true }); });
  };
  const empty = choices.read.length === 0 && choices.write.length === 0;
  const list = (right: "read" | "write", legend: string): ReactNode => (
    <fieldset className="manifest-subgroup">
      <legend>{legend}</legend>
      {subjects.map((subject) => (
        <Checkbox
          key={subject.id}
          label={subject.label}
          checked={(right === "read" ? choices.read : choices.write).includes(subject.id)}
          disabled={readOnly}
          onChange={(on) => { write(toggle(choices, subject.id, right, on, subject.id === OWNER || subject.id === AUDIENCE ? undefined : subject.label)); }}
        />
      ))}
    </fieldset>
  );
  return (
    <At path={path}>
      <GovNote>{t(empty ? "manifestForm.storage.grants.ownerOnly" : "manifestForm.storage.grants.review")}</GovNote>
      {issue(path) === undefined ? null : <p className="field__error">{issue(path)}</p>}
      {more.length === 0 || readOnly ? null : (
        <SelectField
          label={t("manifestForm.storage.grants.addGroup")}
          hint={t("manifestForm.storage.grants.addGroupHint")}
          value=""
          options={[{ value: "", label: t("manifestForm.storage.grants.addGroupChoose") }, ...more.map((group) => ({ value: group.id, label: group.label }))]}
          onChange={(id) => { if (id !== "") setAdded([...added, id]); }}
        />
      )}
      <div className="manifest-row">
        {list("read", t("manifestForm.storage.grants.read"))}
        {list("write", t("manifestForm.storage.grants.write"))}
      </div>
      {choices.assigned ? (
        <fieldset className="manifest-subgroup">
          <legend>{t("manifestForm.storage.grants.assign")}</legend>
          {subjects.map((subject) => (
            <Checkbox
              key={subject.id}
              label={subject.label}
              checked={choices.assign.includes(subject.id)}
              disabled={readOnly || empty}
              onChange={(on) => { write(setAssign(choices, subject.id, on, subject.id === OWNER || subject.id === AUDIENCE ? undefined : subject.label)); }}
            />
          ))}
        </fieldset>
      ) : null}
      <Checkbox
        label={t(choices.assigned ? "manifestForm.storage.grants.involvedRows" : "manifestForm.storage.grants.ownRows")}
        description={t("manifestForm.storage.grants.ownRowsHint")}
        checked={choices.ownRows}
        disabled={readOnly || empty}
        onChange={(on) => { write(setOwnRows(choices, on)); }}
      />
    </At>
  );
}

function Table({ index, table }: { readonly index: number; readonly table: Data }): ReactNode {
  const { data, edit, issue, readOnly } = useForm();
  const tr = useI18n();
  const { t } = tr;
  const [column, setColumn] = useState("");
  const [columnType, setColumnType] = useState("text");
  const base: Path = [...TABLES, index];
  const name = text(table, ["name"]);
  const permitted = storeTables(data).has(name);
  const columns = items(table, ["columns"]);
  const identPattern = propertyPattern("StoreColumn", "name");
  return (
    <At path={base} className="manifest-card">
      <div className="manifest-card__head">
        <h3 className="manifest-card__title">{t("manifestForm.storage.table", { name: name || "…" })}</h3>
        <Button
          size="sm"
          variant="ghost"
          icon="trash-2"
          disabled={readOnly}
          onClick={() => {
            edit((e) => {
              revokeTable(e, data, name);
              e.removeAt(TABLES, index);
            });
          }}
        >
          {t("manifestForm.storage.removeTable")}
        </Button>
      </div>
      <div className="manifest-row">
        <TextField label={t("manifestForm.storage.tableName")} hint={t("manifestForm.patternHint.sqlIdent")} required value={name} readOnly={readOnly} error={issue([...base, "name"])} onChange={(v) => { edit((e) => { renameTable(e, data, index, name, v); }); }} />
        <SelectField
          label={t("manifestForm.storage.tableClass")}
          hint={t("manifestForm.storage.tableClassHint")}
          value={text(table, ["class"]) || "internal"}
          options={schemaEnum("DataClass").map((c) => ({ value: c, label: tr.label("dataClass", c) }))}
          disabled={readOnly}
          error={issue([...base, "class"])}
          onChange={(v) => { edit((e) => { e.set([...base, "class"], v); }); }}
        />
      </div>
      {tableClass(table) >= classRank("personal") ? <GovNote tone="warning">{t("manifestForm.storage.personalNote")}</GovNote> : null}
      <Checkbox
        label={t("manifestForm.storage.access")}
        description={t("manifestForm.storage.accessHint")}
        checked={permitted}
        disabled={readOnly || name === ""}
        onChange={(on) => { edit((e) => { if (on) grantTable(e, data, name); else revokeTable(e, data, name); }); }}
      />
      {permitted ? <TableGrants index={index} table={table} /> : null}
      <fieldset className="manifest-subgroup">
        <legend>{t("manifestForm.storage.columns")}</legend>
        {issue([...base, "columns"]) === undefined ? null : <p className="field__error">{issue([...base, "columns"])}</p>}
        {columns.map((c, ci) => (isRecord(c) ? <Column key={ci} tableIndex={index} columnIndex={ci} column={c} /> : null))}
        <div className="manifest-row manifest-row--end">
          <TextField label={t("manifestForm.storage.columnName")} value={column} readOnly={readOnly} error={column !== "" && identPattern !== undefined && !identPattern.test(column) ? t("manifestForm.patternHint.sqlIdent") : undefined} onChange={setColumn} />
          <SelectField label={t("manifestForm.storage.columnType")} value={columnType} options={schemaEnum("ColumnType").map((c) => ({ value: c, label: tr.label("manifestForm.storage.columnTypes", c) }))} disabled={readOnly} onChange={setColumnType} />
          <Button
            size="sm"
            icon="plus"
            disabled={readOnly || column === "" || (identPattern !== undefined && !identPattern.test(column))}
            onClick={() => {
              edit((e) => { e.append([...base, "columns"], { name: column, type: columnType }, { flowMaps: true }); });
              setColumn("");
            }}
          >
            {t("manifestForm.storage.addColumn")}
          </Button>
        </div>
      </fieldset>
    </At>
  );
}

export function StorageSection(): ReactNode {
  const { data, edit, readOnly } = useForm();
  const { t } = useI18n();
  const [name, setName] = useState("");
  const tables = items(data, TABLES);
  const pattern = propertyPattern("StoreTable", "name");
  const taken = tables.some((tb) => isRecord(tb) && tb["name"] === name);
  const invalid = name !== "" && pattern !== undefined && !pattern.test(name);
  return (
    <FormSection title={t("manifestForm.section.storage")} description={t("manifestForm.section.storageIntro")}>
      {tables.length === 0 ? <p className="meta">{t("manifestForm.storage.empty")}</p> : null}
      {tables.map((table, i) => (isRecord(table) ? <Table key={i} index={i} table={table} /> : null))}
      <fieldset className="manifest-add">
        <legend>{t("manifestForm.storage.addTable")}</legend>
        <div className="manifest-row manifest-row--end">
          <TextField
            label={t("manifestForm.storage.newTableName")}
            hint={t("manifestForm.patternHint.sqlIdent")}
            value={name}
            readOnly={readOnly}
            error={invalid ? t("manifestForm.issue.pattern") : taken ? t("manifestForm.issue.duplicate", { value: name }) : undefined}
            onChange={setName}
          />
          <Button
            icon="plus"
            disabled={readOnly || name === "" || invalid || taken}
            onClick={() => {
              edit((e) => {
                e.append(TABLES, { name, class: "internal", columns: [] });
                grantTable(e, data, name);
              });
              setName("");
            }}
          >
            {t("manifestForm.storage.addTable")}
          </Button>
        </div>
      </fieldset>
    </FormSection>
  );
}
