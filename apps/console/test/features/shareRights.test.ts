/** Table rights as plain choices, and what they write into the manifest (ADR-0093). */
import { describe, expect, it } from "vitest";
import { parse } from "yaml";

import { AUDIENCE, grantChoices, grantsFor, toggle } from "../../src/features/builder/manifest/grants";
import { changesGrants, initialRights, needsPersonalConsent, ownTables, rightsOf, setTableRights, sharedWith } from "../../src/features/builder/manifest/shareRights";
import { withGrants } from "../../src/features/builder/simple/manifestSync";
import { present } from "../utils";

const EVERYTHING = { read: true, insert: true, update: true, delete: true };
const OWNER = { who: { kind: "owner" }, ...EVERYTHING };

const MANIFEST = `apiVersion: papaia-studio/v1
kind: App
metadata:
  slug: loans
  team: purchasing
spec:
  # Reviewed text stays as it is.
  visibility:
    reach: private
  permissions:
    - {kind: store, tables: [requests, checks, notes]}
  store:
    tables:
      - {name: requests, class: personal, columns: [{name: person, type: text, personal: true}]}
      - {name: checks, class: internal, columns: [{name: item, type: text}]}
      - name: notes
        class: internal
        columns: [{name: text, type: text}]
        grants:
          - {who: {kind: owner}, read: true, insert: true, update: true, delete: true}
          - {who: {kind: group, id: finance, label: Finance}, insert: true}
      - {name: unused, class: internal, columns: [{name: x, type: text}]}
`;
const SCREENS = JSON.stringify({
  sources: { all: { kind: "table", table: "notes" } },
  screens: [
    {
      blocks: [
        { type: "form", table: "requests" },
        { type: "checklist", table: "checks" },
        { type: "form", table: "notes" },
        { type: "table", source: "all" },
      ],
    },
  ],
});

const TEAM = sharedWith("team", ["purchasing"], "Purchasing");
const ORG = sharedWith("org", []);

function grantsIn(text: string, table: string): unknown {
  const manifest = parse(text) as { spec: { store: { tables: { name: string; grants?: unknown }[] } } };
  return manifest.spec.store.tables.find((t) => t.name === table)?.grants;
}

describe("table rights when sharing", () => {
  const tables = ownTables(MANIFEST, SCREENS);
  const [requests, checks, notes] = tables.map((t) => present(t)) as [(typeof tables)[number], (typeof tables)[number], (typeof tables)[number]];

  it("asks for every own table the app uses", () => {
    expect(tables.map((t) => [t.name, t.use, t.personal])).toEqual([
      ["requests", "entry", true],
      ["checks", "shared", false],
      ["notes", "shared", false],
    ]);
    expect(ownTables("spec: [unclosed", SCREENS)).toEqual([]);
    // Without the screens the author chooses for every table.
    expect(ownTables(MANIFEST, null).every((t) => t.use === "shared")).toBe(true);
  });

  it("suggests own entries for a form, nothing for lists, and keeps rights written by hand", () => {
    expect(initialRights(requests, TEAM, [])).toBe("own");
    expect(initialRights(checks, TEAM, [])).toBeUndefined();
    expect(rightsOf(notes, TEAM)).toBe("keep");
    expect(initialRights(notes, TEAM, [])).toBe("keep");
    expect(changesGrants(notes, "keep", TEAM)).toBe(false);
  });

  it("asks before the others see personal data", () => {
    expect((["own", "all", "read", "owner", undefined] as const).map((r) => needsPersonalConsent(requests, r))).toEqual([false, true, true, false, false]);
    expect(needsPersonalConsent(checks, "all")).toBe(false);
  });

  it("writes group rights for a team, the audience for the company, and always the owner's", () => {
    const team = present(setTableRights(MANIFEST, { requests: "own", checks: "all", notes: "keep" }, TEAM));
    const group = { who: { kind: "group", id: "purchasing", label: "Purchasing" } };
    expect(grantsIn(team, "requests")).toEqual([OWNER, { ...group, ...EVERYTHING, rows: "own" }]);
    expect(grantsIn(team, "checks")).toEqual([OWNER, { ...group, ...EVERYTHING }]);
    expect(grantsIn(team, "notes")).toEqual(grantsIn(MANIFEST, "notes"));
    expect(grantsIn(team, "unused")).toBeUndefined();
    expect(team).toContain("# Reviewed text stays as it is.");

    const org = present(setTableRights(MANIFEST, { requests: "read", checks: "owner" }, ORG));
    expect(grantsIn(org, "requests")).toEqual([OWNER, { who: { kind: "audience" }, read: true }]);
    expect(grantsIn(org, "checks")).toEqual([OWNER]);
    expect(setTableRights("spec: [unclosed", {}, ORG)).toBeUndefined();
  });

  it("recognises the written choice and asks again when other people get the app", () => {
    const saved = present(setTableRights(MANIFEST, { requests: "read", checks: "all" }, TEAM));
    const [savedRequests, savedChecks] = ownTables(saved, SCREENS).map((t) => present(t)) as [typeof requests, typeof checks];
    expect(rightsOf(savedChecks, TEAM)).toBe("all");
    expect(changesGrants(savedChecks, "all", TEAM)).toBe(false);
    // The team's right says nothing about the whole company.
    expect(initialRights(savedChecks, ORG, TEAM)).toBeUndefined();
    expect(initialRights(savedRequests, ORG, TEAM)).toBe("own");
    // Private in between: the team's grants are still in the file, but nobody chose them for the company.
    expect(initialRights(savedChecks, ORG, [])).toBeUndefined();
    expect(initialRights(savedRequests, ORG, [])).toBeUndefined();
    // Back to the same team, the choice still holds.
    expect(initialRights(savedChecks, TEAM, [])).toBe("all");
  });
});

describe("keeping rights when the screens change", () => {
  const grants = [OWNER, { who: { kind: "audience" }, read: true, rows: "own" }];

  it("keeps them by table name and drops those of a removed table", () => {
    const current = { tables: [{ name: "a", grants }, { name: "gone", grants }] };
    const derived = { tables: [{ name: "a", class: "internal", columns: [] }, { name: "b", class: "internal", columns: [] }] };
    expect(withGrants(derived, current)).toEqual({ tables: [{ name: "a", class: "internal", columns: [], grants }, { name: "b", class: "internal", columns: [] }] });
    expect(withGrants(derived, undefined)).toEqual(derived);
    expect(withGrants(undefined, current)).toBeUndefined();
  });
});

describe("everyone who may open the app in the settings form", () => {
  it("is read, kept and written as its own subject", () => {
    const table = { grants: [OWNER, { who: { kind: "audience" }, read: true, rows: "own" }] };
    expect(grantChoices(table).read).toEqual(["owner", AUDIENCE]);
    expect(grantsFor(grantChoices(table))).toEqual(table.grants);
    expect(grantsFor(toggle(grantChoices({}), AUDIENCE, "read", true))).toEqual([OWNER, { who: { kind: "audience" }, read: true }]);
  });
});
