/**
 * The form of the page "Approvals" and the document behind it (ADR-0109).
 *
 * The page edits two rows (apps for a team; sensitive data and effects on the
 * outside) and the additional approvals. A row nobody has set follows the
 * organisation profile: it is shown, but it is not part of the document until
 * somebody changes it. The server checks every document again.
 */
import type { ApprovalRules, RuleApprover, RuleEntry, RuleRow } from "../../../api/types";
import type { Translator } from "../../../i18n";

export type Mode = RuleRow["mode"];
export type RowId = "T" | "H";
export type OnOverdue = "notify" | "revert_private";
export const ROW_IDS: readonly RowId[] = ["T", "H"];
export const CONDITIONS = ["connection", "data_source", "target", "team"] as const;
export type ConditionKind = (typeof CONDITIONS)[number];

/** Days offered when "usable at once" is chosen. */
const DEFAULT_DAYS = "14";
const MAX_DAYS = 90;
export const MAX_ENTRIES = 2;
export const MAX_ALTERNATIVES = 20;

export interface Approver {
  readonly kind: RuleApprover["kind"];
  readonly id: string;
  readonly label: { readonly de: string; readonly en: string } | null;
  readonly problem?: RuleApprover["problem"];
}

export interface RowState {
  /** False: the organisation profile answers, and nothing is stored for the row. */
  readonly configured: boolean;
  readonly mode: Mode;
  readonly days: string;
  readonly onOverdue: OnOverdue;
  /** One or two approvals; any one of the people in an approval gives it. */
  readonly entries: readonly (readonly Approver[])[];
}

export interface ExtraState {
  /** Stable while the page is open, so React and the focus keep the rule. */
  readonly key: number;
  readonly kind: ConditionKind;
  readonly id: string;
  readonly approvers: readonly Approver[];
}

export interface RulesState {
  readonly T: RowState;
  readonly H: RowState;
  readonly extra: readonly ExtraState[];
}

/** The document `PUT /config/approval-rules/default` takes. */
export interface RulesDocument {
  readonly tiers: Partial<Record<RowId, { mode: Mode; days?: number; on_overdue?: OnOverdue; entries: { alternatives: Approver[] }[] }>>;
  readonly additional: { when: { kind: ConditionKind; id: string }; entry: { alternatives: Approver[] } }[];
}

function approvers(entry: RuleEntry): Approver[] {
  return entry.alternatives.map((a) => ({ kind: a.kind, id: a.id, label: a.label ?? null, ...(a.problem == null ? {} : { problem: a.problem }) }));
}

function rowState(row: RuleRow): RowState {
  return {
    configured: row.configured,
    mode: row.mode,
    days: row.days === null ? DEFAULT_DAYS : String(row.days),
    onOverdue: row.on_overdue ?? "revert_private",
    // What the platform adds by itself (information security, works council) is not the row's.
    entries: row.entries.filter((e) => e.origin === "preset" || e.origin === "rule").map(approvers),
  };
}

export function rowOf(rules: ApprovalRules, id: RuleRow["tier"]): RuleRow {
  const row = rules.rows.find((r) => r.tier === id);
  if (row === undefined) throw new Error(`the server sent no row ${id}`);
  return row;
}

/** The row as the organisation profile alone answers it. */
export function profileRow(rules: ApprovalRules, id: RowId): RowState {
  const row = rules.profile_rows.find((r) => r.tier === id);
  if (row === undefined) throw new Error(`the server sent no profile row ${id}`);
  return rowState(row);
}

export function stateOf(rules: ApprovalRules): RulesState {
  return {
    T: rowState(rowOf(rules, "T")),
    H: rowState(rowOf(rules, "H")),
    extra: rules.additional.map((rule, key) => ({ key, kind: rule.when.kind, id: rule.when.id, approvers: approvers(rule.entry) })),
  };
}

const plain = ({ kind, id, label }: Approver): Approver => ({ kind, id, label });

function withoutLabel(a: Approver): Approver {
  const { label, ...rest } = plain(a);
  return (label === null ? rest : { ...rest, label }) as Approver;
}

export function documentOf(state: RulesState): RulesDocument {
  const tiers: RulesDocument["tiers"] = {};
  for (const id of ROW_IDS) {
    const row = state[id];
    if (!row.configured) continue;
    tiers[id] = {
      mode: row.mode,
      ...(row.mode === "live_first" ? { days: Number(row.days), on_overdue: row.onOverdue } : {}),
      entries: row.mode === "none" ? [] : row.entries.map((e) => ({ alternatives: e.map(withoutLabel) })),
    };
  }
  return { tiers, additional: state.extra.map((x) => ({ when: { kind: x.kind, id: x.id }, entry: { alternatives: x.approvers.map(withoutLabel) } })) };
}

/** What still has to be filled in, by field. */
export interface RowProblems {
  readonly days: boolean;
  /** Indexes of approvals nobody is named for. */
  readonly entries: readonly number[];
}

export function rowProblems(row: RowState): RowProblems {
  if (!row.configured || row.mode === "none") return { days: false, entries: [] };
  const days = Number(row.days);
  return {
    days: row.mode === "live_first" && !(Number.isInteger(days) && days >= 1 && days <= MAX_DAYS),
    entries: row.entries.flatMap((e, i) => (e.length === 0 ? [i] : [])),
  };
}

export function extraProblems(extra: ExtraState): { readonly id: boolean; readonly approvers: boolean } {
  return { id: extra.id === "", approvers: extra.approvers.length === 0 };
}

export function isComplete(state: RulesState): boolean {
  return (
    ROW_IDS.every((id) => {
      const p = rowProblems(state[id]);
      return !p.days && p.entries.length === 0;
    }) && state.extra.every((x) => !extraProblems(x).id && !extraProblems(x).approvers)
  );
}

// -- changes --------------------------------------------------------------------------------

/** Choosing when: an approval needs a place for names, "nobody" needs none. */
export function withMode(row: RowState, mode: Mode): RowState {
  return { ...row, configured: true, mode, entries: mode !== "none" && row.entries.length === 0 ? [[]] : row.entries };
}

/** People somebody chose before; the profile's roles do not count as chosen. */
function chosen(row: RowState): readonly (readonly Approver[])[] {
  return row.configured && row.entries.length > 0 ? row.entries : [[]];
}

/** "Simple": teams need nobody, sensitive apps one approval before use. */
export function simple(state: RulesState): RulesState {
  return {
    ...state,
    T: { ...state.T, configured: true, mode: "none" },
    H: { ...state.H, configured: true, mode: "before_use", entries: chosen(state.H).slice(0, 1) },
  };
}

/** "Balanced": both need an approval before use. */
export function balanced(state: RulesState): RulesState {
  return {
    ...state,
    T: { ...state.T, configured: true, mode: "before_use", entries: chosen(state.T) },
    H: { ...state.H, configured: true, mode: "before_use", entries: chosen(state.H) },
  };
}

/** Takes the rules of the profile over as rules of the organisation. */
export function fromProfile(state: RulesState): RulesState {
  return { ...state, T: { ...state.T, configured: true }, H: { ...state.H, configured: true } };
}

// -- in words -------------------------------------------------------------------------------

export function approverName(tr: Translator, a: Approver): string {
  if (a.kind === "role") return tr.label("approver", a.id);
  return a.label?.[tr.locale] ?? tr.t(a.problem === "person_erased" ? "adminArea.approvalRules.erasedPerson" : "approval.unnamed");
}

function who(tr: Translator, entries: readonly (readonly Approver[])[]): string {
  return tr.list(entries.map((e) => tr.list(e.map((a) => approverName(tr, a)), "disjunction")));
}

/** One sentence per row: "Usable only after one of these people agreed: …". */
export function rowText(tr: Translator, row: Pick<RowState, "mode" | "days" | "entries">): string {
  if (row.mode === "none") return tr.t("adminArea.approvalRules.says.none");
  const people = who(tr, row.entries);
  const text =
    row.mode === "live_first"
      ? tr.tp("adminArea.approvalRules.says.liveFirst", Number(row.days), { who: people })
      : tr.t("adminArea.approvalRules.says.beforeUse", { who: people });
  return row.entries.length > 1 ? `${text} ${tr.t("adminArea.approvalRules.says.both")}` : text;
}

function extraText(tr: Translator, rule: RulesDocument["additional"][number]): string {
  return tr.t("adminArea.approvalRules.says.extra", {
    when: tr.t(`adminArea.approvalRules.extra.when.${rule.when.kind}`, { name: rule.when.id }),
    who: who(tr, [rule.entry.alternatives]),
  });
}

export interface Change {
  readonly key: string;
  readonly title: string;
  readonly before: string | null;
  readonly after: string | null;
}

function documentRow(tr: Translator, doc: RulesDocument, id: RowId, profile: Record<RowId, string>): string {
  const row = doc.tiers[id];
  if (row === undefined) return profile[id];
  return rowText(tr, { mode: row.mode, days: String(row.days ?? 0), entries: row.entries.map((e) => e.alternatives) });
}

/** What saving `after` would change against `before`, in sentences. */
export function changes(tr: Translator, before: RulesDocument, after: RulesDocument, profile: Record<RowId, string>): Change[] {
  const found: Change[] = [];
  for (const id of ROW_IDS) {
    const [was, now] = [documentRow(tr, before, id, profile), documentRow(tr, after, id, profile)];
    const [had, has] = [before.tiers[id] !== undefined, after.tiers[id] !== undefined];
    if (was !== now || had !== has || JSON.stringify(before.tiers[id]?.on_overdue) !== JSON.stringify(after.tiers[id]?.on_overdue)) {
      found.push({ key: id, title: tr.t(`adminArea.approvalRules.rows.${id}.title`), before: was, after: now });
    }
  }
  const lines = (doc: RulesDocument): string[] => doc.additional.map((r) => extraText(tr, r));
  const [old, next] = [lines(before), lines(after)];
  const title = tr.t("adminArea.approvalRules.extra.title");
  for (const line of old.filter((l) => !next.includes(l))) found.push({ key: `-${line}`, title, before: line, after: null });
  for (const line of next.filter((l) => !old.includes(l))) found.push({ key: `+${line}`, title, before: null, after: line });
  return found;
}

/** A stored document as the page compares it; the server omits what is empty. */
export function readDocument(raw: unknown): RulesDocument {
  const doc = (raw ?? {}) as Partial<RulesDocument>;
  return { tiers: doc.tiers ?? {}, additional: doc.additional ?? [] };
}

export function sameDocument(a: RulesDocument, b: RulesDocument): boolean {
  const canonical = (doc: RulesDocument): string => {
    const names = (e: { alternatives: readonly Approver[] }): string[] => e.alternatives.map((x) => `${x.kind}:${x.id}`).sort();
    return JSON.stringify([
      ROW_IDS.map((id) => {
        const row = doc.tiers[id];
        return row === undefined ? null : [row.mode, row.days ?? null, row.mode === "live_first" ? (row.on_overdue ?? "revert_private") : null, row.entries.map(names)];
      }),
      doc.additional.map((r) => [r.when.kind, r.when.id, names(r.entry)]),
    ]);
  };
  return canonical(a) === canonical(b);
}
