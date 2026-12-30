/**
 * Neutral starting points for the builder (M2): an app of one kind built
 * from what the author said (title, a line of text, the fields to record),
 * with generic names where nothing was said and no example content from any
 * trade. The ready-made example apps stay in `starters.ts` (templates).
 *
 * Every result is valid (`validateScreens`).
 */
import type { StarterKind } from "./starters.js";
import { foldPhrase } from "./phrases.js";
import type { Block, Column, ColumnType, FilterField, KpiBlock, ScreensV1, Voice, VoiceCommand } from "./types.js";

/** Kinds with a neutral version. `orders` is an example only: its process and its fields belong together. */
export type NeutralKind = Exclude<StarterKind, "orders">;

export const NEUTRAL_KINDS: readonly NeutralKind[] = ["dashboard", "form", "checklist", "list", "display", "voice", "document"];

/** A field the author named, with the type the console inferred from the words. */
export interface NeutralField {
  readonly label: string;
  readonly type?: ColumnType;
  /** The field holds data about a person; the table's class then rises to at least `personal`. */
  readonly personal?: boolean;
}

export interface NeutralOptions {
  /** Alias of a model that reads images, for `document`; default `default`. */
  model?: string;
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
    title: { dashboard: "Übersicht", form: "Erfassung", checklist: "Checkliste", list: "Liste", display: "Anzeige", voice: "Sprach-App", document: "Dokumente auslesen" },
    intro: {
      dashboard: "Kennzahlen zu Ihren Einträgen.",
      form: "Erfassen Sie hier neue Einträge.",
      checklist: "Haken Sie jeden Punkt ab, sobald er erledigt ist.",
      list: "Einträge sammeln, suchen und bearbeiten.",
      display: "Der aktuelle Stand auf einen Blick.",
      document: "Fotografieren Sie ein Dokument oder wählen Sie ein PDF, vergleichen Sie die Werte und speichern Sie sie.",
      voice: "Bedienen Sie diese App mit Sprache oder tippen Sie die Befehle. „Hilfe“ zeigt, was möglich ist.",
    },
    entries: "Einträge",
    newEntry: "Neuer Eintrag",
    allEntries: "Alle Einträge",
    count: "Anzahl",
    sum: "Summe: {field}",
    by: "Nach {field}",
    trend: "Verlauf",
    say: { new: ["Eintrag anlegen", "etwas eintragen"], list: ["Einträge zeigen", "zurück zur Übersicht"], all: ["alles anzeigen"], refresh: ["neu laden"], count: ["wie viele Einträge"], only: "nur {field}", period: ["Zeitraum"] },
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
    page: "Erste Seite",
    fullText: "Gelesener Text",
    checklistColumns: { item: "Punkt", done: "Erledigt", period: "Zeitraum", note: "Notiz" },
  },
  en: {
    title: { dashboard: "Overview", form: "Records", checklist: "Checklist", list: "List", display: "Display", voice: "Voice app", document: "Read documents" },
    intro: {
      dashboard: "Key figures of your entries.",
      form: "Record new entries here.",
      checklist: "Tick each point as soon as it is done.",
      list: "Collect, search and edit entries.",
      display: "The current state at a glance.",
      document: "Photograph a document or choose a PDF, compare the values and save them.",
      voice: "Use this app by voice or type the commands. \"Help\" shows what is possible.",
    },
    entries: "Entries",
    newEntry: "New entry",
    allEntries: "All entries",
    count: "Count",
    sum: "Total: {field}",
    by: "By {field}",
    trend: "Trend",
    say: { new: ["add an entry", "record something"], list: ["show the entries", "back to the overview"], all: ["show everything"], refresh: ["load again"], count: ["how many entries"], only: "only {field}", period: ["period"] },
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
    page: "First page",
    fullText: "Text that was read",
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

/**
 * Whether a number column names something instead of measuring it: a cost
 * centre, a postcode, a customer number, a year. Adding such numbers up gives
 * nonsense ("Summe: Kostenstelle", CT-2). German compounds carry the meaning at
 * their end.
 */
export function namesSomething(column: Pick<Column, "name" | "label">): boolean {
  const code = /(?:nummer|nr|konto|plz|postleitzahl|kennung|kennzeichen|stelle|kostenart|art|jahr|monat|woche|telefon|code|_id|^id)$|(?:^|[\s_])(?:id|no|number|zip|postcode|account|year|month|week|code|cent(?:er|re))$/iu;
  return [column.label ?? "", column.name].some((text) => code.test(text.trim().replace(/[.\s]+$/u, "")));
}

function columnsOf(fields: readonly NeutralField[]): Column[] {
  const taken = new Set<string>();
  return fields.slice(0, 30).map((field, index) => {
    const label = field.label.trim().slice(0, 120);
    // Choices need options nobody named yet: they start as text.
    const type: ColumnType = field.type === undefined || field.type === "choice" ? "text" : field.type;
    return {
      name: columnName(label, taken),
      label,
      type,
      ...(index === 0 && type !== "boolean" && type !== "photo" && type !== "file" ? { required: true } : {}),
      ...(field.personal === true ? { personal: true } : {}),
    };
  });
}

function usable(fields: readonly NeutralField[] | undefined): NeutralField[] {
  return (fields ?? []).filter((f) => f.label.trim() !== "");
}

/** Fields people narrow the entries down by: one date and up to two short values. */
function filterFields(columns: readonly Column[]): FilterField[] {
  const date = columns.find((c) => c.type === "date" || c.type === "datetime");
  const values = columns.filter((c) => c.type === "choice" || c.type === "text").slice(0, 2);
  return [
    ...(date === undefined ? [] : [{ field: date.name, control: "daterange" as const }]),
    ...values.map((c): FilterField => ({ field: c.name, control: c.type === "choice" ? "select" : "search" })),
  ];
}

/**
 * Commands for the neutral voice app: open, filter, read and one command per
 * form field that spoken words can fill. A phrase that another command (or a
 * second field of the same name) already uses is left out, because the
 * validator refuses it.
 */
function voiceCommands(say: (typeof TEXT)["de" | "en"]["say"], columns: readonly Column[], filters: readonly FilterField[]): VoiceCommand[] {
  const taken = new Set<string>();
  const commands: VoiceCommand[] = [];
  const add = (id: string, phrases: readonly string[], action: VoiceCommand["action"]): void => {
    const free = phrases.map((p) => p.slice(0, 80)).filter((p) => {
      const folded = foldPhrase(p);
      if (folded === "" || taken.has(folded)) return false;
      taken.add(folded);
      return true;
    });
    if (free.length > 0 && commands.length < 40) commands.push({ id, phrases: free, action });
  };
  add("new", say.new, { kind: "screen", screen: "new" });
  add("entries", say.list, { kind: "screen", screen: "main" });
  add("all", say.all, { kind: "reset" });
  add("reload", say.refresh, { kind: "refresh" });
  add("count", say.count, { kind: "read", block: "kpi-count" });
  filters.forEach((f, i) => {
    const label = columns.find((c) => c.name === f.field)?.label ?? f.field;
    if (f.control === "daterange") add("period", say.period, { kind: "filter", filter: "filter", field: f.field });
    else add(`only-${String(i + 1)}`, [say.only.replace("{field}", label)], { kind: "filter", filter: "filter", field: f.field });
  });
  columns.forEach((c, i) => {
    if (c.type !== "photo" && c.type !== "file" && c.type !== "boolean") add(`fill-${String(i + 1)}`, [c.label ?? c.name], { kind: "fill", block: "entry-form", column: c.name });
  });
  return commands;
}

/** A complete, valid app of the given kind without example content. */
export function neutralScreens(kind: NeutralKind, opts: NeutralOptions = {}): ScreensV1 {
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
  const defaults: Readonly<Record<Exclude<NeutralKind, "checklist">, NeutralField[]>> = {
    form: [{ label: f.title, type: "text" }, { label: f.date, type: "date" }, { label: f.note, type: "longtext" }],
    list: [{ label: f.name, type: "text" }, { label: f.quantity, type: "integer" }, { label: f.note, type: "longtext" }],
    document: [{ label: f.title, type: "text" }, { label: f.date, type: "date" }, { label: f.note, type: "longtext" }],
    voice: [{ label: f.name, type: "text" }, { label: f.date, type: "date" }, { label: f.note, type: "longtext" }],
    display: [{ label: f.name, type: "text" }, { label: f.category, type: "choice" }, { label: f.value, type: "decimal" }, { label: f.date, type: "date" }],
    dashboard: [{ label: f.name, type: "text" }, { label: f.category, type: "choice" }, { label: f.value, type: "decimal" }, { label: f.date, type: "date" }],
  };
  // Pictures cannot be read from a document; an app that only names pictures starts with the usual fields.
  const named = kind === "document" ? fields.filter((field) => field.type !== "photo" && field.type !== "file") : fields;
  const columns = columnsOf(named.length > 0 ? named : defaults[kind]);
  // The neutral dashboard and display group by a category with two generic choices.
  const withChoices = fields.length === 0 && (kind === "dashboard" || kind === "display") ? columns.map((col) => (col.label === f.category ? { ...col, type: "choice" as const, options: [f.categoryA, f.categoryB] } : col)) : columns;
  const table = { name: "entries", label: x.entries, class: "internal" as const, columns: withChoices };
  const form: Block = { id: "entry-form", type: "form", table: "entries", title: x.newEntry, fields: withChoices.map((c) => ({ column: c.name })) };
  const list: Block = { id: "entries-table", type: "table", source: "entries", title: x.allEntries, search: true };
  const base = { version: 1 as const, sources: { entries: { kind: "table" as const, table: "entries" } }, tables: [table] };

  if (kind === "document") {
    // The page and its text are kept, so that a value can be looked up later.
    const page = { name: columnName(x.page, new Set(withChoices.map((c) => c.name))), label: x.page, type: "photo" as const };
    const text = { name: columnName(x.fullText, new Set([...withChoices.map((c) => c.name), page.name])), label: x.fullText, type: "longtext" as const };
    const read: Block = {
      id: "read-document",
      type: "document",
      model: opts.model ?? "default",
      table: "entries",
      fields: withChoices.map((c) => ({ column: c.name })),
      pageColumn: page.name,
      textColumn: text.name,
    };
    return {
      ...base,
      tables: [{ ...table, columns: [...withChoices, page, text] }],
      screens: [
        { id: "main", title, blocks: [introBlock, read] },
        { id: "entries", title: x.allEntries, blocks: [{ ...list, title: x.entries, columns: withChoices.map((c) => ({ field: c.name })) }] },
      ],
    };
  }
  if (kind === "form") {
    // Entries can be corrected and removed; who may do it follows the table's rights (SK-5).
    return { ...base, screens: [{ id: "main", title, blocks: [introBlock, { ...form, width: "half" }, { ...list, width: "half", editable: true }] }] };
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
  const filters = filterFields(withChoices);
  const filter: Block[] = filters.length === 0 ? [] : [{ id: "filter", type: "filter", width: "full", fields: filters }];
  if (kind === "voice") {
    const voice: Voice = { class: "internal", language: opts.locale ?? "de", dictation: true, commands: voiceCommands(x.say, withChoices, filters) };
    return {
      ...base,
      screens: [
        { id: "main", title, blocks: [introBlock, ...filter, { id: "kpi-count", type: "kpi", width: "full", source: "entries", label: x.count, aggregate: "count" }, { ...list, search: false }] },
        { id: "new", title: x.newEntry, blocks: [form] },
      ],
      voice,
    };
  }
  // The sum figure adds up an amount or a quantity, never a number that names something (CT-2).
  const summable = withChoices.filter((c) => !namesSomething(c));
  const numeric = summable.find((c) => c.type === "decimal") ?? summable.find((c) => c.type === "integer");
  const date = withChoices.find((c) => c.type === "date" || c.type === "datetime");
  const group = withChoices.find((c) => c.type === "choice") ?? date ?? withChoices[0];
  // With a date in the entries the figures can say how this month compares.
  const periods: Pick<KpiBlock, "compare" | "spark"> = date === undefined ? {} : { compare: { field: date.name, period: "month" }, spark: { field: date.name, period: "week" } };
  // One figure fills the row, two share it: no empty place next to them.
  const width = numeric === undefined ? ("full" as const) : ("half" as const);
  const figures: Block[] = [
    { id: "kpi-count", type: "kpi", width, source: "entries", label: x.count, aggregate: "count", ...periods },
    ...(numeric === undefined ? [] : [{ id: "kpi-sum", type: "kpi" as const, width, source: "entries", label: fill(x.sum, { field: numeric.label ?? numeric.name }).slice(0, 120), aggregate: "sum" as const, field: numeric.name, ...periods }]),
    ...(group === undefined || group === date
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
    ...(date === undefined ? [] : [{ id: "chart-trend", type: "chart" as const, width: "half" as const, source: "entries", title: x.trend, chart: "area" as const, x: date.name, dateGroup: "month" as const, aggregate: "count" as const }]),
  ];
  if (kind === "display") {
    return {
      ...base,
      screens: [
        { id: "main", title, blocks: [introBlock, ...figures] },
        { id: "entries", title: x.allEntries, blocks: [{ ...list, title: x.entries, search: false }] },
      ],
      display: { refreshSeconds: 300, rotateSeconds: 30, clock: true, theme: "auto" },
    };
  }
  return {
    ...base,
    screens: [
      { id: "main", title, blocks: [introBlock, ...filter, ...figures, list] },
      { id: "new", title: x.newEntry, blocks: [form] },
    ],
  };
}
