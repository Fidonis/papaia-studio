/**
 * Plain-language texts of the share dialog (ADR-0060): what stops a request
 * and what to do next, the check findings worth acting on, and the capability
 * diff as sentences ("The app may take photos") instead of scope strings.
 *
 * Pure functions over the publish preview, so the dialog, the checks panel
 * and the settings form say the same thing.
 */
import { ApiError } from "../../api/http";
import type { CapabilityChange, CheckFinding, PublishPreview } from "../../api/types";
import type { MessageKey, Translator } from "../../i18n";

/** Where the author fixes a refusal. */
export type RefusalAction = "deputy" | "settings" | "manage" | "qualification" | "none";

export interface Refusal {
  readonly code: string;
  readonly text: string;
  readonly action: RefusalAction;
}

const QUALIFICATION = new Set(["qualification_required", "qualification_expired", "author_ceiling", "attribute_required"]);
const SETTINGS = new Set(["team_membership_required", "invalid_manifest", "slug_mismatch", "purpose_forbidden"]);

/**
 * The refusal the preview reports, as text and next step; `undefined` when
 * the request is allowed. A missing deputy is solved inline, a missing team
 * membership in the settings, a missing level on the qualification page.
 */
export function refusalOf(tr: Translator, preview: Pick<PublishPreview, "authorization" | "owners">): Refusal | undefined {
  const { authorization, owners } = preview;
  if (authorization.allowed) return undefined;
  const code = authorization.reason_code;
  if (code === "owners_required") {
    if (owners.accountable_missing) return { code, text: tr.t("share.refusal.accountable_missing"), action: "manage" };
    return { code, text: tr.t("share.refusal.owners_required"), action: owners.may_choose_deputy ? "deputy" : "manage" };
  }
  if (code === "emergency_contact_required") return { code, text: tr.t("share.refusal.emergency_contact_required"), action: "manage" };
  if (QUALIFICATION.has(code)) {
    const level = authorization.required_level;
    const text = level === null ? tr.t("share.refusal.qualification") : tr.t("share.refusal.qualificationLevel", { level });
    return { code, text, action: "qualification" };
  }
  if (SETTINGS.has(code)) return { code, text: tr.t(`share.refusal.${code}` as MessageKey), action: "settings" };
  if (code === "account_not_personal") return { code, text: tr.t("share.refusal.account_not_personal"), action: "none" };
  if (code === "checks_blocked") return { code, text: tr.t("share.refusal.checks_blocked"), action: "none" };
  const core = tr.core(`policy.${code}`);
  return { code, text: core === tr.t("errors.generic") ? tr.t("share.refusal.generic") : core, action: "none" };
}

/**
 * Why the server refused to *save* a draft, in the same terms as a refused
 * share request; `undefined` for anything that is not a policy refusal
 * (network, conflicts, server errors), which the caller reports as such.
 */
export function saveRefusalOf(tr: Translator, error: unknown): Refusal | undefined {
  if (!(error instanceof ApiError) || error.status !== 403) return undefined;
  const code = error.problem.reason_code;
  if (code === undefined) return undefined;
  if (QUALIFICATION.has(code)) {
    return { code, text: tr.t(code === "qualification_expired" ? "simple.save.refusedExpired" : code === "attribute_required" ? "simple.save.refusedAttribute" : "simple.save.refusedQualification"), action: "qualification" };
  }
  if (code === "account_not_personal") return { code, text: tr.t("share.refusal.account_not_personal"), action: "none" };
  const core = tr.core(`policy.${code}`);
  return { code, text: core === tr.t("errors.generic") ? tr.t("simple.save.refusedOther") : core, action: "none" };
}

/** Warnings and blocking findings once per message, most severe first; infos are left out. */
export function problemsOf(tr: Translator, findings: readonly CheckFinding[]): { text: string; severity: "warn" | "block"; count: number }[] {
  const groups = new Map<string, { text: string; severity: "warn" | "block"; count: number }>();
  for (const finding of findings) {
    if (finding.severity === "info") continue;
    const text = tr.core(finding.message_key);
    const key = `${finding.severity}\u0000${text}`;
    const group = groups.get(key);
    if (group === undefined) groups.set(key, { text, severity: finding.severity, count: 1 });
    else group.count += 1;
  }
  return [...groups.values()].sort((a, b) => (a.severity === b.severity ? 0 : a.severity === "block" ? -1 : 1));
}

/** Names the author gave tables and fields in the simple builder (`app.screens.json`). */
export interface PlainLabels {
  readonly tables?: Readonly<Record<string, string>>;
  /** Keyed by `table.column`. */
  readonly columns?: Readonly<Record<string, string>>;
  /** Display names of teams, keyed by group name. */
  readonly teams?: Readonly<Record<string, string>>;
}

/** A team's display name when known. */
export function teamName(labels: PlainLabels | undefined, team: string): string {
  return labels?.teams?.[team] ?? team;
}

function tableName(labels: PlainLabels, table: string): string {
  return labels.tables?.[table] ?? table;
}

function scopeSentence(tr: Translator, labels: PlainLabels, subject: string, added: boolean): string | undefined {
  const [kind = "", ...rest] = subject.split(":");
  const resource = rest.join(":");
  switch (kind) {
    case "media":
      if (resource === "speech") return tr.t(added ? "simple.speechScope.added" : "simple.speechScope.removed");
      return resource === "photo" ? tr.t(added ? "share.plain.photoAdded" : "share.plain.photoRemoved") : undefined;
    case "store":
      return tr.t(added ? "share.plain.storeAdded" : "share.plain.storeRemoved", { table: tableName(labels, resource) });
    case "offline":
      return tr.t(added ? "share.plain.offlineAdded" : "share.plain.offlineRemoved", { table: tableName(labels, resource) });
    case "view":
      return tr.t(added ? "share.plain.viewAdded" : "share.plain.viewRemoved", { name: resource });
    case "export":
      return tr.t(added ? "share.plain.exportAdded" : "share.plain.exportRemoved", { format: resource.toUpperCase() });
    case "egress":
      return tr.t(added ? "share.plain.egressAdded" : "share.plain.egressRemoved", { name: resource });
    case "llm": {
      const [model = resource, qualifier] = resource.split(":");
      if (!added) return tr.t("share.plain.llmRemoved", { name: model });
      return tr.t(qualifier === "data" ? "share.plain.llmDataAdded" : "share.plain.llmAdded", { name: model });
    }
    case "tool": {
      const cut = resource.lastIndexOf(":");
      const target = (cut < 0 ? resource : resource.slice(0, cut)).split("/")[0] ?? resource;
      const access = cut < 0 ? "read" : resource.slice(cut + 1);
      if (!added) return tr.t("share.plain.toolRemoved", { name: target });
      return tr.t(access === "read" ? "share.plain.toolReadAdded" : "share.plain.toolWriteAdded", { name: target });
    }
    default:
      return undefined;
  }
}

function changeSentence(tr: Translator, labels: PlainLabels, change: CapabilityChange): string {
  const added = change.op === "added";
  const fallback = tr.t("share.plain.other", { kind: tr.label("diff.kind", change.kind) });
  switch (change.kind) {
    case "permission":
    case "egress_target":
      return scopeSentence(tr, labels, change.subject, added) ?? fallback;
    case "store_table": {
      const key = change.op === "added" ? "share.plain.tableAdded" : change.op === "removed" ? "share.plain.tableRemoved" : "share.plain.tableChanged";
      return tr.t(key, { table: tableName(labels, change.subject) });
    }
    case "store_grant": {
      const colon = change.subject.indexOf(":");
      return tr.t("share.plain.grantChanged", { table: tableName(labels, colon < 0 ? change.subject : change.subject.slice(0, colon)) });
    }
    case "store_column":
    case "form_field": {
      const dot = change.subject.indexOf(".");
      const table = dot < 0 ? change.subject : change.subject.slice(0, dot);
      const column = dot < 0 ? change.subject : change.subject.slice(dot + 1);
      const key = change.op === "added" ? "share.plain.columnAdded" : change.op === "removed" ? "share.plain.columnRemoved" : "share.plain.columnChanged";
      return tr.t(key, { table: tableName(labels, table), column: labels.columns?.[change.subject] ?? column });
    }
    case "visibility":
      if (change.subject === "reach") {
        return tr.t("share.plain.reach", { before: tr.label("reach", change.before ?? "private"), after: tr.label("reach", change.after ?? "private") });
      }
      if (change.subject === "team") return tr.t("share.plain.team", { after: teamName(labels, change.after ?? "") });
      return tr.t(change.subject === "users" ? "share.plain.users" : "share.plain.groups");
    case "governance":
      return tr.t(change.subject === "audit_relevant" ? "share.plain.auditRelevant" : "share.plain.governance");
    case "audit_relevant":
      return tr.t("share.plain.auditRelevant");
    default:
      return fallback;
  }
}

/**
 * The capability diff as sentences, each once. A new table also shows up as
 * a store permission; the sentence about storing entries says it already.
 */
export function plainChanges(tr: Translator, changes: readonly CapabilityChange[], labels: PlainLabels = {}): string[] {
  const storedNew = new Set(changes.filter((c) => c.kind === "permission" && c.op === "added" && c.subject.startsWith("store:")).map((c) => c.subject.slice("store:".length)));
  const sentences: string[] = [];
  for (const change of changes) {
    if (change.kind === "store_table" && change.op === "added" && storedNew.has(change.subject)) continue;
    const sentence = changeSentence(tr, labels, change);
    if (!sentences.includes(sentence)) sentences.push(sentence);
  }
  return sentences;
}
