/**
 * Settings of the document block (ADR-0103): what is read and by which model,
 * the table and its fields, what is kept, the checks and the limits. The switches add the
 * columns they need, so that nobody has to know their names and types.
 */
import { type ReactNode, useId } from "react";

import { Alert } from "../../../components/Feedback";
import { Checkbox, SelectField, Switch, TextField } from "../../../components/Form";
import { useI18n } from "../../../i18n";
import { useEditor } from "./context";
import { usePatch } from "./fields";
import { FormProcessSettings } from "./FormProcessSettings";
import { LimitsInspector } from "./LimitsInspector";
import { checkDocument, type Column, compact, DOCUMENT_INPUTS, type DocumentArticles, type DocumentBlock, type DocumentCheckKind, type DocumentInput, type DocumentTexts, findTable, keepOfDocument, limitDocument, MAX_DOCUMENT_FIELDS, MAX_DOCUMENT_PAGES, ownColumns, pagesOfDocument, routeDocument, type Table, tables, withFields } from "./model";
import { RoutesInspector } from "./RoutesInspector";
import { fieldId } from "./RequiredText";

const optional = (text: string): string | undefined => (text === "" ? undefined : text);

function useDocumentTexts(): DocumentTexts {
  const { t } = useI18n();
  return {
    page: t("simple.document.pageLabel"),
    nextPage: (page) => t("simple.document.nextPageLabel", { page }),
    text: t("simple.document.textLabel"),
    checks: {
      dangerous_goods: { result: t("simple.document.resultLabel"), signs: t("simple.document.signsLabel") },
      hazardous_waste: { result: t("simple.document.wasteResultLabel"), signs: t("simple.document.wasteSignsLabel") },
    },
    limit: { result: t("simple.document.limitResultLabel"), reason: t("simple.document.limitReasonLabel") },
    limitResults: { good: t("simple.document.limitResults.good"), warn: t("simple.document.limitResults.warn"), bad: t("simple.document.limitResults.bad"), undecided: t("simple.document.limitResults.undecided") },
    route: { result: t("simple.document.routeResultLabel"), route: t("simple.document.routeLabel"), reason: t("simple.document.routeReasonLabel") },
    results: { found: t("simple.document.results.found"), possible: t("simple.document.results.possible"), none: t("simple.document.results.none"), unreadable: t("simple.document.results.unreadable") },
  };
}

function ModelField({ block }: { readonly block: DocumentBlock }): ReactNode {
  const { t } = useI18n();
  const { options } = useEditor();
  const patch = usePatch(block);
  // While the choices load nobody is told that something is missing.
  const words = block.input === "text";
  const reading = options?.llm_models.filter((m) => m.images || words);
  const known = reading?.some((m) => m.alias === block.model) === true;
  return (
    <>
      {reading?.length === 0 && !words ? (
        <Alert tone="warning" title={t("simple.document.noModelTitle")}>
          <p>{t("simple.document.noModel")}</p>
        </Alert>
      ) : null}
      <SelectField
        id={fieldId(block.id, "model")}
        label={t("simple.document.model")}
        hint={t(words ? "simple.document.modelTextHint" : "simple.document.modelHint")}
        value={block.model}
        options={[
          ...(reading ?? []).map((m) => ({ value: m.alias, label: m.with_data.allowed ? m.alias : t("simple.inspector.viewNotAllowed", { name: m.alias }), disabled: !m.with_data.allowed && m.alias !== block.model })),
          ...(known ? [] : [{ value: block.model, label: reading === undefined || words ? block.model : t("simple.document.modelBlind", { name: block.model }) }]),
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
  const check = block.checks?.find((c) => c.kind === "dangerous_goods");
  if (check === undefined) return null;
  const { articles } = check;
  const lists = tables(screens).filter((table) => table.name !== block.table && textual(table).length >= 2);
  const list = findTable(screens, articles?.table);
  const set = (next: DocumentArticles | undefined): void => {
    patch(t("simple.document.articles"), { checks: block.checks?.map((c) => (c.kind === check.kind ? compact({ ...c, articles: next }) : c)) });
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
  const checked = (kind: DocumentCheckKind): boolean => block.checks?.some((c) => c.kind === kind) === true;
  const readable = (findTable(screens, block.table)?.columns ?? []).filter((c) => c.type !== "photo" && c.type !== "file" && !own.has(c.name));
  const step = (field: string, fn: Parameters<typeof change>[1]): void => {
    change(t("simple.history.changedField", { name: t("simple.blocks.document"), field }), fn);
  };
  return (
    <>
      <TextField label={t("simple.inspector.title")} value={block.title ?? ""} maxLength={120} onChange={(v) => { patch(t("simple.inspector.title"), { title: optional(v) }); }} />
      <SelectField
        id={fieldId(block.id, "input")}
        label={t("simple.document.input")}
        {...(block.input === undefined || block.input === "document" ? {} : { hint: t("simple.document.inputHint") })}
        value={block.input ?? "document"}
        options={DOCUMENT_INPUTS.map((input) => ({ value: input, label: t(`simple.document.inputs.${input}`) }))}
        onChange={(v) => {
          const input = v as DocumentInput;
          patch(t("simple.document.input"), { input: input === "document" ? undefined : input, ...(input === "text" ? { pageColumn: undefined, morePageColumns: undefined } : {}) });
        }}
      />
      <ModelField block={block} />
      <SelectField
        id={fieldId(block.id, "table")}
        label={t("simple.inspector.saveInto")}
        hint={t("simple.document.saveIntoHint")}
        value={block.table}
        options={tables(screens).filter((table) => table.columns.some((c) => c.type !== "photo" && c.type !== "file")).map((table) => ({ value: table.name, label: table.label ?? table.name }))}
        onChange={(name) => {
          const columns = (findTable(screens, name)?.columns ?? []).filter((c) => c.type !== "photo" && c.type !== "file").slice(0, MAX_DOCUMENT_FIELDS);
          // The other columns belong to the table before; the switches below set them up again.
          patch(t("simple.inspector.saveInto"), { table: name, fields: columns.map((c) => ({ column: c.name })), pageColumn: undefined, morePageColumns: undefined, process: undefined, textColumn: undefined, checks: undefined, limits: undefined, routes: undefined });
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
                  patch(t("simple.document.fields"), withFields(block, readable.flatMap((x) => (x.name === c.name ? (on ? [{ column: x.name }] : []) : (block.fields.find((f) => f.column === x.name) ?? [])))));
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
      {block.input === "text" ? null : (
        <>
          <SelectField
            label={t("simple.document.maxPages")}
            hint={t("simple.document.maxPagesHint")}
            value={String(block.maxPages ?? 4)}
            options={Array.from({ length: MAX_DOCUMENT_PAGES }, (_, i) => ({ value: String(i + 1), label: String(i + 1) }))}
            onChange={(v) => { step(t("simple.document.maxPages"), (s) => pagesOfDocument(s, block.id, Number(v), texts)); }}
          />
          <Switch label={t("simple.document.keepPage")} checked={block.pageColumn !== undefined} onChange={(on) => { step(t("simple.document.keepPage"), (s) => keepOfDocument(s, block.id, "pageColumn", on, texts)); }} />
        </>
      )}
      <Switch label={t("simple.document.keepText")} description={t("simple.document.keepTextHint")} checked={block.textColumn !== undefined} onChange={(on) => { step(t("simple.document.keepText"), (s) => keepOfDocument(s, block.id, "textColumn", on, texts)); }} />
      <Switch label={t("simple.document.check")} description={t("simple.document.checkHint")} checked={checked("dangerous_goods")} onChange={(on) => { step(t("simple.document.check"), (s) => checkDocument(s, block.id, "dangerous_goods", on, texts)); }} />
      <ArticleList block={block} />
      <Switch label={t("simple.document.checkWaste")} description={t("simple.document.checkWasteHint")} checked={checked("hazardous_waste")} onChange={(on) => { step(t("simple.document.checkWaste"), (s) => checkDocument(s, block.id, "hazardous_waste", on, texts)); }} />
      <Switch label={t("simple.document.limits")} description={t(block.routes === undefined ? "simple.document.limitsHint" : "simple.document.routesOther")} checked={block.limits !== undefined} disabled={block.routes !== undefined} onChange={(on) => { step(t("simple.document.limits"), (s) => limitDocument(s, block.id, on, texts)); }} />
      <LimitsInspector block={block} />
      <Switch label={t("simple.document.routes")} description={t(block.limits === undefined ? "simple.document.routesHint" : "simple.document.routesOther")} checked={block.routes !== undefined} disabled={block.limits !== undefined} onChange={(on) => { step(t("simple.document.routes"), (s) => routeDocument(s, block.id, on, texts)); }} />
      <RoutesInspector block={block} />
      <TextField label={t("simple.inspector.submitLabel")} value={block.submitLabel ?? ""} maxLength={40} onChange={(v) => { patch(t("simple.inspector.submitLabel"), { submitLabel: optional(v) }); }} />
      <TextField label={t("simple.inspector.successMessage")} value={block.successMessage ?? ""} maxLength={240} onChange={(v) => { patch(t("simple.inspector.successMessage"), { successMessage: optional(v) }); }} />
      <FormProcessSettings block={block} />
    </>
  );
}
