/**
 * Presentation of governance data computed by the server with `papaia_studio_core`:
 * status, tiers, data classes, check results ("ampel"), capability diffs and
 * data sheets. Nothing here decides anything; it explains.
 */
import { classes } from "@papaia/kit";
import type { ReactNode } from "react";

import { asReleaseStatus, platformIdentitySourcesOf, type ReleaseStatus } from "../api/contract02";
import type {
  CapabilityChange,
  CheckReport,
  DataClass,
  DataSheet,
  LifecycleState,
  RiskTier,
  Severity,
  SlaState,
} from "../api/types";
import { asRiskTier, DATA_CLASSES } from "../api/types";
import { grantSignature, rightsWords } from "../features/builder/shareText";
import { describeScope } from "../features/runner/dataAccess";
import { type MessageKey, type Params, type Translator, useI18n } from "../i18n";
import { Badge, type BadgeTone, EmptyState } from "./Feedback";
import { Icon, type IconName } from "./Icon";
import { TableWrap } from "./TableWrap";

const STATUS_TONE: Readonly<Record<ReleaseStatus, BadgeTone>> = {
  private: "neutral",
  testgroup: "info",
  post_review_pending: "warning",
  reviewed: "success",
  self_approved: "warning",
  no_approval_needed: "neutral",
  rejected: "danger",
  preview: "warning",
};

/**
 * Review status of a live release or a preview (contract §3 B-BADGE):
 * private, test group, review pending, reviewed, preview. A live release is
 * never called "draft"; that word belongs to unreleased work in the builder.
 * Accepts the server's plain string so that a 0.1 server's `draft` and `team`
 * are shown with their 0.2 meaning during an upgrade (`asReleaseStatus`).
 */
export function AppStatusBadge({ status, version }: { readonly status: string; readonly version?: number | undefined }): ReactNode {
  const { t } = useI18n();
  const value = asReleaseStatus(status);
  const text = t(`runner.status.${value}`);
  return (
    <Badge tone={STATUS_TONE[value]} dot>
      {version === undefined ? text : t("runner.status.withVersion", { status: text, version })}
    </Badge>
  );
}

const LIFECYCLE_TONE: Readonly<Record<LifecycleState, BadgeTone>> = {
  draft: "neutral",
  in_review: "info",
  released: "success",
  frozen: "warning",
  archived: "neutral",
  killed: "danger",
};

/** Lifecycle state of an app or release (spec §6.4). */
export function LifecycleBadge({ state }: { readonly state: LifecycleState | (string & {}) }): ReactNode {
  const { label } = useI18n();
  const tone = (LIFECYCLE_TONE as Readonly<Record<string, BadgeTone>>)[state] ?? "neutral";
  return (
    <Badge tone={tone} dot icon={state === "killed" ? "power" : state === "frozen" ? "lock" : undefined}>
      {label("lifecycle", state)}
    </Badge>
  );
}

/**
 * Risk tier pill (spec §6.2). The letter is shown as a key, the label states
 * the meaning; the colour follows the tier but never carries it alone.
 */
export function TierBadge({
  tier: value,
  compact = false,
  plain = false,
}: {
  /** The server sends tiers as strings; an absent or unknown tier renders as a dash. */
  readonly tier: RiskTier | (string & {}) | null;
  readonly compact?: boolean;
  /** The risk in words instead of the tier's letter and name (catalog); the status badge says who reviewed. */
  readonly plain?: boolean;
}): ReactNode {
  const { t } = useI18n();
  const tier = asRiskTier(value);
  if (tier === null) return "–";
  if (plain) return <span className={`pill pill--tier-${tier.toLowerCase()}`}>{t(`tierPlain.${tier}`)}</span>;
  return (
    <span className={`pill pill--tier-${tier.toLowerCase()}`}>
      <span className="pill__key" aria-hidden="true">
        {tier}
      </span>
      {compact ? <span className={classes.srOnly}>{t(`tier.${tier}`)}</span> : <span>{t(`tier.${tier}`)}</span>}
    </span>
  );
}

/** Design-system name of TierBadge. */
export const RiskTierPill = TierBadge;

/** Plain-language name of a data class. */
export function useDataClassLabel(): (cls: DataClass) => string {
  const { t } = useI18n();
  return (cls) => t(`dataClass.${cls}`);
}

const CLASS_TOKEN: Readonly<Record<DataClass, string>> = {
  public: "public",
  internal: "internal",
  partner_contact: "partner",
  personal: "personal",
  employee: "employee",
  confidential: "confidential",
  special: "special",
  professional_secret: "secret",
};

const CLASS_ICON: Readonly<Partial<Record<DataClass, IconName>>> = {
  personal: "user",
  employee: "users",
  confidential: "lock",
  special: "shield-alert",
  professional_secret: "shield-alert",
};

/**
 * Data class pill (spec §5.1), coloured along the class order from cool
 * (public) to warm (professional secret). Classes above `internal` carry an
 * icon so the sensitivity is visible without colour.
 */
export function DataClassBadge({ value }: { readonly value: DataClass }): ReactNode {
  const label = useDataClassLabel();
  const icon = CLASS_ICON[value];
  return (
    <span className={`pill pill--dc-${CLASS_TOKEN[value]}`}>
      {icon === undefined ? null : <Icon name={icon} size={12} />}
      {label(value)}
    </span>
  );
}

/** Design-system name of DataClassBadge. */
export const DataClassPill = DataClassBadge;

const SLA_TONE: Readonly<Record<SlaState, BadgeTone>> = { ok: "success", due_soon: "warning", overdue: "danger" };

export function SlaBadge({ state, due }: { readonly state: SlaState; readonly due: string }): ReactNode {
  const { label, date } = useI18n();
  return <Badge tone={SLA_TONE[state]}>{label("sla", state, { date: date(due) })}</Badge>;
}

/** Ampel state from check counts: red blocks promotion, yellow needs attention. */
export function ampelState(counts: Readonly<Record<Severity, number>>, blocked: boolean): "red" | "yellow" | "green" {
  if (blocked || counts.block > 0) return "red";
  if (counts.warn > 0) return "yellow";
  return "green";
}

/** Traffic light for the check pipeline. The text carries the meaning; the lights are decoration. */
export function Ampel({ counts, blocked }: { readonly counts: Readonly<Record<Severity, number>>; readonly blocked: boolean }): ReactNode {
  const { t } = useI18n();
  const state = ampelState(counts, blocked);
  return (
    <span className="ampel">
      <span className="ampel__lights" aria-hidden="true">
        {(["red", "yellow", "green"] as const).map((light) => (
          <span key={light} className={`ampel__light ampel__light--${light}${light === state ? " is-on" : ""}`} />
        ))}
      </span>
      <span>{t(`checks.ampel.${state}`, { blocking: counts.block, warn: counts.warn, info: counts.info })}</span>
    </span>
  );
}

/** Findings of the check pipeline, with core messages and author-facing locations. */
/**
 * Findings of the automatic checks. With `collapseInfo`, informational
 * findings (vendored libraries, "changed since the last version") are folded
 * behind a disclosure so warnings and blockers stand out; nothing is dropped.
 */
export function CheckFindings({ report, collapseInfo = false }: { readonly report: CheckReport; readonly collapseInfo?: boolean }): ReactNode {
  const tr = useI18n();
  if (report.findings.length === 0) {
    return <EmptyState>{tr.t("checks.none")}</EmptyState>;
  }
  if (collapseInfo) {
    const important = report.findings.filter((f) => f.severity !== "info");
    const notes = report.findings.filter((f) => f.severity === "info");
    if (notes.length > 0) {
      return (
        <div className="stack-sm">
          {important.length > 0 ? <CheckFindings report={{ ...report, findings: important }} /> : null}
          <details className="check-notes">
            <summary>{tr.tp("checks.moreInfo", notes.length)}</summary>
            <CheckFindings report={{ ...report, findings: notes }} />
          </details>
        </div>
      );
    }
  }
  return (
    <TableWrap label={tr.t("checks.caption")}>
      <table className="table">
        <caption>{tr.t("checks.caption")}</caption>
        <thead>
          <tr>
            <th scope="col">{tr.t("checks.severity")}</th>
            <th scope="col">{tr.t("checks.message")}</th>
            <th scope="col">{tr.t("checks.location")}</th>
          </tr>
        </thead>
        <tbody>
          {report.findings.map((f, index) => (
            <tr key={`${f.code}-${f.file ?? ""}-${String(f.line ?? 0)}-${String(index)}`}>
              <td>
                <Badge tone={f.severity === "block" ? "danger" : f.severity === "warn" ? "warning" : "neutral"}>
                  {tr.t(`checks.sev.${f.severity}`)}
                </Badge>
              </td>
              <td>
                {tr.core(f.message_key)}
                {f.detail === null ? null : <span className="meta"> ({f.detail})</span>}
              </td>
              <td>
                <code>{f.file === null ? "–" : f.line === null ? f.file : `${f.file}:${String(f.line)}`}</code>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </TableWrap>
  );
}

/** Plain wording of a change's subject: a permission as a sentence, everything else as is. */
function changeSubject(change: CapabilityChange, t: (key: MessageKey, params?: Params) => string): string | null {
  if (change.kind !== "permission") return null;
  const line = describeScope(change.subject);
  return line.key === "runner.access.unknownScope" ? null : t(line.key, line.params);
}

/** Before and after of a change, with reach values in words. */
/** A value longer than this, written as JSON, is shown on demand instead of in the line. */
const LONG_VALUE = 60;

function isLongJson(value: string | null): boolean {
  return value !== null && value.length > LONG_VALUE && (value.startsWith("{") || value.startsWith("["));
}

function changeValue(change: CapabilityChange, value: string | null, tr: Translator): string {
  if (value === null) return "–";
  if (change.kind === "visibility" && change.subject === "reach") return tr.label("reach", value);
  if (change.kind === "store_grant") {
    const grant = grantSignature(value);
    if (grant !== undefined) return rightsWords(tr, grant.ops, grant.rows, grant.assign);
  }
  // A data class reads in words ("Intern"), not as its code (usability review).
  if ((DATA_CLASSES as readonly string[]).includes(value)) return tr.label("dataClass", value);
  return value;
}

/**
 * The changes with one row per model: `llm:<model>` and `llm:<model>:data`
 * with the same operation are one model, shown as the row that says data goes
 * to it (usability review: two rows for one model read as two models).
 */
export function oneRowPerModel(changes: readonly CapabilityChange[]): CapabilityChange[] {
  const withData = new Set(changes.filter((c) => c.kind === "permission" && /^llm:[^:]+:data$/u.test(c.subject)).map((c) => `${c.op} ${c.subject.slice(0, -":data".length)}`));
  return changes.filter((c) => !(c.kind === "permission" && /^llm:[^:]+$/u.test(c.subject) && withData.has(`${c.op} ${c.subject}`)));
}

function pretty(value: string | null): string {
  if (value === null) return "–";
  try {
    return JSON.stringify(JSON.parse(value), null, 2);
  } catch {
    return value;
  }
}

/** Before and after of one change: short values in the line, long settings on demand. */
function ChangeValues({ change }: { readonly change: CapabilityChange }): ReactNode {
  const tr = useI18n();
  if (change.before === null && change.after === null) return null;
  if (!isLongJson(change.before) && !isLongJson(change.after)) {
    return (
      <span className="meta">
        {" "}
        {tr.t("diff.beforeAfter", { before: changeValue(change, change.before, tr), after: changeValue(change, change.after, tr) })}
      </span>
    );
  }
  return (
    <details className="change-details">
      <summary>{tr.t("diff.details")}</summary>
      {change.before === null ? null : (
        <>
          <div className="meta">{tr.t("diff.before")}</div>
          <pre>{pretty(change.before)}</pre>
        </>
      )}
      {change.after === null ? null : (
        <>
          <div className="meta">{tr.t("diff.after")}</div>
          <pre>{pretty(change.after)}</pre>
        </>
      )}
    </details>
  );
}

/** One capability change in plain language, e.g. "New: reads data (tool:erp/get_order:read)". */
export function CapabilityDiffList({ changes, label: listLabel }: { readonly changes: readonly CapabilityChange[]; readonly label?: string }): ReactNode {
  const { t, label } = useI18n();
  if (changes.length === 0) {
    return <EmptyState>{t("diff.empty")}</EmptyState>;
  }
  return (
    <ul className="change-list" aria-label={listLabel}>
      {oneRowPerModel(changes).map((c, index) => (
        <li key={`${c.kind}-${c.op}-${c.subject}-${String(index)}`}>
          <Badge tone={c.op === "added" ? "warning" : c.op === "removed" ? "neutral" : "info"}>{t(`diff.op.${c.op}`)}</Badge>
          <span>
            <strong>{label("diff.kind", c.kind)}</strong> {changeSubject(c, t) === null ? null : <span>{changeSubject(c, t)} </span>}
            <code className={changeSubject(c, t) === null ? undefined : "meta"}>{c.subject}</code>
            <ChangeValues change={c} />
          </span>
          <TierBadge tier={c.tier} />
        </li>
      ))}
    </ul>
  );
}

/** Data sheet: purpose, classes, retention, channels. */
export function DataSheetView({ sheet }: { readonly sheet: DataSheet }): ReactNode {
  const { t, tp, label: text } = useI18n();
  const label = useDataClassLabel();
  return (
    <dl className="dl">
      <dt>{t("dataSheet.purpose")}</dt>
      <dd>{sheet.purpose ?? t("dataSheet.notSet")}</dd>
      <dt>{t("dataSheet.classes")}</dt>
      <dd>{sheet.data_classes.length === 0 ? t("dataSheet.none") : sheet.data_classes.map(label).join(", ")}</dd>
      <dt>{t("dataSheet.personal")}</dt>
      <dd>{sheet.personal_data ? t("common.yes") : t("common.no")}</dd>
      <dt>{t("dataSheet.retention")}</dt>
      <dd>{sheet.retention_days === null ? t("dataSheet.notSet") : tp("dataSheet.days", sheet.retention_days)}</dd>
      <dt>{t("dataSheet.reach")}</dt>
      <dd>{text("reach", sheet.reach)}</dd>
      <dt>{t("dataSheet.llm")}</dt>
      <dd>{sheet.llm_with_data ? t("dataSheet.llmWithData") : t("dataSheet.llmNoData")}</dd>
      <dt>{t("dataSheet.exports")}</dt>
      <dd>{sheet.export_formats.length === 0 ? t("dataSheet.none") : sheet.export_formats.map((f) => f.toUpperCase()).join(", ")}</dd>
      <dt>{t("dataSheet.egress")}</dt>
      <dd>{sheet.egress_targets.length === 0 ? t("dataSheet.none") : sheet.egress_targets.join(", ")}</dd>
      <dt>{t("dataSheet.identity.title")}</dt>
      <dd>
        <PlatformIdentityNote sources={platformIdentitySourcesOf(sheet)} />
      </dd>
    </dl>
  );
}

/**
 * Whose rights a data sheet's sources use (contract §5 S5). Views on a
 * `service` source run with the platform's database login; the person is then
 * limited only by groups, parameters and the minimum group size, which the
 * sheet must say plainly.
 */
export function PlatformIdentityNote({ sources }: { readonly sources: readonly string[] }): ReactNode {
  const { t } = useI18n();
  if (sources.length === 0) return <>{t("dataSheet.identity.person")}</>;
  return (
    <span className="stack-xs">
      <PlatformIdentityBadge />
      <span>{t("dataSheet.identity.platform", { sources: sources.join(", ") })}</span>
    </span>
  );
}

/** "Runs with platform rights" (contract §5 S5); never shown without the server saying so. */
export function PlatformIdentityBadge(): ReactNode {
  const { t } = useI18n();
  return (
    <Badge tone="warning" icon="server">
      {t("catalog.platformIdentity")}
    </Badge>
  );
}
