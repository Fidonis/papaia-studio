/**
 * Small dependency-free charts in inline SVG: Sparkline, BarList (horizontal
 * bars with direct labels) and Donut.
 *
 * Rules (from the console design system): one axis, thin marks, series
 * colours from the fixed chart palette in token order (never cycled), text in
 * text colours (never the series colour), values shown as text so colour is
 * never the only carrier, and every chart has a data table for assistive
 * technology (visually hidden) plus a hover readout for pointer users.
 */
import { classes } from "@papaia/kit";
import { type ReactNode, useId, useState } from "react";

import { useI18n } from "../i18n";
import { cx } from "../lib/cx";

/** Chart series slots in their fixed order. */
export const SERIES = ["a", "b", "c", "d", "e", "f", "g", "h"] as const;
export type Series = (typeof SERIES)[number];

export interface Datum {
  readonly label: string;
  readonly value: number;
  /** Fixed series slot, so an entity keeps its colour when filters change. */
  readonly series?: Series;
}

function DataTableFallback({ caption, data, format }: { readonly caption: string; readonly data: readonly Datum[]; readonly format: (n: number) => string }): ReactNode {
  const { t } = useI18n();
  return (
    <table className={classes.srOnly}>
      <caption>{caption}</caption>
      <thead>
        <tr>
          <th scope="col">{t("ui.chart.category")}</th>
          <th scope="col">{t("ui.chart.value")}</th>
        </tr>
      </thead>
      <tbody>
        {data.map((d) => (
          <tr key={d.label}>
            <th scope="row">{d.label}</th>
            <td>{format(d.value)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

export interface SparklineProps {
  readonly values: readonly number[];
  /** Labels per point (e.g. dates) for the hover readout and the table. */
  readonly labels?: readonly string[];
  /** Accessible summary, e.g. "Calls over the last 14 days". */
  readonly label: string;
  readonly width?: number;
  readonly height?: number;
  readonly series?: Series;
  readonly area?: boolean;
  /** Skip the data table, when the surrounding text already states the values. */
  readonly decorative?: boolean;
}

export function Sparkline({ values, labels, label, width = 120, height = 32, series = "a", area = true, decorative = false }: SparklineProps): ReactNode {
  const { number } = useI18n();
  const [hover, setHover] = useState<number | null>(null);
  if (values.length === 0) return null;
  const min = Math.min(...values, 0);
  const max = Math.max(...values, 1);
  const pad = 2;
  const x = (i: number): number => (values.length === 1 ? width / 2 : pad + (i * (width - pad * 2)) / (values.length - 1));
  const y = (v: number): number => height - pad - ((v - min) / (max - min || 1)) * (height - pad * 2);
  const line = values.map((v, i) => `${i === 0 ? "M" : "L"}${x(i).toFixed(1)},${y(v).toFixed(1)}`).join(" ");
  const fill = `${line} L${x(values.length - 1).toFixed(1)},${String(height)} L${x(0).toFixed(1)},${String(height)} Z`;
  const data = values.map((v, i) => ({ label: labels?.[i] ?? String(i + 1), value: v }));
  const point = hover === null ? undefined : values[hover];
  return (
    <span className={cx("sparkline", `series-${series}`)}>
      <svg
        width={width}
        height={height}
        viewBox={`0 0 ${String(width)} ${String(height)}`}
        aria-hidden="true"
        onPointerMove={(e) => {
          const rect = e.currentTarget.getBoundingClientRect();
          const rel = ((e.clientX - rect.left) / rect.width) * width;
          setHover(Math.max(0, Math.min(values.length - 1, Math.round(((rel - pad) / (width - pad * 2)) * (values.length - 1)))));
        }}
        onPointerLeave={() => {
          setHover(null);
        }}
      >
        {area ? <path d={fill} className="sparkline__area" /> : null}
        <path d={line} className="sparkline__line" />
        {hover === null || point === undefined ? null : (
          <>
            <line x1={x(hover)} x2={x(hover)} y1={0} y2={height} className="sparkline__crosshair" />
            <circle cx={x(hover)} cy={y(point)} r={3} className="sparkline__dot" />
          </>
        )}
      </svg>
      {hover === null || point === undefined ? null : (
        <span className="chart-readout" aria-hidden="true">
          {data[hover]?.label}: {number(point)}
        </span>
      )}
      {decorative ? null : <DataTableFallback caption={label} data={data} format={number} />}
    </span>
  );
}

export interface BarListProps {
  readonly data: readonly Datum[];
  readonly label: string;
  readonly format?: (value: number) => string;
  /** Maximum for the bar scale; defaults to the largest value. */
  readonly max?: number;
}

/** Horizontal bars with labels and values as text: readable at any width, no axis needed. */
export function BarList({ data, label, format, max }: BarListProps): ReactNode {
  const { number } = useI18n();
  const fmt = format ?? number;
  const top = max ?? Math.max(...data.map((d) => d.value), 1);
  return (
    <figure className="bar-list">
      <figcaption className={classes.srOnly}>{label}</figcaption>
      <ul aria-hidden="true">
        {data.map((d, i) => (
          <li key={d.label} className="bar-list__row" title={`${d.label}: ${fmt(d.value)}`}>
            <span className="bar-list__label">{d.label}</span>
            <span className="bar-list__track">
              <span className={cx("bar-list__bar", `series-${d.series ?? SERIES[Math.min(i, SERIES.length - 1)] ?? "a"}`)} style={{ width: `${String(Math.max(0, Math.min(100, (d.value / top) * 100)))}%` }} />
            </span>
            <span className="bar-list__value">{fmt(d.value)}</span>
          </li>
        ))}
      </ul>
      <DataTableFallback caption={label} data={data} format={fmt} />
    </figure>
  );
}

export interface DonutProps {
  readonly data: readonly Datum[];
  readonly label: string;
  /** Text in the centre, e.g. the total. */
  readonly centerLabel?: string;
  readonly centerValue?: string;
  readonly size?: number;
  readonly format?: (value: number) => string;
}

/** Part-to-whole for few categories (≤ 5); with more, use BarList. */
export function Donut({ data, label, centerLabel, centerValue, size = 132, format }: DonutProps): ReactNode {
  const { number, percent } = useI18n();
  const fmt = format ?? number;
  const id = useId();
  const [hover, setHover] = useState<number | null>(null);
  const total = data.reduce((s, d) => s + Math.max(0, d.value), 0);
  const stroke = 14;
  const r = (size - stroke) / 2;
  const c = 2 * Math.PI * r;
  const gap = data.length > 1 ? 2 : 0;
  let offset = 0;
  const hovered = hover === null ? undefined : data[hover];
  return (
    <figure className="donut" aria-labelledby={`${id}-cap`}>
      <figcaption id={`${id}-cap`} className={classes.srOnly}>
        {label}
      </figcaption>
      <div className="donut__chart">
        <svg width={size} height={size} viewBox={`0 0 ${String(size)} ${String(size)}`} aria-hidden="true">
          <circle cx={size / 2} cy={size / 2} r={r} className="donut__track" strokeWidth={stroke} fill="none" />
          {total > 0
            ? data.map((d, i) => {
                const length = (Math.max(0, d.value) / total) * c;
                const dash = Math.max(0, length - gap);
                const el = (
                  <circle
                    key={d.label}
                    cx={size / 2}
                    cy={size / 2}
                    r={r}
                    fill="none"
                    strokeWidth={hover === i ? stroke + 3 : stroke}
                    strokeDasharray={`${dash.toFixed(2)} ${(c - dash).toFixed(2)}`}
                    strokeDashoffset={(-offset).toFixed(2)}
                    transform={`rotate(-90 ${String(size / 2)} ${String(size / 2)})`}
                    className={cx("donut__segment", `series-${d.series ?? SERIES[Math.min(i, SERIES.length - 1)] ?? "a"}`)}
                    onPointerEnter={() => {
                      setHover(i);
                    }}
                    onPointerLeave={() => {
                      setHover(null);
                    }}
                  />
                );
                offset += length;
                return el;
              })
            : null}
        </svg>
        <div className="donut__center" aria-hidden="true">
          <span className="donut__value">{hovered === undefined ? (centerValue ?? fmt(total)) : fmt(hovered.value)}</span>
          <span className="donut__caption">{hovered === undefined ? centerLabel : hovered.label}</span>
        </div>
      </div>
      <ul className="legend" aria-hidden="true">
        {data.map((d, i) => (
          <li key={d.label}>
            <span className={cx("legend__swatch", `series-${d.series ?? SERIES[Math.min(i, SERIES.length - 1)] ?? "a"}`)} aria-hidden="true" />
            <span className="legend__label">{d.label}</span>
            <span className="legend__value">
              {fmt(d.value)}
              {total > 0 ? <span className="meta"> · {percent(d.value / total)}</span> : null}
            </span>
          </li>
        ))}
      </ul>
      <DataTableFallback caption={label} data={data} format={fmt} />
    </figure>
  );
}
