/** Heading, text and key-figure blocks. */
import type { ComponentChild } from "preact";

import type { HeadingBlock, KpiAggregate, KpiBlock, KpiCompare, KpiSpark, TextBlock } from "../types.js";
import { combine, combiningFor, measureColumn, type Combining, type Figure } from "./combine.js";
import { html, uid, type Env } from "./env.js";
import { applyFilters, filterLabel } from "./filter.js";
import { aggregate, formatKpi, formatNumber, formatPercentChange, isUnreadable, tidy, type DataRow } from "./format.js";
import { ArrowMark, ToneMark } from "./marks.js";
import { cellDate, fitsPeriod, periodLabel, periodStart, samePointBefore, shiftPeriod } from "./periods.js";
import { measureOf, SourceBlock, type SourceState } from "./source-block.js";

export function Heading({ block, env }: { block: HeadingBlock; env: Env }): ComponentChild {
  const level = block.level ?? 2;
  return html`<${env.heading(level)} class=${`pb-heading pb-heading-${String(level)}`}>${block.text}<//>`;
}

/** Plain text: blank lines separate paragraphs, single line breaks are kept. */
export function Text({ block }: { block: TextBlock; env: Env }): ComponentChild {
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

/**
 * The current calendar period up to `now` against the previous one up to the
 * same point in time. Days without a time count in full on both sides, so for
 * the period "day" the two sides are not comparable (`wholeDays`).
 */
export function compareValuesOf(rows: readonly DataRow[], kind: KpiCalculation, field: string | undefined, compare: KpiCompare, now: Date): Comparison {
  const start = periodStart(now, compare.period);
  const before = shiftPeriod(start, compare.period, -1);
  const until = samePointBefore(now, compare.period);
  const current: DataRow[] = [];
  const previous: DataRow[] = [];
  let dated = 0;
  let wholeMonths = false;
  let wholeDays = false;
  for (const row of rows) {
    const date = cellDate(row[compare.field]);
    if (date === undefined || !fitsPeriod(date.grain, compare.period)) continue;
    dated += 1;
    if (date.grain === "month") wholeMonths = true;
    if (date.grain === "day" && compare.period === "day") wholeDays = true;
    if (date.start >= start && date.start <= now) current.push(row);
    else if (date.start >= before && date.start <= until) previous.push(row);
  }
  if (dated === 0) return { kind: "no_dates" };
  if (previous.length === 0) return { kind: "no_previous" };
  const old = figureOf(previous, kind, field);
  const recent = figureOf(current, kind, field);
  if (old.blocked || recent.blocked) return { kind: "not_combinable" };
  if (old.value === undefined) return { kind: "no_previous" };
  // Nothing has happened yet in this period: a sum of nothing is 0, an average of nothing is no value.
  const value = current.length === 0 && addsUp(kind) ? 0 : recent.value;
  return value === undefined ? { kind: "no_current" } : { kind: "values", current: value, previous: old.value, wholeMonths, wholeDays };
}

export interface SparkPoint {
  readonly label: string;
  readonly value: number | undefined;
  /** The period holds several groups that cannot become one figure. */
  readonly blocked?: boolean;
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
  const current = periodStart(now, spark.period);
  const starts = Array.from({ length: SPARK_POINTS }, (_, i) => shiftPeriod(current, spark.period, i - SPARK_POINTS + 1));
  const first = starts.findIndex((start) => groups.has(start.getTime()));
  return first < 0
    ? []
    : starts.slice(first).map((start) => {
        const group = groups.get(start.getTime());
        const figure = group === undefined ? { value: addsUp(kind) ? 0 : undefined, blocked: false } : figureOf(group, kind, field);
        return { label: periodLabel(start, spark.period, env.locale, env.t), value: figure.value, ...(figure.blocked ? { blocked: true } : {}) };
      });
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

export class Kpi extends SourceBlock<KpiBlock> {
  override state: SourceState = { status: "loading", rows: [], error: undefined };
  private readonly labelId = uid("kpi");
  private unregister: (() => void) | undefined;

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

  private text(value: number): string {
    const { block, env } = this.props;
    return formatKpi(value, block.format ?? "number", block.unit ?? measureColumn(this.state.meta)?.unit, env.locale);
  }

  private figure(): Figure {
    // One answer with several lists is not one entry.
    if (this.state.unclear === true) return { value: undefined, blocked: false };
    return figureOf(this.filtered().rows, this.kind(), this.field());
  }

  /**
   * Rows for the comparison and the trend: they name their periods themselves,
   * so a filter on their own date field does not cut the period before away.
   */
  private rowsOver(dateField: string): readonly DataRow[] {
    const values = Object.fromEntries(Object.entries(this.props.env.filters.values).filter(([field]) => field !== dateField));
    return applyFilters(this.state.rows, values).rows;
  }

  /** The change in words, and the two values behind it. */
  private change(compare: KpiCompare): { direction: "up" | "down" | "same" | undefined; good: boolean; text: string; detail: string | undefined; note: string | undefined } {
    const { block, env } = this.props;
    const { t } = env;
    const result = compareValuesOf(this.rowsOver(compare.field), this.kind(), this.field(), compare, new Date());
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
    const signed = `${difference > 0 ? "+" : "−"}${this.text(Math.abs(difference))}`;
    // A share changes by points; a change from 0 has no percentage.
    const points = Math.round(tidy(Math.abs(difference) * 100) * 100) / 100;
    const change =
      block.format === "percent"
        ? points === 0
          ? undefined
          : t("kpi.points", { points: `${difference > 0 ? "+" : "−"}${formatNumber(points, env.locale)}` })
        : previous === 0
          ? signed
          : formatPercentChange(difference / Math.abs(previous), env.locale);
    if (change === undefined) return { direction: "same", good: false, text: about(block.format === "percent" ? t("kpi.almost") : `${t("kpi.almost")} (${signed})`), detail, note };
    const up = difference > 0;
    const good = up === ((block.better ?? "up") === "up");
    return { direction: up ? "up" : "down", good, text: about(t(`kpi.${up ? "up" : "down"}_${good ? "good" : "bad"}`, { change })), detail, note };
  }

  private target(value: number | undefined, target: number): { met: boolean | undefined; text: string; share: number | undefined } {
    const { block, env } = this.props;
    const shown = this.text(target);
    if (value === undefined) return { met: undefined, text: env.t("kpi.target_none", { target: shown }), share: undefined };
    const gap = this.text(Math.abs(tidy(target - value)));
    if ((block.better ?? "up") === "down") {
      const met = value <= target;
      return { met, text: env.t(met ? "kpi.target_kept" : "kpi.target_over", { target: shown, gap }), share: undefined };
    }
    if (value >= target) return { met: true, text: env.t("kpi.target_reached", { target: shown }), share: target > 0 ? 1 : undefined };
    if (target <= 0 || value < 0) return { met: false, text: env.t("kpi.target_missing_plain", { target: shown, gap }), share: undefined };
    // Rounded down: 99.9 % must not read as 100 %. Without the noise of binary fractions 29 of 100 is 29 %.
    const share = Math.floor(tidy((value / target) * 100)) / 100;
    return { met: false, text: env.t("kpi.target_missing", { target: shown, gap, share: formatKpi(share, "percent", undefined, env.locale) }), share };
  }

  private read(): string | undefined {
    if (this.state.status !== "ready") return undefined;
    const { block } = this.props;
    const { value, blocked } = this.figure();
    if (blocked) return `${block.label}: ${this.props.env.t("figure.not_combinable")}`;
    if (value === undefined) return undefined;
    const parts = [`${block.label}: ${this.text(value)}.`];
    if (block.target !== undefined) parts.push(`${this.target(value, block.target).text}.`);
    if (this.state.rows.length === 0) parts.push(this.props.env.t("empty.rows"));
    else if (block.compare !== undefined && this.state.cut !== true) {
      const { text, detail } = this.change(block.compare);
      parts.push(detail === undefined ? text : `${text}. ${detail}`);
    }
    if (this.state.cut === true) parts.push(this.cutText());
    return parts.join(" ");
  }

  private spark(spark: KpiSpark): ComponentChild {
    const { env } = this.props;
    const points = sparkPoints(this.rowsOver(spark.field), this.kind(), this.field(), spark, new Date(), env);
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
    const periods = this.state.rows.length > 0 && this.state.cut !== true;
    const change = block.compare === undefined || !periods ? undefined : this.change(block.compare);
    return html`${blocked ? html`<p class="pb-state">${env.t("figure.not_combinable")}</p>` : html`<p class="pb-kpi-value">${value === undefined ? env.t("kpi.none") : this.text(value)}</p>`}
      ${target === undefined
        ? null
        : html`<div class="pb-kpi-target">
            <p class="pb-kpi-line">${target.met === undefined ? null : html`<${ToneMark} tone=${target.met ? "good" : "warn"} />`}<span>${target.text}</span></p>
            ${target.share === undefined ? null : html`<progress class="pb-progress" max="1" value=${target.share} aria-label=${target.text}></progress>`}
          </div>`}
      ${change === undefined
        ? null
        : html`<div class="pb-kpi-compare">
            <p class=${`pb-kpi-line${change.direction === "up" || change.direction === "down" ? (change.good ? " pb-kpi-good" : " pb-kpi-bad") : ""}`}>
              ${change.direction === undefined ? null : html`<${ArrowMark} direction=${change.direction} />`}<span>${change.text}</span>
            </p>
            ${change.detail === undefined ? null : html`<p class="pb-kpi-detail">${change.detail}</p>`}
            ${change.note === undefined ? null : html`<p class="pb-kpi-detail">${change.note}</p>`}
          </div>`}
      ${block.spark === undefined || !periods ? null : this.spark(block.spark)}
      ${this.state.rows.length === 0 ? this.nothingYet() : null}
      ${this.state.cut === true && (block.compare !== undefined || block.spark !== undefined) ? html`<p class="pb-kpi-detail">${env.t("kpi.cut")}</p>` : null}`;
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
    const count = this.kind() === "count" || field === undefined ? 0 : rows.filter((row) => isUnreadable(row[field])).length;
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
