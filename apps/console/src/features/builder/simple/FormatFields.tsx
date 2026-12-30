/**
 * "Number formats": how the numbers of a field are written, on the Data tab
 * with places and unit, and as a short choice next to the field in the settings
 * of a building block (ADR-0098). A proposal is shown as one, with an example,
 * and takes effect only when the author takes it over.
 */
import { type ReactNode, useEffect, useId, useRef, useState } from "react";

import { Button } from "../../../components/Button";
import { SelectField, TextField } from "../../../components/Form";
import { useI18n } from "../../../i18n";
import { useEditor } from "./context";
import { CURRENCIES, DEFAULT_CURRENCY, FORMAT_LIMIT, formatExample, type FormatField, formatFields, MAX_UNIT, proposeFormat, takesDecimals, takesUnit, withKind } from "./formats";
import { type FieldFormat, type FieldFormatKind, FORMAT_KINDS, setFormat } from "./model";

/** Sets the format of a field as one step of the history. */
function useSetFormat(): (name: string, format: FieldFormat | undefined, separate?: boolean) => void {
  const { t } = useI18n();
  const { change } = useEditor();
  return (name, format, separate = false) => {
    change(t("simple.history.formatChanged", { field: name }), (s) => setFormat(s, name, format), { separate });
  };
}

/** The kind of format of one field, with an example, and the proposal when nothing is set. */
function KindChoice({ field, label }: { readonly field: FormatField; readonly label: string }): ReactNode {
  const { t, locale } = useI18n();
  const { screens } = useEditor();
  const set = useSetFormat();
  const current = screens.formats?.[field.name];
  const proposal = current === undefined ? proposeFormat(field) : undefined;
  const example = current === undefined ? undefined : t("simple.formats.example", { example: formatExample(current, locale) });
  const percent = (current ?? proposal)?.kind === "percent" ? t("simple.formats.percentHint") : undefined;
  const id = useId();
  const choice = `${id}-format`;
  // The button goes with the proposal: the keyboard goes on at the format, whose hint then holds the example.
  const taken = useRef(false);
  useEffect(() => {
    if (!taken.current || current === undefined) return;
    taken.current = false;
    document.getElementById(choice)?.focus();
  }, [current, choice]);
  return (
    <>
      <SelectField
        id={choice}
        label={label}
        value={current?.kind ?? ""}
        emptyLabel={t("simple.formats.none")}
        options={FORMAT_KINDS.map((kind) => ({ value: kind, label: t(`simple.formats.kinds.${kind}`) }))}
        {...(example === undefined ? {} : { hint: percent === undefined ? example : `${example} ${percent}` })}
        onChange={(v) => {
          set(field.name, v === "" ? undefined : withKind(current, v as FieldFormatKind));
        }}
      />
      {proposal === undefined ? null : (
        <div className="simple-proposal">
          <p id={id} className="meta">
            {t("simple.formats.proposal", { format: t(`simple.formats.kinds.${proposal.kind}`), example: formatExample(proposal, locale) })}
            {percent === undefined ? null : ` ${percent}`}
          </p>
          <Button
            size="sm"
            aria-describedby={id}
            aria-label={t("simple.formats.takeOverFor", { field: field.label })}
            onClick={() => {
              taken.current = true;
              set(field.name, proposal, true);
            }}
          >
            {t("simple.formats.takeOver")}
          </Button>
        </div>
      )}
    </>
  );
}

/** Short choice next to a field in the settings of a building block; nothing for fields without numbers. */
export function FieldFormatChoice({ name }: { readonly name: string | undefined }): ReactNode {
  const { t } = useI18n();
  const { screens, viewFields } = useEditor();
  const field = formatFields(screens, viewFields).find((f) => f.name === name);
  // A state or a name in a chart is text: a format would only be in the way there.
  return field === undefined || (field.quiet && field.type === "text") ? null : <KindChoice field={field} label={t("simple.formats.of", { field: field.label })} />;
}

/** The same choice for the fields a table shows; fields that nothing suggests a format for stay on the Data tab. */
export function TableFormats({ names }: { readonly names: readonly string[] }): ReactNode {
  const { t } = useI18n();
  const { screens, viewFields } = useEditor();
  const fields = formatFields(screens, viewFields).filter((f) => !f.quiet && names.includes(f.name));
  if (fields.length === 0) return null;
  return (
    <fieldset className="simple-fieldset">
      <legend>{t("simple.formats.title")}</legend>
      <p className="meta">{t("simple.formats.everywhere")}</p>
      {fields.map((field) => (
        <KindChoice key={field.name} field={field} label={field.label} />
      ))}
    </fieldset>
  );
}

function FormatEditor({ field }: { readonly field: FormatField }): ReactNode {
  const { t, locale } = useI18n();
  const { screens } = useEditor();
  const set = useSetFormat();
  const format = screens.formats?.[field.name];
  const currency = format?.unit ?? DEFAULT_CURRENCY;
  return (
    <li className="simple-view" aria-label={t("simple.formats.of", { field: field.label })}>
      <p className="simple-view__name">{field.label}</p>
      <KindChoice field={field} label={t("simple.formats.kind")} />
      {format === undefined || !takesDecimals(format.kind) ? null : (
        <SelectField
          label={t("simple.formats.decimals")}
          value={format.decimals === undefined ? "" : String(format.decimals)}
          emptyLabel={t("simple.formats.decimalsAuto")}
          options={[0, 1, 2, 3, 4, 5, 6].map((n) => ({ value: String(n), label: String(n) }))}
          onChange={(v) => {
            set(field.name, { ...format, decimals: v === "" ? undefined : Number(v) });
          }}
        />
      )}
      {format?.kind === "currency" ? (
        <SelectField
          label={t("simple.formats.currency")}
          value={currency}
          options={[...new Set([...CURRENCIES, currency])].map((c) => ({ value: c, label: `${c} – ${new Intl.DisplayNames([locale], { type: "currency" }).of(c) ?? c}` }))}
          onChange={(unit) => {
            set(field.name, { ...format, unit });
          }}
        />
      ) : null}
      {format !== undefined && takesUnit(format.kind) ? (
        <TextField
          label={t("simple.formats.unit")}
          hint={t("simple.formats.unitHint")}
          value={format.unit ?? ""}
          maxLength={MAX_UNIT}
          onChange={(v) => {
            set(field.name, { ...format, unit: v === "" ? undefined : v });
          }}
        />
      ) : null}
    </li>
  );
}

/** Data tab: every field with numbers, and a way to reach the others. */
export function FormatSection(): ReactNode {
  const { t } = useI18n();
  const { screens, viewFields } = useEditor();
  const [name, setName] = useState("");
  const [opened, setOpened] = useState<readonly string[]>([]);
  const all = formatFields(screens, viewFields);
  const shown = all.filter((f) => !f.quiet || opened.includes(f.name));
  const others = all.filter((f) => !shown.includes(f));
  const typed = opened.filter((n) => !all.some((f) => f.name === n));
  // Nobody describes the fields of a source: the name is typed as elsewhere.
  const unknown = Object.values(screens.sources ?? {}).some((s) => s.kind !== "table" && viewFields(s.kind === "view" ? s.view : "", s).length === 0);
  const full = Object.keys(screens.formats ?? {}).length >= FORMAT_LIMIT;
  if (all.length === 0 && !unknown) return null;
  return (
    <section className="stack-sm" aria-labelledby="simple-formats-title">
      <h3 id="simple-formats-title" className="simple-pane__title">
        {t("simple.formats.title")}
      </h3>
      <p className="meta">{t("simple.formats.intro")}</p>
      <ul className="simple-views">
        {[...shown, ...typed.map((n): FormatField => ({ name: n, label: n, quiet: false }))].map((field) => (
          <FormatEditor key={field.name} field={field} />
        ))}
      </ul>
      {full || (others.length === 0 && !unknown) ? null : (
        <form
          className="simple-inline-form"
          onSubmit={(e) => {
            e.preventDefault();
            const next = name.trim();
            if (next === "") return;
            setOpened((current) => [...new Set([...current, next])]);
            setName("");
          }}
        >
          {unknown ? (
            <TextField label={t("simple.formats.other")} hint={t("simple.inspector.fieldNameHint")} value={name} maxLength={128} onChange={setName} />
          ) : (
            <SelectField label={t("simple.formats.other")} value={name} emptyLabel={t("simple.formats.chooseField")} options={others.map((f) => ({ value: f.name, label: f.label }))} onChange={setName} />
          )}
          <Button type="submit" size="sm" icon="plus" disabled={name.trim() === ""}>
            {t("simple.formats.add")}
          </Button>
        </form>
      )}
    </section>
  );
}
