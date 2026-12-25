/**
 * Settings of the document block (ADR-0103): the model, the table and its
 * fields, what is kept, and the check for dangerous goods. The switches add the
 * columns they need, so that nobody has to know their names and types.
 */
import { type ReactNode, useId } from "react";

import { Alert } from "../../../components/Feedback";
import { Checkbox, SelectField, Switch, TextField } from "../../../components/Form";
import { useI18n } from "../../../i18n";
import { useEditor } from "./context";
import { usePatch } from "./fields";
import { checkDocument, type Column, compact, type DocumentArticles, type DocumentBlock, type DocumentTexts, findTable, keepOfDocument, MAX_DOCUMENT_PAGES, ownColumns, type Table, tables } from "./model";
import { fieldId } from "./RequiredText";

const optional = (text: string): string | undefined => (text === "" ? undefined : text);

function useDocumentTexts(): DocumentTexts {
  const { t } = useI18n();
  return {
    page: t("simple.document.pageLabel"),
    text: t("simple.document.textLabel"),
    result: t("simple.document.resultLabel"),
    signs: t("simple.document.signsLabel"),
    results: { found: t("simple.document.results.found"), possible: t("simple.document.results.possible"), none: t("simple.document.results.none"), unreadable: t("simple.document.results.unreadable") },
  };
}

function ModelField({ block }: { readonly block: DocumentBlock }): ReactNode {
  const { t } = useI18n();
  const { options } = useEditor();
  const patch = usePatch(block);
  // While the choices load nobody is told that something is missing.
  const reading = options?.llm_models.filter((m) => m.images);
  const known = reading?.some((m) => m.alias === block.model) === true;
  return (
    <>
      {reading?.length === 0 ? (
        <Alert tone="warning" title={t("simple.document.noModelTitle")}>
          <p>{t("simple.document.noModel")}</p>
        </Alert>
      ) : null}
      <SelectField
        id={fieldId(block.id, "model")}
        label={t("simple.document.model")}
        hint={t("simple.document.modelHint")}
        value={block.model}
        options={[
          ...(reading ?? []).map((m) => ({ value: m.alias, label: m.with_data.allowed ? m.alias : t("simple.inspector.viewNotAllowed", { name: m.alias }), disabled: !m.with_data.allowed && m.alias !== block.model })),
          ...(known ? [] : [{ value: block.model, label: reading === undefined ? block.model : t("simple.document.modelBlind", { name: block.model }) }]),
        ]}
        onChange={(v) => {
          patch(t("simple.document.model"), { model: v });
        }}
      />
    </>
  );
}

/** Columns that can hold an article or a UN number. */
const textual = (table: Table): readonly Column[] => table.columns.filter((c) => c.type === "text" || c.type === "integer");

function ArticleList({ block }: { readonly block: DocumentBlock }): ReactNode {
  const { t } = useI18n();
  const { screens } = useEditor();
  const patch = usePatch(block);
  const { check } = block;
  if (check === undefined) return null;
  const { articles } = check;
  const lists = tables(screens).filter((table) => table.name !== block.table && textual(table).length >= 2);
  const list = findTable(screens, articles?.table);
  const set = (next: DocumentArticles | undefined): void => {
    patch(t("simple.document.articles"), { check: compact({ ...check, articles: next }) });
  };
  const column = (key: "articleColumn" | "unColumn", label: string): ReactNode =>
    articles === undefined || list === undefined ? null : (
      <SelectField
        label={label}
        value={articles[key]}
        options={textual(list).map((c) => ({ value: c.name, label: c.label ?? c.name, disabled: c.name === articles[key === "unColumn" ? "articleColumn" : "unColumn"] }))}
        onChange={(v) => {
          set({ ...articles, [key]: v });
        }}
      />
    );
  return (
    <>
      <SelectField
        label={t("simple.document.articles")}
        hint={t(lists.length === 0 && articles === undefined ? "simple.document.articlesNone" : "simple.document.articlesHint")}
        value={articles?.table ?? ""}
        emptyLabel={t("simple.document.articlesOff")}
        options={lists.map((table) => ({ value: table.name, label: table.label ?? table.name }))}
        onChange={(name) => {
          const next = findTable(screens, name);
          if (next === undefined) {
            set(undefined);
            return;
          }
          const columns = textual(next);
          const un = columns.find((c) => /(?:^|[^a-z])un(?:[^a-z]|$)/iu.test(`${c.name} ${c.label ?? ""}`)) ?? columns[1];
          const article = columns.find((c) => c.name !== un?.name);
          if (un !== undefined && article !== undefined) set({ table: next.name, articleColumn: article.name, unColumn: un.name });
        }}
      />
      {column("articleColumn", t("simple.document.articleColumn"))}
      {column("unColumn", t("simple.document.unColumn"))}
    </>
  );
}

export function DocumentInspector({ block }: { readonly block: DocumentBlock }): ReactNode {
  const { t } = useI18n();
  const { screens, change } = useEditor();
  const patch = usePatch(block);
  const texts = useDocumentTexts();
  const id = useId();
  const own = ownColumns(block);
  const readable = (findTable(screens, block.table)?.columns ?? []).filter((c) => c.type !== "photo" && !own.has(c.name));
  const step = (field: string, fn: Parameters<typeof change>[1]): void => {
    change(t("simple.history.changedField", { name: t("simple.blocks.document"), field }), fn);
  };
  return (
    <>
      <TextField label={t("simple.inspector.title")} value={block.title ?? ""} maxLength={120} onChange={(v) => { patch(t("simple.inspector.title"), { title: optional(v) }); }} />
      <ModelField block={block} />
      <SelectField
        id={fieldId(block.id, "table")}
        label={t("simple.inspector.saveInto")}
        hint={t("simple.document.saveIntoHint")}
        value={block.table}
        options={tables(screens).filter((table) => table.columns.some((c) => c.type !== "photo")).map((table) => ({ value: table.name, label: table.label ?? table.name }))}
        onChange={(name) => {
          const columns = (findTable(screens, name)?.columns ?? []).filter((c) => c.type !== "photo").slice(0, 40);
          // The other columns belong to the table before; the switches below set them up again.
          patch(t("simple.inspector.saveInto"), { table: name, fields: columns.map((c) => ({ column: c.name })), pageColumn: undefined, textColumn: undefined, check: undefined });
        }}
      />
      <fieldset className="simple-fieldset" aria-describedby={`${id}-hint`}>
        <legend>{t("simple.document.fields")}</legend>
        <p id={`${id}-hint`} className="meta">
          {t("simple.document.fieldsHint")}
        </p>
        {readable.map((c) => {
          const field = block.fields.find((f) => f.column === c.name);
          const name = c.label ?? c.name;
          return (
            <div key={c.name}>
              <Checkbox
                label={name}
                {...(c.required === true ? { description: t("simple.inspector.requiredColumn") } : {})}
                checked={field !== undefined}
                disabled={field !== undefined && block.fields.length === 1}
                onChange={(on) => {
                  patch(t("simple.document.fields"), { fields: readable.flatMap((x) => (x.name === c.name ? (on ? [{ column: x.name }] : []) : (block.fields.find((f) => f.column === x.name) ?? []))) });
                }}
              />
              {field === undefined ? null : (
                <TextField
                  label={t("simple.document.hintFor", { field: name })}
                  value={field.hint ?? ""}
                  maxLength={240}
                  onChange={(v) => {
                    patch(t("simple.document.hintFor", { field: name }), { fields: block.fields.map((f) => (f.column === c.name ? compact({ ...f, hint: optional(v) }) : f)) });
                  }}
                />
              )}
            </div>
          );
        })}
      </fieldset>
      <SelectField
        label={t("simple.document.maxPages")}
        hint={t("simple.document.maxPagesHint")}
        value={String(block.maxPages ?? 4)}
        options={Array.from({ length: MAX_DOCUMENT_PAGES }, (_, i) => ({ value: String(i + 1), label: String(i + 1) }))}
        onChange={(v) => { patch(t("simple.document.maxPages"), { maxPages: Number(v) }); }}
      />
      <Switch label={t("simple.document.keepPage")} checked={block.pageColumn !== undefined} onChange={(on) => { step(t("simple.document.keepPage"), (s) => keepOfDocument(s, block.id, "pageColumn", on, texts)); }} />
      <Switch label={t("simple.document.keepText")} description={t("simple.document.keepTextHint")} checked={block.textColumn !== undefined} onChange={(on) => { step(t("simple.document.keepText"), (s) => keepOfDocument(s, block.id, "textColumn", on, texts)); }} />
      <Switch label={t("simple.document.check")} description={t("simple.document.checkHint")} checked={block.check !== undefined} onChange={(on) => { step(t("simple.document.check"), (s) => checkDocument(s, block.id, on, texts)); }} />
      <ArticleList block={block} />
      <TextField label={t("simple.inspector.submitLabel")} value={block.submitLabel ?? ""} maxLength={40} onChange={(v) => { patch(t("simple.inspector.submitLabel"), { submitLabel: optional(v) }); }} />
      <TextField label={t("simple.inspector.successMessage")} value={block.successMessage ?? ""} maxLength={240} onChange={(v) => { patch(t("simple.inspector.successMessage"), { successMessage: optional(v) }); }} />
    </>
  );
}
