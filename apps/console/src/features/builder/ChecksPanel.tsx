/**
 * Inline check results and capability diff of the current draft head.
 *
 * The data is the server's publish preview (`GET .../publish-preview`): the
 * same check pipeline, risk classification and capability diff that a
 * publish request runs (spec §6.3, §12). It refreshes after every save or
 * applied proposal, so authors see a blocking finding or a new capability
 * while they work, not only when they ask for a review.
 */
import type { ReactNode } from "react";

import type { CapabilityChange, CheckFinding, PublishPreview } from "../../api/types";
import { severityCounts } from "../../api/types";
import { Alert, Badge, EmptyState } from "../../components/Feedback";
import { Ampel, CapabilityDiffList, TierBadge } from "../../components/Governance";
import { useI18n } from "../../i18n";
import { refusalOf } from "./shareText";

export interface ChecksPanelProps {
  readonly preview: PublishPreview;
  /** Opens a file at a line (finding locations are clickable). */
  readonly onOpenLocation: (file: string, line: number | null) => void;
}

/** Findings sorted by severity (block, warn, info), then by file and line. */
export function sortFindings(findings: readonly CheckFinding[]): CheckFinding[] {
  const rank = { block: 0, warn: 1, info: 2 } as const;
  return [...findings].sort(
    (a, b) => rank[a.severity] - rank[b.severity] || (a.file ?? "").localeCompare(b.file ?? "") || (a.line ?? 0) - (b.line ?? 0),
  );
}

export function ChecksPanel({ preview, onOpenLocation }: ChecksPanelProps): ReactNode {
  const tr = useI18n();
  const { t } = tr;
  const report = preview.check_report;
  const findings = sortFindings(report.findings);
  const refusal = refusalOf(tr, preview);
  return (
    <div className="stack-sm">
      <Ampel counts={severityCounts(report.counts)} blocked={report.blocked} />
      {refusal === undefined ? null : (
        <Alert tone="warning" title={t("share.refusal.title")}>
          <p>{refusal.action === "deputy" ? t("share.deputyLight") : refusal.text}</p>
        </Alert>
      )}
      {findings.length === 0 ? (
        <EmptyState>{t("checks.none")}</EmptyState>
      ) : (
        <ul className="finding-list" aria-label={t("checks.caption")}>
          {findings.map((f, i) => (
            <li key={`${f.code}-${f.file ?? ""}-${String(f.line ?? 0)}-${String(i)}`} className={`finding finding--${f.severity}`}>
              <Badge tone={f.severity === "block" ? "danger" : f.severity === "warn" ? "warning" : "neutral"}>{t(`checks.sev.${f.severity}`)}</Badge>
              <span className="finding__text">
                {tr.core(f.message_key)}
                {f.detail === null ? null : <span className="meta"> ({f.detail})</span>}
              </span>
              {f.file === null ? null : (
                <button
                  type="button"
                  className="btn btn--link btn--sm finding__loc"
                  onClick={() => {
                    if (f.file !== null) onOpenLocation(f.file, f.line);
                  }}
                  aria-label={t("studio.goToFinding", { location: f.line === null ? f.file : `${f.file}:${String(f.line)}` })}
                >
                  <code>{f.line === null ? f.file : `${f.file}:${String(f.line)}`}</code>
                </button>
              )}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

export function ChangesPanel({ preview }: { readonly preview: PublishPreview }): ReactNode {
  const { t, tp, label } = useI18n();
  const changes: readonly CapabilityChange[] = preview.capability_diff;
  return (
    <div className="stack-sm">
      <p>
        <TierBadge tier={preview.tier} />{" "}
        {preview.approvers.length === 0
          ? t("publish.noReview")
          : t("publish.approvers", {
              roles: preview.approvers.map((r) => label("approver", r)).join(", "),
              sla: tp("publish.workingDays", preview.sla_working_days),
            })}
      </p>
      <p className="meta">{t(`submit.outcome.${preview.outcome}`)}</p>
      <CapabilityDiffList changes={changes} />
    </div>
  );
}
