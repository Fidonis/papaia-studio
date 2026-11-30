/**
 * Read-only code or configuration with a copy button and optional line
 * numbers. No syntax highlighting library: manifests and policies are short,
 * and the editor (CodeMirror) is loaded only in the builder. Line numbers are
 * hidden from assistive technology and from the clipboard.
 */
import { classes } from "@papaia/kit";
import { type ReactNode, useState } from "react";

import { useI18n } from "../i18n";
import { cx } from "../lib/cx";
import { Icon } from "./Icon";

export interface CodeBlockProps {
  readonly code: string;
  /** Shown in the header, e.g. "papaia-studio.yaml" or "JSON". */
  readonly title?: string;
  readonly lineNumbers?: boolean;
  readonly wrap?: boolean;
  readonly maxHeight?: string;
  readonly copyable?: boolean;
}

export function CodeBlock({ code, title, lineNumbers = false, wrap = false, maxHeight, copyable = true }: CodeBlockProps): ReactNode {
  const { t } = useI18n();
  const [state, setState] = useState<"idle" | "copied" | "failed">("idle");
  const lines = code.replace(/\n$/u, "").split("\n");
  const copy = (): void => {
    const clipboard = navigator.clipboard as Clipboard | undefined;
    if (clipboard === undefined) {
      setState("failed");
      return;
    }
    clipboard.writeText(code).then(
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
  return (
    <div className="code-block">
      {title === undefined && !copyable ? null : (
        <div className="code-block__header">
          <span className="code-block__title">{title}</span>
          {copyable ? (
            <button type="button" className="btn btn--ghost btn--sm" onClick={copy}>
              <Icon name={state === "copied" ? "check" : "copy"} size={14} />
              {state === "copied" ? t("ui.copy.copied") : state === "failed" ? t("ui.copy.failed") : t("ui.copy.copy")}
            </button>
          ) : null}
          <span className={classes.srOnly} role="status">
            {state === "copied" ? t("ui.copy.copied") : ""}
          </span>
        </div>
      )}
      <pre
        className={cx("code-block__pre", wrap && "is-wrapped")}
        style={maxHeight === undefined ? undefined : { maxHeight }}
        // Scrollable content must be keyboard reachable.
        // eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex
        tabIndex={0}
      >
        <code>
          {lineNumbers
            ? lines.map((line, i) => (
                <span className="code-block__line" key={i}>
                  <span className="code-block__ln" aria-hidden="true">
                    {i + 1}
                  </span>
                  {line}
                  {"\n"}
                </span>
              ))
            : code}
        </code>
      </pre>
    </div>
  );
}
