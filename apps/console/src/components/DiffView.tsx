/**
 * Code diff as computed by the server (unified hunks per file). Each line
 * carries a visually hidden "added"/"removed" prefix so that the diff is not
 * conveyed by colour alone (WCAG 1.4.1). Files are collapsible (native
 * <details>) and show their number of added and removed lines.
 */
import { classes } from "@papaia/kit";
import type { ReactNode } from "react";

import type { FileDiff } from "../api/types";
import { useI18n } from "../i18n";
import { cx } from "../lib/cx";
import { EmptyState } from "./Feedback";
import { Icon } from "./Icon";

export function diffStats(file: FileDiff): { readonly added: number; readonly removed: number } {
  let added = 0;
  let removed = 0;
  for (const hunk of file.hunks) {
    for (const line of hunk.lines) {
      if (line.op === "+") added++;
      else if (line.op === "-") removed++;
    }
  }
  return { added, removed };
}

const VENDORED = "vendor/";

/** What the author wrote first; the vetted runtime files, checked by their digest, last. */
export function vendoredLast(files: readonly FileDiff[]): readonly FileDiff[] {
  return [...files].sort((a, b) => Number(a.path.startsWith(VENDORED)) - Number(b.path.startsWith(VENDORED)));
}

export function DiffView({ files }: { readonly files: readonly FileDiff[] }): ReactNode {
  const { t, tp } = useI18n();
  if (files.length === 0) {
    return <EmptyState>{t("codeDiff.empty")}</EmptyState>;
  }
  return (
    <div className="diff-list">
      {files.map((file) => {
        const stats = diffStats(file);
        return (
          <section className="diff" key={file.path} aria-label={t("codeDiff.file", { path: file.path })}>
            <details open={!file.path.startsWith(VENDORED)}>
              <summary className="diff__file">
                <Icon name="chevron-right" size={14} className="diff__chevron" />
                <span className="diff__path">{file.path}</span>
                <span className="meta">({t(`codeDiff.status.${file.status}`)})</span>
                {file.binary ? null : (
                  <span className="diff__stats">
                    <span className="diff__stat--add">+{stats.added}</span>
                    <span className="diff__stat--remove">−{stats.removed}</span>
                    <span className={classes.srOnly}>
                      {tp("ui.diff.added", stats.added)}, {tp("ui.diff.removed", stats.removed)}
                    </span>
                  </span>
                )}
              </summary>
              {file.binary ? (
                <p className="diff__header">{t("codeDiff.binary")}</p>
              ) : (
                <div className="diff__body">
                  {file.hunks.map((hunk, h) => (
                    <ul className="diff__hunk" key={`${file.path}-${String(h)}`}>
                      <li className="diff__header">{hunk.header}</li>
                      {hunk.lines.map((line, i) => (
                        <li key={`${String(h)}-${String(i)}`} className={cx("diff__line", line.op === "+" && "diff__line--add", line.op === "-" && "diff__line--remove")}>
                          {line.op === " " ? null : (
                            <span className={classes.srOnly}>{line.op === "+" ? t("codeDiff.added") : t("codeDiff.removed")} </span>
                          )}
                          <span aria-hidden="true" className="diff__op">
                            {line.op}
                          </span>
                          {line.text}
                        </li>
                      ))}
                    </ul>
                  ))}
                </div>
              )}
            </details>
          </section>
        );
      })}
    </div>
  );
}
