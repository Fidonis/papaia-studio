/** Heading, text and key-figure blocks. */
import type { ComponentChild } from "preact";

import type { StoreAggregateQuery } from "@papaia-studio/sdk";

import { betterOf, type Better } from "../better.js";
import type { FieldFormat, HeadingBlock, KpiAggregate, KpiBlock, KpiCompare, KpiSpark, Period, Table, TextBlock } from "../types.js";
import { combine, combiningFor, measureColumn, type Combining, type Figure } from "./combine.js";
import { figureFormat, html, tableOfSource, uid, type Env, type FilterValues } from "./env.js";
import { applyFilters, filterLabel } from "./filter.js";
import { aggregate, formatKpi, formatNumber, formatNumberAs, formatPercentChange, isUnreadable, tidy, type DataRow } from "./format.js";
import { ArrowMark, ToneMark } from "./marks.js";
import { cellDate, fitsPeriod, periodLabel, periodStart, samePointBefore, shiftPeriod } from "./periods.js";
import { measureOf, SourceBlock, type SourceState } from "./source-block.js";
import { between, chosen, columnOf, figureOfGroup, isDateColumn, isNumberColumn, question, without, type Choice, type Questions, type Whole } from "./whole.js";

export function Heading({ block, env }: { block: HeadingBlock; env: Env }): ComponentChild {
  const level = block.level ?? 2;
  return html`<${env.heading(level)} class=${`pb-heading pb-heading-${String(level)}`}>${block.text}<//>`;
}

/** Plain text: blank lines separate paragraphs, single line breaks are kept. */
export function Text({ block }: { block: TextBlock }): ComponentChild {
  const paragraphs = block.text
    .split(/\n\s*\n/u)
    .map((p) => p.trim())
    .filter((p) => p !== "");
  return html`<div class="pb-text">${paragraphs.map((p) => html`<p>${p}</p>`)}</div>`;
}

/** Points of the trend line, the current period included. */
const SPARK_POINTS = 12;

export type Comparison =
  /** Why there is nothing to compare: no fitting dates, nothing now, nothing before. */
  | { readonly kind: "no_dates" | "no_current" | "no_previous" | "not_combinable" }
  | {
      readonly kind: "values";
      readonly current: number;
      readonly previous: number;
      /** The data only name months. */
      readonly wholeMonths: boolean;
      /** The data only name days: today so far stands next to the whole of yesterday. */
      readonly wholeDays: boolean;
    };

/** How a figure is made from rows: as the block says, or as the figures of a Data metric may be combined. */
export type KpiCalculation = KpiAggregate | { readonly groups: Combining };

/** One figure from rows; `blocked` when groups of a Data metric cannot become one. */
export function figureOf(rows: readonly DataRow[], kind: KpiCalculation, field: string | undefined): Figure {
  return typeof kind === "object" ? combine(rows, kind.groups, field) : { value: aggregate(rows, kind, field), blocked: false };
}

/** Whether a period without rows has the value 0: nothing happened, nothing was added. */
function addsUp(kind: KpiCalculation): boolean {
  return typeof kind === "object" ? kind.groups === "sum" : kind === "sum" || kind === "count";
}

/** One side of a comparison: how many entries, and their figure. */
interface Side {
  readonly rows: number;
  readonly figure: Figure;
}

/** What two periods say about each other; the same rules for loaded rows and for figures over a whole table. */
function comparisonOf(dated: boolean, current: Side, previous: Side, kind: KpiCalculation, wholeMonths: boolean, wholeDays: boolean): Comparison {
  if (!dated) return { kind: "no_dates" };
  if (previous.rows === 0) return { kind: "no_previous" };
  if (previous.figure.blocked || current.figure.blocked) return { kind: "not_combinable" };
  if (previous.figure.value === undefined) return { kind: "no_previous" };
  // Nothing has happened yet in this period: a sum of nothing is 0, an average of nothing is no value.
  const value = current.rows === 0 && addsUp(kind) ? 0 : current.figure.value;
  return value === undefined ? { kind: "no_current" } : { kind: "values", current: value, previous: previous.figure.value, wholeMonths, wholeDays };
}

/** The two sides of a comparison: from when to when, both ends included. */
function comparedPeriods(period: Period, now: Date): { readonly start: Date; readonly before: Date; readonly until: Date } {
  const start = periodStart(now, period);
  return { start, before: shiftPeriod(start, period, -1), until: samePointBefore(now, period) };
}

/**
 * The current calendar period up to `now` against the previous one up to the
 * same point in time. Days without a time count in full on both sides, so for
 * the period "day" the two sides are not comparable (`wholeDays`).
 */
export function compareValuesOf(rows: readonly DataRow[], kind: KpiCalculation, field: string | undefined, compare: KpiCompare, now: Date): Comparison {
  const { start, before, until } = comparedPeriods(compare.period, now);
  const current: DataRow[] = [];
  const previous: DataRow[] = [];
  let dated = false;
  let wholeMonths = false;
  let wholeDays = false;
  for (const row of rows) {
    const date = cellDate(row[compare.field]);
    if (date === undefined || !fitsPeriod(date.grain, compare.period)) continue;
    dated = true;
    if (date.grain === "month") wholeMonths = true;
    if (date.grain === "day" && compare.period === "day") wholeDays = true;
    if (date.start >= start && date.start <= now) current.push(row);
    else if (date.start >= before && date.start <= until) previous.push(row);
  }
  const side = (part: readonly DataRow[]): Side => ({ rows: part.length, figure: figureOf(part, kind, field) });
  return comparisonOf(dated, side(current), side(previous), kind, wholeMonths, wholeDays);
}

export interface SparkPoint {
  readonly label: string;
  readonly value: number | undefined;
  /** The period holds several groups that cannot become one figure. */
  readonly blocked?: boolean;
}

/** Starts of the periods a trend shows, the current one last. */
function sparkStarts(period: Period, now: Date): Date[] {
  const current = periodStart(now, period);
  return Array.from({ length: SPARK_POINTS }, (_, i) => shiftPeriod(current, period, i - SPARK_POINTS + 1));
}

/** The points of a trend from the figures of the periods that have entries, by their start. */
function pointsOf(figures: ReadonlyMap<number, Figure>, kind: KpiCalculation, spark: KpiSpark, now: Date, env: Pick<Env, "locale" | "t">): SparkPoint[] {
  const starts = sparkStarts(spark.period, now);
  const first = starts.findIndex((start) => figures.has(start.getTime()));
  return first < 0
    ? []
    : starts.slice(first).map((start) => {
        const figure = figures.get(start.getTime()) ?? { value: addsUp(kind) ? 0 : undefined, blocked: false };
        return { label: periodLabel(start, spark.period, env.locale, env.t), value: figure.value, ...(figure.blocked ? { blocked: true } : {}) };
      });
}

/** One value per period up to now, from the first period with data on, at most 12. */
export function sparkPoints(rows: readonly DataRow[], kind: KpiCalculation, field: string | undefined, spark: KpiSpark, now: Date, env: Pick<Env, "locale" | "t">): SparkPoint[] {
  const groups = new Map<number, DataRow[]>();
  for (const row of rows) {
    const date = cellDate(row[spark.field]);
    if (date === undefined || !fitsPeriod(date.grain, spark.period) || date.start > now) continue;
    const start = periodStart(date.start, spark.period).getTime();
    const group = groups.get(start);
    if (group === undefined) groups.set(start, [row]);
    else group.push(row);
  }
  return pointsOf(new Map([...groups].map(([start, group]) => [start, figureOf(group, kind, field)])), kind, spark, now, env);
}

/** What a key figure asks about a whole table; `undefined` when the platform cannot answer it. */
export function kpiQuestions(block: KpiBlock, table: Table, values: FilterValues, choice: Choice, now: Date): Questions | undefined {
  const kind = block.aggregate ?? "count";
  const number = kind === "count" ? undefined : block.field;
  if (kind !== "count" && !isNumberColumn(columnOf(table, number))) return undefined;
  const asked: Record<string, StoreAggregateQuery> = { all: question(choice.where, number) };
  if (block.compare !== undefined) {
    const { field, period } = block.compare;
    const column = columnOf(table, field);
    // Comparison and trend name their periods themselves, whatever the filter on their own date says.
    const others = chosen(without(values, field), table, now);
    if (!isDateColumn(column) || others === undefined) return undefined;
    const { start, before, until } = comparedPeriods(period, now);
    asked["dated"] = question({ ...others.where, [field]: { is_null: false } }, undefined);
    asked["current"] = question({ ...others.where, [field]: between(column, start, now) }, number);
    asked["previous"] = question({ ...others.where, [field]: between(column, before, until) }, number);
  }
  if (block.spark !== undefined) {
    const { field, period } = block.spark;
    const column = columnOf(table, field);
    const others = chosen(without(values, field), table, now);
    if (!isDateColumn(column) || others === undefined) return undefined;
    asked["trend"] = question({ ...others.where, [field]: between(column, sparkStarts(period, now)[0] ?? now, now) }, number, [{ column: field, period }], SPARK_POINTS);
  }
  return asked;
}

/** The value over the whole table. */
export function wholeFigure(whole: Whole, kind: KpiAggregate): Figure | undefined {
  const all = whole.results["all"]?.total;
  return all === undefined ? undefined : { value: figureOfGroup(all, kind), blocked: false };
}

/** The comparison over the whole table, by the rules of `compareValuesOf`. */
export function wholeComparison(whole: Whole, kind: KpiAggregate, compare: KpiCompare, table: Table): Comparison | undefined {
  const { dated, current, previous } = whole.results;
  if (dated === undefined || current === undefined || previous === undefined) return undefined;
  const side = ({ total }: typeof current): Side => ({ rows: total.rows, figure: { value: figureOfGroup(total, kind), blocked: false } });
  return comparisonOf(dated.total.rows > 0, side(current), side(previous), kind, false, compare.period === "day" && columnOf(table, compare.field)?.type === "date");
}

/** The trend over the whole table, by the rules of `sparkPoints`. */
export function wholeTrend(whole: Whole, kind: KpiAggregate, spark: KpiSpark, env: Pick<Env, "locale" | "t">): SparkPoint[] | undefined {
  const trend = whole.results["trend"];
  if (trend === undefined) return undefined;
  const figures = new Map<number, Figure>();
  for (const group of trend.groups) {
    const start = cellDate(group.keys[0])?.start;
    if (start !== undefined) figures.set(start.getTime(), { value: figureOfGroup(group, kind), blocked: false });
  }
  return pointsOf(figures, kind, spark, whole.now, env);
}

const SPARK_WIDTH = 160;
const SPARK_HEIGHT = 36;
const SPARK_EDGE = 5;

/** Line segments between the points; a period without a value interrupts the line. */
export function sparkPath(values: readonly (number | undefined)[]): { path: string; last: readonly [number, number] | undefined } {
  const known = values.filter((v): v is number => v !== undefined);
  const low = known.reduce((a, b) => Math.min(a, b), known[0] ?? 0);
  const high = known.reduce((a, b) => Math.max(a, b), known[0] ?? 0);
  const round = (n: number): number => Math.round(n * 10) / 10;
  const at = (value: number, i: number): readonly [number, number] => [
    round(SPARK_EDGE + (values.length < 2 ? 0.5 : i / (values.length - 1)) * (SPARK_WIDTH - 2 * SPARK_EDGE)),
    round(high === low ? SPARK_HEIGHT / 2 : SPARK_HEIGHT - SPARK_EDGE - ((value - low) / (high - low)) * (SPARK_HEIGHT - 2 * SPARK_EDGE)),
  ];
  let path = "";
  let last: readonly [number, number] | undefined;
  values.forEach((value, i) => {
    if (value === undefined) return;
    last = at(value, i);
    path += `${i === 0 || values[i - 1] === undefined ? "M" : "L"}${String(last[0])} ${String(last[1])}`;
  });
  return { path, last };
}

/** The large figure; a long one gets smaller instead of breaking off its unit (blocks.css). */
function valueLine(text: string): ComponentChild {
  return html`<div class="pb-kpi-figure"><p class="pb-kpi-value" style=${{ "--pb-kpi-length": text.length }}>${text}</p></div>`;
}

export class Kpi extends SourceBlock<KpiBlock> {
  override state: SourceState = { status: "loading", rows: [], error: undefined };
  private readonly labelId = uid("kpi");
  private unregister: (() => void) | undefined;
  protected override readonly lists = false;

  override componentDidMount(): void {
    super.componentDidMount();
    this.unregister = this.props.env.voice.register(this.props.block.id, { read: () => this.read() });
  }

  override componentWillUnmount(): void {
    super.componentWillUnmount();
    this.unregister?.();
  }

  /** A Data metric is one measure, and the metric says whether its groups become one figure. */
  private kind(): KpiCalculation {
    const { block } = this.props;
    const groups = combiningFor(this.state.meta, block.aggregate);
    return groups === undefined ? (block.aggregate ?? "count") : { groups };
  }

  private field(): string | undefined {
    return measureOf(this.state.meta) ?? this.props.block.field;
  }

  protected override questions(table: Table, choice: Choice, now: Date): Questions | undefined {
    return kpiQuestions(this.props.block, table, this.props.env.filters.values, choice, now);
  }

  protected override incomplete(): boolean {
    return this.whole() === undefined && super.incomplete();
  }

  /** The format of the field, where the key figure has none of its own. */
  private format(): FieldFormat | undefined {
    const { block, env } = this.props;
    if (block.format !== undefined || block.unit !== undefined) return undefined;
    const format = figureFormat(env.screens, this.field(), this.kind() === "count" ? "count" : block.aggregate);
    const unit = measureColumn(this.state.meta)?.unit;
    return format !== undefined && unit !== undefined && format.unit === undefined && (format.kind === "number" || format.kind === "integer") ? { ...format, unit } : format;
  }

  /** Whether the figure is a share: it changes by points. */
  private isShare(): boolean {
    return (this.props.block.format ?? this.format()?.kind) === "percent";
  }

  private text(value: number): string {
    const { block, env } = this.props;
    const format = this.format();
    if (format !== undefined) return formatNumberAs(value, format, env.locale);
    return formatKpi(value, block.format ?? "number", block.unit ?? measureColumn(this.state.meta)?.unit, env.locale);
  }

  private figure(): Figure {
    // One answer with several lists is not one entry.
    if (this.state.unclear === true) return { value: undefined, blocked: false };
    const whole = this.whole();
    const all = whole === undefined ? undefined : wholeFigure(whole, this.props.block.aggregate ?? "count");
    if (all !== undefined) return all;
    return figureOf(this.filtered().rows, this.kind(), this.field());
  }

  /**
   * Rows for the comparison and the trend: they name their periods themselves,
   * so a filter on their own date field does not cut the period before away.
   */
  private rowsOver(dateField: string): readonly DataRow[] {
    return applyFilters(this.state.rows, without(this.props.env.filters.values, dateField)).rows;
  }

  private comparison(compare: KpiCompare): Comparison {
    const { block, env } = this.props;
    const whole = this.whole();
    const table = tableOfSource(env.screens, block.source);
    const known = whole === undefined || table === undefined ? undefined : wholeComparison(whole, block.aggregate ?? "count", compare, table);
    return known ?? compareValuesOf(this.rowsOver(compare.field), this.kind(), this.field(), compare, new Date());
  }

  private trend(spark: KpiSpark): SparkPoint[] {
    const { block, env } = this.props;
    const whole = this.whole();
    const known = whole === undefined ? undefined : wholeTrend(whole, block.aggregate ?? "count", spark, env);
    return known ?? sparkPoints(this.rowsOver(spark.field), this.kind(), this.field(), spark, new Date(), env);
  }

  /** The change in words, and the two values behind it. */
  private change(compare: KpiCompare): { direction: "up" | "down" | "same" | undefined; good: boolean | undefined; text: string; detail: string | undefined; note: string | undefined } {
    const { env } = this.props;
    const { t } = env;
    const result = this.comparison(compare);
    if (result.kind !== "values") {
      const text =
        result.kind === "not_combinable" ? t("figure.not_combinable") : result.kind === "no_dates" ? t("kpi.no_dates", { field: filterLabel(env, compare.field) }) : t(result.kind === "no_current" ? "kpi.no_current" : "kpi.no_comparison");
      return { direction: undefined, good: false, text, detail: undefined, note: undefined };
    }
    const { current, previous } = result;
    const difference = tidy(current - previous);
    const detail = `${t(`kpi.now.${compare.period}`)}: ${this.text(current)}. ${t(result.wholeDays ? "kpi.before.whole_day" : `kpi.before.${compare.period}`)}: ${this.text(previous)}.`;
    if (result.wholeDays) return { direction: undefined, good: false, text: t("kpi.whole_days"), detail, note: undefined };
    const note = result.wholeMonths ? t("kpi.whole_months") : undefined;
    // The large figure counts everything; the change is about this period only, so it says so first.
    const about = (text: string): string => t("kpi.about", { period: t(`kpi.now.${compare.period}`), change: text });
    if (difference === 0) return { direction: "same", good: false, text: about(t("kpi.unchanged")), detail, note };
    const size = this.text(Math.abs(difference));
    const signed = `${difference > 0 ? "+" : "−"}${size}`;
    // A share changes by points; a change from 0 has no percentage.
    const points = Math.round(tidy(Math.abs(difference) * 100) * 100) / 100;
    const change =
      this.isShare()
        ? points === 0
          ? undefined
          : t("kpi.points", { points: formatNumber(points, env.locale) })
        : previous === 0
          ? size
          : formatPercentChange(difference / Math.abs(previous), env.locale);
    if (change === undefined) return { direction: "same", good: false, text: about(this.isShare() ? t("kpi.almost") : `${t("kpi.almost")} (${signed})`), detail, note };
    const up = difference > 0;
    const better = this.better();
    // Neutral: higher or lower, without calling it better or worse (costs, for example).
    if (better === "neutral") return { direction: up ? "up" : "down", good: undefined, text: about(t(`kpi.${up ? "up" : "down"}_neutral`, { change })), detail, note };
    const good = up === (better === "up");
    return { direction: up ? "up" : "down", good, text: about(t(`kpi.${up ? "up" : "down"}_${good ? "good" : "bad"}`, { change })), detail, note };
  }

  /** The direction this figure is judged by; the label of its column counts like its name. */
  private better(): Better {
    const { block, env } = this.props;
    const column = block.field === undefined ? undefined : tableOfSource(env.screens, block.source)?.columns.find((c) => c.name === block.field);
    return betterOf(block, column?.label);
  }

  private target(value: number | undefined, target: number): { met: boolean | undefined; text: string; share: number | undefined } {
    const { env } = this.props;
    const shown = this.text(target);
    if (value === undefined) return { met: undefined, text: env.t("kpi.target_none", { target: shown }), share: undefined };
    const gap = this.text(Math.abs(tidy(target - value)));
    const better = this.better();
    if (better === "neutral") {
      const side = tidy(value - target);
      return { met: undefined, text: env.t(side === 0 ? "kpi.target_equal" : side > 0 ? "kpi.target_above" : "kpi.target_below", { target: shown, gap }), share: undefined };
    }
    if (better === "down") {
      const met = value <= target;
      return { met, text: env.t(met ? "kpi.target_kept" : "kpi.target_over", { target: shown, gap }), share: undefined };
    }
    if (value >= target) return { met: true, text: env.t("kpi.target_reached", { target: shown }), share: target > 0 ? 1 : undefined };
    if (target <= 0 || value < 0) return { met: false, text: env.t("kpi.target_missing_plain", { target: shown, gap }), share: undefined };
    // Rounded down: 99.9 % must not read as 100 %. Without the noise of binary fractions 29 of 100 is 29 %.
    const share = Math.floor(tidy((value / target) * 100)) / 100;
    return { met: false, text: env.t("kpi.target_missing", { target: shown, gap, share: formatKpi(share, "percent", undefined, env.locale) }), share };
  }

  /** There are entries, but the filter of the page leaves none. */
  private nothingMatches(): boolean {
    return this.state.rows.length > 0 && !this.incomplete() && (this.whole()?.results["all"]?.total.rows ?? this.filtered().rows.length) === 0;
  }

  private read(): string | undefined {
    if (this.state.status !== "ready" || this.waiting()) return undefined;
    const { block } = this.props;
    const { value, blocked } = this.figure();
    if (blocked) return `${block.label}: ${this.props.env.t("figure.not_combinable")}`;
    if (value === undefined) return this.nothingMatches() ? `${block.label}: ${this.props.env.t("empty.filter")}` : undefined;
    const parts = [`${block.label}: ${this.text(value)}.`];
    if (block.target !== undefined) parts.push(`${this.target(value, block.target).text}.`);
    if (this.state.rows.length === 0) parts.push(this.props.env.t("empty.rows"));
    else if (this.nothingMatches()) parts.push(this.props.env.t("empty.filter"));
    else if (block.compare !== undefined && !this.incomplete()) {
      const { text, detail } = this.change(block.compare);
      parts.push(detail === undefined ? text : `${text}. ${detail}`);
    }
    if (this.incomplete()) parts.push(this.cutText());
    return parts.join(" ");
  }

  private spark(spark: KpiSpark): ComponentChild {
    const { env } = this.props;
    const points = this.trend(spark);
    if (points.some((p) => p.blocked === true)) return html`<p class="pb-kpi-detail">${env.t("figure.not_combinable")}</p>`;
    if (points.filter((p) => p.value !== undefined).length < 2) return html`<p class="pb-kpi-detail">${env.t("kpi.spark_none")}</p>`;
    const { path, last } = sparkPath(points.map((p) => p.value));
    const label = env.t("kpi.spark", {
      count: points.length,
      period: env.t(`period.name.${spark.period}`),
      points: points.map((p) => `${p.label}: ${p.value === undefined ? env.t("kpi.gap") : this.text(p.value)}`).join("; "),
    });
    return html`<svg class="pb-spark" viewBox=${`0 0 ${String(SPARK_WIDTH)} ${String(SPARK_HEIGHT)}`} role="img" aria-label=${label} focusable="false">
      <path class="pb-spark-line" d=${path} />
      ${last === undefined ? null : html`<circle class="pb-spark-end" cx=${last[0]} cy=${last[1]} r="4" />`}
    </svg>`;
  }

  private body(): ComponentChild {
    const { block, env } = this.props;
    const { value, blocked } = this.figure();
    const target = block.target === undefined ? undefined : this.target(value, block.target);
    // Nothing recorded yet, or only a part of the rows: neither says anything about periods.
    const unmatched = this.nothingMatches();
    const periods = this.state.rows.length > 0 && !this.incomplete() && !unmatched;
    const change = block.compare === undefined || !periods ? undefined : this.change(block.compare);
    return html`${blocked ? html`<p class="pb-state">${env.t("figure.not_combinable")}</p>` : valueLine(value === undefined ? env.t("kpi.none") : this.text(value))}
      ${target === undefined
        ? null
        : html`<div class="pb-kpi-target">
            <p class="pb-kpi-line">${target.met === undefined ? null : html`<${ToneMark} tone=${target.met ? "good" : "warn"} />`}<span>${target.text}</span></p>
            ${target.share === undefined ? null : html`<progress class="pb-progress" max="1" value=${target.share} aria-label=${target.text}></progress>`}
          </div>`}
      ${change === undefined
        ? null
        : html`<div class="pb-kpi-compare">
            <p class=${`pb-kpi-line${(change.direction === "up" || change.direction === "down") && change.good !== undefined ? (change.good ? " pb-kpi-good" : " pb-kpi-bad") : ""}`}>
              ${change.direction === undefined ? null : html`<${ArrowMark} direction=${change.direction} />`}<span>${change.text}</span>
            </p>
            ${change.detail === undefined ? null : html`<p class="pb-kpi-detail">${change.detail}</p>`}
            ${change.note === undefined ? null : html`<p class="pb-kpi-detail">${change.note}</p>`}
          </div>`}
      ${block.spark === undefined || !periods ? null : this.spark(block.spark)}
      ${this.state.rows.length === 0 ? this.nothingYet() : null}
      ${unmatched ? html`<p class="pb-kpi-detail">${env.t("empty.filter")}</p>` : null}
      ${this.incomplete() && (block.compare !== undefined || block.spark !== undefined) ? html`<p class="pb-kpi-detail">${env.t("kpi.cut")}</p>` : null}`;
  }

  /** The source has no rows at all: say so, and where entries come from when the app has a form for them. */
  private nothingYet(): ComponentChild {
    const { block, env } = this.props;
    const table = env.hub.tableOf(block.source);
    const screen = table === undefined ? undefined : env.screens.screens.find((s) => s.blocks.some((b) => b.type === "form" && b.table === table));
    return html`<p class="pb-kpi-detail">${env.t("empty.rows")}</p>
      ${screen === undefined || screen.id === env.screenId
        ? null
        : html`<button type="button" class="pb-link" onClick=${() => {
            env.voice.dispatch({ kind: "screen", screen: screen.id });
          }}>${env.t("empty.add", { screen: screen.title })}</button>`}`;
  }

  /** Cells that should be numbers and are not; they are missing in the figure. */
  private unreadable(rows: readonly DataRow[]): string[] {
    const { env } = this.props;
    const field = this.field();
    const count = this.kind() === "count" || field === undefined || this.whole() !== undefined ? 0 : rows.filter((row) => isUnreadable(row[field])).length;
    return count === 0 ? [] : [env.t("note.unreadable", { count: formatNumber(count, env.locale) })];
  }

  override render(): ComponentChild {
    const { block, env } = this.props;
    const { rows, ignored } = this.filtered();
    return html`<section class="pb-card pb-kpi" aria-labelledby=${this.labelId}>
      <${env.heading(1)} class="pb-kpi-label" id=${this.labelId}>${block.label}<//>
      ${this.stateView() ?? this.body()}
      ${this.notes(ignored, this.unreadable(rows))}
      ${this.dataFacts()}
    </section>`;
  }
}
