/**
 * KPI tile: label, value, optional change against a previous period and a
 * sparkline. The change is stated in words for assistive technology ("up 12 %")
 * and its colour follows whether the direction is good, never the direction
 * alone.
 */
import { classes } from "@papaia/kit";
import type { ReactNode } from "react";
import { Link } from "react-router";

import { leavesConsole } from "../lib/documentLinks";

import { useI18n } from "../i18n";
import { cx } from "../lib/cx";
import { Sparkline } from "./Charts";
import { Icon, type IconName } from "./Icon";

export interface StatProps {
  readonly label: string;
  readonly value: string;
  readonly icon?: IconName;
  /** Relative change, e.g. 0.12 for +12 %. */
  readonly delta?: number;
  /** Which direction is good (default: up). */
  readonly goodDirection?: "up" | "down";
  /** e.g. "vs. last week". */
  readonly deltaLabel?: string;
  readonly hint?: string;
  readonly trend?: readonly number[];
  readonly to?: string;
  readonly tone?: "default" | "warning" | "danger";
}

/** A value made of words rather than a figure, e.g. "8 minutes ago". */
function isWordy(value: string): boolean {
  return /\p{L}{3,}/u.test(value) && value.length > 6;
}

export function Stat({ label, value, icon, delta, goodDirection = "up", deltaLabel, hint, trend, to, tone = "default" }: StatProps): ReactNode {
  const { t, percent } = useI18n();
  const direction = delta === undefined || delta === 0 ? "flat" : delta > 0 ? "up" : "down";
  const quality = direction === "flat" ? "neutral" : direction === goodDirection ? "good" : "bad";
  const body = (
    <>
      <div className="stat__top">
        <span className="stat__label">{label}</span>
        {icon === undefined ? null : <Icon name={icon} className="stat__icon" />}
      </div>
      <div className={cx("stat__value", isWordy(value) && "stat__value--text")}>{value}</div>
      <div className="stat__bottom">
        {delta === undefined ? null : (
          <span className={cx("stat__delta", `stat__delta--${quality}`)}>
            <Icon name={direction === "up" ? "arrow-up" : direction === "down" ? "arrow-down" : "minus"} size={12} />
            <span className={classes.srOnly}>
              {direction === "flat" ? t("ui.stat.flat") : t(direction === "up" ? "ui.stat.up" : "ui.stat.down", { value: percent(Math.abs(delta), 1) })}
            </span>
            <span aria-hidden="true">{percent(Math.abs(delta), 1)}</span>
          </span>
        )}
        {deltaLabel === undefined ? null : <span className="stat__hint">{deltaLabel}</span>}
        {hint === undefined ? null : <span className="stat__hint">{hint}</span>}
        {trend === undefined || trend.length < 2 ? null : (
          <span className="stat__trend">
            <Sparkline values={trend} label={label} width={88} height={28} decorative />
          </span>
        )}
      </div>
    </>
  );
  return to === undefined ? (
    <div className={cx("stat", `stat--${tone}`)}>{body}</div>
  ) : (
    <Link to={to} reloadDocument={leavesConsole(to)} className={cx("stat", "stat--link", `stat--${tone}`)}>
      {body}
    </Link>
  );
}
