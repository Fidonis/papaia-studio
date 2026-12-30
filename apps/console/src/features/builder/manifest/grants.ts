/**
 * "Who may read / who may write" of an app table as manifest grants
 * (`spec.store.tables[].grants`). The form offers choices only: the owners,
 * everybody who may open the app (ADR-0093) and the directory groups. Writing a table implies reading it. Without any
 * choice the grants are removed and only the owners use the table.
 *
 * Grants written in the manifest file with finer rights (insert only, own rows
 * for one group only) stay exactly as written until their subject is toggled
 * in the form; only the toggled subject is normalised to the form's choices
 * and keeps its written row scope. A new group gets the form's row choice.
 */
import { isRecord, items, text } from "./model";
import type { Value } from "./yamlDoc";

export const OWNER = "owner";
/** Everybody who may open the app. A group name never starts with a space, so no group has this id. */
export const AUDIENCE = " audience";

export interface GrantChoices {
  /** Subjects that may read: {@link OWNER}, {@link AUDIENCE} or a group id. */
  readonly read: readonly string[];
  /** Subjects that may insert, update and delete (and therefore read). */
  readonly write: readonly string[];
  /** Every group sees and changes only the rows its members created. */
  readonly ownRows: boolean;
  /** Entries are assigned to people (ADR-0104): own rows then include the assigned ones. */
  readonly assigned: boolean;
  /** Subjects that may say whom an entry is assigned to. */
  readonly assign: readonly string[];
  /** Display names of groups, as stored with their grants. */
  readonly labels: Readonly<Record<string, string>>;
  /** Grants as written in the file, per subject. */
  readonly written: Readonly<Record<string, Value>>;
  /** Subjects changed in the form; the others keep their written grant verbatim. */
  readonly touched: readonly string[];
  /** Subjects whose right to assign was changed in the form: their rows follow the form's choice. */
  readonly assignTouched?: readonly string[];
}

function subjectOf(grant: Record<string, unknown>): string | undefined {
  const who = grant["who"];
  if (!isRecord(who)) return undefined;
  if (who["kind"] === "owner") return OWNER;
  if (who["kind"] === "audience") return AUDIENCE;
  if (who["kind"] === "group" && typeof who["id"] === "string")
    return who["id"];
  return undefined;
}

/** The choices a table's grants express. */
export function grantChoices(table: unknown): GrantChoices {
  const read: string[] = [];
  const write: string[] = [];
  const labels: Record<string, string> = {};
  const written: Record<string, Value> = {};
  const assign: string[] = [];
  let ownRows = false;
  for (const grant of items(table, ["grants"])) {
    if (!isRecord(grant)) continue;
    const subject = subjectOf(grant);
    if (subject === undefined) continue;
    const label = text(grant, ["who", "label"]);
    if (label !== "") labels[subject] = label;
    written[subject] = grant as Value;
    if (
      grant["insert"] === true ||
      grant["update"] === true ||
      grant["delete"] === true
    )
      write.push(subject);
    if (grant["read"] === true || write.includes(subject)) read.push(subject);
    if (grant["assign"] === true) assign.push(subject);
    if (subject !== OWNER && (grant["rows"] === "own" || grant["rows"] === "involved")) ownRows = true;
  }
  return { read, write, ownRows, assigned: isRecord(table) && isRecord(table["assignment"]), assign, labels, written, touched: [] };
}

/** Whether `subject` sees only its own rows: as written in the file, else the form's choice. Whoever assigns sees all. */
function rowsOf(choices: GrantChoices, subject: string): "own" | "involved" | undefined {
  if (subject === OWNER || choices.assign.includes(subject)) return undefined;
  const original = choices.written[subject];
  if (isRecord(original) && !choices.assignTouched?.includes(subject)) return original["rows"] === "own" || original["rows"] === "involved" ? original["rows"] : undefined;
  return choices.ownRows ? narrow(choices.assigned) : undefined;
}

function narrow(assigned: boolean): "own" | "involved" {
  return assigned ? "involved" : "own";
}

/** The grants for a set of choices; `undefined` when nothing is chosen (owner default). */
export function grantsFor(choices: GrantChoices): Value[] | undefined {
  const subjects = [...new Set([...choices.read, ...choices.write])];
  if (subjects.length === 0) return undefined;
  // Owners first, then the groups in the order they were chosen.
  subjects.sort((a, b) => Number(b === OWNER) - Number(a === OWNER));
  return subjects.map((subject) => {
    const original = choices.written[subject];
    if (original !== undefined && !choices.touched.includes(subject)) return original;
    const writes = choices.write.includes(subject);
    const label = choices.labels[subject];
    const rows = rowsOf(choices, subject);
    const who: Value =
      subject === OWNER
        ? { kind: "owner" }
        : subject === AUDIENCE
        ? { kind: "audience" }
        : {
            kind: "group",
            id: subject,
            ...(label === undefined ? {} : { label }),
          };
    return {
      who,
      read: true,
      ...(writes ? { insert: true, update: true, delete: true } : {}),
      ...(choices.assign.includes(subject) ? { assign: true } : {}),
      ...(rows === undefined ? {} : { rows }),
    };
  });
}

/** Choices after one subject was switched on or off for reading or writing. */
export function toggle(
  choices: GrantChoices,
  subject: string,
  right: "read" | "write",
  on: boolean,
  label?: string,
): GrantChoices {
  const empty = choices.read.length === 0 && choices.write.length === 0;
  // The first choice keeps the owners' rights: declaring grants replaces the default.
  let read = empty && on ? [OWNER] : [...choices.read];
  let write = empty && on ? [OWNER] : [...choices.write];
  if (right === "write") {
    write = on
      ? [...write.filter((s) => s !== subject), subject]
      : write.filter((s) => s !== subject);
    if (on && !read.includes(subject)) read = [...read, subject];
  } else {
    read = on
      ? [...read.filter((s) => s !== subject), subject]
      : read.filter((s) => s !== subject);
    if (!on) write = write.filter((s) => s !== subject);
  }
  const assign = read.includes(subject) ? (empty && on && choices.assigned ? [...new Set([OWNER, ...choices.assign])] : choices.assign) : choices.assign.filter((s) => s !== subject);
  const labels =
    label === undefined
      ? choices.labels
      : { ...choices.labels, [subject]: label };
  const touched = choices.touched.includes(subject) ? choices.touched : [...choices.touched, subject];
  return { ...choices, read, write, assign, labels, touched };
}

/** Choices after the right to assign was given or taken; it includes reading. */
export function setAssign(choices: GrantChoices, subject: string, on: boolean, label?: string): GrantChoices {
  const base = on && !choices.read.includes(subject) ? toggle(choices, subject, "read", true, label) : choices;
  return {
    ...base,
    assign: on ? [...base.assign.filter((s) => s !== subject), subject] : base.assign.filter((s) => s !== subject),
    touched: [...new Set([...base.touched, subject])],
    assignTouched: [...new Set([...(base.assignTouched ?? []), subject])],
  };
}

/** Choices after "only their own entries" was switched; kept grants keep their operations. */
export function setOwnRows(choices: GrantChoices, on: boolean): GrantChoices {
  const written = Object.fromEntries(
    Object.entries(choices.written).map(([subject, grant]): [string, Value] => {
      if (subject === OWNER || choices.assign.includes(subject) || typeof grant !== "object" || grant === null || Array.isArray(grant))
        return [subject, grant];
      const rest = Object.fromEntries(Object.entries(grant).filter(([key]) => key !== "rows"));
      return [subject, on ? { ...rest, rows: narrow(choices.assigned) } : rest];
    }),
  );
  return { ...choices, ownRows: on, written };
}
