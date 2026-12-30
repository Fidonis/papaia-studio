/**
 * "Für Assistenten bereitstellen" (ADR-0072): which questions assistants of the
 * suite may ask the app for a person.
 *
 * Each data view the app reads and each own table can be offered as one
 * read-only question (`spec.assistant.queries`). The owner opts in per
 * question; nothing is offered by default. Simple mode shows only the switch
 * and plain text; the full form also edits the title, example phrases and the
 * row limit. The server derives the data class, refuses anything above the
 * rule set's ceiling and sends the app to review (at least tier T).
 */
import type { ReactNode } from "react";

import { DATA_CLASSES } from "../../../api/types";
import { Checkbox, FormSection, TextField } from "../../../components/Form";
import { useI18n } from "../../../i18n";
import { At, GovNote, TagListField } from "./controls";
import { type Data, isRecord, items, permissions, storeTables, useForm } from "./model";
import { classRank, errorProp, tableClass } from "./sections";
import type { Value } from "./yamlDoc";

const MAX_COLUMNS = 20;
const NOT_ANSWERABLE = new Set(["json", "attachment", "photo", "file"]);

/** One source that can be offered: a view the app reads or one of its tables. */
interface Candidate {
  readonly kind: "view" | "table";
  readonly source: string;
  readonly columns: readonly string[];
  readonly rank: number;
  /** Why it cannot be offered (a message key), if so. */
  readonly blocked?: "assistant.needsParams" | "assistant.noColumns";
}

/** Query name derived from a source name (`^[a-z][a-z0-9_]{1,30}$`). */
export function queryName(source: string): string {
  let name = source.toLowerCase().replace(/[^a-z0-9]+/gu, "_").replace(/^_+|_+$/gu, "");
  if (!/^[a-z]/u.test(name)) name = `q_${name}`;
  name = name.slice(0, 31).replace(/_+$/u, "");
  return name.length < 2 ? "query" : name;
}

function queries(data: unknown): readonly Data[] {
  return items(data, ["spec", "assistant", "queries"]).filter(isRecord);
}

function titleOf(query: Data): string {
  const title = query["title"];
  if (!isRecord(title)) return "";
  const text = title["de"] ?? title["en"];
  return typeof text === "string" ? text : "";
}

function sourceOf(query: Data): { kind: "view" | "table"; name: string } | undefined {
  const source = query["source"];
  if (!isRecord(source)) return undefined;
  if (typeof source["view"] === "string") return { kind: "view", name: source["view"] };
  if (typeof source["table"] === "string") return { kind: "table", name: source["table"] };
  return undefined;
}

export function AssistantSection({ simple = false }: { readonly simple?: boolean }): ReactNode {
  const { data, edit, issue, options, readOnly } = useForm();
  const tr = useI18n();
  const { t } = tr;
  const cap = options?.preset.assistant_max_class;
  const offered = queries(data);
  const permitted = storeTables(data);

  const candidates: Candidate[] = [];
  for (const permission of permissions(data, ["view"])) {
    const view = typeof permission.value["view"] === "string" ? permission.value["view"] : "";
    const option = options?.views.find((v) => v.name === view);
    if (view === "" || option === undefined) continue;
    const bound = isRecord(permission.value["params"]) ? Object.keys(permission.value["params"]) : [];
    const open = option.params.filter((p) => p.required && !bound.includes(p.name));
    const rank = Math.max(classRank(option.data_class), ...option.columns.map((c) => (c.data_class ? classRank(c.data_class) : 0)));
    const columns = option.columns.map((c) => c.name).slice(0, MAX_COLUMNS);
    candidates.push({
      kind: "view",
      source: view,
      columns,
      rank,
      ...(open.length > 0 ? { blocked: "assistant.needsParams" as const } : columns.length === 0 ? { blocked: "assistant.noColumns" as const } : {}),
    });
  }
  for (const table of items(data, ["spec", "store", "tables"]).filter(isRecord)) {
    const name = typeof table["name"] === "string" ? table["name"] : "";
    if (name === "" || !permitted.has(name)) continue;
    const columns = items(table, ["columns"])
      .filter(isRecord)
      .filter((c) => typeof c["name"] === "string" && !NOT_ANSWERABLE.has(String(c["type"])))
      .map((c) => String(c["name"]))
      .slice(0, MAX_COLUMNS);
    candidates.push({ kind: "table", source: name, columns, rank: tableClass(table), ...(columns.length === 0 ? { blocked: "assistant.noColumns" as const } : {}) });
  }

  const write = (next: readonly Data[]): void => {
    edit((e) => {
      e.set(["spec", "assistant"], next.length === 0 ? undefined : ({ queries: next } as unknown as Value));
    });
  };

  return (
    <FormSection title={t("manifestForm.section.assistant")} description={t("manifestForm.section.assistantIntro")}>
      {candidates.length === 0 ? <p className="meta">{t("manifestForm.assistant.empty")}</p> : null}
      {candidates.map((candidate) => {
        const index = offered.findIndex((q) => {
          const source = sourceOf(q);
          return source?.kind === candidate.kind && source.name === candidate.source;
        });
        const query = index < 0 ? undefined : offered[index];
        const checked = query !== undefined;
        const tooHigh = cap !== undefined && candidate.rank > classRank(cap);
        const className = tr.label("dataClass", DATA_CLASSES[candidate.rank] ?? "professional_secret");
        const description =
          candidate.blocked === "assistant.needsParams"
            ? t("manifestForm.assistant.needsParams")
            : candidate.blocked === "assistant.noColumns"
              ? t("manifestForm.assistant.noColumns")
              : tooHigh
                ? t("manifestForm.assistant.tooHigh", { class: tr.label("dataClass", cap) })
              : t("manifestForm.assistant.plain", { class: className });
        const path = ["spec", "assistant", "queries", index < 0 ? offered.length : index];
        return (
          <At key={`${candidate.kind}-${candidate.source}`} path={path}>
            <Checkbox
              label={t(candidate.kind === "view" ? "manifestForm.assistant.view" : "manifestForm.assistant.table", { name: candidate.source })}
              description={description}
              checked={checked}
              disabled={readOnly || (!checked && (tooHigh || candidate.blocked !== undefined))}
              {...errorProp(issue(path))}
              onChange={(on) => {
                if (!on) {
                  write(offered.filter((_, i) => i !== index));
                  return;
                }
                const taken = new Set(offered.map((q) => String(q["name"])));
                let name = queryName(candidate.source);
                for (let n = 2; taken.has(name); n += 1) name = `${queryName(candidate.source).slice(0, 28)}_${String(n)}`;
                write([
                  ...offered,
                  {
                    name,
                    title: { de: candidate.source.slice(0, 80) },
                    source: candidate.kind === "view" ? { view: candidate.source } : { table: candidate.source },
                    columns: [...candidate.columns],
                    max_rows: 20,
                  },
                ]);
              }}
            />
            {query !== undefined && !simple ? (
              <div className="manifest-subgroup">
                <TextField
                  label={t("manifestForm.assistant.title")}
                  hint={t("manifestForm.assistant.titleHint")}
                  value={titleOf(query)}
                  maxLength={80}
                  readOnly={readOnly}
                  onChange={(value) => {
                    edit((e) => {
                      e.set([...path, "title"], { de: value.trim() === "" ? candidate.source.slice(0, 80) : value });
                    });
                  }}
                />
                <TagListField
                  label={t("manifestForm.assistant.examples")}
                  hint={t("manifestForm.assistant.examplesHint")}
                  values={items(query, ["examples", "de"]).filter((v): v is string => typeof v === "string")}
                  max={12}
                  disabled={readOnly}
                  onChange={(values) => {
                    edit((e) => {
                      e.set([...path, "examples"], values.length === 0 ? undefined : { de: values.map((v) => v.slice(0, 80)) });
                    });
                  }}
                />
                <TextField
                  label={t("manifestForm.assistant.maxRows")}
                  hint={t("manifestForm.assistant.maxRowsHint")}
                  type="number"
                  inputMode="numeric"
                  min={1}
                  max={50}
                  value={String(typeof query["max_rows"] === "number" ? query["max_rows"] : 20)}
                  readOnly={readOnly}
                  onChange={(value) => {
                    const rows = Number.parseInt(value, 10);
                    edit((e) => {
                      e.set([...path, "max_rows"], Number.isFinite(rows) ? Math.min(50, Math.max(1, rows)) : 20);
                    });
                  }}
                />
              </div>
            ) : null}
          </At>
        );
      })}
      {offered.length > 0 ? (
        <GovNote>
          {t("manifestForm.assistant.review")} {t("manifestForm.assistant.rooms")}
        </GovNote>
      ) : null}
    </FormSection>
  );
}
