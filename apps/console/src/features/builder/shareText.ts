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

/** One line of the plain check list. */
export interface Problem {
  readonly code: string;
  readonly text: string;
  readonly severity: "warn" | "block";
  count: number;
}

/** The check that a shared app has a table nobody but its owners may use (ADR-0093). */
export const STORE_UNREACHABLE = "store.unreachable";

/** Warnings and blocking findings once per message, most severe first; infos are left out. */
export function problemsOf(tr: Translator, findings: readonly CheckFinding[]): Problem[] {
  const groups = new Map<string, Problem>();
  for (const finding of findings) {
    if (finding.severity === "info") continue;
    const text = tr.core(finding.message_key);
    const key = `${finding.severity}\u0000${text}`;
    const group = groups.get(key);
    if (group === undefined) groups.set(key, { code: finding.code, text, severity: finding.severity, count: 1 });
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
      if (resource === "file") return tr.t(added ? "share.plain.fileAdded" : "share.plain.fileRemoved");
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

const OPERATIONS = ["read", "insert", "update", "delete"] as const;

/** What a right allows, in words ("read, add, change (only their own entries)"). */
export function rightsWords(tr: Translator, operations: readonly string[], rows: string, assign = false): string {
  const words = OPERATIONS.filter((op) => operations.includes(op)).map((op) => tr.t(`share.rights.operations.${op}`));
  if (assign) words.push(tr.t("share.rights.operations.assign"));
  return tr.t(rows === "own" ? "share.rights.ownRows" : rows === "involved" ? "share.rights.involvedRows" : "share.rights.allRows", { operations: words.join(", ") });
}

/** The right a change describes (`{"ops": [...], "rows": "own"}`); `undefined` when it cannot be read. */
export function grantSignature(value: string | null): { readonly ops: readonly string[]; readonly rows: string; readonly assign: boolean } | undefined {
  try {
    const parsed: unknown = JSON.parse(value ?? "null");
    if (typeof parsed !== "object" || parsed === null) return undefined;
    const { ops, rows, assign } = parsed as { ops?: unknown; rows?: unknown; assign?: unknown };
    return Array.isArray(ops) && typeof rows === "string" ? { ops: ops.map(String), rows, assign: assign === true } : undefined;
  } catch {
    return undefined;
  }
}

/** What the person an entry is assigned to may fill in (ADR-0104), by the names of the columns. */
function assigneeSentence(tr: Translator, table: string, change: CapabilityChange): string {
  if (change.op === "removed") return tr.t("share.plain.assigneeRemoved", { table });
  try {
    const { columns } = JSON.parse(change.after ?? "null") as { columns?: unknown };
    if (Array.isArray(columns)) return tr.t("share.plain.assigneeWrites", { table, columns: columns.map(String).join(", ") });
  } catch {
    // Told without the columns.
  }
  return tr.t("share.plain.grantChanged", { table });
}

/**
 * Who gets which right on a table. The group is named only by its display
 * name; `null` for the owners' own full right, which every table has.
 */
function grantSentence(tr: Translator, labels: PlainLabels, change: CapabilityChange): string | null {
  const [table = change.subject, kind = "", ...rest] = change.subject.split(":");
  const name = tableName(labels, table);
  const fallback = tr.t("share.plain.grantChanged", { table: name });
  const group = rest.join(":");
  if (kind === "assignee") return assigneeSentence(tr, name, change);
  const known = labels.teams?.[group];
  const who = kind === "owner" || kind === "audience" ? tr.t(`share.rights.who.${kind}`) : known === undefined ? tr.t("share.rights.who.group") : tr.t("share.rights.who.team", { team: known });
  if (change.op === "removed") return grantSignature(change.before) === undefined ? fallback : tr.t("share.plain.grantRemoved", { who, table: name });
  const after = grantSignature(change.after);
  if (after === undefined) return fallback;
  if (kind === "owner" && after.rows === "all" && after.ops.length === OPERATIONS.length) return null;
  return tr.t("share.plain.grantAdded", { who, table: name, rights: rightsWords(tr, after.ops, after.rows, after.assign) });
}

/** The confirmation step behind a field of a step's hand-over: `<field> (<table>.<column>)` (ADR-0113). */
const STEP_SUFFIX = /^(.*) \(([^.()\s]+)\.([^.()\s]+)\)$/u;

/**
 * Which value a process gets, or no longer gets (ADR-0104): `<target>:<field>` and `<table>.<column>`.
 * A confirmation that goes on to a process (ADR-0113) adds its step, ` (<table>.<column>)`; its start
 * has no field of the process, so it gets a sentence of its own.
 */
function handoverSentence(tr: Translator, labels: PlainLabels, change: CapabilityChange): string {
  const cut = change.subject.indexOf(":");
  const process = change.subject.slice(0, cut);
  const rest = change.subject.slice(cut + 1);
  const removed = change.op === "removed";
  const value = change.after === null ? "" : (labels.columns?.[change.after] ?? change.after);
  const step = STEP_SUFFIX.exec(rest);
  if (step === null) {
    const values = { process, field: rest };
    return removed ? tr.t("share.plain.handoverRemoved", values) : tr.t("share.plain.handover", { ...values, value });
  }
  const [, field = "", table = "", column = ""] = step;
  const stepName = labels.columns?.[`${table}.${column}`] ?? `${table}.${column}`;
  if (field === "") return tr.t(removed ? "share.plain.handoverStepRemoved" : "share.plain.handoverStep", { process, step: stepName });
  const values = { process, field, step: stepName };
  return removed ? tr.t("share.plain.handoverAtStepRemoved", values) : tr.t("share.plain.handoverAtStep", { ...values, value });
}

function changeSentence(tr: Translator, labels: PlainLabels, change: CapabilityChange): string | null {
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
    case "store_grant":
      return grantSentence(tr, labels, change);
    case "handover":
      return handoverSentence(tr, labels, change);
    case "screen_rule":
      return tr.t(`share.plain.rule.${change.op}`, { rule: tr.label("share.plain.ruleName", change.subject.slice(change.subject.lastIndexOf(":") + 1)) });
    case "document_reading":
      return tr.t(change.op === "removed" ? "share.plain.readingRemoved" : "share.plain.reading");
    case "connection_call": {
      const target = change.subject.replace(/^egress:[a-z]+\/|^tool:|:(?:read|write|delete)$/gu, "");
      return tr.t("share.plain.call", { target });
    }
    case "label":
      return change.before === null || change.after === null ? tr.t("share.plain.label", { name: change.subject }) : tr.t("share.plain.labelChanged", { name: change.subject, before: change.before, after: change.after });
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
    if (sentence !== null && !sentences.includes(sentence)) sentences.push(sentence);
  }
  return sentences;
}
