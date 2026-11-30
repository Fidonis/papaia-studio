/**
 * Neutral starting points for the builder (M2): an app of one kind built
 * from what the author said (title, a line of text, the fields to record),
 * with generic names where nothing was said and no example content from any
 * trade. The ready-made example apps stay in `starters.ts` (templates).
 *
 * Every result is valid (`validateScreens`).
 */
import type { StarterKind } from "./starters.js";
import type { Block, Column, ColumnType, ScreensV1 } from "./types.js";

/** A field the author named, with the type the console inferred from the words. */
export interface NeutralField {
  readonly label: string;
  readonly type?: ColumnType;
}

export interface NeutralOptions {
  /** Title of the first screen (the app's name). */
  title?: string;
  /** A first line of text for the app (the author's description). */
  intro?: string;
  /** What is recorded (form, list, dashboard) or ticked off (checklist). */
  fields?: readonly NeutralField[];
  locale?: "de" | "en";
}

const TEXT = {
  de: {
    title: { dashboard: "Übersicht", form: "Erfassung", checklist: "Checkliste", list: "Liste" },
    intro: {
      dashboard: "Kennzahlen zu Ihren Einträgen.",
      form: "Erfassen Sie hier neue Einträge.",
      checklist: "Haken Sie jeden Punkt ab, sobald er erledigt ist.",
      list: "Einträge sammeln, suchen und bearbeiten.",
    },
    entries: "Einträge",
    newEntry: "Neuer Eintrag",
    allEntries: "Alle Einträge",
    count: "Anzahl",
    sum: "Summe: {field}",
    by: "Nach {field}",
    items: "Punkte",
    item: "Punkt {n}",
    fields: {
      title: "Titel",
      name: "Bezeichnung",
      date: "Datum",
      note: "Notiz",
      quantity: "Anzahl",
      category: "Kategorie",
      value: "Wert",
      categoryA: "Kategorie A",
      categoryB: "Kategorie B",
    },
    checklistColumns: { item: "Punkt", done: "Erledigt", period: "Zeitraum", note: "Notiz" },
  },
  en: {
    title: { dashboard: "Overview", form: "Records", checklist: "Checklist", list: "List" },
    intro: {
      dashboard: "Key figures of your entries.",
      form: "Record new entries here.",
      checklist: "Tick each point as soon as it is done.",
      list: "Collect, search and edit entries.",
    },
    entries: "Entries",
    newEntry: "New entry",
    allEntries: "All entries",
    count: "Count",
    sum: "Total: {field}",
    by: "By {field}",
    items: "Points",
    item: "Point {n}",
    fields: {
      title: "Title",
      name: "Name",
      date: "Date",
      note: "Note",
      quantity: "Quantity",
      category: "Category",
      value: "Value",
      categoryA: "Category A",
      categoryB: "Category B",
    },
    checklistColumns: { item: "Point", done: "Done", period: "Period", note: "Note" },
  },
} as const;

/** `Rückgabe am` -> `rueckgabe_am`: a schema-valid identifier, never `id`. */
function columnName(label: string, taken: Set<string>): string {
  const base =
    label
      .toLowerCase()
      .replace(/ä/gu, "ae")
      .replace(/ö/gu, "oe")
      .replace(/ü/gu, "ue")
      .replace(/ß/gu, "ss")
      .normalize("NFKD")
      .replace(/[̀-ͯ]/gu, "")
      .replace(/[^a-z0-9]+/gu, "_")
      .replace(/^[^a-z]+/u, "")
      .slice(0, 36)
      .replace(/_+$/u, "") || "field";
  let name = base === "id" ? "id_field" : base;
  for (let i = 2; taken.has(name); i += 1) name = `${base}_${String(i)}`;
  taken.add(name);
  return name;
}

function columnsOf(fields: readonly NeutralField[]): Column[] {
  const taken = new Set<string>();
  return fields.slice(0, 30).map((field, index) => {
    const label = field.label.trim().slice(0, 120);
    // Choices need options nobody named yet: they start as text.
    const type: ColumnType = field.type === undefined || field.type === "choice" ? "text" : field.type;
    return { name: columnName(label, taken), label, type, ...(index === 0 && type !== "boolean" && type !== "photo" ? { required: true } : {}) };
  });
}

function usable(fields: readonly NeutralField[] | undefined): NeutralField[] {
  return (fields ?? []).filter((f) => f.label.trim() !== "");
}

/** A complete, valid app of the given kind without example content. */
export function neutralScreens(kind: StarterKind, opts: NeutralOptions = {}): ScreensV1 {
  const x = TEXT[opts.locale ?? "de"];
  const fill = (text: string, values: Readonly<Record<string, string>>): string => text.replace(/\{(\w+)\}/gu, (all, key: string) => values[key] ?? all);
  const title = (opts.title ?? "").trim().slice(0, 120) || x.title[kind];
  const intro = (opts.intro ?? "").trim().slice(0, 2000) || x.intro[kind];
  const fields = usable(opts.fields);
  const introBlock: Block = { id: "intro", type: "text", text: intro };

  if (kind === "checklist") {
    const items = fields.length > 0 ? fields.slice(0, 60).map((f) => f.label.trim().slice(0, 200)) : [1, 2, 3].map((n) => fill(x.item, { n: String(n) }));
    const c = x.checklistColumns;
    return {
      version: 1,
      tables: [
        {
          name: "checks",
          label: title,
          class: "internal",
          columns: [
            { name: "item", label: c.item, type: "text", required: true },
            { name: "done", label: c.done, type: "boolean" },
            { name: "period", label: c.period, type: "text" },
            { name: "note", label: c.note, type: "longtext" },
          ],
        },
      ],
      screens: [{ id: "main", title, blocks: [introBlock, { id: "checklist", type: "checklist", table: "checks", title: x.items, items, period: "day", notes: true }] }],
    };
  }

  const f = x.fields;
  const defaults: Readonly<Record<Exclude<StarterKind, "checklist">, NeutralField[]>> = {
    form: [{ label: f.title, type: "text" }, { label: f.date, type: "date" }, { label: f.note, type: "longtext" }],
    list: [{ label: f.name, type: "text" }, { label: f.quantity, type: "integer" }, { label: f.note, type: "longtext" }],
    dashboard: [{ label: f.name, type: "text" }, { label: f.category, type: "choice" }, { label: f.value, type: "decimal" }, { label: f.date, type: "date" }],
  };
  const columns = columnsOf(fields.length > 0 ? fields : defaults[kind]);
  // The neutral dashboard groups by a category with two generic choices.
  const withChoices = fields.length === 0 && kind === "dashboard" ? columns.map((col) => (col.label === f.category ? { ...col, type: "choice" as const, options: [f.categoryA, f.categoryB] } : col)) : columns;
  const table = { name: "entries", label: x.entries, class: "internal" as const, columns: withChoices };
  const form: Block = { id: "entry-form", type: "form", table: "entries", title: x.newEntry, fields: withChoices.map((c) => ({ column: c.name })) };
  const list: Block = { id: "entries-table", type: "table", source: "entries", title: x.allEntries, search: true };
  const base = { version: 1 as const, sources: { entries: { kind: "table" as const, table: "entries" } }, tables: [table] };

  if (kind === "form") {
    return { ...base, screens: [{ id: "main", title, blocks: [introBlock, { ...form, width: "half" }, { ...list, width: "half" }] }] };
  }
  if (kind === "list") {
    return {
      ...base,
      screens: [
        { id: "main", title, blocks: [introBlock, { ...list, editable: true }] },
        { id: "new", title: x.newEntry, blocks: [form] },
      ],
    };
  }
  const numeric = withChoices.find((c) => c.type === "decimal" || c.type === "integer");
  const group = withChoices.find((c) => c.type === "choice") ?? withChoices.find((c) => c.type === "date") ?? withChoices[0];
  const blocks: Block[] = [
    introBlock,
    { id: "kpi-count", type: "kpi", width: "third", source: "entries", label: x.count, aggregate: "count" },
    ...(numeric === undefined ? [] : [{ id: "kpi-sum", type: "kpi" as const, width: "third" as const, source: "entries", label: fill(x.sum, { field: numeric.label ?? numeric.name }).slice(0, 120), aggregate: "sum" as const, field: numeric.name }]),
    ...(group === undefined
      ? []
      : [
          {
            id: "chart",
            type: "chart" as const,
            width: "half" as const,
            source: "entries",
            title: fill(x.by, { field: group.label ?? group.name }).slice(0, 120),
            chart: "bar" as const,
            x: group.name,
            aggregate: "count" as const,
          },
        ]),
    list,
  ];
  return {
    ...base,
    screens: [
      { id: "main", title, blocks },
      { id: "new", title: x.newEntry, blocks: [form] },
    ],
  };
}
