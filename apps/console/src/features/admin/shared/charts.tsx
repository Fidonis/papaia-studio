/**
 * Charts the administration area needs beyond the design-system set:
 * a daily column chart (security events over time) and a two-bar baseline
 * comparison (anomaly detail).
 *
 * Same rules as `components/Charts.tsx`: one axis, series colours from the
 * fixed palette, values as text, a visually hidden data table for assistive
 * technology, and nothing that relies on colour alone.
 */
import { classes } from "@papaia/kit";
import type { ReactNode } from "react";

import { useI18n } from "../../../i18n";
import { cx } from "../../../lib/cx";

export interface Column {
  /** ISO date (`YYYY-MM-DD`) or another label. */
  readonly label: string;
  readonly value: number;
  /** Second, stacked value (e.g. high-severity events), drawn darker. */
  readonly highlight?: number;
}

/** Vertical columns per day; the highlight part is stacked at the bottom. */
export function ColumnChart({ data, label, highlightLabel, height = 96 }: {
  readonly data: readonly Column[];
  readonly label: string;
  readonly highlightLabel?: string;
  readonly height?: number;
}): ReactNode {
  const { t, number } = useI18n();
  const max = Math.max(1, ...data.map((d) => d.value));
  const width = Math.max(1, data.length) * 14;
  return (
    <figure className="column-chart">
      <figcaption className={classes.srOnly}>{label}</figcaption>
      <svg viewBox={`0 0 ${String(width)} ${String(height)}`} preserveAspectRatio="none" className="column-chart__svg" aria-hidden="true">
        {data.map((d, i) => {
          const total = (d.value / max) * (height - 2);
          const high = ((d.highlight ?? 0) / max) * (height - 2);
          return (
            <g key={d.label}>
              <title>{`${d.label}: ${number(d.value)}`}</title>
              <rect x={i * 14 + 2} y={height - total} width={10} height={total} rx={2} className="column-chart__bar series-a" />
              {high > 0 ? <rect x={i * 14 + 2} y={height - high} width={10} height={high} rx={2} className="column-chart__bar column-chart__bar--high" /> : null}
            </g>
          );
        })}
      </svg>
      <div className="column-chart__axis" aria-hidden="true">
        <span>{data[0]?.label ?? ""}</span>
        <span>{data[data.length - 1]?.label ?? ""}</span>
      </div>
      <table className={classes.srOnly}>
        <caption>{label}</caption>
        <thead>
          <tr>
            <th scope="col">{t("ui.chart.category")}</th>
            <th scope="col">{t("ui.chart.value")}</th>
            {highlightLabel === undefined ? null : <th scope="col">{highlightLabel}</th>}
          </tr>
        </thead>
        <tbody>
          {data.map((d) => (
            <tr key={d.label}>
              <th scope="row">{d.label}</th>
              <td>{number(d.value)}</td>
              {highlightLabel === undefined ? null : <td>{number(d.highlight ?? 0)}</td>}
            </tr>
          ))}
        </tbody>
      </table>
    </figure>
  );
}

/** Observed value against its baseline, as two labelled bars with the factor in words. */
export function BaselineBars({ observed, baseline, observedLabel, baselineLabel }: {
  readonly observed: number;
  readonly baseline: number;
  readonly observedLabel: string;
  readonly baselineLabel: string;
}): ReactNode {
  const { t, number } = useI18n();
  const max = Math.max(1, observed, baseline);
  const factor = baseline > 0 ? observed / baseline : null;
  const rows = [
    { key: "baseline", label: baselineLabel, value: baseline, cls: "series-b" },
    { key: "observed", label: observedLabel, value: observed, cls: "baseline-bars__bar--alert" },
  ];
  return (
    <div className="baseline-bars">
      <ul>
        {rows.map((r) => (
          <li key={r.key} className="bar-list__row">
            <span className="bar-list__label">{r.label}</span>
            <span className="bar-list__track">
              <span className={cx("bar-list__bar", r.cls)} style={{ width: `${String((r.value / max) * 100)}%` }} />
            </span>
            <span className="bar-list__value">{number(r.value)}</span>
          </li>
        ))}
      </ul>
      <p className="meta">
        {factor === null ? t("adminArea.security.noBaseline") : t("adminArea.security.factor", { factor: number(Math.round(factor * 10) / 10) })}
      </p>
    </div>
  );
}

/** Groups timestamps into the last `days` calendar days (local time), oldest first. */
export function dailyBuckets<T>(
  items: readonly T[],
  at: (item: T) => string,
  days: number,
  highlight: (item: T) => boolean = () => false,
  now: Date = new Date(),
): Column[] {
  const start = new Date(now.getFullYear(), now.getMonth(), now.getDate() - (days - 1));
  const columns = Array.from({ length: days }, (_, i) => {
    const day = new Date(start.getFullYear(), start.getMonth(), start.getDate() + i);
    return { day, label: isoDay(day), value: 0, highlight: 0 };
  });
  for (const item of items) {
    const when = new Date(at(item));
    if (Number.isNaN(when.getTime())) continue;
    const index = Math.floor((new Date(when.getFullYear(), when.getMonth(), when.getDate()).getTime() - start.getTime()) / 86_400_000);
    const column = columns[index];
    if (column === undefined) continue;
    column.value += 1;
    if (highlight(item)) column.highlight += 1;
  }
  return columns.map(({ label, value, highlight: h }) => ({ label, value, highlight: h }));
}

/** `YYYY-MM-DD` in local time. */
export function isoDay(day: Date): string {
  const pad = (n: number): string => String(n).padStart(2, "0");
  return `${String(day.getFullYear())}-${pad(day.getMonth() + 1)}-${pad(day.getDate())}`;
}
