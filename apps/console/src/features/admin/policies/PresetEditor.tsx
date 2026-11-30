/**
 * Preset editor (C6): Administration → Policies → Presets → "New preset from …".
 *
 * - The form is generated from the core's field metadata (`GET /presets`
 *   `fields`), so the console holds no second copy of the preset schema
 *   (ADR-0048). Every field shows its help text and, where a floor guards
 *   it, the floor in words; number inputs carry the validator's bounds and
 *   classes above a floor cannot be chosen.
 * - The YAML tab edits the same document as text. Every change is checked by
 *   the server (`presets:validate`, debounced) with the floors included;
 *   problems are shown at their field and in a summary.
 * - "Preview changes" shows the document against the active preset with
 *   weakening changes marked in text, not colour alone (`presets:diff`).
 * - "Propose" stores a proposal through `POST /policies`. Nothing takes
 *   effect until a second person approves it (four eyes, server-enforced),
 *   so the editor is a convenience; the validator and the approval are the
 *   controls.
 */
import { useQuery } from "@tanstack/react-query";
import { type ReactNode, useEffect, useId, useMemo, useState } from "react";

import { useApi } from "../../../api/context";
import { builtinDocumentsOf, type PolicyDiff, type PresetFieldMeta, presetFieldsOf, type PresetValidation } from "../../../api/contract02";
import { describeError } from "../../../api/errors";
import { useWrite } from "../../../api/queries";
import { Button } from "../../../components/Button";
import { CodeBlock } from "../../../components/CodeBlock";
import { Alert, Badge, ErrorState, Loading } from "../../../components/Feedback";
import { Checkbox, ChoiceGroup, SelectField, TextArea, TextField } from "../../../components/Form";
import { Tabs } from "../../../components/Tabs";
import { useToast } from "../../../components/Toasts";
import { type Translator, useI18n } from "../../../i18n";
import {
  aboveCeiling,
  displayValue,
  isClassList,
  isRecord,
  isScalar,
  numberFromInput,
  type PresetDoc,
  presetYaml,
  problemsByField,
  type Scalar,
  weakeningCount,
  withField,
  withNested,
} from "./presetDocument";
import { TableWrap } from "../../../components/TableWrap";

/** Delay between the last keystroke and the server check. */
export const VALIDATE_DELAY_MS = 300;

type Problem = PresetValidation["errors"][number];

function problemText(tr: Translator, problem: Problem): string {
  return tr.core(problem.message_key);
}

function optionLabel(tr: Translator, meta: PresetFieldMeta, value: string): string {
  if (isClassList(meta)) return tr.label("dataClass", value);
  if (meta.type === "tier") return tr.label("tier", value);
  return value;
}

/** Help text, floor and bounds of a field as one hint (linked by `aria-describedby`). */
export function fieldHint(tr: Translator, meta: PresetFieldMeta): string {
  const parts = [tr.core(meta.help_key)];
  if (meta.floor_key !== null) parts.push(tr.t("adminArea.policies.editor.floor", { text: tr.core(meta.floor_key) }));
  const min = meta.minimum ?? null;
  const max = meta.maximum ?? null;
  if (min !== null && max !== null) parts.push(tr.t("adminArea.policies.editor.bounds", { min: tr.number(min), max: tr.number(max) }));
  else if (min !== null) parts.push(tr.t("adminArea.policies.editor.atLeast", { min: tr.number(min) }));
  if (meta.ceiling !== null && meta.ceiling !== undefined) parts.push(tr.t("adminArea.policies.editor.ceiling", { label: tr.label("dataClass", meta.ceiling) }));
  return parts.filter((p) => p !== "").join(" ");
}

interface FieldProps {
  readonly meta: PresetFieldMeta;
  readonly value: unknown;
  readonly problems: readonly Problem[];
  readonly onChange: (next: unknown) => void;
  readonly onNested: (key: string, next: Scalar) => void;
}

function NestedFields({ meta, value, onNested }: { readonly meta: PresetFieldMeta; readonly value: Readonly<Record<string, unknown>>; readonly onNested: (key: string, next: Scalar) => void }): ReactNode {
  const tr = useI18n();
  const entries = Object.entries(value);
  const complex = entries.some(([, v]) => !isScalar(v));
  return (
    <div className="stack">
      {entries.filter((entry): entry is [string, Scalar] => isScalar(entry[1])).map(([key, v]) => {
        const label = `${meta.name}.${key}`;
        if (typeof v === "boolean") {
          return <Checkbox key={key} label={<code>{label}</code>} checked={v} onChange={(c) => { onNested(key, c); }} />;
        }
        if (typeof v === "string" && meta.allowed.includes(v)) {
          return (
            <SelectField
              key={key}
              label={label}
              value={v}
              options={meta.allowed.map((a) => ({ value: a, label: optionLabel(tr, meta, a) }))}
              onChange={(next) => { onNested(key, next); }}
            />
          );
        }
        if (typeof v === "string") {
          return <TextField key={key} label={label} value={v} onChange={(next) => { onNested(key, next); }} />;
        }
        return (
          <TextField
            key={key}
            label={label}
            type="number"
            value={v === null ? "" : String(v)}
            hint={v === null ? tr.t("adminArea.policies.editor.notSet") : undefined}
            onChange={(text) => {
              const parsed = numberFromInput(text);
              onNested(key, parsed ?? null);
            }}
          />
        );
      })}
      {complex ? <p className="meta">{tr.t("adminArea.policies.editor.nestedHint")}</p> : null}
    </div>
  );
}

/** One preset field, rendered by its metadata type. */
export function PresetField({ meta, value, problems, onChange, onNested }: FieldProps): ReactNode {
  const tr = useI18n();
  const id = useId();
  const hint = fieldHint(tr, meta);
  const error = problems.length === 0 ? undefined : problems.map((p) => problemText(tr, p)).join(" ");
  switch (meta.type) {
    case "bool":
      return (
        <Checkbox
          label={<code>{meta.name}</code>}
          checked={value === true}
          description={hint}
          {...(error === undefined ? {} : { error })}
          onChange={(checked) => { onChange(checked); }}
        />
      );
    case "int":
    case "number":
      return (
        <TextField
          label={meta.name}
          type="number"
          value={typeof value === "number" || typeof value === "string" ? String(value) : ""}
          {...(meta.minimum === null || meta.minimum === undefined ? {} : { min: meta.minimum })}
          {...(meta.maximum === null || meta.maximum === undefined ? {} : { max: meta.maximum })}
          inputMode={meta.type === "int" ? "numeric" : "decimal"}
          hint={hint}
          error={error}
          onChange={(text) => { onChange(numberFromInput(text)); }}
        />
      );
    case "string":
      return meta.name === "description" ? (
        <TextArea label={meta.name} value={typeof value === "string" ? value : ""} rows={2} maxLength={1000} hint={hint} error={error} onChange={(text) => { onChange(text); }} />
      ) : (
        <TextField label={meta.name} value={typeof value === "string" ? value : ""} hint={hint} error={error} onChange={(text) => { onChange(text); }} />
      );
    case "enum":
    case "class":
    case "tier":
      return (
        <SelectField
          label={meta.name}
          value={typeof value === "string" ? value : ""}
          emptyLabel={tr.t("adminArea.policies.editor.notSet")}
          options={meta.allowed.map((v) => {
            const blocked = aboveCeiling(meta, v);
            const text = optionLabel(tr, meta, v);
            return { value: v, label: blocked ? tr.t("adminArea.policies.editor.aboveCeiling", { label: text }) : text, disabled: blocked };
          })}
          hint={hint}
          error={error}
          onChange={(next) => { onChange(next === "" ? undefined : next); }}
        />
      );
    case "enum_list":
      return (
        <ChoiceGroup
          label={meta.name}
          multiple
          variant="inline"
          options={meta.allowed.map((v) => ({ value: v, label: optionLabel(tr, meta, v) }))}
          selected={Array.isArray(value) ? value.filter((v): v is string => typeof v === "string") : []}
          hint={hint}
          error={error}
          onChange={(next) => { onChange(meta.allowed.filter((v) => next.includes(v))); }}
        />
      );
    default:
      // Maps and objects: scalar members inline, everything deeper in the YAML tab.
      return (
        <fieldset className="field" aria-describedby={`${id}-hint${error === undefined ? "" : ` ${id}-error`}`}>
          <legend className="field__label"><code>{meta.name}</code></legend>
          {isRecord(value) && Object.values(value).some(isScalar) ? (
            <NestedFields meta={meta} value={value} onNested={onNested} />
          ) : (
            <>
              <p className="meta">{tr.t("adminArea.policies.editor.complexField")}</p>
              <CodeBlock code={presetYaml({ [meta.name]: value ?? null })} title={tr.t("adminArea.policies.editor.current")} copyable={false} maxHeight="10rem" />
            </>
          )}
          <span id={`${id}-hint`} className="field__hint">{hint}</span>
          {error === undefined ? null : <span id={`${id}-error`} className="field__error">{error}</span>}
        </fieldset>
      );
  }
}

/** Changed fields with the weakening ones marked, plus the unified diff. */
export function PresetDiffView({ diff }: { readonly diff: PolicyDiff }): ReactNode {
  const tr = useI18n();
  const { t, tp } = tr;
  if (diff.changes.length === 0) {
    return <p>{t("adminArea.policies.editor.noChanges")}</p>;
  }
  const weaker = weakeningCount(diff);
  const notSet = t("adminArea.policies.editor.notSet");
  return (
    <div className="stack">
      {weaker === 0 ? null : (
        <Alert tone="warning" title={t("adminArea.policies.editor.weakens")}>
          <p>{tp("adminArea.policies.editor.weakenSummary", weaker)}</p>
        </Alert>
      )}
      <TableWrap label={t("adminArea.policies.editor.changesCaption")}>
        <table className="table">
          <caption>{t("adminArea.policies.editor.changesCaption")}</caption>
          <thead>
            <tr>
              <th scope="col">{t("adminArea.policies.editor.field")}</th>
              <th scope="col">{t("adminArea.policies.editor.activeValue")}</th>
              <th scope="col">{t("adminArea.policies.editor.proposedValue")}</th>
              <th scope="col">{t("adminArea.policies.editor.effect")}</th>
            </tr>
          </thead>
          <tbody>
            {diff.changes.map((c) => (
              <tr key={c.field}>
                <th scope="row"><code>{c.field}</code></th>
                <td>{displayValue(c.old, notSet)}</td>
                <td>{displayValue(c.new, notSet)}</td>
                <td>
                  {c.weakens ? (
                    <Badge tone="warning" icon="shield-alert">{t("adminArea.policies.editor.weakens")}</Badge>
                  ) : (
                    <Badge tone="neutral">{t("adminArea.policies.editor.neutral")}</Badge>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </TableWrap>
      <CodeBlock code={diff.unified_diff} title={t("adminArea.policies.editor.unifiedDiff")} maxHeight="20rem" />
    </div>
  );
}

interface EditorProps {
  readonly fields: readonly PresetFieldMeta[];
  readonly initial: PresetDoc;
  readonly onClose: () => void;
}

/** The editor for one document. Exported for tests. */
export function PresetEditor({ fields, initial, onClose }: EditorProps): ReactNode {
  const tr = useI18n();
  const { t, tp } = tr;
  const api = useApi();
  const toast = useToast();
  const statusId = useId();
  const [doc, setDoc] = useState<PresetDoc>(initial);
  const [yaml, setYaml] = useState(() => presetYaml(initial));
  const [tab, setTab] = useState("form");
  const [validation, setValidation] = useState<{ readonly yaml: string; readonly result: PresetValidation } | null>(null);
  const [checkFailed, setCheckFailed] = useState<unknown>(null);
  const [preview, setPreview] = useState<{ readonly yaml: string; readonly diff: PolicyDiff } | null>(null);
  const previewDiff = useWrite("previewPresetDiff", { onSuccess: (diff, [text]) => { setPreview({ yaml: text, diff }); } });
  const propose = useWrite("proposePolicy", {
    onSuccess: () => {
      toast.show(t("adminArea.policies.editor.proposed"), "success");
      onClose();
    },
  });

  useEffect(() => {
    let current = true;
    const timer = window.setTimeout(() => {
      api.validatePreset(yaml).then(
        (result) => {
          if (!current) return;
          setCheckFailed(null);
          setValidation({ yaml, result });
          // The form follows edits made in the YAML tab (the server parsed them).
          if (result.document !== undefined && result.document !== null) setDoc(result.document);
        },
        (error: unknown) => {
          if (current) setCheckFailed(error);
        },
      );
    }, VALIDATE_DELAY_MS);
    return () => {
      current = false;
      window.clearTimeout(timer);
    };
  }, [api, yaml]);

  const checked = validation !== null && validation.yaml === yaml ? validation.result : null;
  const problems = useMemo(() => problemsByField(checked), [checked]);
  const unreadable = checked !== null && checked.document === null;
  const canPropose = checked?.valid === true;
  const allProblems = checked?.errors ?? [];

  const editForm = (next: PresetDoc): void => {
    setDoc(next);
    setYaml(presetYaml(next));
  };

  const form = (
    <div className="stack">
      {unreadable ? <Alert tone="warning"><p>{t("adminArea.policies.editor.yamlUnreadable")}</p></Alert> : null}
      {fields.map((meta) => (
        <PresetField
          key={meta.name}
          meta={meta}
          value={doc[meta.name]}
          problems={problems.get(meta.name) ?? []}
          onChange={(next) => { editForm(withField(doc, meta.name, next)); }}
          onNested={(key, next) => { editForm(withNested(doc, meta.name, key, next)); }}
        />
      ))}
    </div>
  );
  const yamlTab = (
    <TextArea
      label={t("adminArea.policies.editor.yamlLabel")}
      hint={t("adminArea.policies.editor.yamlHint")}
      value={yaml}
      rows={24}
      mono
      onChange={setYaml}
    />
  );

  return (
    <section className="card stack" aria-labelledby={`${statusId}-title`}>
      <h3 id={`${statusId}-title`}>{t("adminArea.policies.editor.title")}</h3>
      <Alert tone="info"><p>{t("adminArea.policies.editor.fourEyes")}</p></Alert>
      <div id={statusId} role="status" aria-live="polite">
        {checkFailed !== null ? (
          <ErrorState error={checkFailed} />
        ) : checked === null ? (
          <p className="meta">{t("adminArea.policies.editor.checking")}</p>
        ) : checked.valid ? (
          <p><Badge tone="success" icon="shield-check">{t("adminArea.policies.editor.valid")}</Badge></p>
        ) : (
          <Alert tone="danger" title={t("adminArea.policies.editor.invalidTitle")}>
            <p>{tp("adminArea.policies.editor.invalidCount", allProblems.length)}</p>
            <ul>
              {allProblems.map((p, index) => (
                <li key={`${p.field}-${String(index)}`}>
                  {t("adminArea.policies.editor.problem", {
                    field: p.field === "" || p.field === "<root>" ? t("adminArea.policies.editor.wholeDocument") : p.field,
                    message: problemText(tr, p),
                  })}
                </li>
              ))}
            </ul>
          </Alert>
        )}
      </div>
      <Tabs
        label={t("adminArea.policies.editor.title")}
        variant="segmented"
        items={[
          { id: "form", label: t("adminArea.policies.editor.tabs.form"), icon: "pencil", content: form },
          { id: "yaml", label: t("adminArea.policies.editor.tabs.yaml"), icon: "file-code", content: yamlTab },
        ]}
        selected={tab}
        onSelect={setTab}
      />
      <div className="btn-row">
        <Button icon="git-compare" busy={previewDiff.isPending} disabled={!canPropose} onClick={() => { previewDiff.mutate([yaml]); }}>
          {t("adminArea.policies.editor.preview")}
        </Button>
        <Button
          variant="primary"
          busy={propose.isPending}
          disabled={!canPropose}
          aria-describedby={canPropose ? undefined : `${statusId}-why`}
          onClick={() => { propose.mutate([{ content: yaml }]); }}
        >
          {t("adminArea.policies.editor.propose")}
        </Button>
        <Button variant="ghost" onClick={onClose}>{t("adminArea.policies.editor.close")}</Button>
      </div>
      {canPropose ? null : <p id={`${statusId}-why`} className="meta">{t("adminArea.policies.editor.proposeDisabled")}</p>}
      {propose.isError ? <Alert tone="danger"><p>{describeError(tr, propose.error).text}</p></Alert> : null}
      {previewDiff.isError ? <Alert tone="danger"><p>{describeError(tr, previewDiff.error).text}</p></Alert> : null}
      {preview === null ? null : (
        <section className="stack" aria-labelledby={`${statusId}-preview`}>
          <h4 id={`${statusId}-preview`}>{t("adminArea.policies.editor.previewTitle")}</h4>
          {preview.yaml === yaml ? null : <p className="meta">{t("adminArea.policies.editor.previewStale")}</p>}
          <PresetDiffView diff={preview.diff} />
        </section>
      )}
    </section>
  );
}

/** "New preset from …": pick the starting point, then edit. */
export function PresetEditorLauncher(): ReactNode {
  const tr = useI18n();
  const { t } = tr;
  const api = useApi();
  const presets = useQuery({ queryKey: ["presets"], queryFn: () => api.presets() });
  const [base, setBase] = useState("");
  const [open, setOpen] = useState<{ readonly key: number; readonly doc: PresetDoc } | null>(null);
  if (presets.isPending) return <Loading />;
  if (presets.isError) return <ErrorState error={presets.error} onRetry={() => void presets.refetch()} />;
  const fields = presetFieldsOf(presets.data);
  const builtins = builtinDocumentsOf(presets.data);
  if (fields.length === 0) return null;
  const options = [
    { value: "@active", label: t("adminArea.policies.editor.baseActive", { name: presets.data.active_name }) },
    ...Object.keys(builtins).map((name) => ({ value: name, label: t("adminArea.policies.editor.baseBuiltin", { name: tr.label("adminArea.profile.presets", name) }) })),
  ];
  const start = (): void => {
    const doc = base === "" || base === "@active" ? presets.data.active : builtins[base];
    if (doc !== undefined) setOpen({ key: Date.now(), doc });
  };
  return (
    <div className="stack">
      <section className="card stack" aria-labelledby="preset-editor-open">
        <h3 id="preset-editor-open">{t("adminArea.policies.editor.open")}</h3>
        <p>{t("adminArea.policies.editor.openIntro")}</p>
        <SelectField label={t("adminArea.policies.editor.base")} value={base === "" ? "@active" : base} options={options} onChange={setBase} />
        <div className="btn-row">
          <Button icon="pencil" onClick={start}>{t("adminArea.policies.editor.start")}</Button>
        </div>
      </section>
      {open === null ? null : <PresetEditor key={open.key} fields={fields} initial={open.doc} onClose={() => { setOpen(null); }} />}
    </div>
  );
}
