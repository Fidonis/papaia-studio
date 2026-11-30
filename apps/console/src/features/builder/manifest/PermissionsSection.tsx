/**
 * "Data access": the permissions that reach data or send it somewhere
 * (data views, connector tools, exports, egress). Language models, own
 * tables and photos have their own sections.
 *
 * Every reference is chosen from the list the server computed for the
 * signed-in author (`GET /builder/manifest-options`): only entries the
 * author holds the groups for, each with the author-ceiling decision and
 * the review tier it implies. A value in the file that the list does not
 * know stays visible as "(not in the list)" so nothing is dropped silently.
 */
import { type ReactNode, useState } from "react";

import type { ManifestOptions } from "../../../api/types";
import { Button } from "../../../components/Button";
import { Badge } from "../../../components/Feedback";
import { ChoiceGroup, FormSection, type Option, SelectField, TextField } from "../../../components/Form";
import { useI18n } from "../../../i18n";
import { At, DecisionNote, type Decision, GovNote } from "./controls";
import { type Data, get, isRecord, items, permissions, strings, text, useForm } from "./model";
import { schemaEnum } from "./schema";
import { withCurrent } from "./sections";
import type { Path, Value } from "./yamlDoc";

type Kind = "view" | "tool" | "export" | "egress";
const KINDS: readonly Kind[] = ["view", "tool", "export", "egress"];
const PERMISSIONS: Path = ["spec", "permissions"];
const ACCESS = schemaEnum("Access");

type ConnectorOption = ManifestOptions["connectors"][number];
type ToolOption = ConnectorOption["tools"][number];

function worst(decisions: readonly (Decision | undefined)[]): Decision | undefined {
  const tiers = ["G", "T", "H", "K"];
  let result: Decision | undefined;
  for (const d of decisions) {
    if (d === undefined) continue;
    if (result === undefined) {
      result = d;
      continue;
    }
    result = {
      allowed: result.allowed && d.allowed,
      reason_code: result.allowed ? d.reason_code : result.reason_code,
      required_level: d.required_level > result.required_level ? d.required_level : result.required_level,
      tier: tiers.indexOf(d.tier) > tiers.indexOf(result.tier) ? d.tier : result.tier,
    };
  }
  return result;
}

/** A scalar for a constraint or parameter value, typed as chosen. */
export function typedValue(raw: string, type: "text" | "number" | "bool"): string | number | boolean {
  if (type === "number" && /^-?\d+$/u.test(raw.trim())) return Number(raw.trim());
  if (type === "bool") return raw.trim() === "true";
  return raw;
}

function typeOfValue(value: unknown): "text" | "number" | "bool" {
  const sample = Array.isArray(value) ? (value as unknown[])[0] : value;
  if (typeof sample === "number") return "number";
  if (typeof sample === "boolean") return "bool";
  return "text";
}

/** A text input that commits on blur or Enter (for comma-separated lists, which cannot round-trip per keystroke). */
function CommitField({ label, hint, value, onCommit, error, disabled }: {
  readonly label: string;
  readonly hint?: string;
  readonly value: string;
  readonly onCommit: (value: string) => void;
  readonly error?: string | undefined;
  readonly disabled: boolean;
}): ReactNode {
  const [draft, setDraft] = useState<string | undefined>();
  const commit = (): void => {
    if (draft !== undefined && draft !== value) onCommit(draft);
    setDraft(undefined);
  };
  return (
    // A form of its own so that Enter commits (implicit submission of a single field).
    <form
      onSubmit={(e) => {
        e.preventDefault();
        commit();
      }}
    >
      <TextField label={label} {...(hint === undefined ? {} : { hint })} value={draft ?? value} error={error} readOnly={disabled} onBlur={commit} onChange={setDraft} />
    </form>
  );
}

function ViewCard({ index, value }: { readonly index: number; readonly value: Data }): ReactNode {
  const { edit, issue, options, readOnly } = useForm();
  const tr = useI18n();
  const { t } = tr;
  const base: Path = [...PERMISSIONS, index];
  const name = text(value, ["view"]);
  const views = options?.views ?? [];
  const view = views.find((v) => v.name === name);
  const params = isRecord(value["params"]) ? value["params"] : {};
  const paramNames = [...new Set([...(view?.params.map((p) => p.name) ?? []), ...Object.keys(params)])];
  const claims = options?.author.attribute_names ?? [];
  return (
    <>
      <At path={[...base, "view"]}>
        {options === undefined ? (
          <TextField label={t("manifestForm.data.view")} required value={name} readOnly={readOnly} error={issue([...base, "view"])} onChange={(v) => { edit((e) => { e.set([...base, "view"], v); }); }} />
        ) : (
          <SelectField
            label={t("manifestForm.data.view")}
            required
            value={name}
            {...(name === "" ? { emptyLabel: t("manifestForm.data.viewChoose") } : {})}
            options={withCurrent(
              views.map((v) => ({ value: v.name, label: `${v.name} – ${tr.label("dataClass", v.data_class)}`, disabled: !v.decision.allowed && v.name !== name })),
              name,
              (v) => t("manifestForm.unknownOption", { value: v }),
            )}
            error={issue([...base, "view"])}
            disabled={readOnly}
            onChange={(v) => { edit((e) => { e.set([...base, "view"], v); }); }}
          />
        )}
      </At>
      {view === undefined ? null : (
        <>
          <p className="meta">{t("manifestForm.data.viewFacts", { class: tr.label("dataClass", view.data_class), purpose: view.purpose })}</p>
          <DecisionNote decision={view.decision} />
          {view.aggregating ? <GovNote>{t("manifestForm.data.aggregating")}</GovNote> : null}
          {view.identity_mode === "service" ? <GovNote>{t("manifestForm.data.platformRights")}</GovNote> : null}
          {view.works_council ? <GovNote tone="warning">{t("manifestForm.data.worksCouncil")}</GovNote> : null}
        </>
      )}
      {paramNames.length > 0 ? (
        <fieldset className="manifest-subgroup">
          <legend>{t("manifestForm.data.params")}</legend>
          <p className="meta">{t("manifestForm.data.paramsHint")}</p>
          {paramNames.map((param) => {
            const path: Path = [...base, "params", param];
            const binding = isRecord(params[param]) ? params[param] : undefined;
            const mode = binding === undefined ? "free" : get(binding, ["from_claim"]) !== undefined ? "claim" : "value";
            const spec = view?.params.find((p) => p.name === param);
            const numeric = spec?.type === "integer" || spec?.type === "number";
            return (
              <At key={param} path={path} className="manifest-row">
                <SelectField
                  label={t("manifestForm.data.paramMode", { name: param })}
                  value={mode}
                  disabled={readOnly}
                  error={issue(path)}
                  options={[
                    { value: "free", label: t("manifestForm.data.paramFree") },
                    { value: "claim", label: t("manifestForm.data.paramClaim") },
                    { value: "value", label: t("manifestForm.data.paramValue") },
                  ]}
                  onChange={(v) => {
                    edit((e) => {
                      if (v === "free") e.delete(path);
                      else if (v === "claim") e.set(path, { from_claim: claims[0] ?? "" });
                      else e.set(path, { value: spec?.enum[0] ?? "" });
                    });
                  }}
                />
                {mode === "claim" ? (
                  <TextField
                    label={t("manifestForm.data.paramClaimName")}
                    hint={t("manifestForm.data.paramClaimHint", { names: claims.join(", ") || "–" })}
                    value={text(binding, ["from_claim"])}
                    readOnly={readOnly}
                    error={issue([...path, "from_claim"])}
                    onChange={(v) => { edit((e) => { e.set([...path, "from_claim"], v); }); }}
                  />
                ) : null}
                {mode === "value" && spec !== undefined && spec.enum.length > 0 ? (
                  <SelectField
                    label={t("manifestForm.data.paramFixed")}
                    value={text(binding, ["value"])}
                    options={withCurrent(spec.enum.map((v) => ({ value: String(v), label: String(v) })), text(binding, ["value"]), (v) => t("manifestForm.unknownOption", { value: v }))}
                    disabled={readOnly}
                    error={issue([...path, "value"])}
                    onChange={(v) => { edit((e) => { e.set([...path, "value"], numeric ? typedValue(v, "number") : v); }); }}
                  />
                ) : null}
                {mode === "value" && (spec === undefined || spec.enum.length === 0) ? (
                  <TextField
                    label={t("manifestForm.data.paramFixed")}
                    value={text(binding, ["value"])}
                    readOnly={readOnly}
                    error={issue([...path, "value"])}
                    onChange={(v) => { edit((e) => { e.set([...path, "value"], numeric ? typedValue(v, "number") : v); }); }}
                  />
                ) : null}
              </At>
            );
          })}
        </fieldset>
      ) : null}
    </>
  );
}

function ConstraintRow({ base, argument, constraint, argumentsKnown }: {
  readonly base: Path;
  readonly argument: string;
  readonly constraint: Data;
  readonly argumentsKnown: readonly string[];
}): ReactNode {
  const { edit, issue, readOnly } = useForm();
  const { t } = useI18n();
  const path: Path = [...base, "constraints", argument];
  const rule = constraint["in"] !== undefined && constraint["in"] !== null ? "in" : constraint["eq"] !== undefined && constraint["eq"] !== null ? "eq" : "none";
  const current = rule === "in" ? constraint["in"] : constraint["eq"];
  const type = typeOfValue(current);
  const valuesText = rule === "in" ? items(constraint, ["in"]).map(String).join(", ") : rule === "eq" ? String(current) : "";
  const writeRule = (next: string, raw: string, kind: "text" | "number" | "bool"): void => {
    edit((e) => {
      if (next === "none") {
        e.delete([...path, "in"], path.length);
        e.delete([...path, "eq"], path.length);
      } else if (next === "eq") {
        e.delete([...path, "in"], path.length);
        e.set([...path, "eq"], typedValue(raw.split(",")[0]?.trim() ?? "", kind));
      } else {
        e.delete([...path, "eq"], path.length);
        const list = raw.split(",").map((s) => s.trim()).filter((s) => s !== "").map((s) => typedValue(s, kind));
        e.set([...path, "in"], list.length === 0 ? [typedValue("", kind)] : list);
      }
    });
  };
  const argumentOptions = withCurrent(argumentsKnown.map((a) => ({ value: a, label: a })), argument, (v) => t("manifestForm.unknownOption", { value: v }));
  return (
    <At path={path} className="manifest-card manifest-card--nested">
      <div className="manifest-row">
        <SelectField
          label={t("manifestForm.data.argument")}
          value={argument}
          options={argumentOptions}
          disabled={readOnly}
          error={issue(path)}
          onChange={(next) => {
            if (next === argument) return;
            edit((e) => {
              e.delete(path, path.length);
              e.set([...base, "constraints", next], constraint as Value);
            });
          }}
        />
        <SelectField
          label={t("manifestForm.data.valueRule")}
          value={rule}
          disabled={readOnly}
          options={[
            { value: "none", label: t("manifestForm.data.ruleNone") },
            { value: "eq", label: t("manifestForm.data.ruleEq") },
            { value: "in", label: t("manifestForm.data.ruleIn") },
          ]}
          onChange={(next) => { writeRule(next, valuesText, type); }}
        />
        {rule === "none" ? null : (
          <SelectField
            label={t("manifestForm.data.valueType")}
            value={type}
            disabled={readOnly}
            options={[
              { value: "text", label: t("manifestForm.data.typeText") },
              { value: "number", label: t("manifestForm.data.typeNumber") },
              { value: "bool", label: t("manifestForm.data.typeBool") },
            ]}
            onChange={(next) => { writeRule(rule, valuesText, next as "text" | "number" | "bool"); }}
          />
        )}
      </div>
      {rule === "none" ? null : (
        <CommitField
          label={t("manifestForm.data.values")}
          {...(rule === "in" ? { hint: t("manifestForm.data.valuesHint") } : {})}
          value={valuesText}
          disabled={readOnly}
          error={issue([...path, rule])}
          onCommit={(raw) => { writeRule(rule, raw, type); }}
        />
      )}
      <div className="manifest-row">
        <TextField label={t("manifestForm.data.prefix")} value={text(constraint, ["prefix"])} readOnly={readOnly} error={issue([...path, "prefix"])} onChange={(v) => { edit((e) => { e.set([...path, "prefix"], v === "" ? undefined : v); }); }} />
        <TextField
          label={t("manifestForm.data.maxRows")}
          type="number"
          min={1}
          max={100000}
          value={text(constraint, ["max_rows"])}
          readOnly={readOnly}
          error={issue([...path, "max_rows"])}
          onChange={(v) => { edit((e) => { e.set([...path, "max_rows"], v.trim() === "" ? undefined : /^\d+$/u.test(v.trim()) ? Number(v.trim()) : v); }); }}
        />
      </div>
      <Button size="sm" variant="ghost" icon="trash-2" disabled={readOnly} onClick={() => { edit((e) => { e.delete(path, base.length); }); }}>
        {t("manifestForm.remove")}
      </Button>
    </At>
  );
}

function ToolCard({ index, value }: { readonly index: number; readonly value: Data }): ReactNode {
  const { edit, issue, options, readOnly } = useForm();
  const tr = useI18n();
  const { t } = tr;
  const [newArgument, setNewArgument] = useState("");
  const base: Path = [...PERMISSIONS, index];
  const connectorName = text(value, ["connector"]);
  const connectors = options?.connectors ?? [];
  const connector: ConnectorOption | undefined = connectors.find((c) => c.name === connectorName);
  const chosen = strings(value, ["tools"]);
  const access = text(value, ["access"]) || "read";
  const tools: readonly ToolOption[] = connector?.tools ?? [];
  const selectedTools = tools.filter((tool) => chosen.includes(tool.name));
  const maxAllowed = selectedTools.reduce((min, tool) => Math.min(min, ACCESS.indexOf(tool.max_access)), ACCESS.length - 1);
  const decision = worst(selectedTools.map((tool) => tool.access.find((a) => a.access === access)));
  const constraints = isRecord(value["constraints"]) ? value["constraints"] : {};
  const argumentsKnown = [...new Set(selectedTools.flatMap((tool) => tool.arguments))].sort();
  const unusedArguments = argumentsKnown.filter((a) => !(a in constraints));
  const toolChoices: Option[] = tools.map((tool) => ({
    value: tool.name,
    label: tool.name,
    description: [t("manifestForm.data.toolFacts", { class: tr.label("dataClass", tool.data_class), access: tr.label("access", tool.max_access) }), tool.description].filter((s) => s !== "").join(" – "),
    disabled: !chosen.includes(tool.name) && !(tool.access[0]?.allowed ?? false),
  }));
  for (const name of chosen) if (!toolChoices.some((c) => c.value === name)) toolChoices.push({ value: name, label: t("manifestForm.unknownOption", { value: name }) });
  return (
    <>
      <At path={[...base, "connector"]}>
        {options === undefined ? (
          <TextField label={t("manifestForm.data.connector")} required value={connectorName} readOnly={readOnly} error={issue([...base, "connector"])} onChange={(v) => { edit((e) => { e.set([...base, "connector"], v); }); }} />
        ) : (
          <SelectField
            label={t("manifestForm.data.connector")}
            required
            value={connectorName}
            {...(connectorName === "" ? { emptyLabel: t("manifestForm.data.connectorChoose") } : {})}
            options={withCurrent(connectors.map((c) => ({ value: c.name, label: c.name })), connectorName, (v) => t("manifestForm.unknownOption", { value: v }))}
            disabled={readOnly}
            error={issue([...base, "connector"])}
            onChange={(v) => {
              edit((e) => {
                e.set([...base, "connector"], v);
                // Tools and restrictions belong to the previous system.
                e.set([...base, "tools"], []);
                e.delete([...base, "constraints"], base.length);
              });
            }}
          />
        )}
      </At>
      {connector?.auth_mode === "legacy_passthrough" ? <GovNote tone="warning">{t("manifestForm.data.legacy")}</GovNote> : null}
      <At path={[...base, "tools"]}>
        {options === undefined ? (
          <p className="meta">{chosen.join(", ")}</p>
        ) : (
          <ChoiceGroup label={t("manifestForm.data.tools")} hint={t("manifestForm.data.toolsHint")} multiple options={toolChoices} selected={chosen} disabled={readOnly} error={issue([...base, "tools"])} onChange={(v) => { edit((e) => { e.set([...base, "tools"], v); }); }} />
        )}
      </At>
      <At path={[...base, "access"]}>
        <SelectField
          label={t("manifestForm.data.access")}
          hint={tr.label("manifestForm.data.accessHint", access)}
          value={access}
          options={ACCESS.map((a, i) => ({ value: a, label: tr.label("access", a), disabled: a !== access && selectedTools.length > 0 && i > maxAllowed }))}
          disabled={readOnly}
          error={issue([...base, "access"]) ?? (selectedTools.length > 0 && ACCESS.indexOf(access) > maxAllowed ? t("manifestForm.data.accessTooHigh", { access: tr.label("access", ACCESS[maxAllowed] ?? "read") }) : undefined)}
          onChange={(v) => { edit((e) => { e.set([...base, "access"], v); }); }}
        />
        <DecisionNote decision={decision} />
      </At>
      <fieldset className="manifest-subgroup">
        <legend>{t("manifestForm.data.constraints")}</legend>
        <p className="meta">{t("manifestForm.data.constraintsHint")}</p>
        {Object.entries(constraints).map(([argument, constraint]) =>
          isRecord(constraint) ? <ConstraintRow key={argument} base={base} argument={argument} constraint={constraint} argumentsKnown={argumentsKnown} /> : null,
        )}
        <div className="manifest-row manifest-row--end">
          {unusedArguments.length > 0 ? (
            <SelectField label={t("manifestForm.data.argument")} value={newArgument} emptyLabel={t("manifestForm.data.argumentChoose")} options={unusedArguments.map((a) => ({ value: a, label: a }))} disabled={readOnly} onChange={setNewArgument} />
          ) : (
            <TextField label={t("manifestForm.data.argument")} value={newArgument} readOnly={readOnly} onChange={setNewArgument} />
          )}
          <Button
            size="sm"
            icon="plus"
            disabled={readOnly || newArgument.trim() === "" || newArgument in constraints}
            onClick={() => {
              const key = newArgument.trim();
              edit((e) => { e.set([...base, "constraints", key], {}); });
              setNewArgument("");
            }}
          >
            {t("manifestForm.data.constraintAdd")}
          </Button>
        </div>
      </fieldset>
    </>
  );
}

function ExportCard({ index, value }: { readonly index: number; readonly value: Data }): ReactNode {
  const { edit, issue, options, readOnly } = useForm();
  const tr = useI18n();
  const { t } = tr;
  const base: Path = [...PERMISSIONS, index];
  const formats = strings(value, ["formats"]);
  const known = options?.export_formats ?? [];
  const rules = options?.preset.export_rules ?? {};
  const decision = worst(known.filter((f) => formats.includes(f.format)));
  return (
    <>
      <At path={[...base, "formats"]}>
        <ChoiceGroup
          label={t("manifestForm.data.formats")}
          multiple
          variant="inline"
          options={schemaEnum("ExportFormat").map((f) => ({ value: f, label: f.toUpperCase() }))}
          selected={formats}
          disabled={readOnly}
          error={issue([...base, "formats"])}
          onChange={(v) => { edit((e) => { e.set([...base, "formats"], v); }); }}
        />
      </At>
      <DecisionNote decision={decision} />
      {Object.keys(rules).length > 0 ? (
        <GovNote>
          {t("manifestForm.data.exportRules", {
            rules: Object.entries(rules).map(([cls, rule]) => `${tr.label("dataClass", cls)}: ${tr.label("manifestForm.data.exportRule", rule)}`).join("; "),
          })}
        </GovNote>
      ) : null}
    </>
  );
}

function EgressCard({ index, value }: { readonly index: number; readonly value: Data }): ReactNode {
  const { edit, issue, options, readOnly } = useForm();
  const tr = useI18n();
  const { t } = tr;
  const base: Path = [...PERMISSIONS, index];
  const channel = text(value, ["channel"]);
  const chosen = strings(value, ["targets"]);
  const known = (options?.egress_targets ?? []).filter((target) => target.channel === channel);
  const choices: Option[] = known.map((target) => ({
    value: target.target,
    label: target.target,
    description: t("manifestForm.data.targetFacts", { class: tr.label("dataClass", target.max_class) }),
    disabled: !chosen.includes(target.target) && !target.allowed,
  }));
  for (const name of chosen) if (!choices.some((c) => c.value === name)) choices.push({ value: name, label: t("manifestForm.unknownOption", { value: name }) });
  return (
    <>
      <At path={[...base, "channel"]}>
        <SelectField
          label={t("manifestForm.data.channel")}
          required
          value={channel}
          options={schemaEnum("EgressChannel").map((c) => ({ value: c, label: tr.label("manifestForm.data.channelOption", c) }))}
          disabled={readOnly}
          error={issue([...base, "channel"])}
          onChange={(v) => { edit((e) => { e.set([...base, "channel"], v); e.set([...base, "targets"], []); }); }}
        />
      </At>
      <At path={[...base, "targets"]}>
        {choices.length === 0 ? (
          <p className="meta">{t("manifestForm.data.targetsNone")}</p>
        ) : (
          <ChoiceGroup label={t("manifestForm.data.targets")} multiple options={choices} selected={chosen} disabled={readOnly} error={issue([...base, "targets"])} onChange={(v) => { edit((e) => { e.set([...base, "targets"], v); }); }} />
        )}
      </At>
      <DecisionNote decision={worst(known.filter((target) => chosen.includes(target.target)))} />
    </>
  );
}

/** Skeleton of a new permission; required lists start empty and are flagged until filled. */
export function newPermission(kind: Kind, target: string): Readonly<Record<string, Value>> {
  switch (kind) {
    case "view":
      return { kind, view: target };
    case "tool":
      return { kind, connector: target, tools: [], access: "read" };
    case "export":
      return { kind, formats: [] };
    case "egress":
      return { kind, channel: target, targets: [] };
  }
}

function AddAccess(): ReactNode {
  const { edit, options, readOnly } = useForm();
  const tr = useI18n();
  const { t } = tr;
  const [kind, setKind] = useState<Kind | "">("");
  const [target, setTarget] = useState("");
  const targets: Option[] =
    kind === "view"
      ? (options?.views ?? []).map((v) => ({ value: v.name, label: `${v.name} – ${tr.label("dataClass", v.data_class)}`, disabled: !v.decision.allowed }))
      : kind === "tool"
        ? (options?.connectors ?? []).map((c) => ({ value: c.name, label: c.name }))
        : kind === "egress"
          ? schemaEnum("EgressChannel").map((c) => ({ value: c, label: tr.label("manifestForm.data.channelOption", c) }))
          : [];
  const needsTarget = kind === "view" || kind === "tool" || kind === "egress";
  return (
    <fieldset className="manifest-add">
      <legend>{t("manifestForm.data.add")}</legend>
      <div className="manifest-row manifest-row--end">
        <SelectField
          label={t("manifestForm.data.addKind")}
          value={kind}
          emptyLabel={t("manifestForm.none")}
          options={KINDS.map((k) => ({ value: k, label: tr.label("manifestForm.data.kind", k) }))}
          hint={kind === "" ? undefined : tr.label("manifestForm.data.kindHint", kind)}
          disabled={readOnly}
          onChange={(v) => {
            setKind(v as Kind | "");
            setTarget("");
          }}
        />
        {needsTarget && options !== undefined ? (
          targets.length === 0 ? (
            <p className="meta">{kind === "view" ? t("manifestForm.data.viewNone") : t("manifestForm.data.connectorNone")}</p>
          ) : (
            <SelectField
              label={kind === "view" ? t("manifestForm.data.view") : kind === "tool" ? t("manifestForm.data.connector") : t("manifestForm.data.channel")}
              value={target}
              emptyLabel={t("manifestForm.none")}
              options={targets}
              disabled={readOnly}
              onChange={setTarget}
            />
          )
        ) : null}
        {needsTarget && options === undefined ? <TextField label={kind === "view" ? t("manifestForm.data.view") : t("manifestForm.data.connector")} value={target} onChange={setTarget} /> : null}
        <Button
          icon="plus"
          disabled={readOnly || kind === "" || (needsTarget && target === "")}
          onClick={() => {
            if (kind === "") return;
            edit((e) => { e.append(PERMISSIONS, newPermission(kind, target)); });
            setKind("");
            setTarget("");
          }}
        >
          {t("manifestForm.add")}
        </Button>
      </div>
    </fieldset>
  );
}

export function PermissionsSection(): ReactNode {
  const { data, edit, readOnly } = useForm();
  const tr = useI18n();
  const { t } = tr;
  const list = permissions(data, KINDS);
  return (
    <FormSection title={t("manifestForm.section.data")} description={t("manifestForm.section.dataIntro")}>
      {list.length === 0 ? <p className="meta">{t("manifestForm.data.empty")}</p> : null}
      {list.map(({ index, value }) => {
        const kind = String(value["kind"]) as Kind;
        return (
          <At key={index} path={[...PERMISSIONS, index]} className="manifest-card">
            <div className="manifest-card__head">
              <Badge tone="primary">{tr.label("manifestForm.data.kind", kind)}</Badge>
              <Button size="sm" variant="ghost" icon="trash-2" disabled={readOnly} aria-label={`${t("manifestForm.remove")}: ${tr.label("manifestForm.data.kind", kind)}`} onClick={() => { edit((e) => { e.removeAt(PERMISSIONS, index); }); }}>
                {t("manifestForm.remove")}
              </Button>
            </div>
            {kind === "view" ? <ViewCard index={index} value={value} /> : null}
            {kind === "tool" ? <ToolCard index={index} value={value} /> : null}
            {kind === "export" ? <ExportCard index={index} value={value} /> : null}
            {kind === "egress" ? <EgressCard index={index} value={value} /> : null}
          </At>
        );
      })}
      <AddAccess />
    </FormSection>
  );
}

