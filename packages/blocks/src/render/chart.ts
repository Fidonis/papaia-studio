/**
 * Chart block: Chart.js (vetted, loaded by the page as a classic script that
 * sets the global `Chart`) on a canvas, always with the same figures as a
 * table. Without Chart.js the table is shown on its own.
 */
import type { Scalar, StoreAggregateQuery, StoreAggregateResult, StoreFigureGroup, StoreFigures } from "@papaia-studio/sdk";
import { createRef, type ComponentChild } from "preact";

import { betterOf, type Better } from "../better.js";
import type { ChartAggregate, ChartBlock, ChartKind, FieldFormat, Table } from "../types.js";
import { ColorSlots, COLORS } from "./colors.js";
import { combiningFor, measureColumn, type Combining } from "./combine.js";
import { fieldLabel, figureFormat, html, namedValue, uid, type FilterValue } from "./env.js";
import { filterLabel } from "./filter.js";
import { compareValues, formatCategory, formatNumber, formatNumberAs, isDateLike, isUnreadable, tidy, toNumber, type DataRow, type Value } from "./format.js";
import type { Locale, Translate } from "./i18n.js";
import { cellDate, fitsPeriod, isoDay, periodCount, periodEnd, periodLabel, periodStart, shiftPeriod } from "./periods.js";
import { Empty, measureOf, SourceBlock, type SourceState } from "./source-block.js";
import { columnOf, isDateColumn, isGroupable, isNumberColumn, MAX_GROUPS, question, type Choice, type Questions, type Whole } from "./whole.js";

interface ChartInstance {
  destroy(): void;
}
type ChartConstructor = new (canvas: HTMLCanvasElement, config: object) => ChartInstance;

/** Chart.js as set by `vendor/chart.js@4.4.4/chart.umd.js`, if the page loaded it. */
export function chartLibrary(): ChartConstructor | undefined {
  const candidate = (globalThis as { Chart?: unknown }).Chart;
  return typeof candidate === "function" ? (candidate as ChartConstructor) : undefined;
}

/** Default of `limit`: at most this many categories; the rest is summed up as "other". */
const DEFAULT_LIMIT = 12;
/** Categories the plan is worked out for: all there are, in practice. */
const PLAN_CATEGORIES = 100_000;
/** At most this many data sets, "other" included. */
const MAX_SETS = COLORS;

export interface Category {
  readonly label: string;
  /** What choosing this category sets as the filter of `x`; `undefined` when it cannot be chosen ("other", empty). */
  readonly choice: FilterValue | undefined;
  /** Colour of a slice, 0 to 5; `undefined` for "other". */
  readonly slot?: number | undefined;
}

export interface DataSet {
  readonly label: string;
  /** Place in the colour order, 0 to 5; `undefined` for "other". */
  readonly slot: number | undefined;
  /** One value per category; `null` where there is nothing to calculate with. */
  readonly values: readonly (number | null)[];
}

export interface ChartData {
  readonly categories: readonly Category[];
  readonly sets: readonly DataSet[];
  /** Entries left out because `x` holds no date that fits the period. */
  readonly undated: number;
  /** Entries left out because `y` is no number. */
  readonly unreadable: number;
  /** Values there are; more than shown when only the latest ones are. */
  readonly total: number;
  /** Some points would combine groups of a Data metric that cannot be combined; they have no value. */
  readonly blocked: boolean;
}

/** How the points are made: as the block says, or as the figures of a Data metric may be combined. */
export type ChartCalculation = ChartAggregate | Combining;

/** Running total of one point; averages are made from it at the end, so merging points stays exact. */
interface Total {
  sum: number;
  min: number;
  max: number;
  /** Numbers added. */
  n: number;
  rows: number;
}

const nothing = (): Total => ({ sum: 0, min: Number.POSITIVE_INFINITY, max: Number.NEGATIVE_INFINITY, n: 0, rows: 0 });

/** Largest first; entries of the same size keep their order. */
function descending(a: number, b: number): number {
  return a === b ? 0 : b - a;
}

const OTHER = "\u0000other";

function keyOf(raw: Value): string {
  return raw === null || raw === undefined ? "" : typeof raw === "object" ? JSON.stringify(raw) : String(raw);
}

function add(into: Map<string, Total>, key: string, from: Total): void {
  const total = into.get(key) ?? nothing();
  total.sum += from.sum;
  total.min = Math.min(total.min, from.min);
  total.max = Math.max(total.max, from.max);
  total.n += from.n;
  total.rows += from.rows;
  into.set(key, total);
}

/** Whether a point holds several groups of which no figure can be made. */
const isBlocked = (total: Total | undefined, kind: ChartCalculation): boolean => kind === "single" && (total?.rows ?? 0) > 1;

function valueOf(total: Total | undefined, kind: ChartCalculation): number | null {
  if (kind === "count") return total?.rows ?? 0;
  // Nothing happened: the sum is 0. Something happened without a figure: there is no sum.
  if (total === undefined || total.rows === 0) return kind === "sum" ? 0 : null;
  if (total.n === 0 || isBlocked(total, kind)) return null;
  switch (kind) {
    case "min":
      return total.min;
    case "max":
      return total.max;
    case "avg":
      return tidy(tidy(total.sum) / total.n);
    default:
      // A point of `single` holds one group here: its sum is its figure.
      return tidy(total.sum);
  }
}

/** Order of the points only, never shown: groups that cannot be combined stand by their largest one. */
function sizeOf(total: Total | undefined, kind: ChartCalculation): number {
  if (isBlocked(total, kind)) return total?.max ?? Number.NEGATIVE_INFINITY;
  return valueOf(total, kind) ?? Number.NEGATIVE_INFINITY;
}

/** What choosing an ungrouped category filters by. Days and months become ranges, as a date filter shows them. */
function choiceOf(raw: Value): FilterValue | undefined {
  const date = cellDate(raw);
  if (date !== undefined && date.grain !== "moment") {
    return { kind: "range", from: isoDay(date.start), to: isoDay(date.grain === "month" ? periodEnd(date.start, "month") : date.start) };
  }
  return raw !== "" && (typeof raw === "string" || typeof raw === "number" || typeof raw === "boolean") ? { kind: "one", value: raw } : undefined;
}

interface Group {
  readonly key: string;
  readonly raw: Value;
  readonly label: string;
  readonly choice: FilterValue | undefined;
}

/** Groups of a whole table as the platform answers them: the key of `x` (or of its period), then that of `series`. */
export interface ChartGroups {
  readonly groups: readonly StoreFigureGroup[];
}

/** Entries that share a category and a data set. */
interface Point {
  readonly x: Value;
  readonly set: Value;
  readonly total: Total;
  readonly unreadable: boolean;
}

function totalOf(figures: StoreFigures): Total {
  const nothingYet = nothing();
  return { sum: toNumber(figures.sum) ?? 0, min: toNumber(figures.min) ?? nothingYet.min, max: toNumber(figures.max) ?? nothingYet.max, n: figures.n, rows: figures.rows };
}

function pointOf(row: DataRow, block: ChartBlock, kind: ChartCalculation): Point {
  const cell = block.y === undefined ? undefined : row[block.y];
  const y = kind === "count" ? undefined : toNumber(cell);
  return {
    x: row[block.x],
    set: block.series === undefined ? undefined : row[block.series],
    total: y === undefined ? { ...nothing(), rows: 1 } : { sum: y, min: y, max: y, n: 1, rows: 1 },
    unreadable: kind !== "count" && isUnreadable(cell),
  };
}

/** The keys of groups as rows with nothing else in them. */
function keyRows(groups: readonly StoreFigureGroup[], fields: readonly (string | undefined)[]): DataRow[] {
  return groups.map(({ keys }) => Object.fromEntries(fields.flatMap((field, i): [string, Scalar][] => (field === undefined ? [] : [[field, keys[i] ?? null]]))));
}

/**
 * Groups rows by `x` (or by the calendar period `x` is in), splits them by
 * `series` and aggregates `y` (or counts rows). `all` are the rows before the
 * filters: they keep the colour of a data set when others are filtered out.
 * `colors` are the colours of the whole app, `named` its names for values.
 * With `until`, counts and sums over time go on with 0 up to that moment, like
 * the trend line of a key figure: nothing happened is a value too. `kind` is
 * how points are made; for a Data metric the metric decides it, not the block.
 * `from` may also be the groups of a whole table; both ways give the same
 * chart. `byName` orders categories of the same size by their name: rows of a
 * table have no order of their own that a reader would know.
 */
export function chartData(
  block: ChartBlock,
  from: readonly DataRow[] | ChartGroups,
  locale: Locale,
  t: Translate,
  all: readonly DataRow[] = "groups" in from ? keyRows(from.groups, [block.x, block.series]) : from,
  colors: ColorSlots = new ColorSlots(),
  named: (field: string, value: Value) => string | undefined = () => undefined,
  until?: Date,
  kind: ChartCalculation = block.aggregate ?? "count",
  byName = false,
): ChartData {
  const points: readonly Point[] =
    "groups" in from ? from.groups.map((group) => ({ x: group.keys[0], set: block.series === undefined ? undefined : group.keys[1], total: totalOf(group), unreadable: false })) : from.map((row) => pointOf(row, block, kind));
  const textOf = (field: string, value: Value): string => named(field, value) ?? formatCategory(value, locale, t);
  const round = isRound(block.chart ?? "bar");
  const period = block.dateGroup;
  const groups = new Map<string, Group>();
  /** Totals by data set, then by category. */
  const cells = new Map<string, Map<string, Total>>();
  const perCategory = new Map<string, Total>();
  const perSet = new Map<string, Total>();
  const names = new Map<string, Value>();
  let undated = 0;
  let unreadable = 0;
  let first: Date | undefined;
  let last: Date | undefined;

  const periodGroup = (start: Date): Group => ({
    key: isoDay(start),
    raw: isoDay(start),
    label: periodLabel(start, period ?? "day", locale, t),
    choice: { kind: "range", from: isoDay(start), to: isoDay(periodEnd(start, period ?? "day")) },
  });

  for (const { x: raw, set: name, total: one, unreadable: lost } of points) {
    let key: string;
    if (period === undefined) {
      key = keyOf(raw);
      if (!groups.has(key)) groups.set(key, { key, raw, label: textOf(block.x, raw), choice: choiceOf(raw) });
    } else {
      const date = cellDate(raw);
      if (date === undefined || !fitsPeriod(date.grain, period)) {
        undated += one.rows;
        continue;
      }
      const start = periodStart(date.start, period);
      if (first === undefined || start < first) first = start;
      if (last === undefined || start > last) last = start;
      key = isoDay(start);
    }
    if (lost) unreadable += 1;
    const set = keyOf(name);
    names.set(set, name);
    add(perCategory, key, one);
    add(perSet, set, one);
    let cellsOfSet = cells.get(set);
    if (cellsOfSet === undefined) {
      cellsOfSet = new Map<string, Total>();
      cells.set(set, cellsOfSet);
    }
    add(cellsOfSet, key, one);
  }

  const byKey = (a: string, b: string): number => (a === b ? 0 : a < b ? -1 : 1);
  // Categories -------------------------------------------------------------
  const limit = block.limit ?? DEFAULT_LIMIT;
  /** Named slices there are colours for; one more is "other". */
  const most = round ? Math.min(limit, COLORS) : limit;
  let shown: Group[];
  let total: number;
  /** Categories behind "other". */
  let rest: Group[] = [];
  if (period !== undefined) {
    if (until !== undefined && last !== undefined && (kind === "count" || kind === "sum") && !round) {
      const now = periodStart(until, period);
      // Data that end long ago stay in the picture instead of a row of zeros.
      if (now > last && periodCount(last, now, period) <= most) last = now;
    }
    // Periods without entries stay visible as gaps in time; the latest ones are kept.
    total = first === undefined || last === undefined ? 0 : periodCount(first, last, period);
    shown = [];
    for (let i = Math.min(total, most) - 1; i >= 0 && last !== undefined; i -= 1) shown.push(periodGroup(shiftPeriod(last, period, -i)));
  } else {
    shown = [...groups.values()];
    total = shown.length;
    const inOrder = shown.every((g) => isDateLike(g.raw) || g.raw === null || g.raw === undefined) || block.chart === "line" || block.chart === "area";
    if (inOrder && !(round && shown.length > most)) {
      shown.sort((a, b) => compareValues(a.raw, b.raw, locale) || (byName ? byKey(a.key, b.key) : 0));
      if (block.limit !== undefined) shown = shown.slice(-block.limit);
    } else {
      const size = (g: Group): number => sizeOf(perCategory.get(g.key), kind);
      const sizes = new Map(shown.map((g) => [g.key, size(g)]));
      const tie = (a: Group, b: Group): number => (byName ? compareValues(a.raw, b.raw, locale) || byKey(a.key, b.key) : 0);
      shown.sort((a, b) => descending(sizes.get(a.key) ?? 0, sizes.get(b.key) ?? 0) || tie(a, b));
      if (shown.length > most && (round || (kind !== "avg" && kind !== "single") || block.limit !== undefined)) {
        const kept = round ? Math.min(limit - 1, COLORS) : limit - 1;
        rest = shown.slice(kept);
        shown = shown.slice(0, kept);
      }
      total = shown.length;
    }
  }

  // Data sets --------------------------------------------------------------
  const inNameOrder = (keys: Iterable<readonly [string, Value]>): string[] => [...keys].sort(([k, a], [l, b]) => compareValues(a, b, locale) || byKey(k, l)).map(([key]) => key);
  let sets = inNameOrder(names);
  let merged: string[] = [];
  const known = block.series === undefined ? sets : inNameOrder(new Map(all.map((row) => [keyOf(row[block.series ?? ""]), row[block.series ?? ""]] as const)));
  if (sets.length > MAX_SETS) {
    const size = (key: string): number => sizeOf(perSet.get(key), kind);
    const largest = new Set([...sets].sort((a, b) => descending(size(a), size(b))).slice(0, MAX_SETS - 1));
    merged = sets.filter((key) => !largest.has(key));
    sets = sets.filter((key) => largest.has(key));
  }
  const slots = block.series === undefined ? sets.map(() => 0) : colors.slots(block.series, sets, known);
  /** Slices: the values in the order of their names, so that they get the colours a split chart gives them. */
  const sliceSlots = ((): ReadonlyMap<string, number> => {
    if (!round) return new Map();
    const keys = inNameOrder(shown.map((g) => [g.key, g.raw] as const));
    const every = period === undefined ? inNameOrder(new Map(all.map((row) => [keyOf(row[block.x]), row[block.x]] as const))) : keys;
    const found = colors.slots(period === undefined ? block.x : `${block.x} by ${period}`, keys, every);
    return new Map(keys.map((key, i) => [key, found[i] ?? 0]));
  })();

  let blocked = false;
  const valuesOf = (keys: readonly string[]): (number | null)[] => {
    const totals = new Map<string, Total>();
    const others = new Set(rest.map((g) => g.key));
    for (const key of keys) {
      for (const [category, cell] of cells.get(key) ?? []) add(totals, others.has(category) ? OTHER : category, cell);
    }
    return [...shown.map((g) => g.key), ...(rest.length > 0 ? [OTHER] : [])].map((key) => {
      const total = totals.get(key);
      blocked ||= isBlocked(total, kind);
      return valueOf(total, kind);
    });
  };
  const values = [
    ...sets.map((key, i): DataSet => ({ label: block.series === undefined ? "" : textOf(block.series, names.get(key)), slot: slots[i] ?? 0, values: valuesOf([key]) })),
    ...(merged.length > 0 ? [{ label: t("chart.other"), slot: undefined, values: valuesOf(merged) }] : []),
  ];

  return {
    categories: [
      ...shown.map(({ key, label, choice }) => ({ label, choice, ...(round ? { slot: sliceSlots.get(key) } : {}) })),
      ...(rest.length > 0 ? [{ label: t("chart.other"), choice: undefined }] : []),
    ],
    sets: values,
    undated,
    unreadable,
    total,
    blocked,
  };
}

/** What a chart asks about a whole table; `undefined` when the platform cannot answer it. */
export function chartQuestions(block: ChartBlock, table: Table, { where }: Choice): Questions | undefined {
  const { x, series, dateGroup } = block;
  const number = (block.aggregate ?? "count") === "count" ? undefined : block.y;
  const column = columnOf(table, x);
  if (!isGroupable(column) || (series !== undefined && !isGroupable(columnOf(table, series)))) return undefined;
  if (dateGroup !== undefined && !isDateColumn(column)) return undefined;
  if (number !== undefined && !isNumberColumn(columnOf(table, number))) return undefined;
  const asked: Record<string, StoreAggregateQuery> = {
    points: question(where, number, [{ column: x, period: dateGroup }, ...(series === undefined ? [] : [{ column: series }])], MAX_GROUPS),
  };
  // Every value of the table keeps its colour when a filter hides some of them.
  const colored = series ?? (isRound(block.chart ?? "bar") && dateGroup === undefined ? x : undefined);
  if (colored !== undefined && Object.keys(where).length > 0) asked["known"] = question({}, undefined, [{ column: colored }], MAX_GROUPS);
  // Entries without a date come last among the periods, so they are counted on their own. A filter on the date leaves them out.
  if (dateGroup !== undefined && !Object.hasOwn(where, x)) asked["undated"] = question({ ...where, [x]: { is_null: true } }, undefined);
  return asked;
}

export interface WholeChart {
  readonly data: ChartData;
  /** There are more groups than the platform gives; what is shown leaves some out. */
  readonly incomplete: boolean;
  /** `data.total` does not count the periods beyond the groups the platform gave. */
  readonly open: boolean;
}

/** The chart over the whole table, by the rules of `chartData`. */
export function wholeChart(block: ChartBlock, whole: Whole, locale: Locale, t: Translate, colors?: ColorSlots, named?: (field: string, value: Value) => string | undefined): WholeChart | undefined {
  const points: StoreAggregateResult | undefined = whole.results["points"];
  if (points === undefined) return undefined;
  const known = whole.results["known"];
  const all = known === undefined ? undefined : keyRows(known.groups, [block.series ?? block.x]);
  const until = Object.hasOwn(whole.where, block.x) ? undefined : whole.now;
  const data = chartData(block, points, locale, t, all, colors, named, until, block.aggregate ?? "count", true);
  if (!points.truncated) return { data, incomplete: false, open: false };
  // The newest periods come first: those before the oldest one given are complete.
  const last = points.groups[points.groups.length - 1]?.keys[0];
  const oldest = data.categories[0]?.choice;
  const complete = block.dateGroup !== undefined && typeof last === "string" && oldest?.kind === "range" && (oldest.from ?? "") > last;
  return { data: { ...data, undated: whole.results["undated"]?.total.rows ?? data.undated }, incomplete: !complete, open: block.dateGroup !== undefined };
}

function cssColor(element: Element, name: string, fallback: string): string {
  const value = getComputedStyle(element).getPropertyValue(name).trim();
  return value === "" ? fallback : value;
}

/** Labels in the canvas keep their share of the text around it: 12 px next to 16 px, larger on a wall screen. */
function labelSize(element: Element): number {
  const size = Number.parseFloat(getComputedStyle(element).fontSize);
  return Number.isFinite(size) ? Math.max(12, Math.round(size * 0.75)) : 12;
}

/** The colour at part strength; other notations than `#rrggbb` stay as they are. */
function faded(color: string, alpha: string): string {
  return /^#[0-9a-f]{6}$/iu.test(color) ? `${color}${alpha}` : color;
}

const isRound = (kind: ChartKind): boolean => kind === "pie" || kind === "donut";

/** Whether the block shows a plan beside the actual values (a sum or average of `y`, no series, no slices). */
export function showsPlan(block: ChartBlock): boolean {
  const kind = block.chart ?? "bar";
  return block.plan !== undefined && block.y !== undefined && block.series === undefined && (block.aggregate ?? "count") !== "count" && !isRound(kind) && kind !== "stacked_bar";
}

/** Most categories a plan may bring in that have no actual value: `limit`, or its default. */
export const planLimit = (block: ChartBlock): number => block.limit ?? DEFAULT_LIMIT;

/**
 * The actual values with the plan as a second data set, category by category
 * (usability review). `plan` is worked out over every category (no limit), so
 * each category the actual values show finds its plan. Categories only the
 * plan has are added with no actual value while there is room below `limit`,
 * so a month without bookings still shows its plan.
 */
export function withPlan(actual: ChartData, plan: ChartData, labels: { readonly actual: string; readonly plan: string }, limit = DEFAULT_LIMIT): ChartData {
  const planned = new Map(plan.categories.map((c, i) => [c.label, plan.sets[0]?.values[i] ?? null] as const));
  const categories = [...actual.categories];
  const values = [...(actual.sets[0]?.values ?? [])];
  for (const [i, category] of plan.categories.entries()) {
    if (categories.length >= limit) break;
    if (!categories.some((c) => c.label === category.label) && (plan.sets[0]?.values[i] ?? null) !== null) {
      categories.push(category);
      values.push(null);
    }
  }
  return {
    ...actual,
    categories,
    sets: [
      { label: labels.actual, slot: 0, values },
      { label: labels.plan, slot: 1, values: categories.map((c) => planned.get(c.label) ?? null) },
    ],
    blocked: actual.blocked || plan.blocked,
  };
}

export interface PlanDeviation {
  readonly actual: number;
  readonly plan: number;
  /** Actual minus plan. */
  readonly difference: number;
  /** Difference relative to the plan; `undefined` when the plan is 0. */
  readonly ratio: number | undefined;
  /** "good", "bad" or "neutral" after `better`; "none" without a difference. */
  readonly judgement: "good" | "bad" | "neutral" | "none";
}

/**
 * Actual against plan over the categories where both have a value: their sum,
 * or for averages (`mean`) the mean of the categories, since averages do not add up.
 */
export function planDeviation(data: ChartData, better: Better, mean = false): PlanDeviation | undefined {
  const [actual, plan] = data.sets;
  if (actual === undefined || plan === undefined) return undefined;
  let a = 0;
  let p = 0;
  let pairs = 0;
  actual.values.forEach((value, i) => {
    const planned = plan.values[i];
    if (value === null || planned === null || planned === undefined) return;
    a += value;
    p += planned;
    pairs += 1;
  });
  if (pairs === 0) return undefined;
  if (mean) {
    a /= pairs;
    p /= pairs;
  }
  const difference = a - p;
  const judgement: PlanDeviation["judgement"] = difference === 0 ? "none" : better === "neutral" ? "neutral" : (difference > 0) === (better === "up") ? "good" : "bad";
  return { actual: a, plan: p, difference, ratio: p === 0 ? undefined : difference / Math.abs(p), judgement };
}

/** Signs of the points and patterns of the lines, by colour: lines are told apart without colour too. */
const POINTS = ["circle", "rect", "triangle", "rectRot", "star", "cross"] as const;
const DASHES: readonly (readonly number[])[] = [[], [8, 4], [2, 3], [10, 3, 2, 3], [5, 5], [14, 4]];

/** Chart.js types behind the kinds. */
const TYPES: Readonly<Record<ChartKind, string>> = { bar: "bar", line: "line", pie: "pie", area: "line", donut: "doughnut", stacked_bar: "bar", horizontal_bar: "bar" };

export class Chart extends SourceBlock<ChartBlock> {
  override state: SourceState = { status: "loading", rows: [], error: undefined };
  private readonly canvas = createRef<HTMLCanvasElement>();
  private instance: ChartInstance | undefined;
  /** What the canvas shows, to draw again only when something changed. */
  private drawn = "";
  private drawnOn: HTMLCanvasElement | null = null;
  private scheme: MediaQueryList | undefined;
  private readonly titleId = uid("chart");
  protected override readonly lists = false;

  override componentDidMount(): void {
    super.componentDidMount();
    // The canvas holds its colours as values, so it is drawn again when they change.
    if (typeof globalThis.matchMedia === "function") this.scheme = globalThis.matchMedia("(prefers-color-scheme: dark)");
    this.scheme?.addEventListener("change", this.onScheme);
    this.draw();
  }

  override componentDidUpdate(): void {
    super.componentDidUpdate();
    this.draw();
  }

  override componentWillUnmount(): void {
    super.componentWillUnmount();
    this.scheme?.removeEventListener("change", this.onScheme);
    this.clear();
  }

  private readonly onScheme = (): void => {
    this.draw();
  };

  private clear(): void {
    this.instance?.destroy();
    this.instance = undefined;
    this.drawn = "";
    this.drawnOn = null;
  }

  /** The block as drawn: a Data metric plots its measure. */
  private effective(): ChartBlock {
    const { block } = this.props;
    const measure = measureOf(this.state.meta);
    return measure === undefined ? block : { ...block, y: measure };
  }

  /** How points are made; the metric decides for figures of Data. */
  private kind(): ChartCalculation {
    const { block } = this.props;
    return combiningFor(this.state.meta, block.aggregate) ?? block.aggregate ?? "count";
  }

  /** Slices and stacked bars show a whole: figures of Data that do not add up have none. */
  private noWhole(): boolean {
    const { chart, series } = this.props.block;
    return this.state.meta !== undefined && this.kind() !== "sum" && (isRound(chart ?? "bar") || (chart === "stacked_bar" && series !== undefined));
  }

  protected override questions(table: Table, choice: Choice): Questions | undefined {
    return chartQuestions(this.props.block, table, choice);
  }

  protected override incomplete(): boolean {
    // A plan is drawn from the loaded rows (usability review), so their cut counts.
    return (showsPlan(this.props.block) || this.whole()?.results["points"] === undefined) && super.incomplete();
  }

  /** The chart over the whole table; `undefined` when only the loaded rows are known. */
  private wholeChart(): WholeChart | undefined {
    const { env, block } = this.props;
    const whole = this.whole();
    return whole === undefined ? undefined : wholeChart(block, whole, env.locale, env.t, env.hub.colors, this.named);
  }

  private readonly named = (field: string, value: Value): string | undefined => namedValue(this.props.env, field, value);

  private data(): ChartData {
    const { env, block } = this.props;
    if (showsPlan(block)) {
      // Actual and plan from the same rows, so that both cover the same entries.
      const rows = this.filtered().rows;
      const until = env.filters.values[block.x] === undefined ? new Date() : undefined;
      const byName = env.hub.tableOf(block.source) !== undefined;
      const effective = this.effective();
      const actual = chartData(effective, rows, env.locale, env.t, this.state.rows, env.hub.colors, this.named, until, this.kind(), byName);
      // Without a limit, so that every category of the actual values finds its plan.
      const plan = chartData({ ...effective, y: block.plan ?? effective.y ?? "", limit: PLAN_CATEGORIES }, rows, env.locale, env.t, this.state.rows, env.hub.colors, this.named, until, this.kind(), byName);
      return withPlan(actual, plan, { actual: this.yLabel(), plan: fieldLabel(env.screens, block.source, block.plan ?? "") }, planLimit(block));
    }
    return (
      this.wholeChart()?.data ??
      chartData(this.effective(), this.filtered().rows, env.locale, env.t, this.state.rows, env.hub.colors, this.named, env.filters.values[block.x] === undefined ? new Date() : undefined, this.kind(), env.hub.tableOf(block.source) !== undefined)
    );
  }

  /** The format of the figures, when the app gave their field one. */
  private format(): FieldFormat | undefined {
    const { env, block } = this.props;
    return figureFormat(env.screens, this.effective().y, this.kind() === "count" ? "count" : block.aggregate);
  }

  private figureText(value: number, axis = false): string {
    const { env } = this.props;
    const format = this.format();
    return format === undefined ? formatNumber(value, env.locale) : formatNumberAs(value, format, env.locale, axis);
  }

  /** Shares need a whole: no value below zero, and at least one above. */
  private hasShares(data: ChartData): boolean {
    const values = data.sets.flatMap((set) => set.values).filter((v): v is number => v !== null);
    return values.every((v) => v >= 0) && values.some((v) => v > 0);
  }

  private config(data: ChartData, color: (name: string, fallback: string) => string, size: number): object {
    const { env, block } = this.props;
    const kind = block.chart ?? "bar";
    const round = isRound(kind);
    const split = block.series !== undefined;
    const lines = kind === "line" || kind === "area";
    const single = color("--pb-chart-1", "#0a2f4d");
    const palette = [1, 2, 3, 4, 5, 6].map((i) => color(`--pb-series-${String(i)}`, "#2b6fa8"));
    const other = color("--pb-series-other", "#7b8794");
    const surface = color("--pb-surface", "#ffffff");
    const text = color("--pb-text-muted", "#4e5967");
    const grid = color("--pb-border-subtle", "#e0e5ea");
    const slices = data.categories.map((c) => (c.slot === undefined ? other : (palette[c.slot] ?? other)));
    const planned = showsPlan(block);
    const datasets = data.sets.map((set, index) => {
      const main = split ? (set.slot === undefined ? other : (palette[set.slot % 6] ?? other)) : single;
      if (planned && index === 1) {
        // The plan: lighter and dashed, so it is told apart without colour too.
        const plan = palette[1] ?? other;
        return {
          label: set.label,
          data: set.values,
          backgroundColor: lines ? plan : faded(plan, "40"),
          borderColor: plan,
          borderWidth: 2,
          borderDash: [6, 4],
          borderRadius: kind === "bar" || kind === "horizontal_bar" ? 6 : 0,
          tension: 0,
          pointStyle: "rect",
          ...(lines ? { fill: false, pointRadius: 3 } : {}),
        };
      }
      return {
        label: split || planned ? set.label : this.yLabel(),
        data: set.values,
        backgroundColor: round ? slices : kind === "area" ? faded(main, split ? "14" : "26") : main,
        borderColor: round || kind === "stacked_bar" ? surface : main,
        borderWidth: lines ? 2 : 1,
        borderRadius: kind === "bar" || kind === "horizontal_bar" ? 6 : 0,
        // A curve between periods would swing past the values.
        tension: kind === "area" || split || block.dateGroup !== undefined ? 0 : 0.25,
        ...(kind === "area" ? { fill: "origin" } : {}),
        ...(kind === "stacked_bar" ? { borderSkipped: false } : {}),
        ...(lines && split
          ? { pointBackgroundColor: main, pointRadius: 4, pointStyle: POINTS[set.slot ?? 0] ?? "circle", borderDash: set.slot === undefined ? [1, 4] : (DASHES[set.slot] ?? []) }
          : {}),
      };
    });
    const label = { color: text, font: { size } };
    // Nobody counts half an entry.
    const whole = (block.aggregate ?? "count") === "count" && this.state.meta === undefined;
    const formatted = this.format() !== undefined;
    const ticks = formatted ? { ...label, callback: (value: number | string) => this.figureText(Number(value), true) } : label;
    const values = { beginAtZero: true, ticks: whole ? { ...label, precision: 0 } : ticks, grid: { color: grid } };
    const readout = (item: { readonly raw?: unknown; readonly label?: string; readonly dataset?: { readonly label?: string } }): string =>
      `${(round ? item.label : item.dataset?.label) ?? ""}: ${typeof item.raw === "number" ? this.figureText(item.raw) : env.t("kpi.none")}`;
    const names = { ticks: label, grid: { display: false } };
    const stacked = kind === "stacked_bar" ? { stacked: true } : {};
    return {
      type: TYPES[kind],
      data: { labels: data.categories.map((c) => c.label), datasets },
      options: {
        animation: false,
        responsive: true,
        maintainAspectRatio: false,
        locale: env.locale === "de" ? "de-DE" : "en-GB",
        ...(kind === "horizontal_bar" ? { indexAxis: "y" } : {}),
        // One readout for all data sets at the place of the pointer.
        ...(split || planned ? { interaction: { mode: "index", intersect: false, axis: kind === "horizontal_bar" ? "y" : "x" } } : {}),
        plugins: { ...(formatted ? { tooltip: { callbacks: { label: readout } } } : {}), legend: { display: round || split || planned, labels: lines && split ? { ...label, usePointStyle: true, pointStyleWidth: 32 } : label } },
        scales: round ? {} : kind === "horizontal_bar" ? { x: values, y: { ...names, ticks: { ...label, autoSkip: false } } } : { x: { ...names, ...stacked }, y: { ...values, ...stacked } },
        ...(block.drill === true
          ? {
              onClick: (_event: unknown, elements: readonly { index: number }[]) => {
                const category = this.data().categories[elements[0]?.index ?? -1];
                if (category !== undefined) this.drill(category);
              },
            }
          : {}),
      },
    };
  }

  private draw(): void {
    const library = chartLibrary();
    const canvas = this.canvas.current;
    if (library === undefined || canvas === null || this.state.status !== "ready") {
      this.clear();
      return;
    }
    const config = this.config(this.data(), (name, fallback) => cssColor(canvas, name, fallback), labelSize(canvas));
    // Functions are not part of the text, so the format they use is named next to it.
    const wanted = JSON.stringify([config, this.format() ?? null]);
    if (wanted === this.drawn && canvas === this.drawnOn) return;
    this.clear();
    this.drawn = wanted;
    this.drawnOn = canvas;
    try {
      this.instance = new library(canvas, config);
    } catch {
      // A chart that cannot be drawn (for example without canvas support)
      // still has its table.
      this.instance = undefined;
    }
  }

  private yLabel(): string {
    const { env } = this.props;
    const block = this.effective();
    const meta = this.state.meta;
    if (meta !== undefined) {
      const unit = measureColumn(meta)?.unit;
      return unit === undefined ? meta.metric.title : `${meta.metric.title} (${unit})`;
    }
    return block.y === undefined || (block.aggregate ?? "count") === "count" ? env.t("chart.count") : fieldLabel(env.screens, block.source, block.y);
  }

  private isChosen(category: Category): boolean {
    const { block, env } = this.props;
    const current = env.filters.values[block.x];
    return current !== undefined && category.choice !== undefined && JSON.stringify(current) === JSON.stringify(category.choice);
  }

  /** Filters the screen by a category; choosing it again shows all. */
  private drill(category: Category): void {
    const { block, env } = this.props;
    if (category.choice === undefined) return;
    if (this.isChosen(category)) {
      this.undrill();
      return;
    }
    env.filters.set(block.x, category.choice);
    env.announce(env.t("chart.drilled", { field: filterLabel(env, block.x), value: category.label }));
  }

  private undrill(): void {
    const { block, env } = this.props;
    env.filters.set(block.x, undefined);
    env.announce(env.t("chart.drill_cleared", { field: filterLabel(env, block.x) }));
  }

  private rowHead(category: Category): ComponentChild {
    const { block, env } = this.props;
    if (block.drill !== true || category.choice === undefined) return category.label;
    return html`<button type="button" class="pb-link" aria-pressed=${this.isChosen(category) ? "true" : "false"} aria-label=${env.t("chart.drill", { value: category.label })} onClick=${() => {
      this.drill(category);
    }}>${category.label}</button>`;
  }

  private table(data: ChartData, title: string): ComponentChild {
    const { block, env } = this.props;
    const planned = showsPlan(block);
    const split = block.series !== undefined || planned;
    const gap = (i: number): { readonly abs: string; readonly pct: string } => {
      const a = data.sets[0]?.values[i] ?? null;
      const p = data.sets[1]?.values[i] ?? null;
      if (a === null || p === null) return { abs: env.t("kpi.none"), pct: env.t("kpi.none") };
      return { abs: this.signed(a - p), pct: p === 0 ? env.t("kpi.none") : this.percent((a - p) / Math.abs(p)) };
    };
    const text = (value: number | null | undefined): string => (value === null || value === undefined ? env.t("kpi.none") : this.figureText(value));
    // Wider than its box on small screens: reachable and named, so that it can be scrolled with the keyboard.
    return html`<div class="pb-table-wrap" tabindex="0" role="region" aria-label=${env.t("chart.table_of", { title })}>
      <table role="table" class=${`pb-table pb-table-compact${data.sets.length > 1 ? " pb-table-cards" : ""}`}>
        <caption class="pb-visually-hidden">${split ? `${title}: ${this.yLabel()}` : title}</caption>
        <thead role="rowgroup"><tr role="row">
          <th scope="col" role="columnheader">${fieldLabel(env.screens, block.source, block.x)}</th>
          ${data.sets.map((set) => html`<th scope="col" role="columnheader" class="pb-num">${split ? set.label : this.yLabel()}</th>`)}
          ${planned ? html`<th scope="col" role="columnheader" class="pb-num">${env.t("chart.plan_gap")}</th><th scope="col" role="columnheader" class="pb-num">${env.t("chart.plan_gap_pct")}</th>` : null}
        </tr></thead>
        <tbody role="rowgroup">
          ${data.categories.map((category, i) => html`<tr role="row" key=${`${String(category.choice === undefined)}-${category.label}`}><th scope="row" role="rowheader">${this.rowHead(category)}</th>${data.sets.map((set) => html`<td role="cell" class="pb-num" data-label=${split ? set.label : this.yLabel()}>${text(set.values[i])}</td>`)}${planned ? html`<td role="cell" class="pb-num" data-label=${env.t("chart.plan_gap")}>${gap(i).abs}</td><td role="cell" class="pb-num" data-label=${env.t("chart.plan_gap_pct")}>${gap(i).pct}</td>` : null}</tr>`)}
        </tbody>
      </table>
    </div>`;
  }

  /** A difference with its sign, in the format of the figures. */
  private signed(value: number): string {
    const text = this.figureText(Math.abs(value));
    return value > 0 ? `+${text}` : value < 0 ? `−${text}` : text;
  }

  private percent(ratio: number): string {
    const { env } = this.props;
    const text = new Intl.NumberFormat(env.locale === "de" ? "de-DE" : "en-GB", { style: "percent", maximumFractionDigits: 1, minimumFractionDigits: 1 }).format(Math.abs(ratio));
    return ratio > 0 ? `+${text}` : ratio < 0 ? `−${text}` : text;
  }

  /** "Actual 12,500 against plan 10,000: +2,500 (+25.0 %), a change for the worse." */
  private deviationLine(data: ChartData): string | undefined {
    const { env, block } = this.props;
    if (!showsPlan(block)) return undefined;
    const better = betterOf({ better: block.better, field: block.y, label: block.title }, this.yLabel());
    // A sum over the loaded part of a longer table is no total: then only the table shows the figures.
    if (this.incomplete()) return undefined;
    const deviation = planDeviation(data, better, block.aggregate === "avg");
    if (deviation === undefined) return undefined;
    const values = {
      actual: this.figureText(deviation.actual),
      plan: this.figureText(deviation.plan),
      difference: this.signed(deviation.difference),
      percent: deviation.ratio === undefined ? env.t("kpi.none") : this.percent(deviation.ratio),
    };
    return env.t(`chart.plan_${deviation.judgement}`, values);
  }

  private summary(data: ChartData, title: string): string {
    const { block, env } = this.props;
    const points = data.sets.flatMap((set) => set.values.map((value, i) => ({ value, set: set.label, category: data.categories[i]?.label ?? "" })));
    const best = points.reduce<(typeof points)[number] | undefined>((max, p) => (p.value !== null && (max?.value ?? null) === null) || (p.value !== null && p.value > (max?.value ?? 0)) ? p : max, undefined);
    const common = { title, count: data.categories.length, max: this.figureText(best?.value ?? 0) };
    return block.series === undefined
      ? env.t("chart.summary", { ...common, max_label: best?.category ?? "" })
      : env.t("chart.summary_sets", { ...common, sets: data.sets.length, names: data.sets.map((s) => s.label).join(", "), max_label: `${best?.category ?? ""}, ${best?.set ?? ""}` });
  }

  override render(): ComponentChild {
    const { env, block } = this.props;
    const title = block.title ?? fieldLabel(env.screens, block.source, block.x);
    const field = fieldLabel(env.screens, block.source, block.x);
    const { rows, ignored } = this.filtered();
    const whole = this.wholeChart();
    const data = showsPlan(block) ? this.data() : (whole?.data ?? this.data());
    const empty = data.categories.length === 0 || data.sets.every((set) => set.values.every((v) => v === null));
    const more: string[] = [];
    let body = this.stateView();
    if (body === undefined) {
      if (data.unreadable > 0) more.push(env.t("note.unreadable", { count: formatNumber(data.unreadable, env.locale) }));
      if (empty && data.blocked) {
        body = html`<${Empty} text=${env.t("figure.not_combinable")} />`;
      } else if (empty) {
        const filteredOut = this.state.rows.length > 0 && (whole === undefined ? rows.length === 0 : Object.keys(this.whole()?.where ?? {}).length > 0);
        body = html`<${Empty} text=${data.undated > 0 && (whole !== undefined || data.undated === rows.length) ? env.t("chart.no_dates", { field }) : env.t(filteredOut ? "empty.filter" : "empty.chart")} />`;
      } else {
        if (data.undated > 0) more.push(env.t("chart.undated", { field, count: formatNumber(data.undated, env.locale) }));
        const shown = data.categories.length;
        if (data.total > shown) more.push(whole?.open === true ? env.t("chart.latest_only", { count: shown }) : env.t("chart.latest", { count: shown, total: formatNumber(data.total, env.locale) }));
        if (whole?.incomplete === true) more.push(env.t("note.groups", { count: formatNumber(MAX_GROUPS, env.locale) }));
        const noWhole = this.noWhole();
        const drawable = !noWhole && (!isRound(block.chart ?? "bar") || this.hasShares(data));
        if (data.blocked || noWhole) more.push(env.t("figure.not_combinable"));
        else if (!drawable) more.push(env.t("chart.no_shares"));
        const deviation = this.deviationLine(data);
        if (deviation !== undefined) more.unshift(deviation);
        const table = this.table(data, title);
        body =
          chartLibrary() !== undefined && drawable
            ? html`<div class=${`pb-chart-canvas${block.chart === "horizontal_bar" && shown > 12 ? (shown > 30 ? " pb-chart-tallest" : " pb-chart-tall") : ""}${block.drill === true ? " pb-chart-drill" : ""}`}><canvas ref=${this.canvas} role="img" aria-label=${this.summary(data, title)}></canvas></div>
                <details class="pb-details"><summary>${env.t("chart.table")}</summary>${table}</details>`
            : html`<p class="pb-visually-hidden">${this.summary(data, title)}</p>${table}`;
        if (block.drill === true) more.unshift(env.t("chart.drill_hint"));
      }
    }
    const chosen = env.filters.values[block.x] !== undefined && !ignored.includes(block.x);
    return html`<section class="pb-card pb-chart" aria-labelledby=${this.titleId}>
      <${env.heading(1)} class="pb-card-title" id=${this.titleId}>${title}<//>
      ${body}
      ${block.drill === true && this.state.status === "ready"
        ? html`<button type="button" class="pb-button pb-chart-reset" aria-disabled=${chosen ? undefined : "true"} onClick=${() => {
            if (chosen) this.undrill();
          }}>${env.t("chart.drill_clear")}</button>`
        : null}
      ${this.notes(ignored, more)}
      ${this.dataFacts()}
    </section>`;
  }
}
