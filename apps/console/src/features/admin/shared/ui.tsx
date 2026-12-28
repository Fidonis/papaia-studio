/**
 * Building blocks shared by the administration, inventory and compliance
 * screens: permission gate, query states, reason chains and small facts.
 *
 * They exist so that every screen handles loading, empty, error and
 * "not allowed" the same way, and explains policy decisions with the same
 * words the gateway uses (`policy.*` texts from `papaia_studio_core`).
 */
import type { UseQueryResult } from "@tanstack/react-query";
import type { ReactNode } from "react";

import type { ApiError } from "../../../api/http";
import { asDataClass } from "../../../api/types";
import { Badge, type BadgeTone, ErrorState, LoadingBlock, StatePage } from "../../../components/Feedback";
import { DataClassBadge } from "../../../components/Governance";
import { Icon } from "../../../components/Icon";
import { useI18n } from "../../../i18n";
import { type Capability, useCan } from "../permissions";

/**
 * Renders `children` only when the session holds `capability`; otherwise the
 * kit's state page "Kein Zugang" (the same text and structure in every
 * module, PLT-73). The server refuses the calls anyway; this avoids a page
 * full of error boxes for people who followed a link.
 */
export function RequireCapability({ capability, children }: {
  readonly capability: Capability | readonly Capability[];
  /** Title of the page for people with access; the state page names no page or object. */
  // eslint-disable-next-line @typescript-eslint/no-unused-destructure-type-properties -- every caller names its page
  readonly title: string;
  readonly children: ReactNode;
}): ReactNode {
  const allowed = useCan();
  const list: readonly Capability[] = typeof capability === "string" ? [capability] : capability;
  if (list.some(allowed)) return children;
  return <StatePage kind="no_access" />;
}

export interface QueryViewProps<T> {
  readonly query: UseQueryResult<T, ApiError>;
  readonly children: (data: T) => ReactNode;
  /** Whether the answer counts as empty (renders `empty` instead of `children`). */
  readonly isEmpty?: (data: T) => boolean;
  readonly empty?: ReactNode;
  readonly loadingLines?: number;
}

/** Loading skeleton, error with retry, empty state or content for one query. */
export function QueryView<T>({ query, children, isEmpty, empty, loadingLines = 3 }: Readonly<QueryViewProps<T>>): ReactNode {
  if (query.isPending) return <LoadingBlock lines={loadingLines} />;
  if (query.isError) return <ErrorState error={query.error} onRetry={() => void query.refetch()} />;
  if (isEmpty?.(query.data) === true) return empty ?? null;
  return children(query.data);
}

/** Data class pill that accepts the server's plain strings (unknown = highest class). */
export function ClassPill({ value }: { readonly value: string | null | undefined }): ReactNode {
  if (value === null || value === undefined || value === "") return <span className="meta">–</span>;
  return <DataClassBadge value={asDataClass(value)} />;
}

const RULE_RESULT_TONE: Readonly<Record<string, BadgeTone>> = { pass: "success", fail: "danger", not_evaluated: "neutral" };

/**
 * The rule chain of a decision (spec §5.3: first deny wins), in the order the
 * gateway checks it: each rule passed, failed or was not reached.
 */
export function ReasonChain({ trace, label }: {
  readonly trace: readonly Readonly<Record<string, string>>[];
  readonly label: string;
}): ReactNode {
  const { t, label: text } = useI18n();
  return (
    <ol className="reason-chain" aria-label={label}>
      {trace.map((step, index) => {
        const rule = step["rule"] ?? `#${String(index + 1)}`;
        const result = step["result"] ?? "not_evaluated";
        return (
          <li key={`${rule}-${String(index)}`} className={`reason-chain__step reason-chain__step--${result}`}>
            <Icon name={result === "pass" ? "circle-check" : result === "fail" ? "circle-x" : "circle"} size={14} />
            <span className="reason-chain__rule">{text("adminArea.rules", rule)}</span>
            <Badge tone={RULE_RESULT_TONE[result] ?? "neutral"}>{text("adminArea.ruleResults", result)}</Badge>
          </li>
        );
      })}
      {trace.length === 0 ? <li className="meta">{t("adminArea.common.noTrace")}</li> : null}
    </ol>
  );
}

/**
 * Plain-language text for a reason code: the `papaia_studio_core` text when the
 * core knows the code (the same sentence the gateway and the CLI use),
 * otherwise the console's own label for codes of the flow register and the
 * gateway, otherwise the code itself so nothing is hidden.
 */
export function useReasonText(): (code: string) => string {
  const { core, t, label } = useI18n();
  const generic = t("errors.generic");
  return (code) => {
    const text = core(`policy.${code}`);
    return text === generic ? label("adminArea.reasons", code) : text;
  };
}

/** Allow / deny badge with the plain-language reason. */
export function DecisionBadge({ allow, reason, constrained = false }: {
  readonly allow: boolean;
  readonly reason: string;
  readonly constrained?: boolean;
}): ReactNode {
  const { t } = useI18n();
  const reasonText = useReasonText();
  const tone: BadgeTone = !allow ? "danger" : constrained ? "warning" : "success";
  return (
    <span className="decision">
      <Badge tone={tone} icon={allow ? "circle-check" : "ban"}>
        {!allow ? t("adminArea.common.denied") : constrained ? t("adminArea.common.allowedWithConditions") : t("adminArea.common.allowed")}
      </Badge>
      <span className="decision__reason">{reasonText(reason)}</span>
    </span>
  );
}

/** Obligations (`aggregate_min_k=5`, `route_llm_local_only`) as readable chips. */
export function Obligations({ items }: { readonly items: readonly string[] }): ReactNode {
  const { label } = useI18n();
  if (items.length === 0) return null;
  return (
    <ul className="chip-list">
      {items.map((o) => {
        const [name = o, value] = o.split("=", 2);
        return (
          <li key={o} className="chip">
            {label("adminArea.obligations", name, { value: value ?? "" })}
          </li>
        );
      })}
    </ul>
  );
}

/** Short hash or id in monospace with the full value as a title (shared component). */
export { ShortId } from "../../../components/ShortId";
