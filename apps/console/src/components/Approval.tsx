/**
 * Who approves a version, in words (ADR-0109).
 *
 * A review lists entries; each is decided by any one of its alternatives: a
 * person, a group or an approver role. The server sends names as they were
 * when the version was requested and never an account or group id. Older
 * answers name roles only, so every text falls back to the role's label.
 */
import type { ReactNode } from "react";

import type { ApprovalEntry, VersionApproval } from "../api/types";
import { type Translator, useI18n } from "../i18n";

/** "Sales, Pia Person or Information security": the alternatives of one entry. */
export function entryText(tr: Translator, entry: ApprovalEntry): string {
  return tr.list(
    entry.alternatives.map((a) => (a.kind === "role" ? tr.label("approver", a.role ?? "") : (a.label?.[tr.locale] ?? tr.t("approval.unnamed")))),
    "disjunction",
  );
}

/** Name of the entry `key`: its alternatives, or the role's label without entries. */
export function approverText(tr: Translator, entries: readonly ApprovalEntry[] | undefined, key: string): string {
  const entry = entries?.find((e) => e.key === key);
  return entry === undefined ? tr.label("approver", key) : entryText(tr, entry);
}

/** What the author reads before submitting: who decides and when, or that nobody has to. */
export function approvalSentence(tr: Translator, approval: VersionApproval): string {
  const { t, tp } = tr;
  if (approval.when === "none") return `${t("approval.none")} ${tr.label("approval.noneBecause", approval.reason)}`;
  // Every entry is a decision of its own, so "and" joins them while "or" joins the alternatives.
  const who = tr.list(approval.entries.map((e) => (approval.entries.length > 1 && e.alternatives.length > 1 ? `(${entryText(tr, e)})` : entryText(tr, e))));
  const parts = [approval.when === "live_first" ? tp("approval.liveFirst", approval.days, { who }) : t("approval.beforeUse", { who })];
  if (approval.when === "before_use" && approval.days > 0) parts.push(tp("approval.target", approval.days));
  if (approval.reason !== "required") parts.push(tr.label("approval.because", approval.reason));
  if (approval.entries.length > 1 && approval.distinct_people) parts.push(t("approval.distinct"));
  return parts.join(" ");
}

export function ApprovalSentence({ approval }: { readonly approval: VersionApproval }): ReactNode {
  return <p>{approvalSentence(useI18n(), approval)}</p>;
}
