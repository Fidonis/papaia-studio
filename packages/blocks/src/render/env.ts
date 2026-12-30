/** What every block component gets besides its own definition. */
import type { Row, StoreCountResult, StoreInsertResult, StoreQueryOptions, StoreQueryResult, Where } from "@papaia-studio/sdk";
import { h } from "preact";
import htm from "htm";

import type { ColumnType, DataScalar, DateRangeName, FieldFormat, KpiAggregate, ScreensV1, Table, VoiceAction } from "../types.js";
import { formatCell, formatField, type DataRow, type Value } from "./format.js";
import type { DataHub } from "./hub.js";
import type { Locale, MessageKey, Translate } from "./i18n.js";

/** Tagged templates that compile to `h()` calls: no HTML is ever parsed from strings. */
export const html = htm.bind(h);

/** Context handed to the default export of a custom block module. */
export interface CustomBlockContext {
  readonly blockId: string;
  readonly locale: Locale;
  /** True in the builder's preview. */
  readonly editor: boolean;
  /** Rows of a declared source; other sources are refused. */
  rows(source: string): Promise<readonly Readonly<Record<string, unknown>>[]>;
  /** Store access limited to the declared tables; other tables throw. */
  table(name: string): CustomTableAccess;
  /**
   * The rows that meet the filters of the screen. When the rows do not carry a
   * filtered field, the runtime says below the block that it is not filtered.
   */
  filter(rows: readonly Readonly<Record<string, unknown>>[]): readonly Readonly<Record<string, unknown>>[];
  /**
   * Calls `listener` when the block should show its figures anew: a refresh, a
   * change of a declared table, another choice in a filter. Read the rows again
   * then, and do not write from the listener. Returns the function that ends it;
   * removing the block ends it as well.
   */
  onChange(listener: () => void): () => void;
  /** Shows a short message in the app's status line. */
  announce(message: string): void;
}

/** One app table as seen by a custom block. Writes refresh the other blocks. */
export interface CustomTableAccess {
  query(options?: StoreQueryOptions): Promise<StoreQueryResult>;
  insert(rows: Row | readonly Row[]): Promise<StoreInsertResult>;
  update(where: Where, set: Row): Promise<StoreCountResult>;
  delete(where: Where): Promise<StoreCountResult>;
}

/**
 * A custom block module's default export. It may return a cleanup function
 * (or a promise of one) that runs when the block is removed.
 */
export type CustomBlockFunction = (element: HTMLElement, ctx: CustomBlockContext) => unknown;

export type HeadingTag = "h1" | "h2" | "h3" | "h4" | "h5" | "h6";

/** Heading tag for `level` (1 to 6; values outside are clamped). */
export function headingTag(level: number): HeadingTag {
  return `h${String(Math.min(6, Math.max(1, Math.trunc(level))))}` as HeadingTag;
}

/** What a person chose for one field. A named range moves with the calendar. */
export type FilterValue =
  | { readonly kind: "one"; readonly value: DataScalar }
  | { readonly kind: "many"; readonly values: readonly DataScalar[] }
  /** ISO dates, both ends included. */
  | { readonly kind: "range"; readonly from?: string; readonly to?: string }
  | { readonly kind: "named"; readonly range: DateRangeName }
  | { readonly kind: "search"; readonly text: string };

/** Choices of one screen by field name; a field without a choice is absent. */
export type FilterValues = Readonly<Record<string, FilterValue>>;

/** Rows after the filters of the screen. */
export interface FilteredRows {
  readonly rows: readonly DataRow[];
  /** Chosen fields the rows do not carry: the block says that it is not filtered by them. */
  readonly ignored: readonly string[];
  /** The range of a filter begins or ends inside a month, and the rows only name months. */
  readonly partMonths?: boolean | undefined;
}

/**
 * Filters of the current screen. The state lives in the app shell, per screen
 * and in memory only; filter blocks, chart drill-down and voice commands all
 * change it here, and blocks that show rows read them through `apply`.
 */
export interface ScreenFilters {
  readonly values: FilterValues;
  /** Sets the choice of a field; `undefined` removes it. */
  set(field: string, value: FilterValue | undefined): void;
  /** Back to the start values of the screen's filter blocks. */
  reset(): void;
  apply(rows: readonly DataRow[]): FilteredRows;
}

/** A command that is ready to run: every value is known. */
export type VoiceRequest =
  | Extract<VoiceAction, { kind: "screen" | "reset" | "refresh" | "read" }>
  /** `screen` is the one the filter block is on; it is opened. Default: the current one. */
  | { readonly kind: "filter"; readonly screen?: string; readonly field: string; readonly value: FilterValue }
  | { readonly kind: "fill"; readonly block: string; readonly column: string; readonly text: string };

/** What a block on the current screen lets voice commands do with it. */
export interface VoiceTarget {
  /** The figure or the states as one sentence, for reading aloud; `undefined` while there is none. */
  read?(): string | undefined;
  /** Puts text into a form field, never saves; `false` when the text does not fit the field. */
  fill?(column: string, text: string): boolean;
}

export type VoiceOutcome =
  | { readonly status: "done"; /** Text of a `read`. */ readonly text?: string }
  /** The block is not on the current screen, or offers no such action. */
  | { readonly status: "no_target" }
  /** The block has nothing to read yet, or the text does not fit the field. */
  | { readonly status: "not_possible" };

/** What came out of the shell's recording dialog. */
export type Heard =
  | { readonly status: "heard"; readonly text: string }
  /** The person closed the dialog or said nothing. */
  | { readonly status: "nothing" }
  | { readonly status: "failed"; readonly error: MessageKey };

/**
 * Runs voice commands. The voice bar matches the words and calls `dispatch`;
 * blocks register what they offer while they are mounted. Nothing here writes data.
 */
export interface VoicePort {
  /** Returns the function that removes the target again (call it on unmount). */
  register(blockId: string, target: VoiceTarget): () => void;
  dispatch(request: VoiceRequest): VoiceOutcome;
  /** Offer the microphone: false once the platform said that speech is not set up. */
  readonly canListen: boolean;
  /** Has the shell record one sentence. Never rejects; the builder's preview never records. */
  listen(): Promise<Heard>;
}

export interface Env {
  readonly hub: DataHub;
  readonly screens: ScreensV1;
  readonly locale: Locale;
  readonly t: Translate;
  readonly editor: boolean;
  readonly floor: boolean;
  /**
   * Tag for a heading `depth` levels below the screen title (0 = the title
   * itself), shifted by `RenderOptions.headingOffset`; never deeper than h6.
   */
  heading(depth: number): HeadingTag;
  readonly modules: Readonly<Record<string, CustomBlockFunction | { default: CustomBlockFunction }>>;
  /** Id of the screen shown. */
  readonly screenId: string;
  /** Entry named in the address (`/<screen>/<id>`), for the list of entries on this screen. */
  readonly entryId?: string | undefined;
  readonly filters: ScreenFilters;
  readonly voice: VoicePort;
  /** A block reads a source again on its own: the note about the last refresh follows the outcome. */
  reread(): void;
  /** Short message for the app-wide polite live region; it is cleared after a few seconds, `""` clears it at once. */
  announce(message: string): void;
  /** The whole app was switched off (kill switch): every block stops writing. */
  killed(): void;
  readonly isKilled: boolean;
}

export function tableByName(screens: ScreensV1, name: string | undefined): Table | undefined {
  return name === undefined ? undefined : screens.tables?.find((t) => t.name === name);
}

/** Table behind a source, when the source is one of the app's tables. */
export function tableOfSource(screens: ScreensV1, sourceId: string): Table | undefined {
  const source = screens.sources?.[sourceId];
  return source?.kind === "table" ? tableByName(screens, source.table) : undefined;
}

/** Display label of a field: the column label for app tables, else the field name. */
export function fieldLabel(screens: ScreensV1, sourceId: string, field: string): string {
  return tableOfSource(screens, sourceId)?.columns.find((c) => c.name === field)?.label ?? field;
}

/** What the app calls a value (`labels` of the screens file), when it says so. */
export function valueLabel(screens: Pick<ScreensV1, "labels">, field: string, value: Value): string | undefined {
  if (typeof value === "object" || value === undefined) return undefined;
  const labels = screens.labels !== undefined && Object.hasOwn(screens.labels, field) ? screens.labels[field] : undefined;
  return labels !== undefined && Object.hasOwn(labels, String(value)) ? labels[String(value)] : undefined;
}

/** How the app writes the numbers of a field (`formats` of the screens file), when it says so. */
export function fieldFormat(screens: Pick<ScreensV1, "formats">, field: string | undefined): FieldFormat | undefined {
  return field !== undefined && screens.formats !== undefined && Object.hasOwn(screens.formats, field) ? screens.formats[field] : undefined;
}

/** The format of a figure made from the numbers of `field`. The mean of whole numbers is no whole number. */
export function figureFormat(screens: Pick<ScreensV1, "formats">, field: string | undefined, aggregate: KpiAggregate | undefined): FieldFormat | undefined {
  const format = aggregate === "count" ? undefined : fieldFormat(screens, field);
  if (format === undefined || format.kind === "text") return undefined;
  return format.kind === "integer" && aggregate === "avg" ? { ...format, kind: "number" } : format;
}

/** What the app says about a value: its label, else its number in the format of the field. */
export function namedValue(env: Pick<Env, "screens" | "locale">, field: string, value: Value): string | undefined {
  const format = fieldFormat(env.screens, field);
  const formatted = format === undefined || value === "" ? undefined : formatField(value, format, env.locale);
  return valueLabel(env.screens, field, value) ?? formatted;
}

/** Text of a cell of `field`: what the app says about the value, else the value in the notation of the language. */
export function cellText(env: Pick<Env, "screens" | "locale" | "t">, field: string, value: Value, type: ColumnType | undefined): string {
  return (type === "photo" || type === "file" ? undefined : namedValue(env, field, value)) ?? formatCell(value, type, env.locale, env.t);
}

let counter = 0;
/** Unique id prefix for label/description pairs. */
export function uid(prefix: string): string {
  counter += 1;
  return `pb-${prefix}-${String(counter)}`;
}
