/**
 * Registration of legacy tools (spreadsheets with macros, desktop databases,
 * low-code apps, external services) that are not hosted on the platform but
 * belong in the inventory (spec §8 `legacy-tools`).
 */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { type SubmitEvent, type ReactNode, useState } from "react";

import { useApi } from "../../api/context";
import { DATA_CLASSES, type DataClass, type LegacyToolKind } from "../../api/types";
import { Button } from "../../components/Button";
import { ErrorState } from "../../components/Feedback";
import { ChoiceGroup, ErrorSummary, SelectField, TextArea, TextField } from "../../components/Form";
import { useDataClassLabel } from "../../components/Governance";
import { useI18n } from "../../i18n";

export const LEGACY_KINDS: readonly LegacyToolKind[] = ["spreadsheet", "desktop_db", "low_code", "external_web", "chat_artifact", "other"];

/** The most sensitive of the selected classes: a tool is as sensitive as its most sensitive data. */
function highestClass(selected: readonly string[]): DataClass {
  const known = DATA_CLASSES.filter((c) => selected.includes(c));
  return known[known.length - 1] ?? "internal";
}

interface Values {
  name: string;
  kind: string;
  description: string;
  team: string;
  location: string;
  purpose: string;
  users: string;
  classes: string[];
}

const EMPTY: Values = { name: "", kind: "", description: "", team: "", location: "", purpose: "", users: "", classes: [] };

type Errors = Partial<Record<keyof Values, string>>;

export function LegacyToolForm({ onDone }: { readonly onDone: () => void }): ReactNode {
  const { t, label } = useI18n();
  const api = useApi();
  const client = useQueryClient();
  const classLabel = useDataClassLabel();
  // The person registering the tool is its accountable owner until a handover.
  const me = useQuery({ queryKey: ["me"], queryFn: () => api.me(), staleTime: 5 * 60_000 });
  const [values, setValues] = useState<Values>(EMPTY);
  const [errors, setErrors] = useState<Errors>({});
  // Counts failed submits; the error summary takes focus on each (ADR-0064).
  const [attempt, setAttempt] = useState(0);
  const set = <K extends keyof Values>(key: K) => (value: Values[K]): void => {
    setValues((v) => ({ ...v, [key]: value }));
  };

  const mutation = useMutation({
    mutationFn: () =>
      api.registerLegacyTool({
        name: values.name.trim(),
        kind: LEGACY_KINDS.find((k) => k === values.kind) ?? "other",
        team: values.team.trim(),
        location: values.location.trim(),
        accountable: me.data?.sub ?? "",
        purpose: [values.purpose.trim(), values.description.trim()].filter((p) => p !== "").join("\n\n"),
        data_class: highestClass(values.classes),
      }),
    onSuccess: async () => {
      setValues(EMPTY);
      onDone();
      await client.invalidateQueries({ queryKey: ["inventory"] });
    },
  });

  const submit = (event: SubmitEvent): void => {
    event.preventDefault();
    const next: Errors = {};
    const required = t("inventory.form.required");
    if (values.name.trim() === "") next.name = required;
    if (values.kind === "") next.kind = required;
    if (values.team.trim() === "") next.team = required;
    if (values.location.trim() === "") next.location = required;
    if (values.purpose.trim() === "") next.purpose = required;
    if (values.classes.length === 0) next.classes = t("inventory.form.classesRequired");
    if (values.users.trim() !== "" && !(Number.isInteger(Number(values.users)) && Number(values.users) >= 0)) {
      next.users = t("inventory.form.usersInvalid");
    }
    setErrors(next);
    if (Object.keys(next).length === 0) mutation.mutate();
    else setAttempt((n) => n + 1);
  };
  // In field order; the generic "required" message is prefixed with the field's label.
  const fieldLabels: readonly [keyof Errors, string][] = [
    ["name", t("inventory.form.name")],
    ["kind", t("inventory.form.kind")],
    ["team", t("inventory.form.team")],
    ["location", t("inventory.form.location")],
    ["purpose", t("inventory.form.purpose")],
    ["classes", t("inventory.form.classes")],
    ["users", t("inventory.form.users")],
  ];
  const summary = fieldLabels.flatMap(([key, name]) => {
    const message = errors[key];
    return message === undefined ? [] : [{ field: `legacy-tool-${key}`, message: `${name}: ${message}` }];
  });

  return (
    <form id="legacy-tool-form" onSubmit={submit} noValidate>
      <ErrorSummary errors={summary} attempt={attempt} />
      <TextField id="legacy-tool-name" label={t("inventory.form.name")} value={values.name} onChange={set("name")} required error={errors.name} />
      <SelectField
        id="legacy-tool-kind"
        label={t("inventory.form.kind")}
        emptyLabel={t("inventory.form.choose")}
        options={LEGACY_KINDS.map((k) => ({ value: k, label: label("inventory.legacyKind", k) }))}
        value={values.kind}
        onChange={set("kind")}
        required
        error={errors.kind}
      />
      <TextArea label={t("inventory.form.description")} value={values.description} onChange={set("description")} rows={3} />
      <TextField id="legacy-tool-team" label={t("inventory.form.team")} value={values.team} onChange={set("team")} required error={errors.team} />
      <TextField id="legacy-tool-location" label={t("inventory.form.location")} hint={t("inventory.form.locationHint")} value={values.location} onChange={set("location")} required error={errors.location} />
      <TextField id="legacy-tool-purpose" label={t("inventory.form.purpose")} value={values.purpose} onChange={set("purpose")} required error={errors.purpose} />
      <ChoiceGroup
        id="legacy-tool-classes"
        label={t("inventory.form.classes")}
        multiple
        options={DATA_CLASSES.map((c) => ({ value: c, label: classLabel(c) }))}
        selected={values.classes}
        onChange={set("classes")}
        error={errors.classes}
      />
      <TextField id="legacy-tool-users" type="number" min={0} label={t("inventory.form.users")} value={values.users} onChange={set("users")} error={errors.users} />
      {mutation.isError ? <ErrorState error={mutation.error} triggered /> : null}
      <Button type="submit" variant="primary" busy={mutation.isPending}>
        {t("inventory.form.submit")}
      </Button>
    </form>
  );
}
