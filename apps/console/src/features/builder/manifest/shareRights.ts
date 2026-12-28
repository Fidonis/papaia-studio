/**
 * Who may do what with the app's own tables, as one plain choice per table
 * when the app is shared (ADR-0093).
 *
 * The choices are written as manifest grants for the people the app is shared
 * with: the chosen groups for a team or a department, `audience` (everybody
 * who may open the app as a person) for the whole company. The owners keep
 * every right in each of them, because declared grants replace the default.
 *
 * Grants somebody wrote with finer rights fit none of the choices. They are
 * recognised as such ("keep") and stay as written until another choice is made.
 * Pure functions over the manifest text and the screens file.
 */
import type { Reach } from "../manifestEdit";
import { get, isRecord, items, storeTables, text } from "./model";
import { editManifest, manifestData, openManifest, type Value } from "./yamlDoc";

/** The four choices, in the order they are offered. */
export const RIGHTS = ["own", "all", "read", "owner"] as const;
export type Rights = (typeof RIGHTS)[number];
/** `keep`: rights written by hand that none of the four choices describes. */
export type RightsChoice = Rights | "keep";

const OPERATIONS = ["read", "insert", "update", "delete"] as const;
type Operation = (typeof OPERATIONS)[number];

/** A grant as the dialog and the change list read it. */
export interface GrantFacts {
  readonly who: "owner" | "audience" | "group";
  /** Group name; only for `group`. */
  readonly group?: string;
  /** Display name stored with the grant. */
  readonly label?: string;
  readonly operations: readonly Operation[];
  readonly rows: "all" | "involved" | "own";
  /** May say whom an entry is assigned to (ADR-0104). */
  readonly assign?: boolean;
}

/** One own table the app uses. */
export interface OwnTable {
  readonly name: string;
  /** `entry`: people only fill in a form; `shared`: a checklist or list shows the entries. */
  readonly use: "entry" | "shared";
  /** A column holds personal data, or the table's class says so. */
  readonly personal: boolean;
  readonly grants: readonly GrantFacts[];
  /** Its entries are assigned to people: "own" then covers what is assigned to them. */
  readonly assigned?: boolean;
}

const PERSONAL = new Set(["personal", "employee", "special", "professional_secret"]);
const EVERYTHING: readonly Operation[] = OPERATIONS;

const WHAT: Readonly<Record<Exclude<Rights, "owner">, { readonly operations: readonly Operation[]; readonly rows: "all" | "own" }>> = {
  own: { operations: EVERYTHING, rows: "own" },
  all: { operations: EVERYTHING, rows: "all" },
  read: { operations: ["read"], rows: "all" },
};

function rowsOf(value: unknown): GrantFacts["rows"] {
  return value === "own" || value === "involved" ? value : "all";
}

function factsOf(grant: unknown): GrantFacts | undefined {
  const kind = text(grant, ["who", "kind"]);
  if (kind !== "owner" && kind !== "audience" && kind !== "group") return undefined;
  const group = text(grant, ["who", "id"]);
  const label = text(grant, ["who", "label"]);
  return {
    who: kind,
    ...(kind === "group" ? { group } : {}),
    ...(label === "" ? {} : { label }),
    operations: OPERATIONS.filter((op) => get(grant, [op]) === true),
    rows: rowsOf(get(grant, ["rows"])),
    ...(get(grant, ["assign"]) === true ? { assign: true } : {}),
  };
}

/** Tables a form fills, and tables whose entries a list, checklist or figure shows. */
function tableUses(screens: unknown): { readonly forms: ReadonlySet<string>; readonly shown: ReadonlySet<string> } {
  const forms = new Set<string>();
  const shown = new Set<string>();
  const sources = get(screens, ["sources"]);
  for (const screen of items(screens, ["screens"])) {
    for (const block of items(screen, ["blocks"])) {
      const own = text(block, ["table"]);
      if (text(block, ["type"]) === "form") forms.add(own);
      else if (own !== "") shown.add(own);
      for (const name of items(block, ["tables"])) if (typeof name === "string") shown.add(name);
      for (const id of [text(block, ["source"]), ...items(block, ["sources"])]) {
        const source = isRecord(sources) && typeof id === "string" ? sources[id] : undefined;
        if (text(source, ["kind"]) === "table") shown.add(text(source, ["table"]));
      }
    }
  }
  return { forms, shown };
}

/** The own tables the app uses; empty when a file does not parse. */
export function ownTables(manifest: string, screensFile: string | null | undefined): readonly OwnTable[] {
  const opened = openManifest(manifest);
  if (opened.problems.length > 0) return [];
  const data = manifestData(opened);
  let screens: unknown;
  try {
    screens = JSON.parse(screensFile ?? "null");
  } catch {
    screens = undefined;
  }
  const { forms, shown } = tableUses(screens);
  const used = storeTables(data);
  return items(data, ["spec", "store", "tables"])
    .filter((table) => used.has(text(table, ["name"])))
    .map((table) => {
      const name = text(table, ["name"]);
      return {
        name,
        // Without the screens nobody knows how the table is used: then the author chooses.
        use: forms.has(name) && !shown.has(name) ? "entry" : "shared",
        personal: PERSONAL.has(text(table, ["class"])) || items(table, ["columns"]).some((c) => get(c, ["personal"]) === true || PERSONAL.has(text(c, ["class"]))),
        grants: items(table, ["grants"]).map(factsOf).filter((g) => g !== undefined),
        ...(isRecord(get(table, ["assignment"])) ? { assigned: true } : {}),
      };
    });
}

/** Whom a table right is for besides the owners, for an app with this reach. */
export function sharedWith(reach: Reach, groups: readonly string[], label?: string): readonly GrantFacts[] {
  const nothing = { operations: [], rows: "all" } as const;
  if (reach === "private") return [];
  if (reach !== "team" && reach !== "department") return [{ who: "audience", ...nothing }];
  return groups.map((group) => ({ who: "group", group, ...(label === undefined || label === "" || groups.length > 1 ? {} : { label: label.slice(0, 120) }), ...nothing }));
}

/**
 * The grants of a choice: the owners first with every right, then the others.
 * With `assigned`, the owners assign, and "own" covers what is assigned to a person.
 */
export function grantsOf(rights: Rights, people: readonly GrantFacts[], assigned = false): readonly GrantFacts[] {
  const owner: GrantFacts = { who: "owner", operations: EVERYTHING, rows: "all", ...(assigned ? { assign: true } : {}) };
  if (rights === "owner") return [owner];
  const what = WHAT[rights];
  return [owner, ...people.map((p) => ({ ...p, ...what, rows: assigned && what.rows === "own" ? ("involved" as const) : what.rows }))];
}

function fingerprint(grants: readonly GrantFacts[]): string {
  return grants
    .map((g) => `${g.who}\u0000${g.group ?? ""}\u0000${g.operations.join(",")}\u0000${g.rows}\u0000${g.assign === true ? "assign" : ""}`)
    .sort()
    .join("\u0001");
}

/** The choice the table's grants express for these people; `undefined` when nobody chose yet. */
export function rightsOf(table: OwnTable, people: readonly GrantFacts[]): RightsChoice | undefined {
  if (table.grants.length === 0) return undefined;
  const written = fingerprint(table.grants);
  return RIGHTS.find((rights) => fingerprint(grantsOf(rights, people, table.assigned)) === written) ?? "keep";
}

/** Whether the grants say what the dialog writes, for whichever people they name. */
function isChoice(table: OwnTable): boolean {
  const others = table.grants.filter((g) => g.who !== "owner");
  return others.length > 0 && rightsOf(table, others.map((g) => ({ ...g, operations: [], rows: "all" as const }))) !== "keep";
}

/**
 * What the dialog selects at first. A choice made before stays; hand-written
 * rights are kept. Otherwise a form suggests "own entries"; checklists and
 * lists select nothing, because only the author knows whether the others
 * shall see the entries. A choice made for another reach does not carry over
 * silently: it is asked again for the new people. That holds as well when the
 * app was private in between (`before` is empty): the rights still in the file
 * are for people of an earlier reach. Nothing is suggested then, because they
 * may also have been written by hand.
 */
export function initialRights(table: OwnTable, people: readonly GrantFacts[], before: readonly GrantFacts[]): RightsChoice | undefined {
  const now = rightsOf(table, people);
  if (now === "keep" && before.length === 0 && isChoice(table)) return undefined;
  const chosenForOthers = now === "keep" && rightsOf(table, before) !== "keep";
  if (now !== undefined && !chosenForOthers) return now;
  // Assigned entries are made for the narrow answer: everybody sees what is theirs to do.
  return table.use === "entry" || table.assigned === true ? "own" : undefined;
}

/** Whether the choice shows every entry to the others and the table holds personal data. */
export function needsPersonalConsent(table: OwnTable, rights: RightsChoice | undefined): boolean {
  return table.personal && (rights === "all" || rights === "read");
}

function toValue(grant: GrantFacts): Value {
  const who: Value = grant.who === "group" ? { kind: "group", id: grant.group ?? "", ...(grant.label === undefined ? {} : { label: grant.label }) } : { kind: grant.who };
  return { who, ...Object.fromEntries(grant.operations.map((op) => [op, true])), ...(grant.assign === true ? { assign: true } : {}), ...(grant.rows === "all" ? {} : { rows: grant.rows }) };
}

/** Whether writing `rights` for the table would change its grants. */
export function changesGrants(table: OwnTable, rights: RightsChoice | undefined, people: readonly GrantFacts[]): boolean {
  if (rights === undefined || rights === "keep") return false;
  return table.grants.length === 0 || fingerprint(grantsOf(rights, people, table.assigned)) !== fingerprint(table.grants);
}

/**
 * `source` with the chosen rights of each named table; tables that are not
 * named, or named with `keep`, stay as they are. `undefined` when the file
 * does not parse.
 */
export function setTableRights(source: string, chosen: Readonly<Record<string, RightsChoice | undefined>>, people: readonly GrantFacts[]): string | undefined {
  const opened = openManifest(source);
  if (opened.problems.length > 0) return undefined;
  const tables = items(manifestData(opened), ["spec", "store", "tables"]);
  return editManifest(source, (editor) => {
    tables.forEach((table, index) => {
      const rights = chosen[text(table, ["name"])];
      if (rights === undefined || rights === "keep") return;
      editor.set(["spec", "store", "tables", index, "grants"], grantsOf(rights, people, isRecord(get(table, ["assignment"]))).map(toValue), { flowMaps: true });
    });
  })?.text;
}
