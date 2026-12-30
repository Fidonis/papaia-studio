/**
 * "Data" tab: the app's own tables as a small schema editor (columns with
 * label, type, choices, required and "personal data"), and the data views
 * the app reads. Changing anything here changes the derived manifest
 * (`spec.store`, `spec.permissions`); a table or view that a block still
 * uses cannot be removed.
 */
import { useMutation } from "@tanstack/react-query";
import { type ReactNode, type SubmitEvent, useId, useState } from "react";
import { Link } from "react-router";

import { useApi, useSession } from "../../../api/context";
import type { ManifestOptions } from "../../../api/types";

import { Button, IconButton } from "../../../components/Button";
import { Badge, ErrorState } from "../../../components/Feedback";
import { Checkbox, SelectField, TextField } from "../../../components/Form";
import { useI18n } from "../../../i18n";
import { levelNumber, PERSONAL_DATA_LEVEL, useBlockName, useEditor } from "./context";
import { FormatSection } from "./FormatFields";
import { fieldOf } from "./infer";
import { fieldId, RequiredText } from "./RequiredText";
import { FixedValue, ParamInput } from "./SourceInputs";
import { largestPage, PAGE_SIZE, pageLimit, requiredArgs, viewInput } from "./startFromSource";
import {
  addColumn,
  answerLists,
  type Column,
  COLUMN_TYPES,
  compact,
  type ColumnType,
  DATA_CLASSES,
  type DataClass,
  ensureToolSource,
  ensureViewSource,
  identifier,
  newColumn,
  newTable,
  type ParamBinding,
  removeAssignment,
  removeSource,
  removeTable,
  RESERVED_COLUMNS,
  setLabel,
  setSource,
  sources,
  stepColumns,
  type Table,
  tables,
  tidyFormats,
  type ToolSource,
  upsertTable,
  usages, withoutColumn } from "./model";

/** Choices of a choice column, written as a comma-separated list. */
export function parseOptions(text: string): string[] {
  return [...new Set(text.split(",").map((o) => o.trim()).filter((o) => o !== ""))].slice(0, 100).map((o) => o.slice(0, 120));
}

/**
 * "Personal data" for a column, with the consequence said up front (ADR-0061):
 * in a private draft anyone may mark a column, and sharing then needs the
 * level for personal data; in a shared app an author below that level cannot
 * add the mark (the server would refuse the save), only remove it.
 */
function PersonalFlag({ label, checked, onChange }: { readonly label: string; readonly checked: boolean; readonly onChange: (on: boolean) => void }): ReactNode {
  const { t } = useI18n();
  const { options, reach } = useEditor();
  const level = levelNumber(options?.author.level);
  const below = options !== undefined && level < PERSONAL_DATA_LEVEL;
  const locked = below && reach !== "private" && !checked;
  const required = `Q${String(PERSONAL_DATA_LEVEL)}`;
  // Only ever a proposal to raise the class: an unmarked column that names people (SK-4).
  const suggest = !checked && !locked && fieldOf(label).personal === true;
  return (
    <div className="simple-personal">
      <Checkbox label={t("simple.data.personal")} description={t("simple.data.personalHint")} checked={checked} disabled={locked} onChange={onChange} />
      {suggest ? (
        <p className="meta simple-personal__note">
          {t("simple.data.personalSuggest")}{" "}
          <Button
            variant="link"
            size="sm"
            onClick={() => {
              onChange(true);
            }}
          >
            {t("simple.data.personalSuggestAction")}
          </Button>
        </p>
      ) : null}
      {/* The consequence once the column is marked (or why the mark is locked), not before (SK-3). */}
      {below && (checked || locked) ? (
        <p className="meta simple-personal__note">
          {reach === "private" ? t("simple.data.personalPrivate", { level: required }) : t("simple.data.personalShared", { level: required })}{" "}
          <Link to="/qualification">{t("simple.data.personalQualification")}</Link>
        </p>
      ) : null}
    </div>
  );
}

function ColumnRow({ table, column }: { readonly table: Table; readonly column: Column }): ReactNode {
  const { t } = useI18n();
  const { change, viewFields } = useEditor();
  const label = column.label ?? column.name;
  const tableLabel = table.label ?? table.name;
  // Filled by the person an entry is assigned to: the steps decide about it, not this row.
  const step = stepColumns(table).has(column.name);
  const update = (what: string, patch: Partial<Column>): void => {
    change(t("simple.history.columnChanged", { column: label, field: what }), (s) => {
      const current = tables(s).find((x) => x.name === table.name);
      if (current === undefined) return s;
      return upsertTable(s, { ...current, columns: current.columns.map((c) => (c.name === column.name ? { ...c, ...patch } : c)) });
    });
  };
  return (
    <li className="simple-column" aria-label={t("simple.data.columnLabel", { column: label })}>
      <div className="simple-column__row">
        <RequiredText id={fieldId("table", table.name, "col", column.name, "label")} label={t("simple.data.columnName")} value={label} onCommit={(v) => { update(t("simple.data.columnName"), { label: v }); }} />
        <SelectField
          label={t("simple.data.columnType")}
          value={column.type}
          disabled={step}
          options={COLUMN_TYPES.map((type) => ({ value: type, label: t(`simple.data.types.${type}`) }))}
          onChange={(v) => {
            const type = v as ColumnType;
            update(t("simple.data.columnType"), { type, options: type === "choice" ? (column.options ?? [t("simple.data.defaultOption")]) : undefined });
          }}
        />
      </div>
      {column.type === "choice" ? (
        <TextField
          id={fieldId("table", table.name, "col", column.name, "options")}
          label={t("simple.data.choices")}
          hint={t("simple.data.choicesHint")}
          value={(column.options ?? []).join(", ")}
          maxLength={2000}
          onChange={(v) => {
            const options = parseOptions(v);
            update(t("simple.data.choices"), { options: options.length === 0 ? [t("simple.data.defaultOption")] : options });
          }}
        />
      ) : null}
      <div className="simple-column__flags">
        <Checkbox label={t("simple.data.required")} checked={column.required === true} disabled={step} onChange={(on) => { update(t("simple.data.required"), { required: on ? true : undefined }); }} />
        <PersonalFlag label={label} checked={column.personal === true} onChange={(on) => { update(t("simple.data.personal"), { personal: on ? true : undefined }); }} />
        <IconButton
          icon="trash-2"
          size="sm"
          label={t("simple.data.removeColumn", { column: label })}
          disabled={step || table.columns.length <= 1}
          onClick={() => {
            change(t("simple.history.columnRemoved", { column: label, table: tableLabel }), (s) => {
              const current = tables(s).find((x) => x.name === table.name);
              if (current === undefined || current.columns.length <= 1) return s;
              const next = upsertTable(s, { ...current, columns: current.columns.filter((c) => c.name !== column.name) });
              // What blocks say about the removed column goes with it.
              return tidyFormats(
                {
                  ...next,
                  screens: next.screens.map((sc) => ({ ...sc, blocks: sc.blocks.map((b) => withoutColumn(b, table.name, column.name)) })),
                },
                viewFields,
              );
            });
          }}
        />
      </div>
    </li>
  );
}

function AddColumn({ table }: { readonly table: Table }): ReactNode {
  const { t } = useI18n();
  const { change } = useEditor();
  const [label, setLabel] = useState("");
  const [type, setType] = useState<ColumnType>("text");
  const [error, setError] = useState<string | undefined>();
  const id = useId();
  const submit = (event: SubmitEvent): void => {
    event.preventDefault();
    const text = label.trim();
    if (text === "") {
      setError(t("simple.data.columnNameRequired"));
      return;
    }
    if (RESERVED_COLUMNS.has(identifier(text, 40, "field"))) {
      setError(t("simple.data.columnNameReserved", { name: text }));
      return;
    }
    setError(undefined);
    change(t("simple.history.columnAdded", { column: text, table: table.label ?? table.name }), (s) => {
      const current = tables(s).find((x) => x.name === table.name);
      if (current === undefined) return s;
      const column = { ...newColumn(current, text, type), ...(type === "choice" ? { options: [t("simple.data.defaultOption")] } : {}) };
      return addColumn(s, table.name, column);
    });
    setLabel("");
  };
  return (
    <form className="simple-inline-form" onSubmit={submit} noValidate aria-labelledby={`${id}-title`}>
      <p id={`${id}-title`} className="simple-inline-form__title">
        {t("simple.data.addColumnTitle", { table: table.label ?? table.name })}
      </p>
      <TextField label={t("simple.data.columnName")} hint={t("simple.data.addColumnHint")} value={label} maxLength={120} onChange={setLabel} error={error} />
      <SelectField label={t("simple.data.columnType")} value={type} options={COLUMN_TYPES.map((x) => ({ value: x, label: t(`simple.data.types.${x}`) }))} onChange={(v) => { setType(v as ColumnType); }} />
      <Button type="submit" size="sm" icon="plus">
        {t("simple.data.addColumn")}
      </Button>
    </form>
  );
}

function TableEditor({ table }: { readonly table: Table }): ReactNode {
  const { t, tp } = useI18n();
  const { screens, change, viewFields } = useEditor();
  const blockName = useBlockName();
  const label = table.label ?? table.name;
  const used = usages(screens, { table: table.name });
  const personal = table.columns.some((c) => c.personal === true);
  return (
    <details className="simple-table" open>
      <summary>
        <span className="simple-table__name">{label}</span> <Badge tone="neutral">{tp("simple.data.columnCount", table.columns.length)}</Badge>{" "}
        {personal ? <Badge tone="warning">{t("simple.data.personalBadge")}</Badge> : null}
      </summary>
      <div className="stack-sm">
        <RequiredText
          id={fieldId("table", table.name, "label")}
          label={t("simple.data.tableName")}
          value={label}
          onCommit={(v) => {
            change(t("simple.history.tableRenamed"), (s) => {
              const current = tables(s).find((x) => x.name === table.name);
              return current === undefined ? s : upsertTable(s, { ...current, label: v });
            });
          }}
        />
        <SelectField
          label={t("simple.data.class")}
          hint={personal ? t("simple.data.classPersonalHint") : t("simple.data.classHint")}
          value={table.class ?? "internal"}
          options={DATA_CLASSES.map((c) => ({ value: c, label: t(`dataClass.${c}`) }))}
          onChange={(v) => {
            change(t("simple.history.tableClass", { table: label }), (s) => {
              const current = tables(s).find((x) => x.name === table.name);
              return current === undefined ? s : upsertTable(s, { ...current, class: v as DataClass });
            });
          }}
        />
        <ul className="simple-columns">
          {table.columns.map((c) => (
            <ColumnRow key={c.name} table={table} column={c} />
          ))}
        </ul>
        <AddColumn table={table} />
        {table.assignment !== undefined && !used.some((b) => b.type === "assignments") ? (
          <Button
            size="sm"
            onClick={() => {
              change(t("simple.assign.stopped", { table: label }), (s) => removeAssignment(s, table.name));
            }}
          >
            {t("simple.assign.stop")}
          </Button>
        ) : null}
        {used.length > 0 ? (
          <p className="meta">{t("simple.data.usedBy", { names: used.map(blockName).join(", ") })}</p>
        ) : (
          <Button
            size="sm"
            variant="danger"
            icon="trash-2"
            onClick={() => {
              change(t("simple.history.tableRemoved", { table: label }), (s) => removeTable(s, table.name, viewFields));
            }}
          >
            {t("simple.data.removeTable", { table: label })}
          </Button>
        )}
      </div>
    </details>
  );
}

/** A parameter of a data view that the app reads. */
function ParamField({ sourceId, param, binding }: { readonly sourceId: string; readonly param: ManifestOptions["views"][number]["params"][number]; readonly binding: ParamBinding | undefined }): ReactNode {
  const { t } = useI18n();
  const { change, options } = useEditor();
  const { name } = param;
  return (
    <ParamInput
      spec={viewInput(param)}
      claims={options?.author.attribute_names ?? []}
      binding={binding}
      required={param.required}
      missing={binding === undefined && param.required}
      onChange={(next) => {
        change(t("simple.history.viewParam", { param: name }), (s) => {
          const source = sources(s)[sourceId];
          if (source?.kind !== "view") return s;
          const params = Object.fromEntries([...Object.entries(source.params ?? {}).filter(([key]) => key !== name), ...(next === undefined ? [] : [[name, next] as const])]);
          return setSource(s, sourceId, Object.keys(params).length === 0 ? { kind: "view", view: source.view } : { ...source, params });
        });
      }}
    />
  );
}

/** The required arguments of a function the app reads, and how many entries it loads, as fixed values. */
function ArgFields({ id, name, source, tool }: { readonly id: string; readonly name: string; readonly source: ToolSource; readonly tool: ManifestOptions["connectors"][number]["tools"][number] }): ReactNode {
  const { t } = useI18n();
  const { change } = useEditor();
  const { inputs } = requiredArgs(tool);
  const limit = pageLimit(tool);
  const size = limit === undefined || inputs.some((i) => i.name === PAGE_SIZE) ? [] : [{ name: PAGE_SIZE, type: "integer" as const }];
  const fields = [...inputs, ...size].map((spec) => (
    <FixedValue
      key={spec.name}
      label={spec.name === PAGE_SIZE && limit !== undefined ? t("simple.data.toolLimit", { max: limit }) : t("simple.source.argument", { argument: spec.name })}
      spec={spec}
      value={source.args?.[spec.name]}
      missing={spec.name !== PAGE_SIZE}
      onChange={(value) => {
        change(t("simple.history.toolArgument", { argument: spec.name, function: name }), (s) => {
          const current = sources(s)[id];
          if (current?.kind !== "tool") return s;
          const args = Object.fromEntries([...Object.entries(current.args ?? {}).filter(([key]) => key !== spec.name), ...(value === undefined ? [] : [[spec.name, value] as const])]);
          return setSource(s, id, compact({ ...current, args: Object.keys(args).length === 0 ? undefined : args }));
        });
      }}
    />
  ));
  return (
    <>
      {fields}
      {limit === undefined ? null : <p className="meta">{t("simple.data.toolLimitHint", { max: limit })}</p>}
    </>
  );
}

function ViewSources(): ReactNode {
  const { t, label } = useI18n();
  const { screens, change, options, viewFields } = useEditor();
  const blockName = useBlockName();
  const [choice, setChoice] = useState("");
  const views = Object.entries(sources(screens)).filter((e): e is [string, Extract<(typeof e)[1], { kind: "view" }>] => e[1].kind === "view");
  const inUse = new Set(views.map(([, s]) => s.view));
  const available = (options?.views ?? []).filter((v) => !inUse.has(v.name));
  return (
    <section className="stack-sm" aria-labelledby="simple-views-title">
      <h3 id="simple-views-title" className="simple-pane__title">
        {t("simple.data.viewsTitle")}
      </h3>
      <p className="meta">{t("simple.data.viewsIntro")}</p>
      {views.length === 0 ? <p className="meta">{t("simple.data.noViews")}</p> : null}
      <ul className="simple-views">
        {views.map(([id, source]) => {
          const option = options?.views.find((v) => v.name === source.view);
          const used = usages(screens, { source: id });
          return (
            <li key={id} className="simple-view">
              <p className="simple-view__name">
                {source.view} {option === undefined ? null : <Badge tone="neutral">{label("dataClass", option.data_class)}</Badge>}
              </p>
              {option?.purpose === undefined || option.purpose === "" ? null : <p className="meta">{option.purpose}</p>}
              {option?.decision.allowed === false ? <p className="meta">{t("simple.data.viewNotAllowed")}</p> : null}
              {(option?.params ?? []).map((p) => (
                <ParamField key={p.name} sourceId={id} param={p} binding={source.params?.[p.name]} />
              ))}
              {used.length > 0 ? (
                <p className="meta">{t("simple.data.usedBy", { names: used.map(blockName).join(", ") })}</p>
              ) : (
                <Button
                  size="sm"
                  variant="ghost"
                  icon="trash-2"
                  onClick={() => {
                    change(t("simple.history.viewRemoved", { view: source.view }), (s) => removeSource(s, id, viewFields));
                  }}
                >
                  {t("simple.data.removeView", { view: source.view })}
                </Button>
              )}
            </li>
          );
        })}
      </ul>
      {available.length > 0 ? (
        <form
          className="simple-inline-form"
          onSubmit={(e) => {
            e.preventDefault();
            if (choice === "") return;
            change(t("simple.history.viewAdded", { view: choice }), (s) => ensureViewSource(s, choice).screens);
            setChoice("");
          }}
        >
          <SelectField
            label={t("simple.data.addView")}
            value={choice}
            emptyLabel={t("simple.data.chooseView")}
            options={available.map((v) => ({ value: v.name, label: v.decision.allowed ? `${v.name} – ${v.purpose}` : t("simple.inspector.viewNotAllowed", { name: v.name }), disabled: !v.decision.allowed }))}
            onChange={setChoice}
          />
          <Button type="submit" size="sm" icon="plus" disabled={choice === ""}>
            {t("simple.data.addViewButton")}
          </Button>
        </form>
      ) : null}
    </section>
  );
}

/**
 * No integration is enabled for apps yet (STU-31-A8 after Ä-27, S-26
 * `studio.build.no_connection`): the sentence, the installation's contact
 * point and "Freischaltung anfragen", which files one request for the
 * administration. Own tables stay usable. Whether a request is allowed is
 * decided by the server (build right); a refusal keeps the action.
 */
export function NoConnection(): ReactNode {
  const { t } = useI18n();
  const api = useApi();
  const { contact } = useSession();
  const id = useId();
  const request = useMutation({ mutationFn: () => api.requestIntegration() });
  return (
    <section className="simple-no-connection stack-sm" aria-labelledby={id}>
      <p id={id} className="simple-no-connection__title">
        {t("simple.data.noConnection.title")}
      </p>
      <p>{contact === undefined || contact === null ? t("simple.data.noConnection.contactUnknown") : t("simple.data.noConnection.contact", { contact })}</p>
      <p className="meta">{t("simple.data.noConnection.ownTables")}</p>
      {request.isSuccess ? (
        <p role="status">{t("simple.data.noConnection.sent")}</p>
      ) : (
        <div className="btn-row">
          <Button
            size="sm"
            busy={request.isPending}
            onClick={() => {
              request.mutate();
            }}
          >
            {t("simple.data.noConnection.request")}
          </Button>
        </div>
      )}
      {request.isError ? <ErrorState error={request.error} triggered /> : null}
    </section>
  );
}

/**
 * Which list in the answer of a function holds the entries. Nothing to ask when
 * there is one list; a path to type when the catalog does not describe the answer.
 */
function AnswerList({ id, name, source }: { readonly id: string; readonly name: string; readonly source: ToolSource }): ReactNode {
  const { t } = useI18n();
  const { change, options } = useEditor();
  const lists = answerLists(options, source.connector, source.tool);
  if (lists.length === 1 && (lists[0]?.path ?? "") === (source.rows ?? "")) return null;
  const set = (rows: string): void => {
    change(t("simple.history.toolList", { function: name }), (s) => {
      return setSource(s, id, compact({ ...source, rows: rows === "" ? undefined : rows }));
    });
  };
  if (lists.length === 0) {
    return <TextField label={t("simple.data.toolList")} hint={t("simple.data.toolListHint")} value={source.rows ?? ""} maxLength={200} onChange={(v) => { if (v === "" || /^[A-Za-z_]\w*(?:\.[A-Za-z_]\w*){0,4}$/u.test(v)) set(v); }} />;
  }
  const known = lists.some((l) => l.path === (source.rows ?? ""));
  return (
    <SelectField
      label={t("simple.data.toolList")}
      hint={t("simple.data.toolListChoose")}
      value={known ? `=${source.rows ?? ""}` : ""}
      {...(known ? {} : { emptyLabel: t("simple.data.toolListNone") })}
      options={lists.map((l) => ({ value: `=${l.path}`, label: `${l.path === "" ? t("simple.data.toolListWhole") : l.path} (${l.fields.slice(0, 4).map((f) => f.name).join(", ")})` }))}
      onChange={(v) => { if (v !== "") set(v.slice(1)); }}
    />
  );
}

/** Names people read instead of the values another system stores ("paid" is "Bezahlt"). */
function ValueLabels(): ReactNode {
  const { t } = useI18n();
  const { screens, change } = useEditor();
  const [field, setField] = useState("");
  const [value, setValue] = useState("");
  const [text, setText] = useState("");
  const entries = Object.entries(screens.labels ?? {}).flatMap(([name, values]) => Object.entries(values).map(([stored, shown]) => ({ name, stored, shown })));
  const complete = field.trim() !== "" && value !== "" && text.trim() !== "";
  return (
    <section className="stack-sm" aria-labelledby="simple-labels-title">
      <h3 id="simple-labels-title" className="simple-pane__title">
        {t("simple.data.labelsTitle")}
      </h3>
      <p className="meta">{t("simple.data.labelsIntro")}</p>
      <ul className="simple-views">
        {entries.map(({ name, stored, shown }) => (
          <li key={JSON.stringify([name, stored])} className="simple-view">
            <TextField
              label={t("simple.data.labelOf", { field: name, value: stored })}
              value={shown}
              maxLength={120}
              onChange={(v) => {
                if (v.trim() !== "") change(t("simple.history.labelChanged", { value: stored }), (s) => setLabel(s, name, stored, v));
              }}
            />
            <Button
              size="sm"
              variant="ghost"
              icon="trash-2"
              onClick={() => {
                change(t("simple.history.labelRemoved", { value: stored }), (s) => setLabel(s, name, stored, undefined));
              }}
            >
              {t("simple.data.labelRemove", { value: stored })}
            </Button>
          </li>
        ))}
      </ul>
      <form
        className="simple-inline-form"
        onSubmit={(e) => {
          e.preventDefault();
          if (!complete) return;
          change(t("simple.history.labelAdded", { value }), (s) => setLabel(s, field.trim(), value, text.trim()));
          setValue("");
          setText("");
        }}
      >
        <TextField label={t("simple.data.labelField")} value={field} maxLength={128} onChange={setField} />
        <TextField label={t("simple.data.labelValue")} value={value} maxLength={120} onChange={setValue} />
        <TextField label={t("simple.data.labelText")} value={text} maxLength={120} onChange={setText} />
        <Button type="submit" size="sm" icon="plus" disabled={!complete}>
          {t("simple.data.labelAdd")}
        </Button>
      </form>
    </section>
  );
}

/** Connector tools the app reads (ADR-0070): read-only tools the author may use. */
function ToolSources(): ReactNode {
  const { t, label } = useI18n();
  const { screens, change, options, viewFields } = useEditor();
  const blockName = useBlockName();
  const [choice, setChoice] = useState("");
  const tools = Object.entries(sources(screens)).filter((e): e is [string, Extract<(typeof e)[1], { kind: "tool" }>] => e[1].kind === "tool");
  const inUse = new Set(tools.map(([, s]) => `${s.connector}/${s.tool}`));
  const offered = (options?.connectors ?? []).flatMap((c) =>
    c.tools.filter((tool) => tool.max_access === "read").map((tool) => ({ key: `${c.name}/${tool.name}`, connector: c.name, tool })),
  );
  const available = offered.filter((o) => !inUse.has(o.key));
  return (
    <section className="stack-sm" aria-labelledby="simple-tools-title">
      <h3 id="simple-tools-title" className="simple-pane__title">
        {t("simple.data.toolsTitle")}
      </h3>
      <p className="meta">{t("simple.data.toolsIntro")}</p>
      {options?.connectors.length === 0 ? <NoConnection /> : null}
      {tools.length === 0 ? <p className="meta">{t("simple.data.noTools")}</p> : null}
      <ul className="simple-views">
        {tools.map(([id, source]) => {
          const name = `${source.connector}/${source.tool}`;
          const option = offered.find((o) => o.key === name)?.tool;
          const used = usages(screens, { source: id });
          return (
            <li key={id} className="simple-view">
              <p className="simple-view__name">
                {name} {option === undefined ? null : <Badge tone="neutral">{label("dataClass", option.data_class)}</Badge>}
              </p>
              {option === undefined || option.description === "" ? null : <p className="meta">{option.description}</p>}
              <AnswerList id={id} name={name} source={source} />
              {option === undefined ? null : <ArgFields id={id} name={name} source={source} tool={option} />}
              {used.length > 0 ? (
                <p className="meta">{t("simple.data.usedBy", { names: used.map(blockName).join(", ") })}</p>
              ) : (
                <Button
                  size="sm"
                  variant="ghost"
                  icon="trash-2"
                  onClick={() => {
                    change(t("simple.history.toolRemoved", { function: name }), (s) => removeSource(s, id, viewFields));
                  }}
                >
                  {t("simple.data.removeTool", { function: name })}
                </Button>
              )}
            </li>
          );
        })}
      </ul>
      {available.length > 0 ? (
        <form
          className="simple-inline-form"
          onSubmit={(e) => {
            e.preventDefault();
            const picked = available.find((o) => o.key === choice);
            if (picked === undefined) return;
            // The list of entries is known from the function's schema; with several the author chooses below.
            const lists = answerLists(options, picked.connector, picked.tool.name);
            change(t("simple.history.toolAdded", { function: picked.key }), (s) => {
              const { screens: next, id } = ensureToolSource(s, picked.connector, picked.tool.name, lists.length === 1 ? lists[0]?.path : undefined);
              const added = sources(next)[id];
              const args = largestPage(picked.tool);
              return added?.kind !== "tool" || Object.keys(args).length === 0 ? next : setSource(next, id, { ...added, args: { ...args, ...added.args } });
            });
            setChoice("");
          }}
        >
          <SelectField
            label={t("simple.data.addTool")}
            value={choice}
            emptyLabel={t("simple.data.chooseTool")}
            options={available.map((o) => ({ value: o.key, label: o.tool.description === "" ? o.key : `${o.key} – ${o.tool.description}` }))}
            onChange={setChoice}
          />
          <Button type="submit" size="sm" icon="plus" disabled={choice === ""}>
            {t("simple.data.addViewButton")}
          </Button>
        </form>
      ) : null}
    </section>
  );
}

export function DataPanel(): ReactNode {
  const { t } = useI18n();
  const { screens, change } = useEditor();
  return (
    <div className="stack" data-tour="simple-data">
      <section className="stack-sm" aria-labelledby="simple-tables-title">
        <h3 id="simple-tables-title" className="simple-pane__title">
          {t("simple.data.tablesTitle")}
        </h3>
        <p className="meta">{t("simple.data.tablesIntro")}</p>
        {tables(screens).map((table) => (
          <TableEditor key={table.name} table={table} />
        ))}
        <Button
          size="sm"
          icon="plus"
          onClick={() => {
            change(t("simple.history.tableAdded"), (s) => upsertTable(s, newTable(s, t("simple.data.newTableName"))));
          }}
        >
          {t("simple.data.addTable")}
        </Button>
      </section>
      <ViewSources />
      <ToolSources />
      {Object.values(sources(screens)).some((s) => s.kind === "tool" || s.kind === "view") ? <ValueLabels /> : null}
      <FormatSection />
    </div>
  );
}
