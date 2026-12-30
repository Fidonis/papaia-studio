/**
 * Sections of the manifest form: general metadata, visibility, language models, photos,
 * offline capture, retention and technical settings. Data access and
 * storage live in their own modules.
 *
 * Every enum of the schema is a select (values from the schema itself);
 * free text only where the schema is free text. Notes under the fields
 * restate what the core rules do with a choice (review tier, qualification,
 * works council); the server's check remains the authority.
 */
import type { ReactNode } from "react";

import { DATA_CLASSES } from "../../../api/types";
import { Checkbox, ChoiceGroup, FormSection, type Option, RadioGroup, SelectField, TextArea, TextField } from "../../../components/Form";
import { Button } from "../../../components/Button";
import { useI18n } from "../../../i18n";
import { purposeLabel } from "../../../lib/purpose";
import { At, DecisionNote, GovNote, TagListField } from "./controls";
import { get, items, permissions, storeTables, strings, tableNames, text, useForm, isRecord } from "./model";
import { propertyPattern, propertySchema, schemaEnum } from "./schema";
import type { Path } from "./yamlDoc";

const META = (key: string): Path => ["metadata", key];

/** Parses a number field: whole numbers become numbers, anything else stays text (and is reported). */
export function numberValue(raw: string): number | string | undefined {
  const value = raw.trim();
  if (value === "") return undefined;
  return /^(0|[1-9]\d*)$/u.test(value) ? Number(value) : value;
}

function itemPattern(def: string, property: string): RegExp | undefined {
  const node = propertySchema(def, property)["items"] as { pattern?: string } | undefined;
  return node?.pattern === undefined ? undefined : new RegExp(node.pattern, "u");
}

export function maxLength(def: string, property: string): number {
  const node = propertySchema(def, property);
  const direct = node["maxLength"];
  if (typeof direct === "number") return direct;
  for (const option of (node["anyOf"] as readonly Record<string, unknown>[] | undefined) ?? []) {
    if (typeof option["maxLength"] === "number") return option["maxLength"];
  }
  return 2000;
}

/** Options of a select, keeping a current value the list does not know (shown as such). */
export function withCurrent(options: readonly Option[], current: string, unknownLabel: (value: string) => string): Option[] {
  if (current === "" || options.some((o) => o.value === current)) return [...options];
  return [...options, { value: current, label: unknownLabel(current) }];
}

/** Rank of a data class on the sensitivity scale (unknown = highest). */
export function classRank(value: unknown): number {
  const index = DATA_CLASSES.indexOf(value as (typeof DATA_CLASSES)[number]);
  return index < 0 ? DATA_CLASSES.length - 1 : index;
}

/** Effective class of a store table: table class, column classes, personal columns at least "personal". */
export function tableClass(table: unknown): number {
  if (!isRecord(table)) return 0;
  let rank = classRank(table["class"] ?? "internal");
  for (const column of items(table, ["columns"])) {
    if (!isRecord(column)) continue;
    let own = column["class"] === undefined || column["class"] === null ? 0 : classRank(column["class"]);
    if (column["personal"] === true) own = Math.max(own, classRank("personal"));
    rank = Math.max(rank, own);
  }
  return rank;
}

export function GeneralSection(): ReactNode {
  const { data, edit, issue, options, readOnly, plain = false } = useForm();
  const tr = useI18n();
  const { t } = tr;
  const setText = (key: string, value: string, optional: boolean): void => {
    edit((e) => {
      e.set(META(key), optional && value.trim() === "" ? undefined : value);
    });
  };
  const team = text(data, META("team"));
  const category = text(data, META("purpose_category"));
  const criticality = text(data, META("criticality")) || "low";
  const preset = options?.preset;
  const categories = preset?.purpose_categories;
  const unknown = (value: string): string => t("manifestForm.unknownOption", { value });
  // Display names only; the technical name only where two teams share one.
  const teams = options?.teams ?? [];
  const shared = (name: string): boolean => teams.filter((tm) => tm.display_name === name).length > 1;
  const teamOptions = withCurrent(
    teams.map((tm) => ({ value: tm.name, label: shared(tm.display_name) ? `${tm.display_name} (${tm.name})` : tm.display_name })),
    team,
    unknown,
  );
  const known = new Set([...(categories?.allowed ?? []), ...(categories?.case_by_case ?? []), ...(categories?.forbidden ?? [])]);
  return (
    <FormSection title={t("manifestForm.section.general")} description={t("manifestForm.section.generalIntro")}>
      <At path={META("name")}>
        <TextField label={t("manifestForm.general.name")} hint={t("manifestForm.general.nameHint")} required readOnly={readOnly} value={text(data, META("name"))} maxLength={maxLength("Metadata", "name")} error={issue(META("name"))} onChange={(v) => { setText("name", v, false); }} />
      </At>
      {plain ? null : (
        <At path={META("slug")}>
          <TextField label={t("manifestForm.general.slug")} hint={t("manifestForm.general.slugHint")} required readOnly={readOnly} value={text(data, META("slug"))} maxLength={40} error={issue(META("slug"))} onChange={(v) => { setText("slug", v, false); }} />
        </At>
      )}
      <At path={META("description")}>
        <TextArea label={t("manifestForm.general.description")} value={text(data, META("description"))} rows={3} maxLength={maxLength("Metadata", "description")} showCount error={issue(META("description"))} onChange={(v) => { setText("description", v, true); }} disabled={readOnly} />
      </At>
      <At path={META("purpose")}>
        <TextArea label={t("manifestForm.general.purpose")} hint={t("manifestForm.general.purposeHint")} value={text(data, META("purpose"))} rows={2} maxLength={maxLength("Metadata", "purpose")} showCount error={issue(META("purpose"))} onChange={(v) => { setText("purpose", v, true); }} disabled={readOnly} />
      </At>
      {plain ? null : (
        <At path={META("purpose_category")}>
          <SelectField
            label={t("manifestForm.general.purposeCategory")}
            hint={preset?.works_council_enabled === false ? t("manifestForm.general.purposeCategoryHintNoWc") : t("manifestForm.general.purposeCategoryHint")}
            value={category}
            emptyLabel={t("manifestForm.general.categoryOther")}
            options={category !== "" && !known.has(category) ? [{ value: category, label: unknown(category) }] : []}
            groups={[
              { label: t("manifestForm.general.categoryAllowed"), options: (categories?.allowed ?? []).map((c) => ({ value: c, label: purposeLabel(tr.label, c) })) },
              { label: t("manifestForm.general.categoryCaseByCase"), options: (categories?.case_by_case ?? []).map((c) => ({ value: c, label: purposeLabel(tr.label, c) })) },
              { label: t("manifestForm.general.categoryForbidden"), options: (categories?.forbidden ?? []).map((c) => ({ value: c, label: purposeLabel(tr.label, c) })) },
            ].filter((g) => g.options.length > 0)}
            error={issue(META("purpose_category"))}
            disabled={readOnly}
            onChange={(v) => { setText("purpose_category", v, true); }}
          />
        </At>
      )}
      <At path={META("team")}>
        {options === undefined ? (
          <TextField label={t("manifestForm.general.team")} hint={t("manifestForm.general.teamHint")} required value={team} readOnly={readOnly} error={issue(META("team"))} onChange={(v) => { setText("team", v, false); }} />
        ) : (
          <SelectField label={t("manifestForm.general.team")} hint={t("manifestForm.general.teamHint")} required value={team} options={teamOptions} {...(team === "" ? { emptyLabel: t("manifestForm.none") } : {})} disabled={readOnly} error={issue(META("team"))} onChange={(v) => { setText("team", v, false); }} />
        )}
      </At>
      <At path={META("criticality")}>
        <SelectField
          label={t("manifestForm.general.criticality")}
          hint={tr.label("manifestForm.general.criticalityHint", criticality)}
          value={criticality}
          options={schemaEnum("Criticality").map((c) => ({ value: c, label: tr.label("criticality", c) }))}
          error={issue(META("criticality"))}
          disabled={readOnly}
          onChange={(v) => { edit((e) => { e.set(META("criticality"), v); }); }}
        />
      </At>
      {plain ? null : (
        <At path={META("labels")}>
          <TagListField
            label={t("manifestForm.general.labels")}
            hint={t("manifestForm.general.labelsHint")}
            values={strings(data, META("labels"))}
            pattern={itemPattern("Metadata", "labels")}
            patternHint={t("manifestForm.patternHint.label")}
            error={issue(META("labels"))}
            disabled={readOnly}
            onChange={(values) => { edit((e) => { e.set(META("labels"), values.length === 0 ? undefined : values); }); }}
          />
        </At>
      )}
      {plain ? null : (
        <At path={META("report_relevant")}>
          <Checkbox label={t("manifestForm.general.reportRelevant")} description={t("manifestForm.general.reportRelevantHint")} checked={get(data, META("report_relevant")) === true} disabled={readOnly} {...errorProp(issue(META("report_relevant")))} onChange={(v) => { edit((e) => { e.set(META("report_relevant"), v); }); }} />
        </At>
      )}
      {plain ? null : (
        <At path={META("audit_relevant")}>
          <Checkbox label={t("manifestForm.general.auditRelevant")} description={t("manifestForm.general.auditRelevantHint")} checked={get(data, META("audit_relevant")) === true} disabled={readOnly} {...errorProp(issue(META("audit_relevant")))} onChange={(v) => { edit((e) => { e.set(META("audit_relevant"), v ? true : undefined); }); }} />
        </At>
      )}
    </FormSection>
  );
}

/** `{ error }` only when there is one (exactOptionalPropertyTypes). */
export function errorProp(error: string | undefined): { error: string } | Record<string, never> {
  return error === undefined ? {} : { error };
}

const VIS = (key: string): Path => ["spec", "visibility", key];

export function VisibilitySection(): ReactNode {
  const { data, edit, issue, options, readOnly, plain = false } = useForm();
  const tr = useI18n();
  const { t } = tr;
  const reach = text(data, VIS("reach")) || "private";
  const preset = options?.preset;
  const max = preset?.testgroup_max ?? 5;
  const users = strings(data, VIS("users"));
  const groupPattern = itemPattern("Visibility", "groups");
  return (
    <FormSection title={t("manifestForm.section.visibility")} description={t("manifestForm.section.visibilityIntro")}>
      <At path={VIS("reach")}>
        <RadioGroup
          label={t("manifestForm.visibility.reach")}
          variant="cards"
          value={reach}
          disabled={readOnly}
          error={issue(VIS("reach"))}
          options={schemaEnum("Reach").map((r) => ({ value: r, label: tr.label("reach", r), description: tr.label(plain ? "manifestForm.visibility.plainOption" : "manifestForm.visibility.option", r, { max }) }))}
          onChange={(v) => { edit((e) => { e.set(VIS("reach"), v); }); }}
        />
      </At>
      {reach !== "private" ? <GovNote>{t("manifestForm.visibility.owners")}</GovNote> : null}
      {preset !== undefined && reach !== "private" ? <GovNote>{t(plain ? "manifestForm.visibility.thresholdPlain" : "manifestForm.visibility.threshold", { count: preset.reach_review_threshold })}</GovNote> : null}
      <At path={VIS("groups")}>
        <TagListField
          label={t("manifestForm.visibility.groups")}
          hint={t("manifestForm.visibility.groupsHint")}
          values={strings(data, VIS("groups"))}
          pattern={groupPattern}
          suggestions={(options?.teams ?? []).map((tm) => tm.name)}
          max={64}
          error={issue(VIS("groups"))}
          disabled={readOnly}
          onChange={(values) => { edit((e) => { e.set(VIS("groups"), values.length === 0 ? undefined : values); }); }}
        />
      </At>
      {reach === "testgroup" || users.length > 0 ? (
        <At path={VIS("users")}>
          <TagListField
            label={t("manifestForm.visibility.users")}
            hint={t("manifestForm.visibility.usersHint", { max })}
            values={users}
            max={64}
            error={issue(VIS("users"))}
            disabled={readOnly}
            onChange={(values) => { edit((e) => { e.set(VIS("users"), values.length === 0 ? undefined : values); }); }}
          />
        </At>
      ) : null}
    </FormSection>
  );
}

export function LlmSection(): ReactNode {
  const { data, edit, issue, options, readOnly, files } = useForm();
  const tr = useI18n();
  const { t } = tr;
  const llm = permissions(data, ["llm"]);
  const hasEgress = permissions(data, ["egress"]).length > 0;
  const models = options?.llm_models ?? [];
  const prompts = strings(data, ["spec", "llm", "system_prompts"]);
  const promptFiles = [...new Set([...files.filter((f) => /\.(md|txt)$/iu.test(f)), ...prompts])];
  const firstAllowed = models.find((m) => m.decision.allowed) ?? models[0];
  const enabled = llm.length > 0;
  return (
    <FormSection title={t("manifestForm.section.llm")} description={t("manifestForm.section.llmIntro")}>
      <Checkbox
        label={t("manifestForm.llm.enabled")}
        description={models.length === 0 && options !== undefined ? t("manifestForm.llm.modelsNone") : t("manifestForm.llm.enabledHint")}
        checked={enabled}
        disabled={readOnly || (!enabled && firstAllowed === undefined)}
        onChange={(on) => {
          edit((e) => {
            if (on && firstAllowed !== undefined) e.append(["spec", "permissions"], { kind: "llm", models: [firstAllowed.alias] });
            if (!on) for (const p of [...llm].reverse()) e.removeAt(["spec", "permissions"], p.index);
          });
        }}
      />
      {llm.map(({ index, value }) => {
        const base: Path = ["spec", "permissions", index];
        const chosen = strings(value, ["models"]);
        const withData = value["with_data"] === true;
        const choices = models.map((m) => ({
          value: m.alias,
          label: m.alias,
          description: t("manifestForm.llm.modelFacts", { location: tr.label("llmLocation", m.location), class: tr.label("dataClass", m.max_class) }),
          disabled: !chosen.includes(m.alias) && !m.decision.allowed,
        }));
        for (const alias of chosen) if (!choices.some((c) => c.value === alias)) choices.push({ value: alias, label: t("manifestForm.unknownOption", { value: alias }), description: "", disabled: false });
        const decision = models.find((m) => chosen.includes(m.alias));
        return (
          <div key={index} className="manifest-card">
            <At path={[...base, "models"]}>
              <ChoiceGroup label={t("manifestForm.llm.models")} multiple options={choices} selected={chosen} error={issue([...base, "models"])} disabled={readOnly} onChange={(v) => { edit((e) => { e.set([...base, "models"], v); }); }} />
            </At>
            <At path={[...base, "with_data"]}>
              <Checkbox label={t("manifestForm.llm.withData")} description={t("manifestForm.llm.withDataHint")} checked={withData} disabled={readOnly} {...errorProp(issue([...base, "with_data"]))} onChange={(v) => { edit((e) => { e.set([...base, "with_data"], v ? true : undefined); }); }} />
              {withData ? <DecisionNote decision={decision?.with_data} /> : null}
            </At>
            <At path={[...base, "tool_use"]}>
              <Checkbox label={t("manifestForm.llm.toolUse")} description={t("manifestForm.llm.toolUseHint")} checked={value["tool_use"] === true} disabled={readOnly} {...errorProp(issue([...base, "tool_use"]))} onChange={(v) => { edit((e) => { e.set([...base, "tool_use"], v ? true : undefined); }); }} />
            </At>
            <At path={[...base, "company_memory"]}>
              <Checkbox label={t("manifestForm.llm.companyMemory")} description={t(hasEgress ? "manifestForm.llm.companyMemoryEgress" : "manifestForm.llm.companyMemoryHint")} checked={value["company_memory"] === true} disabled={readOnly || (hasEgress && value["company_memory"] !== true)} {...errorProp(issue([...base, "company_memory"]))} onChange={(v) => { edit((e) => { e.set([...base, "company_memory"], v ? true : undefined); }); }} />
            </At>
            {llm.length > 1 ? (
              <Button size="sm" variant="ghost" icon="trash-2" disabled={readOnly} onClick={() => { edit((e) => { e.removeAt(["spec", "permissions"], index); }); }}>
                {t("manifestForm.remove")}
              </Button>
            ) : null}
          </div>
        );
      })}
      {enabled || prompts.length > 0 ? (
        <At path={["spec", "llm", "system_prompts"]}>
          {promptFiles.length === 0 ? (
            <p className="meta">{t("manifestForm.llm.promptsNone")}</p>
          ) : (
            <ChoiceGroup
              label={t("manifestForm.llm.prompts")}
              hint={t("manifestForm.llm.promptsHint")}
              multiple
              options={promptFiles.map((f) => ({ value: f, label: f }))}
              selected={prompts}
              disabled={readOnly}
              error={issue(["spec", "llm", "system_prompts"])}
              onChange={(v) => { edit((e) => { e.set(["spec", "llm", "system_prompts"], v.length === 0 ? undefined : v); }); }}
            />
          )}
        </At>
      ) : null}
    </FormSection>
  );
}

/** Photos, files and speech are separate choices with a class each; a manifest may still list several in one entry. */
export function MediaSection(): ReactNode {
  const { data, edit, issue, readOnly } = useForm();
  const tr = useI18n();
  const { t } = tr;
  const media = permissions(data, ["media"]);
  return (
    <FormSection title={t("manifestForm.section.media")} description={t("manifestForm.section.mediaIntro")}>
      {(["photo", "file", "speech"] as const).map((capture) => {
        const entries = media.filter((p) => strings(p.value, ["capture"]).includes(capture));
        return (
          <div key={capture} className="stack-sm">
            <Checkbox
              label={t(`manifestForm.media.${capture}`)}
              description={t(`manifestForm.media.${capture}Hint`)}
              checked={entries.length > 0}
              disabled={readOnly}
              {...errorProp(entries.map(({ index }) => issue(["spec", "permissions", index, "capture"])).find((x) => x !== undefined))}
              onChange={(on) => {
                edit((e) => {
                  if (on) e.append(["spec", "permissions"], { kind: "media", capture: [capture] });
                  else {
                    for (const { index, value } of [...entries].reverse()) {
                      const rest = strings(value, ["capture"]).filter((c) => c !== capture);
                      if (rest.length === 0) e.removeAt(["spec", "permissions"], index);
                      else e.set(["spec", "permissions", index, "capture"], rest);
                    }
                  }
                });
              }}
            />
            {entries.map(({ index, value }) => {
              const path: Path = ["spec", "permissions", index, "class"];
              return (
                <div key={index} className="manifest-card">
                  <At path={path}>
                    <SelectField
                      label={t(capture === "photo" ? "manifestForm.media.class" : capture === "file" ? "manifestForm.media.fileClass" : "manifestForm.media.speechClass")}
                      hint={t(capture === "photo" ? "manifestForm.media.classHint" : capture === "file" ? "manifestForm.media.fileClassHint" : "manifestForm.media.speechClassHint")}
                      required
                      value={text(value, ["class"])}
                      emptyLabel={t("manifestForm.none")}
                      options={schemaEnum("DataClass").map((c) => ({ value: c, label: tr.label("dataClass", c) }))}
                      error={issue(path)}
                      disabled={readOnly}
                      onChange={(v) => { edit((e) => { e.set(path, v === "" ? undefined : v); }); }}
                    />
                  </At>
                </div>
              );
            })}
          </div>
        );
      })}
    </FormSection>
  );
}

export function OfflineSection(): ReactNode {
  const { data, edit, issue, options, readOnly } = useForm();
  const tr = useI18n();
  const { t } = tr;
  const tables = items(data, ["spec", "store", "tables"]).filter(isRecord);
  const offline = strings(data, ["spec", "offline", "tables"]);
  const permitted = storeTables(data);
  const cap = options?.preset.offline_max_class;
  return (
    <FormSection title={t("manifestForm.section.offline")} description={t("manifestForm.section.offlineIntro")}>
      {tables.length === 0 ? <p className="meta">{t("manifestForm.offline.empty")}</p> : null}
      {tables.map((table, i) => {
        const name = typeof table["name"] === "string" ? table["name"] : "";
        if (name === "") return null;
        const checked = offline.includes(name);
        const tooHigh = cap !== undefined && tableClass(table) > classRank(cap);
        const position = offline.indexOf(name);
        return (
          <At key={`${name}-${String(i)}`} path={["spec", "offline", "tables", position < 0 ? offline.length : position]}>
            <Checkbox
              label={t("manifestForm.offline.table", { name })}
              description={!permitted.has(name) ? t("manifestForm.offline.needsAccess") : tooHigh ? t("manifestForm.offline.tooHigh", { class: tr.label("dataClass", cap) }) : t("manifestForm.offline.kiosk")}
              checked={checked}
              disabled={readOnly || (!checked && (!permitted.has(name) || tooHigh))}
              {...errorProp(position < 0 ? undefined : issue(["spec", "offline", "tables", position]))}
              onChange={(on) => {
                edit((e) => {
                  const next = on ? [...offline, name] : offline.filter((n) => n !== name);
                  e.set(["spec", "offline", "tables"], next.length === 0 ? undefined : next);
                });
              }}
            />
          </At>
        );
      })}
      {offline.filter((n) => !tableNames(data).includes(n)).map((n) => (
        <p key={n} className="field__error">{t("manifestForm.issue.undeclaredTable", { value: n })}</p>
      ))}
    </FormSection>
  );
}

export function RetentionSection({ appClassRank }: { readonly appClassRank: number }): ReactNode {
  const { data, edit, issue, readOnly } = useForm();
  const { t } = useI18n();
  const path = META("retention_days");
  const value = text(data, path);
  const needed = items(data, ["spec", "store", "tables"]).length > 0 && appClassRank > classRank("internal");
  return (
    <FormSection title={t("manifestForm.section.retention")} description={t("manifestForm.section.retentionIntro")}>
      <At path={path}>
        <TextField
          label={t("manifestForm.retention.days")}
          hint={t("manifestForm.retention.daysHint")}
          type="number"
          inputMode="numeric"
          min={1}
          max={36500}
          required={needed}
          value={value}
          readOnly={readOnly}
          error={issue(path) ?? (needed && value === "" ? t("manifestForm.retention.required") : undefined)}
          onChange={(v) => { edit((e) => { e.set(path, numberValue(v)); }); }}
        />
      </At>
    </FormSection>
  );
}

export function AdvancedSection(): ReactNode {
  const { data, edit, issue, readOnly, files } = useForm();
  const { t } = useI18n();
  const entry = text(data, ["spec", "entry"]) || "index.html";
  const expectations = strings(data, ["spec", "tests", "expectations"]);
  const htmlFiles = withCurrent(files.filter((f) => /\.html?$/iu.test(f)).map((f) => ({ value: f, label: f })), entry, (v) => t("manifestForm.unknownOption", { value: v }));
  const testFiles = [...new Set([...files.filter((f) => /\.(csv|json|ya?ml)$/iu.test(f) && f !== "papaia-studio.yaml"), ...expectations])];
  const sdkPattern = propertyPattern("Spec", "sdk");
  return (
    <FormSection title={t("manifestForm.section.advanced")} description={t("manifestForm.section.advancedIntro")}>
      <At path={["spec", "runtime"]}>
        <SelectField label={t("manifestForm.advanced.runtime")} value={text(data, ["spec", "runtime"]) || "static"} options={[{ value: "static", label: t("manifestForm.advanced.runtimeStatic") }]} disabled={readOnly} error={issue(["spec", "runtime"])} onChange={(v) => { edit((e) => { e.set(["spec", "runtime"], v); }); }} />
      </At>
      <At path={["spec", "entry"]}>
        {htmlFiles.length > 0 ? (
          <SelectField label={t("manifestForm.advanced.entry")} value={entry} options={htmlFiles} disabled={readOnly} error={issue(["spec", "entry"])} onChange={(v) => { edit((e) => { e.set(["spec", "entry"], v); }); }} />
        ) : (
          <TextField label={t("manifestForm.advanced.entry")} hint={t("manifestForm.patternHint.path")} value={entry} readOnly={readOnly} error={issue(["spec", "entry"])} onChange={(v) => { edit((e) => { e.set(["spec", "entry"], v); }); }} />
        )}
      </At>
      <At path={["spec", "sdk"]}>
        <TextField
          label={t("manifestForm.advanced.sdk")}
          hint={t("manifestForm.patternHint.sdk")}
          value={text(data, ["spec", "sdk"])}
          readOnly={readOnly}
          error={issue(["spec", "sdk"]) ?? (sdkPattern !== undefined && text(data, ["spec", "sdk"]) !== "" && !sdkPattern.test(text(data, ["spec", "sdk"])) ? t("manifestForm.issue.pattern") : undefined)}
          onChange={(v) => { edit((e) => { e.set(["spec", "sdk"], v.trim() === "" ? undefined : v); }); }}
        />
      </At>
      {testFiles.length > 0 ? (
        <At path={["spec", "tests", "expectations"]}>
          <ChoiceGroup
            label={t("manifestForm.advanced.expectations")}
            hint={t("manifestForm.advanced.expectationsHint")}
            multiple
            options={testFiles.map((f) => ({ value: f, label: f }))}
            selected={expectations}
            disabled={readOnly}
            error={issue(["spec", "tests", "expectations"])}
            onChange={(v) => { edit((e) => { e.set(["spec", "tests", "expectations"], v.length === 0 ? undefined : v); }); }}
          />
        </At>
      ) : null}
    </FormSection>
  );
}
