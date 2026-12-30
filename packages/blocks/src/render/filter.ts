/** Filter block: the choices of a screen, and how they apply to rows. */
import { Component, type ComponentChild } from "preact";

import { DATE_RANGE_NAMES, type Column, type DataScalar, type DateRangeName, type FilterBlock, type FilterDefault, type FilterField, type Screen } from "../types.js";
import { cellText, html, tableOfSource, uid, valueLabel, type Env, type FilteredRows, type FilterValue, type FilterValues } from "./env.js";
import { compareValues, formatDayLabel, formatNumber, sameValue, type DataRow, type Value } from "./format.js";
import { cellDate, isoDay, periodEnd } from "./periods.js";
import { columnOf, isGroupable, MAX_GROUPS, MAX_QUESTIONS, question } from "./whole.js";

/** The start value of a filter field as a choice; the validator made sure that it fits the control. */
export function startValue(field: FilterField): FilterValue | undefined {
  const value: FilterDefault | undefined = field.default;
  if (value === undefined) return undefined;
  if (Array.isArray(value)) return { kind: "many", values: value };
  if (typeof value === "object") return { kind: "range", ...value };
  if (field.control === "daterange") return { kind: "named", range: value as Extract<FilterValue, { kind: "named" }>["range"] };
  if (field.control === "search") return value === "" ? undefined : { kind: "search", text: String(value) };
  return { kind: "one", value };
}

/** Start values of every filter block of a screen. */
export function startValues(screen: Screen): FilterValues {
  const entries = screen.blocks
    .flatMap((block) => (block.type === "filter" ? block.fields : []))
    .flatMap((field) => {
      const value = startValue(field);
      return value === undefined ? [] : [[field.field, value] as const];
    });
  return Object.fromEntries(entries);
}

/** First and last day of a named range as seen at `now`, in local time. */
export function namedRange(range: Extract<FilterValue, { kind: "named" }>["range"], now: Date): { from: string; to: string } {
  const year = now.getFullYear();
  const month = now.getMonth();
  const day = now.getDate();
  const span = (from: Date, to: Date): { from: string; to: string } => ({ from: isoDay(from), to: isoDay(to) });
  switch (range) {
    case "today":
      return span(now, now);
    case "last_7_days":
      return span(new Date(year, month, day - 6), now);
    case "last_30_days":
      return span(new Date(year, month, day - 29), now);
    case "this_month":
      return span(new Date(year, month, 1), new Date(year, month + 1, 0));
    case "this_quarter": {
      const first = month - (month % 3);
      return span(new Date(year, first, 1), new Date(year, first + 3, 0));
    }
    case "this_year":
      return span(new Date(year, 0, 1), new Date(year, 11, 31));
  }
}

/** Cell as text for comparing; empty cells and structured values have none. */
function textOf(cell: Value): string | undefined {
  return typeof cell === "string" || typeof cell === "number" || typeof cell === "boolean" ? String(cell) : undefined;
}

function matches(cell: Value, wanted: Exclude<FilterValue, { kind: "named" }>): boolean {
  switch (wanted.kind) {
    case "one":
      return sameValue(cell, wanted.value);
    case "many":
      return wanted.values.length === 0 || wanted.values.some((value) => sameValue(cell, value));
    case "search":
      return textOf(cell)?.toLowerCase().includes(wanted.text.trim().toLowerCase()) ?? false;
    case "range": {
      const date = cellDate(cell);
      if (date === undefined) return false;
      const day = isoDay(date.start);
      if (date.grain === "month") {
        // A whole month belongs to the range when any of its days does.
        return (wanted.from === undefined || day.slice(0, 7) >= wanted.from.slice(0, 7)) && (wanted.to === undefined || day.slice(0, 7) <= wanted.to.slice(0, 7));
      }
      return (wanted.from === undefined || day >= wanted.from) && (wanted.to === undefined || day <= wanted.to);
    }
  }
}

/** Whether the cell names a month that the range covers only in part. */
function cutsMonth(cell: Value, wanted: Exclude<FilterValue, { kind: "named" }>): boolean {
  const date = wanted.kind === "range" ? cellDate(cell) : undefined;
  if (wanted.kind !== "range" || date?.grain !== "month") return false;
  return (wanted.from !== undefined && wanted.from > isoDay(date.start)) || (wanted.to !== undefined && wanted.to < isoDay(periodEnd(date.start, "month")));
}

/**
 * Rows that meet every choice. A field that no row carries cannot be applied
 * and is named in `ignored`, so the block can say so instead of showing nothing.
 */
export function applyFilters(rows: readonly DataRow[], values: FilterValues, now: Date = new Date()): FilteredRows {
  const chosen = Object.entries(values);
  if (chosen.length === 0 || rows.length === 0) return { rows, ignored: [] };
  const carried = new Set(rows.flatMap((row) => Object.keys(row)));
  const active = chosen
    .filter(([field]) => carried.has(field))
    .map(([field, value]) => [field, value.kind === "named" ? { kind: "range" as const, ...namedRange(value.range, now) } : value] as const);
  const kept = active.length === 0 ? rows : rows.filter((row) => active.every(([field, value]) => matches(row[field], value)));
  return {
    rows: kept,
    ...(kept.some((row) => active.some(([field, value]) => cutsMonth(row[field], value))) ? { partMonths: true } : {}),
    ignored: chosen.map(([field]) => field).filter((field) => !carried.has(field)),
  };
}

/** Sources the blocks of the current screen show. */
function screenSources(env: Env): string[] {
  const blocks = env.screens.screens.find((s) => s.id === env.screenId)?.blocks ?? [];
  return [...new Set(blocks.flatMap((b) => ("source" in b && b.type !== "ask" ? [b.source] : [])))];
}

/** Column behind a field, when one of the shown sources is a table of the app that has it. */
function filterColumn(env: Env, field: string): Column | undefined {
  return screenSources(env)
    .map((id) => tableOfSource(env.screens, id)?.columns.find((c) => c.name === field))
    .find((column) => column !== undefined);
}

/** Name of a filtered field: as the filter block calls it, else the column label, else the field. */
export function filterLabel(env: Env, field: string): string {
  const blocks = env.screens.screens.find((s) => s.id === env.screenId)?.blocks ?? [];
  const named = blocks.flatMap((b) => (b.type === "filter" ? b.fields : [])).find((f) => f.field === field)?.label;
  return named ?? filterColumn(env, field)?.label ?? field;
}

/** A choice in words, for the live region and for choices a control cannot show itself. */
export function describeFilter(env: Env, field: string, value: FilterValue): string {
  const { t, locale } = env;
  const cell = (v: DataScalar): string => cellText(env, field, v, filterColumn(env, field)?.type);
  switch (value.kind) {
    case "one":
      return cell(value.value);
    case "many":
      return value.values.map(cell).join(", ");
    case "search":
      return value.text;
    case "named":
      return t(`filter.range.${value.range}`);
    case "range": {
      const [from, to] = [value.from, value.to].map((day) => (day === undefined ? undefined : formatDayLabel(day, locale)));
      if (from !== undefined && to !== undefined) return from === to ? from : t("filter.between", { from, to });
      return from !== undefined ? t("filter.since", { from }) : to !== undefined ? t("filter.until", { to }) : t("filter.all");
    }
  }
}

export interface FieldValues {
  /** Values of each field, every one once. */
  readonly found: Readonly<Record<string, readonly DataScalar[]>>;
  /** Fields whose values come from the newest entries of a longer table only. */
  readonly part: readonly string[];
  /** A source could not be read. */
  readonly failed: boolean;
}

/** The values each of `fields` has in one source: of the whole table where there are more entries than were loaded. */
async function sourceValues(env: Env, id: string, fields: readonly string[]): Promise<{ readonly values: ReadonlyMap<string, readonly Value[]>; readonly part: readonly string[] }> {
  const { rows, cut } = await env.hub.load(id);
  const values = new Map<string, readonly Value[]>(fields.map((field) => [field, rows.map((row) => row[field])]));
  const table = cut ? tableOfSource(env.screens, id) : undefined;
  if (table === undefined) return { values, part: [] };
  const known = fields.filter((field) => isGroupable(columnOf(table, field)));
  const complete = new Set<string>();
  for (let i = 0; i < known.length; i += MAX_QUESTIONS) {
    const some = known.slice(i, i + MAX_QUESTIONS);
    const results = await env.hub.figures(table.name, some.map((field) => question({}, undefined, [{ column: field }], MAX_GROUPS))).catch(() => []);
    results.forEach((result, n) => {
      const field = some[n];
      if (field === undefined) return;
      values.set(field, result.groups.map((group) => group.keys[0]));
      if (!result.truncated) complete.add(field);
    });
  }
  return { values, part: known.filter((field) => !complete.has(field)) };
}

/** The values to choose from in the sources the other blocks show; they share the load. */
export async function fieldValues(env: Env, sources: readonly string[], fields: readonly string[]): Promise<FieldValues> {
  const results = await Promise.allSettled(sources.map((id) => sourceValues(env, id, fields)));
  const read = results.flatMap((r) => (r.status === "fulfilled" ? [r.value] : []));
  const found = Object.fromEntries(
    fields.map((field) => {
      const values = new Map<string, DataScalar>();
      for (const value of read.flatMap((r) => r.values.get(field) ?? [])) {
        if (value !== "" && (typeof value === "string" || typeof value === "number" || typeof value === "boolean") && !values.has(String(value))) values.set(String(value), value);
      }
      return [field, [...values.values()]];
    }),
  );
  return { found, part: [...new Set(read.flatMap((r) => r.part))], failed: results.some((r) => r.status === "rejected") };
}

/** Most values offered in one list. */
const MAX_OPTIONS = 200;
/** Option of a choice that the control has no entry of its own for. */
const FOREIGN = "\u0000";
const CUSTOM = "custom";

interface RangeDraft {
  readonly from: string;
  readonly to: string;
}

interface FilterState {
  /** Values to choose from by field, in the order people read them. */
  readonly found: Readonly<Record<string, readonly DataScalar[]>>;
  /** Fields that offer values of the newest entries only. */
  readonly part: readonly string[];
  readonly loading: boolean;
  readonly failed: boolean;
  /** Dates being entered; they become the filter once they fit together. */
  readonly drafts: Readonly<Record<string, RangeDraft>>;
}

interface FilterProps {
  readonly block: FilterBlock;
  readonly env: Env;
}

function without<T>(record: Readonly<Record<string, T>>, key: string): Record<string, T> {
  return Object.fromEntries(Object.entries(record).filter(([name]) => name !== key));
}

function asRange({ from, to }: RangeDraft): FilterValue | undefined {
  return from === "" && to === "" ? undefined : { kind: "range", ...(from === "" ? {} : { from }), ...(to === "" ? {} : { to }) };
}

/** While a year is being typed the field already reports dates such as 0002-05-20. */
function halfTyped(day: string): boolean {
  return day !== "" && day < "1000";
}

export class Filter extends Component<FilterProps, FilterState> {
  override state: FilterState = { found: {}, part: [], loading: true, failed: false, drafts: {} };
  private readonly prefix = uid("filter");
  private unsubscribe: (() => void) | undefined;
  private generation = 0;
  private loadedKey = "";

  override componentDidMount(): void {
    this.unsubscribe = this.props.env.hub.subscribe(() => {
      void this.collect();
    });
    void this.collect();
  }

  override componentDidUpdate(previous: FilterProps): void {
    if (this.sourcesKey() !== this.loadedKey) void this.collect();
    // A choice made elsewhere (reset, chart, voice) replaces dates that were being entered.
    const { drafts } = this.state;
    const now = this.props.env.filters.values;
    const outdated = Object.entries(drafts).filter(([field, draft]) => {
      const current = JSON.stringify(now[field]);
      return current !== JSON.stringify(previous.env.filters.values[field]) && current !== JSON.stringify(asRange(draft));
    });
    if (outdated.length > 0) this.setState({ drafts: outdated.reduce((rest, [field]) => without(rest, field), drafts) });
  }

  override componentWillUnmount(): void {
    this.unsubscribe?.();
    this.generation += 1;
  }

  private sourcesKey(): string {
    const { block, env } = this.props;
    return JSON.stringify([block.fields.map((f) => [f.field, f.control]), screenSources(env).map((id) => env.hub.sourceKey(id))]);
  }

  /** Collects the values to choose from; only lists offer some. */
  private async collect(): Promise<void> {
    const { block, env } = this.props;
    this.loadedKey = this.sourcesKey();
    const generation = ++this.generation;
    const listed = block.fields.filter(({ control }) => control === "select" || control === "multi").map(({ field }) => field);
    const { found, part, failed } = await fieldValues(env, screenSources(env), listed);
    if (generation !== this.generation) return;
    const sorted = Object.entries(found).map(([field, values]) => {
      const shown = (value: DataScalar): DataScalar => valueLabel(env.screens, field, value) ?? value;
      return [field, [...values].sort((a, b) => compareValues(shown(a), shown(b), env.locale))] as const;
    });
    this.setState({ found: Object.fromEntries(sorted), part, loading: false, failed });
  }

  /** Values to choose from: the options of the column first, then the rest; what is chosen is always among them. */
  private options(field: string, chosen: readonly DataScalar[]): { values: DataScalar[]; many: boolean } {
    const all = new Map<string, DataScalar>();
    for (const value of [...(filterColumn(this.props.env, field)?.options ?? []), ...(this.state.found[field] ?? [])]) {
      if (!all.has(String(value))) all.set(String(value), value);
    }
    const values = [...all.values()].slice(0, MAX_OPTIONS);
    return { values: [...values, ...chosen.filter((v) => !values.some((listed) => sameValue(listed, v)))], many: all.size > MAX_OPTIONS };
  }

  private choose(field: FilterField, value: FilterValue | undefined): void {
    this.props.env.filters.set(field.field, value);
    this.tell(field, value);
  }

  private tell(field: FilterField, value: FilterValue | undefined): void {
    const { env } = this.props;
    const label = filterLabel(env, field.field);
    env.announce(value === undefined ? env.t("filter.cleared", { field: label }) : env.t("filter.set", { field: label, value: describeFilter(env, field.field, value) }));
  }

  private hints(field: string, many: boolean, count: number): ComponentChild {
    const { env } = this.props;
    if (this.state.loading) return null;
    if (many) return html`<span class="pb-help">${env.t("filter.many", { count: formatNumber(MAX_OPTIONS, env.locale) })}</span>`;
    if (this.state.part.includes(field)) return html`<span class="pb-help">${env.t("filter.part")}</span>`;
    return count === 0 && !this.state.failed ? html`<span class="pb-help">${env.t("filter.no_values")}</span>` : null;
  }

  private selectField(field: FilterField, id: string, label: string, value: FilterValue | undefined): ComponentChild {
    const { env } = this.props;
    const chosen = value?.kind === "one" ? value.value : value?.kind === "many" && value.values.length === 1 ? value.values[0] : undefined;
    const { values, many } = this.options(field.field, chosen === undefined ? [] : [chosen]);
    const current = value === undefined ? "" : chosen === undefined ? FOREIGN : String(values.find((v) => sameValue(v, chosen)) ?? chosen);
    return html`<div class="pb-field pb-filter-field">
      <label class="pb-label" for=${id}>${label}</label>
      <select id=${id} class="pb-input" value=${current} onChange=${(event: Event) => {
        const picked = (event.currentTarget as HTMLSelectElement).value;
        const next = values.find((v) => String(v) === picked);
        if (picked !== FOREIGN) this.choose(field, next === undefined ? undefined : { kind: "one", value: next });
      }}>
        <option value="" selected=${current === ""}>${env.t("filter.all")}</option>
        ${values.map((v) => html`<option key=${String(v)} value=${String(v)} selected=${current === String(v)}>${describeFilter(env, field.field, { kind: "one", value: v })}</option>`)}
        ${current === FOREIGN && value !== undefined ? html`<option value=${FOREIGN} selected>${describeFilter(env, field.field, value)}</option>` : null}
      </select>
      ${this.hints(field.field, many, values.length)}
    </div>`;
  }

  private multiField(field: FilterField, id: string, label: string, value: FilterValue | undefined): ComponentChild {
    const { env } = this.props;
    const chosen = value?.kind === "many" ? value.values : value?.kind === "one" ? [value.value] : [];
    const { values, many } = this.options(field.field, chosen);
    const picked = new Set(values.filter((v) => chosen.some((c) => sameValue(c, v))).map(String));
    const summary =
      value !== undefined && value.kind !== "many" && value.kind !== "one"
        ? `${label}: ${describeFilter(env, field.field, value)}`
        : picked.size === 0
          ? env.t("filter.any", { field: label })
          : env.t("filter.chosen", { field: label, count: picked.size });
    return html`<details class="pb-details pb-filter-field pb-filter-multi">
      <summary>${summary}</summary>
      <fieldset class="pb-field">
        <legend class="pb-visually-hidden">${label}</legend>
        <div class="pb-choice-list">
          ${values.map(
            (v, i) => html`<label class="pb-choice" for=${`${id}-${String(i)}`} key=${String(v)}>
              <input id=${`${id}-${String(i)}`} type="checkbox" checked=${picked.has(String(v))} onChange=${(event: Event) => {
                const on = (event.currentTarget as HTMLInputElement).checked;
                const next = on ? [...chosen, v] : chosen.filter((c) => !sameValue(c, v));
                this.choose(field, next.length === 0 ? undefined : { kind: "many", values: next });
              }} />
              <span>${describeFilter(env, field.field, { kind: "one", value: v })}</span>
            </label>`,
          )}
        </div>
        ${this.hints(field.field, many, values.length)}
      </fieldset>
    </details>`;
  }

  private setDate(field: FilterField, draft: RangeDraft): void {
    this.setState((state) => ({ drafts: { ...state.drafts, [field.field]: draft } }));
    if (halfTyped(draft.from) || halfTyped(draft.to)) return;
    if (draft.from !== "" && draft.to !== "" && draft.from > draft.to) return;
    this.choose(field, asRange(draft));
  }

  private rangeField(field: FilterField, id: string, label: string, value: FilterValue | undefined): ComponentChild {
    const { env } = this.props;
    const typed = this.state.drafts[field.field];
    const custom = typed !== undefined || value?.kind === "range";
    const draft: RangeDraft = typed ?? (value?.kind === "range" ? { from: value.from ?? "", to: value.to ?? "" } : { from: "", to: "" });
    const current = custom ? CUSTOM : value === undefined ? "" : value.kind === "named" ? value.range : FOREIGN;
    const wrong = !halfTyped(draft.from) && !halfTyped(draft.to) && draft.from !== "" && draft.to !== "" && draft.from > draft.to;
    const dateInput = (side: "from" | "to"): ComponentChild => html`<div class="pb-field">
      <label class="pb-help" for=${`${id}-${side}`}>${env.t(`filter.${side}`)}</label>
      <input id=${`${id}-${side}`} class="pb-input" type="date" aria-label=${`${label}: ${env.t(`filter.${side}`)}`} aria-invalid=${wrong ? "true" : undefined} aria-describedby=${wrong ? `${id}-error` : undefined} value=${draft[side]} onChange=${(event: Event) => {
        this.setDate(field, { ...draft, [side]: (event.currentTarget as HTMLInputElement).value });
      }} />
    </div>`;
    return html`<div class="pb-field pb-filter-field">
      <label class="pb-label" for=${id}>${label}</label>
      <select id=${id} class="pb-input" value=${current} onChange=${(event: Event) => {
        const picked = (event.currentTarget as HTMLSelectElement).value;
        if (picked === FOREIGN) return;
        if (picked === CUSTOM) {
          // The dates start with the range that was chosen before.
          this.setDate(field, value?.kind === "named" ? namedRange(value.range, new Date()) : draft);
          return;
        }
        this.setState((state) => ({ drafts: without(state.drafts, field.field) }));
        this.choose(field, picked === "" ? undefined : { kind: "named", range: picked as DateRangeName });
      }}>
        <option value="" selected=${current === ""}>${env.t("filter.any_time")}</option>
        ${DATE_RANGE_NAMES.map((range) => html`<option key=${range} value=${range} selected=${current === range}>${env.t(`filter.range.${range}`)}</option>`)}
        <option value=${CUSTOM} selected=${custom}>${env.t("filter.custom")}</option>
        ${current === FOREIGN && value !== undefined ? html`<option value=${FOREIGN} selected>${describeFilter(env, field.field, value)}</option>` : null}
      </select>
      ${custom ? html`<div class="pb-filter-dates">${dateInput("from")}${dateInput("to")}</div>` : null}
      ${wrong ? html`<p class="pb-field-error" id=${`${id}-error`} role="alert">${env.t("filter.order")}</p>` : null}
    </div>`;
  }

  private searchField(field: FilterField, id: string, label: string, value: FilterValue | undefined): ComponentChild {
    const { env } = this.props;
    return html`<div class="pb-field pb-filter-field">
      <label class="pb-label" for=${id}>${label}</label>
      <input id=${id} class="pb-input" type="search" autocomplete="off" maxlength="200" value=${value === undefined ? "" : describeFilter(env, field.field, value)}
        onInput=${(event: Event) => {
          const text = (event.currentTarget as HTMLInputElement).value;
          env.filters.set(field.field, text.trim() === "" ? undefined : { kind: "search", text });
        }}
        onChange=${(event: Event) => {
          // Announced once the text is complete, not for every letter.
          const text = (event.currentTarget as HTMLInputElement).value;
          this.tell(field, text.trim() === "" ? undefined : { kind: "search", text });
        }} />
    </div>`;
  }

  override render(): ComponentChild {
    const { block, env } = this.props;
    const titleId = `${this.prefix}-title`;
    return html`<section class="pb-card pb-filter" aria-labelledby=${titleId}>
      <${env.heading(1)} class="pb-card-title" id=${titleId}>${block.title ?? env.t("filter.title")}<//>
      <div class="pb-filter-fields">
        ${block.fields.map((field, i) => {
          const id = `${this.prefix}-${String(i)}`;
          const label = filterLabel(env, field.field);
          const value = env.filters.values[field.field];
          switch (field.control) {
            case "select":
              return this.selectField(field, id, label, value);
            case "multi":
              return this.multiField(field, id, label, value);
            case "daterange":
              return this.rangeField(field, id, label, value);
            case "search":
              return this.searchField(field, id, label, value);
          }
        })}
        <button type="button" class="pb-button pb-filter-reset" onClick=${() => {
          this.setState({ drafts: {} });
          env.filters.reset();
          env.announce(env.t("filter.reset_done"));
        }}>${env.t("filter.reset")}</button>
      </div>
      ${this.state.failed ? html`<p class="pb-help">${env.t("filter.failed")}</p>` : null}
    </section>`;
  }
}
