/**
 * Progress through a multi-step flow (publish request, review). An ordered
 * list; the current step carries `aria-current="step"` and every step states
 * its status in text.
 */
import { classes } from "@papaia/kit";
import type { ReactNode } from "react";

import { useI18n } from "../i18n";
import { cx } from "../lib/cx";
import { Icon } from "./Icon";

export interface Step {
  readonly id: string;
  readonly label: string;
  readonly description?: string;
}

export function Stepper({ steps, current, label, orientation = "horizontal", failed = false }: {
  readonly steps: readonly Step[];
  /** Index of the current step; `steps.length` means all complete. */
  readonly current: number;
  readonly label: string;
  readonly orientation?: "horizontal" | "vertical";
  /** The current step ended in an error (e.g. rejected review). */
  readonly failed?: boolean;
}): ReactNode {
  const { t } = useI18n();
  return (
    <ol className={cx("stepper", `stepper--${orientation}`)} aria-label={label}>
      {steps.map((step, i) => {
        const state = i < current ? "complete" : i === current ? (failed ? "failed" : "current") : "upcoming";
        return (
          <li key={step.id} className={cx("stepper__step", `is-${state}`)} aria-current={state === "current" || state === "failed" ? "step" : undefined}>
            <span className="stepper__marker" aria-hidden="true">
              {state === "complete" ? <Icon name="check" size={14} /> : state === "failed" ? <Icon name="x" size={14} /> : i + 1}
            </span>
            <span className="stepper__text">
              <span className="stepper__label">{step.label}</span>
              <span className={classes.srOnly}> ({t(`ui.stepper.${state}`)})</span>
              {step.description === undefined ? null : <span className="stepper__description">{step.description}</span>}
            </span>
          </li>
        );
      })}
    </ol>
  );
}
