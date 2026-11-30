/**
 * Findings of an import with their fixes (contract §4 M5).
 *
 * Findings are grouped by severity (blocking first), because a blocking
 * finding is what stops a release. Each finding with an automatic fix offers
 * a checkbox "Fix automatically" and shows the exact change (a unified diff
 * from the server) before anything is applied. A guided fix opens "How to
 * fix" with the explanation and, first, a ready instruction for the chat
 * assistant the app was built with; the code example comes second, for
 * whoever edits code. Nothing is changed until the author applies the
 * selection; the server then commits the fixes and runs every check again.
 *
 * The list receives the server report as is and decides presentation here:
 * an external address already covered by a network finding on the same line
 * is folded into that finding (see `findings.ts`), and a `detail` is shown
 * with its meaning (address, risk tier) instead of raw.
 */
import type { ReactNode } from "react";

import type { FixHint } from "../../api/contract02";
import type { CheckFinding, CheckReport, Severity } from "../../api/types";
import { Checkbox } from "../../components/Form";
import { CodeBlock } from "../../components/CodeBlock";
import { Alert, Badge, EmptyState } from "../../components/Feedback";
import { useI18n } from "../../i18n";
import { CopyInstruction, fixFor, useCoreText } from "./AssistantCopy";
import { detailKind, foldedHosts, presentedFindings, scriptFixBreaksHandlers } from "./findings";
import { snippetFor } from "./snippets";

export { fixFor, useCoreText } from "./AssistantCopy";

const ORDER: readonly Severity[] = ["block", "warn", "info"];

/** Findings grouped by severity, blocking first; empty groups are left out. */
export function groupBySeverity(findings: readonly CheckFinding[]): readonly { readonly severity: Severity; readonly items: readonly CheckFinding[] }[] {
  return ORDER.map((severity) => ({ severity, items: findings.filter((f) => f.severity === severity) })).filter((g) => g.items.length > 0);
}

function Location({ file, line }: { readonly file: string | null; readonly line: number | null }): ReactNode {
  const { t } = useI18n();
  if (file === null || file === "") return null;
  return <span className="meta mono">{line === null ? file : t("upload.fileLine", { file, line })}</span>;
}

/** The `detail` of a finding, labelled by what it means. */
function Detail({ finding, all }: { readonly finding: CheckFinding; readonly all: readonly CheckFinding[] }): ReactNode {
  const { t, label } = useI18n();
  const hosts = foldedHosts(finding, all);
  if (finding.code === "risk.tier") return null; // the tier is part of the title, see FixList
  if (hosts.length > 0) return <p className="meta">{t("upload.addresses", { hosts: hosts.join(", ") })}</p>;
  if (finding.detail === null || finding.detail === "") return null;
  switch (detailKind(finding)) {
    case "host":
      return <p className="meta">{t("upload.addresses", { hosts: finding.detail })}</p>;
    case "tier":
      return <p className="meta">{t("upload.tier", { tier: label("tier", finding.detail) })}</p>;
    default:
      return <p className="meta mono">{finding.detail}</p>;
  }
}

function HandlerWarning({ handlers, finding }: { readonly handlers: readonly CheckFinding[]; readonly finding: CheckFinding }): ReactNode {
  const { t } = useI18n();
  if (handlers.length === 0) return null;
  return (
    <Alert tone="warning" title={t("upload.handlerWarningTitle")}>
      <p>{t("upload.handlerWarning")}</p>
      <CopyInstruction findings={[finding, ...handlers]} label={t("upload.assistant.copyBoth")} />
    </Alert>
  );
}

function FixBody({ fix, finding, all, selected, onToggle, disabled }: {
  readonly fix: FixHint;
  readonly finding: CheckFinding;
  readonly all: readonly CheckFinding[];
  readonly selected: boolean;
  readonly onToggle: (id: string, on: boolean) => void;
  readonly disabled: boolean;
}): ReactNode {
  const { t, locale } = useI18n();
  const coreText = useCoreText();
  const explain = coreText(fix.explain_key);
  if (fix.kind === "auto") {
    return (
      <div className="fix-list__fix">
        <Checkbox label={t("upload.fixAuto")} checked={selected} disabled={disabled} onChange={(on) => { onToggle(fix.id, on); }} description={explain ?? t("upload.fixAutoHint")} />
        <HandlerWarning handlers={scriptFixBreaksHandlers(finding, all)} finding={finding} />
        {fix.patch === null ? null : (
          <details className="fix-list__details">
            <summary>{t("upload.showChange")}</summary>
            <CodeBlock code={fix.patch} title={t("upload.change")} maxHeight="14rem" />
          </details>
        )}
      </div>
    );
  }
  const snippet = snippetFor(fix.code, locale);
  return (
    <details className="fix-list__details">
      <summary>{t("upload.howToFix")}</summary>
      <div className="stack-sm">
        <p>{explain ?? t("upload.guidedFallback")}</p>
        {finding.severity === "info" ? null : <CopyInstruction findings={[finding]} />}
        {snippet === null ? null : (
          <details className="fix-list__details fix-list__details--nested">
            <summary>{t("upload.example")}</summary>
            <CodeBlock code={snippet} />
          </details>
        )}
      </div>
    </details>
  );
}

export interface FixListProps {
  readonly report: CheckReport;
  readonly fixes: readonly FixHint[];
  /** Ids of automatic fixes the author picked. */
  readonly selected: ReadonlySet<string>;
  readonly onToggle: (id: string, on: boolean) => void;
  readonly disabled?: boolean;
}

export function FixList({ report, fixes, selected, onToggle, disabled = false }: FixListProps): ReactNode {
  const { t, tp, label } = useI18n();
  const coreText = useCoreText();
  const shown = presentedFindings(report.findings);
  const groups = groupBySeverity(shown);
  if (groups.length === 0) return <EmptyState illustration="done">{t("upload.noFindings")}</EmptyState>;
  return (
    <div className="fix-list stack">
      {groups.map((group) => (
        <section key={group.severity} aria-labelledby={`fix-group-${group.severity}`} className="stack-sm">
          <h3 id={`fix-group-${group.severity}`} className="fix-list__group">
            <Badge tone={group.severity === "block" ? "danger" : group.severity === "warn" ? "warning" : "neutral"}>{label("checks.sev", group.severity)}</Badge>
            <span>{tp("upload.groupCount", group.items.length)}</span>
          </h3>
          <ul className="fix-list__items">
            {group.items.map((finding, index) => {
              const fix = fixFor(finding, fixes);
              const title = finding.code === "risk.tier" && finding.detail !== null
                ? t("upload.riskTier", { tier: label("tier", finding.detail) })
                : coreText(fix?.title_key);
              return (
                <li key={`${finding.code}-${finding.file ?? ""}-${String(finding.line ?? 0)}-${String(index)}`} className={`fix-list__item fix-list__item--${finding.severity}`}>
                  <p className="fix-list__title">
                    <strong>{title ?? coreText(finding.message_key) ?? finding.code}</strong>
                  </p>
                  {fix !== undefined && title !== null ? <p className="meta">{coreText(finding.message_key)}</p> : null}
                  <Detail finding={finding} all={report.findings} />
                  <Location file={finding.file} line={finding.line} />
                  {fix === undefined
                    ? finding.severity === "info" ? null : <CopyInstruction findings={[finding]} />
                    : <FixBody fix={fix} finding={finding} all={report.findings} selected={selected.has(fix.id)} onToggle={onToggle} disabled={disabled} />}
                </li>
              );
            })}
          </ul>
        </section>
      ))}
    </div>
  );
}
