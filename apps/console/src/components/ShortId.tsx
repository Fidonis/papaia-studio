/**
 * Long identifiers (pseudonyms, checksums, decision ids) in a short, readable
 * form: the first characters with an ellipsis, the full value in the tooltip
 * and, optionally, a copy button.
 *
 * Why: a 64-character hex pseudonym wraps over two lines in a table and
 * breaks mid-string, which makes audit tables hard to scan. Auditors still
 * need the exact value to correlate records, so it is one click away, never
 * lost.
 */
import { classes } from "@papaia/kit";
import { type ReactNode, useState } from "react";

import { useI18n } from "../i18n";
import { Icon } from "./Icon";
import { Tooltip } from "./Tooltip";

export interface ShortIdProps {
  readonly value: string | null | undefined;
  /** Characters shown before the ellipsis. */
  readonly length?: number;
  /** What the value is ("Pseudonym"); when set, a copy button is shown. */
  readonly copyLabel?: string;
}

export function ShortId({ value, length = 10, copyLabel }: ShortIdProps): ReactNode {
  const { t } = useI18n();
  const [state, setState] = useState<"idle" | "copied" | "failed">("idle");
  if (value === null || value === undefined || value === "") return <span className="meta">–</span>;
  const shortened = value.length > length;
  const text = (
    <code className="short-id" title={value} translate="no">
      {shortened ? `${value.slice(0, length)}…` : value}
    </code>
  );
  if (copyLabel === undefined) return text;

  const copy = (): void => {
    const clipboard = navigator.clipboard as Clipboard | undefined;
    if (clipboard === undefined) {
      setState("failed");
      return;
    }
    clipboard.writeText(value).then(
      () => {
        setState("copied");
        window.setTimeout(() => {
          setState("idle");
        }, 2000);
      },
      () => {
        setState("failed");
      },
    );
  };
  const label = state === "copied" ? t("ui.copy.copiedWhat", { what: copyLabel }) : state === "failed" ? t("ui.copy.failed") : t("ui.copy.copyWhat", { what: copyLabel });
  return (
    <span className="short-id-wrap">
      {text}
      <Tooltip content={label} labelOnly>
        <button type="button" className="btn btn--ghost btn--icon btn--sm short-id__copy" aria-label={label} onClick={copy}>
          <Icon name={state === "copied" ? "check" : "copy"} size={12} />
        </button>
      </Tooltip>
      <span className={classes.srOnly} aria-live="polite">
        {state === "copied" ? t("ui.copy.copiedWhat", { what: copyLabel }) : ""}
      </span>
    </span>
  );
}
