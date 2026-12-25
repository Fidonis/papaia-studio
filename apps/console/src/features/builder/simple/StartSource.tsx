/**
 * The question a dashboard or display starts with: "Where do the figures come
 * from?" (ADR-0098). A function of a connected system, a data view, or a table
 * of the app itself with a form.
 *
 * Nothing is created before the last click. What the author may not use is
 * shown with the reason and cannot be chosen; the server decides again when the
 * app is saved and shared.
 */
import { type ReactNode, type SubmitEvent, useEffect, useRef, useState } from "react";

import type { ManifestOptions } from "../../../api/types";
import { Button } from "../../../components/Button";
import { Alert, ErrorState, LoadingBlock } from "../../../components/Feedback";
import { ChoiceGroup, SelectField, TextField } from "../../../components/Form";
import { useI18n } from "../../../i18n";
import { NoConnection } from "./DataPanel";
import { fieldsFrom } from "./infer";
import { catalogFields, isNumberType, type ParamBinding, type Scalar } from "./model";
import { FixedValue, ParamInput } from "./SourceInputs";
import { type CompanyData, listChoices, pageLimit, readableName, readingTools, type Refusal, requiredArgs, type StartData, toolRefusal, viewInput, viewRefusal } from "./startFromSource";

type Way = StartData["kind"];

export interface StartSourceProps {
  readonly kind: "dashboard" | "display";
  readonly options: ManifestOptions | undefined;
  /** The question for company data failed; own tables stay possible. */
  readonly optionsError?: unknown;
  readonly onRetry: () => void;
  readonly busy: boolean;
  readonly onBack: () => void;
  readonly onCreate: (data: StartData) => void;
}

/** An entry that cannot be chosen, with the reason in its name. */
function useRefusalText(): (name: string, refusal: Refusal) => string {
  const { t } = useI18n();
  return (name, refusal) => {
    if (refusal.reason === "level") return t("simple.source.refusedLevel", { name, level: refusal.level });
    if (refusal.reason === "argument") return t("simple.source.refusedArgument", { name, argument: refusal.names.join(", ") });
    return t("simple.source.refused", { name });
  };
}

/** The fields the source returns, or what happens when nobody describes them. */
function KnownFields({ data, options }: { readonly data: CompanyData; readonly options: ManifestOptions | undefined }): ReactNode {
  const { t } = useI18n();
  const names = catalogFields(options)(data.kind === "view" ? data.view : "", data).map((f) => readableName(typeof f === "string" ? f : f.label));
  return <p className="meta">{names.length === 0 ? t("simple.source.fieldsUnknown") : t("simple.source.fieldsKnown", { fields: `${names.slice(0, 12).join(", ")}${names.length > 12 ? " …" : ""}` })}</p>;
}

/** Which of the author's own fields are figures: only those can be added up. */
function OwnFields({ text }: { readonly text: string }): ReactNode {
  const { t } = useI18n();
  const fields = fieldsFrom(text);
  if (fields.length === 0) return null;
  const numbers = fields.filter((f) => isNumberType(f.type)).map((f) => f.label);
  return <p className="meta">{numbers.length === 0 ? t("simple.source.numbersNone", { type: t("simple.data.types.decimal") }) : t("simple.source.numbersKnown", { fields: numbers.join(", ") })}</p>;
}

export function StartSource({ kind, options, optionsError, onRetry, busy, onBack, onCreate }: StartSourceProps): ReactNode {
  const { t } = useI18n();
  const refusalText = useRefusalText();
  const heading = useRef<HTMLHeadingElement>(null);
  const form = useRef<HTMLFormElement>(null);
  const [chosen, setChosen] = useState<Way | undefined>();
  const [toolKey, setToolKey] = useState("");
  const [rows, setRows] = useState<string | undefined>();
  const [args, setArgs] = useState<Readonly<Record<string, Scalar | undefined>>>({});
  const [viewName, setViewName] = useState("");
  const [params, setParams] = useState<Readonly<Record<string, ParamBinding | undefined>>>({});
  const [fields, setFields] = useState("");
  const [tried, setTried] = useState(0);

  // The tiles are gone: the keyboard and the screen reader go on at the question.
  useEffect(() => {
    heading.current?.focus();
  }, []);
  // After an attempt with something missing: the first field that says so.
  useEffect(() => {
    if (tried === 0) return;
    const wrong = form.current?.querySelector<HTMLElement>("[aria-invalid='true']");
    (wrong?.matches("fieldset") === true ? wrong.querySelector<HTMLElement>("input:not(:disabled)") : wrong)?.focus();
  }, [tried]);

  const tools = readingTools(options).map((entry) => ({ ...entry, key: `${entry.connector}/${entry.tool.name}`, refusal: toolRefusal(entry.tool) }));
  const views = (options?.views ?? []).map((view) => ({ view, refusal: viewRefusal(view) }));
  const loading = options === undefined && optionsError === undefined;
  // Nobody knows what there is: neither "there is none" nor a choice made for the author.
  const failed = options === undefined && optionsError !== undefined;
  const noConnection = options?.connectors.length === 0;
  // One way left: nothing to choose.
  const way = chosen ?? (!loading && !failed && tools.length === 0 && views.length === 0 ? "table" : undefined);
  const picked = tools.find((x) => x.key === toolKey);
  const lists = picked === undefined ? [] : listChoices(options, picked.connector, picked.tool.name);
  const inputs = picked === undefined ? [] : requiredArgs(picked.tool).inputs;
  const view = views.find((v) => v.view.name === viewName)?.view;
  const needed = (view?.params ?? []).filter((p) => p.required);

  /** What is chosen so far as data for the app; `undefined` while something is missing. */
  const data = (): StartData | undefined => {
    if (way === "table") return { kind: "table", fields };
    if (way === "tool") {
      if (picked === undefined) return undefined;
      if (picked.refusal !== undefined || (lists.length > 0 && rows === undefined)) return undefined;
      const values = inputs.flatMap(({ name }) => (args[name] === undefined ? [] : [[name, args[name]] as const]));
      if (values.length < inputs.length) return undefined;
      const only = options?.connectors.find((c) => c.name === picked.connector)?.tools.find((x) => x.name === picked.tool.name)?.output_lists;
      const path = lists.length > 0 ? rows : only?.length === 1 ? only[0]?.path : undefined;
      return { kind: "tool", connector: picked.connector, tool: picked.tool.name, ...(path === undefined || path === "" ? {} : { rows: path }), ...(values.length === 0 ? {} : { args: Object.fromEntries(values) }) };
    }
    if (way === "view") {
      if (view?.decision.allowed !== true) return undefined;
      const values = needed.flatMap(({ name }) => (params[name] === undefined ? [] : [[name, params[name]] as const]));
      if (values.length < needed.length) return undefined;
      return { kind: "view", view: view.name, ...(values.length === 0 ? {} : { params: Object.fromEntries(values) }) };
    }
    return undefined;
  };
  const ready = data();
  const missing = tried > 0;
  const submit = (event: SubmitEvent): void => {
    event.preventDefault();
    if (busy) return;
    if (ready === undefined) setTried((n) => n + 1);
    else onCreate(ready);
  };

  return (
    <section aria-labelledby="simple-source-title" className="simple-source stack">
      <h2 id="simple-source-title" ref={heading} tabIndex={-1} className="simple-source__title">
        {t("simple.source.title")}
      </h2>
      <p>{t(`simple.source.intro.${kind}`)}</p>
      {loading ? (
        <LoadingBlock lines={3} label={t("common.loading")} />
      ) : (
        <form ref={form} className="simple-source__form" onSubmit={submit} noValidate>
          {optionsError === undefined ? null : <ErrorState error={optionsError} onRetry={onRetry} />}
          <ChoiceGroup
            label={t("simple.source.ways")}
            variant="cards"
            multiple={false}
            required
            disabled={busy}
            selected={way === undefined ? [] : [way]}
            {...(missing && way === undefined ? { error: t("simple.source.wayRequired") } : {})}
            options={[
              { value: "tool", label: t("simple.source.tool"), description: failed ? t("simple.source.notLoaded") : tools.length === 0 ? t("simple.source.toolNone") : t("simple.source.toolText"), disabled: tools.length === 0 },
              { value: "view", label: t("simple.source.view"), description: failed ? t("simple.source.notLoaded") : views.length === 0 ? t("simple.source.viewNone") : t("simple.source.viewText"), disabled: views.length === 0 },
              { value: "table", label: t("simple.source.table"), description: t("simple.source.tableText") },
            ]}
            onChange={([next]) => {
              setChosen(next as Way | undefined);
              setTried(0);
            }}
          />
          {way === "tool" ? (
            <>
              <SelectField
                label={t("simple.source.toolLabel")}
                required
                disabled={busy}
                value={toolKey}
                emptyLabel={t("simple.data.chooseTool")}
                options={tools.map(({ key, tool, refusal }) => ({ value: key, label: refusal !== undefined ? refusalText(key, refusal) : tool.description === "" ? key : `${key} – ${tool.description}`, disabled: refusal !== undefined }))}
                {...(missing && picked === undefined ? { error: t("simple.source.toolRequired") } : {})}
                onChange={(v) => {
                  setToolKey(v);
                  setRows(undefined);
                  setArgs({});
                  setTried(0);
                }}
              />
              {lists.length === 0 ? null : (
                <SelectField
                  label={t("simple.data.toolList")}
                  hint={t("simple.data.toolListChoose")}
                  required
                  disabled={busy}
                  value={rows === undefined ? "" : `=${rows}`}
                  emptyLabel={t("simple.data.toolListNone")}
                  options={lists.map((l) => ({ value: `=${l.path}`, label: `${l.path === "" ? t("simple.data.toolListWhole") : l.path} (${l.fields.slice(0, 4).map((f) => f.name).join(", ")})` }))}
                  {...(missing && rows === undefined ? { error: t("simple.source.listRequired") } : {})}
                  onChange={(v) => {
                    setRows(v === "" ? undefined : v.slice(1));
                  }}
                />
              )}
              {pageLimit(picked?.tool) === undefined ? null : <p className="meta">{t("simple.data.toolLimitHint", { max: pageLimit(picked?.tool) ?? 0 })}</p>}
              {inputs.map((spec) => (
                <FixedValue key={`${toolKey} ${spec.name}`} label={t("simple.source.argument", { argument: spec.name })} spec={spec} value={args[spec.name]} missing={missing} onChange={(v) => { setArgs((current) => ({ ...current, [spec.name]: v })); }} />
              ))}
            </>
          ) : null}
          {way === "view" ? (
            <>
              <SelectField
                label={t("simple.source.viewLabel")}
                required
                disabled={busy}
                value={viewName}
                emptyLabel={t("simple.data.chooseView")}
                options={views.map(({ view: v, refusal }) => ({ value: v.name, label: refusal !== undefined ? refusalText(v.name, refusal) : v.purpose === "" ? v.name : `${v.name} – ${v.purpose}`, disabled: refusal !== undefined }))}
                {...(missing && view === undefined ? { error: t("simple.source.viewRequired") } : {})}
                onChange={(v) => {
                  setViewName(v);
                  setParams({});
                  setTried(0);
                }}
              />
              {needed.map((param) => (
                <ParamInput key={`${viewName} ${param.name}`} spec={viewInput(param)} claims={options?.author.attribute_names ?? []} binding={params[param.name]} required missing={missing} onChange={(b) => { setParams((current) => ({ ...current, [param.name]: b })); }} />
              ))}
            </>
          ) : null}
          {way === "table" ? (
            <>
              <TextField label={t("simple.start.fieldsLabel")} hint={`${t("simple.start.fieldsHint")}. ${t("simple.source.fieldsEmpty")}`} value={fields} disabled={busy} maxLength={1000} onChange={setFields} />
              <OwnFields text={fields} />
              {kind === "display" ? (
                <Alert tone="info">
                  <p>{t("simple.source.displayTable")}</p>
                </Alert>
              ) : null}
            </>
          ) : null}
          {ready === undefined || ready.kind === "table" ? null : <KnownFields data={ready} options={options} />}
          <div className="btn-row">
            <Button type="submit" variant="primary" size="lg" arrow busy={busy} disabled={busy}>
              {t("simple.start.describeSubmit")}
            </Button>
            <Button icon="chevron-left" variant="ghost" disabled={busy} onClick={onBack}>
              {t("simple.source.back")}
            </Button>
            {busy ? (
              <p className="meta" role="status">
                {t("simple.start.working")}
              </p>
            ) : null}
          </div>
        </form>
      )}
      {/* Outside the form: it files a request of its own. */}
      {noConnection ? <NoConnection /> : null}
      {loading ? (
        <div className="btn-row">
          <Button icon="chevron-left" variant="ghost" onClick={onBack}>
            {t("simple.source.back")}
          </Button>
        </div>
      ) : null}
    </section>
  );
}
