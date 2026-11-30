/**
 * Chart block: Chart.js (vetted, loaded by the page as a classic script that
 * sets the global `Chart`) on a canvas, always with the same figures as a
 * table. Without Chart.js the table is shown on its own.
 */
import { createRef, type ComponentChild } from "preact";

import type { ChartBlock } from "../types.js";
import { fieldLabel, html, uid } from "./env.js";
import { compareValues, formatCategory, formatNumber, isDateLike, toNumber, type DataRow, type Value } from "./format.js";
import type { Locale, Translate } from "./i18n.js";
import { Empty, measureOf, SourceBlock, type SourceState } from "./source-block.js";

interface ChartInstance {
  destroy(): void;
}
type ChartConstructor = new (canvas: HTMLCanvasElement, config: object) => ChartInstance;

/** Chart.js as set by `vendor/chart.js@4.4.4/chart.umd.js`, if the page loaded it. */
export function chartLibrary(): ChartConstructor | undefined {
  const candidate = (globalThis as { Chart?: unknown }).Chart;
  return typeof candidate === "function" ? (candidate as ChartConstructor) : undefined;
}

/** At most this many categories; the rest is summed up as "other". */
const MAX_CATEGORIES = 12;

export interface Series {
  readonly labels: string[];
  readonly values: number[];
}

/** Groups rows by `x` and aggregates `y` (or counts rows). */
export function series(block: ChartBlock, rows: readonly DataRow[], locale: Locale, t: Translate): Series {
  const kind = block.aggregate ?? "count";
  const groups = new Map<string, { raw: Value; sum: number; n: number }>();
  for (const row of rows) {
    const raw = row[block.x];
    const key = raw === null || raw === undefined ? "" : typeof raw === "object" ? JSON.stringify(raw) : String(raw);
    const group = groups.get(key) ?? { raw, sum: 0, n: 0 };
    const y = block.y === undefined ? undefined : toNumber(row[block.y]);
    if (kind === "count") {
      group.n += 1;
    } else if (y !== undefined) {
      group.sum += y;
      group.n += 1;
    }
    groups.set(key, group);
  }
  let entries = [...groups.values()].map((g) => ({ raw: g.raw, value: kind === "count" ? g.n : kind === "sum" ? g.sum : g.n === 0 ? 0 : g.sum / g.n }));
  const chronological = entries.length > 0 && entries.every((e) => isDateLike(e.raw) || e.raw === null || e.raw === undefined);
  if (chronological || block.chart === "line") {
    entries.sort((a, b) => compareValues(a.raw, b.raw, locale));
  } else {
    entries.sort((a, b) => b.value - a.value);
    if (entries.length > MAX_CATEGORIES && kind !== "avg") {
      const rest = entries.slice(MAX_CATEGORIES - 1).reduce((sum, e) => sum + e.value, 0);
      entries = [...entries.slice(0, MAX_CATEGORIES - 1), { raw: t("chart.other"), value: rest }];
    }
  }
  return { labels: entries.map((e) => formatCategory(e.raw, locale, t)), values: entries.map((e) => Math.round(e.value * 100) / 100) };
}

function cssColor(element: Element, name: string, fallback: string): string {
  const value = getComputedStyle(element).getPropertyValue(name).trim();
  return value === "" ? fallback : value;
}

export class Chart extends SourceBlock<ChartBlock> {
  override state: SourceState = { status: "loading", rows: [], error: undefined };
  private readonly canvas = createRef<HTMLCanvasElement>();
  private instance: ChartInstance | undefined;
  private readonly titleId = uid("chart");

  override componentDidMount(): void {
    super.componentDidMount();
    this.draw();
  }

  override componentDidUpdate(): void {
    super.componentDidUpdate();
    this.draw();
  }

  override componentWillUnmount(): void {
    super.componentWillUnmount();
    this.instance?.destroy();
    this.instance = undefined;
  }

  /** The block as drawn: a Data metric plots its measure, summed per group. */
  private effective(): ChartBlock {
    const { block } = this.props;
    const measure = measureOf(this.state.meta);
    return measure === undefined ? block : { ...block, y: block.y ?? measure, aggregate: block.aggregate ?? "sum" };
  }

  private draw(): void {
    this.instance?.destroy();
    this.instance = undefined;
    const library = chartLibrary();
    const canvas = this.canvas.current;
    if (library === undefined || canvas === null || this.state.status !== "ready") return;
    const { env } = this.props;
    const block = this.effective();
    const data = series(block, this.state.rows, env.locale, env.t);
    if (data.values.length === 0) return;
    const palette = [1, 2, 3, 4, 5, 6].map((i) => cssColor(canvas, `--pb-chart-${String(i)}`, "#0a2f4d"));
    const text = cssColor(canvas, "--pb-text-muted", "#4e5967");
    const grid = cssColor(canvas, "--pb-border-subtle", "#e0e5ea");
    const kind = block.chart ?? "bar";
    try {
      this.instance = new library(canvas, {
        type: kind,
        data: {
          labels: data.labels,
          datasets: [
            {
              label: this.yLabel(),
              data: data.values,
              backgroundColor: kind === "pie" ? data.values.map((_, i) => palette[i % palette.length]) : palette[0],
              borderColor: kind === "pie" ? cssColor(canvas, "--pb-surface", "#ffffff") : palette[0],
              borderWidth: kind === "line" ? 2 : 1,
              borderRadius: kind === "bar" ? 6 : 0,
              tension: 0.25,
            },
          ],
        },
        options: {
          animation: false,
          responsive: true,
          maintainAspectRatio: false,
          locale: env.locale === "de" ? "de-DE" : "en-GB",
          plugins: { legend: { display: kind === "pie", labels: { color: text } } },
          scales:
            kind === "pie"
              ? {}
              : {
                  x: { ticks: { color: text }, grid: { display: false } },
                  y: { beginAtZero: true, ticks: { color: text }, grid: { color: grid } },
                },
        },
      });
    } catch {
      // A chart that cannot be drawn (for example without canvas support)
      // still has its table.
      this.instance = undefined;
    }
  }

  private yLabel(): string {
    const { block, env } = this.props;
    const meta = this.state.meta;
    if (block.y === undefined && meta !== undefined) return meta.metric.title;
    return block.y === undefined ? env.t("chart.count") : fieldLabel(env.screens, block.source, block.y);
  }

  override render(): ComponentChild {
    const { env } = this.props;
    const block = this.effective();
    const title = block.title ?? fieldLabel(env.screens, block.source, block.x);
    const pending = this.stateView();
    const data = series(block, this.state.rows, env.locale, env.t);
    const hasChart = chartLibrary() !== undefined;
    let body: ComponentChild;
    if (pending !== undefined) {
      body = pending;
    } else if (data.values.length === 0) {
      body = html`<${Empty} text=${env.t("empty.chart")} />`;
    } else {
      const max = Math.max(...data.values);
      const summary = env.t("chart.summary", {
        title,
        count: data.values.length,
        max_label: data.labels[data.values.indexOf(max)] ?? "",
        max: formatNumber(max, env.locale),
      });
      const table = html`<div class="pb-table-wrap">
        <table class="pb-table pb-table-compact">
          <caption class="pb-visually-hidden">${title}</caption>
          <thead><tr><th scope="col">${fieldLabel(env.screens, block.source, block.x)}</th><th scope="col" class="pb-num">${this.yLabel()}</th></tr></thead>
          <tbody>
            ${data.labels.map((label, i) => html`<tr><th scope="row">${label}</th><td class="pb-num">${formatNumber(data.values[i] ?? 0, env.locale)}</td></tr>`)}
          </tbody>
        </table>
      </div>`;
      body = hasChart
        ? html`<div class="pb-chart-canvas"><canvas ref=${this.canvas} role="img" aria-label=${summary}></canvas></div>
            <details class="pb-details"><summary>${env.t("chart.table")}</summary>${table}</details>`
        : html`<p class="pb-visually-hidden">${summary}</p>${table}`;
    }
    return html`<section class="pb-card pb-chart" aria-labelledby=${this.titleId}>
      <${env.heading(1)} class="pb-card-title" id=${this.titleId}>${title}<//>
      ${body}
      ${this.dataFacts()}
    </section>`;
  }
}
