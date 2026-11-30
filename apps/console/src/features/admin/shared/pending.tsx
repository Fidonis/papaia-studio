/**
 * Four eyes for new catalog entries (contract §3 B-4EYES).
 *
 * A new connector, data source or outbound target with an address and a
 * secret is the most direct way to move data out; it therefore waits for a
 * second administrator, like a change does. The list views mark entries that
 * still wait ("Awaiting confirmation"), and the confirmation dialog lists the
 * addresses and secret references the new entry would introduce, so the
 * second person checks exactly those. Detection reads the canonical YAML diff
 * the server sends: a creation is a single hunk starting at `-0,0`.
 *
 * A data source that hands the person to row-level security by
 * `preferred_username` or `email` gets its own warning (RT-11, ADR-0053 item
 * 4): those names can be changeable at the identity provider.
 */
import { classes } from "@papaia/kit";
import type { ReactNode } from "react";

import { isPendingCreation } from "../../../api/contract02";
import { Alert, Badge } from "../../../components/Feedback";
import { useI18n } from "../../../i18n";

const CREATION_HUNK = /^@@ -0,0 \+\d+(?:,\d+)? @@/mu;
const ENDPOINT_FIELD = /^\+\s*(?:-\s*)?([a-z_]*(?:url|base_url|endpoint|host|token_endpoint|_ref))\s*:\s*(.+)$/u;

/** Address and secret fields a creation diff introduces, or `null` when the diff is not a creation. */
export function newEndpoints(diff: string): { readonly field: string; readonly value: string }[] | null {
  if (!CREATION_HUNK.test(diff)) return null;
  const out: { field: string; value: string }[] = [];
  for (const line of diff.split("\n")) {
    if (line.startsWith("+++")) continue;
    const match = ENDPOINT_FIELD.exec(line);
    if (match?.[1] !== undefined && match[2] !== undefined) out.push({ field: match[1], value: match[2].trim().replace(/^["']|["']$/gu, "") });
  }
  return out;
}

/** Warning above the diff of a creation that introduces addresses or secrets. */
export function NewEndpointWarning({ diff }: { readonly diff: string }): ReactNode {
  const { t } = useI18n();
  const endpoints = newEndpoints(diff);
  if (endpoints === null || endpoints.length === 0) return null;
  return (
    <Alert tone="warning" title={t("adminArea.changes.newEndpointTitle")}>
      <p>{t("adminArea.changes.newEndpointWarning")}</p>
      <ul>
        {endpoints.map((e) => (
          <li key={`${e.field}-${e.value}`}>
            <code>{e.field}</code>: <code>{e.value}</code>
          </li>
        ))}
      </ul>
    </Alert>
  );
}

/** Claims a person may be able to change at the identity provider (RT-11). */
export const MUTABLE_USER_CLAIMS = ["preferred_username", "email"] as const;
export type MutableUserClaim = (typeof MUTABLE_USER_CLAIMS)[number];

function asMutableClaim(value: unknown): MutableUserClaim | null {
  return value === "preferred_username" || value === "email" ? value : null;
}

const USER_CLAIM_LINE = /^\+\s*["']?user_claim["']?\s*:\s*["']?([a-z_]+)["']?\s*,?\s*$/mu;

/** The changeable claim a data-source diff adds as `user_claim`, if any. */
export function mutableUserClaimInDiff(diff: string): MutableUserClaim | null {
  for (const line of diff.split("\n")) {
    if (line.startsWith("+++")) continue;
    const match = USER_CLAIM_LINE.exec(line);
    const claim = asMutableClaim(match?.[1]);
    if (claim !== null) return claim;
  }
  return null;
}

/** The changeable claim a stored `user_context` data source uses, if any. */
export function mutableUserClaimOf(source: { readonly identity?: string; readonly options?: Readonly<Record<string, unknown>> }): MutableUserClaim | null {
  if (source.identity !== "user_context") return null;
  const context = source.options?.["user_context"];
  if (typeof context !== "object" || context === null) return null;
  return asMutableClaim((context as Record<string, unknown>)["user_claim"]);
}

/** Warning above the diff of a data source that relies on a changeable name (RT-11). */
export function MutableClaimWarning({ diff }: { readonly diff: string }): ReactNode {
  const { t } = useI18n();
  const claim = mutableUserClaimInDiff(diff);
  if (claim === null) return null;
  return (
    <Alert tone="warning" title={t("adminArea.changes.mutableClaimTitle")}>
      <p>{t("adminArea.changes.mutableClaimWarning", { claim })}</p>
    </Alert>
  );
}

/** "Awaiting confirmation" next to an entry that a second person has not confirmed yet. */
export function PendingCreationBadge({ entry }: { readonly entry: unknown }): ReactNode {
  const { t } = useI18n();
  if (!isPendingCreation(entry)) return null;
  return (
    <span title={t("adminArea.catalog.pendingCreationHint")}>
      {" "}
      <Badge tone="warning" icon="clock">{t("adminArea.catalog.pendingCreation")}</Badge>
      <span className={classes.srOnly}> {t("adminArea.catalog.pendingCreationHint")}</span>
    </span>
  );
}
