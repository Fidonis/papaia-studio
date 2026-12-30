/** Entries assigned to people (ADR-0104): the builder's edits and the rights that go with them. */
import { starterScreens, validateScreens } from "@papaia-studio/blocks";
import { describe, expect, it } from "vitest";
import { parse, stringify } from "yaml";

import { AUDIENCE, grantChoices, grantsFor, OWNER, setAssign, setOwnRows, toggle } from "../../src/features/builder/manifest/grants";
import { initialRights, ownTables, rightsOf, setTableRights, sharedWith } from "../../src/features/builder/manifest/shareRights";
import { rightsWords } from "../../src/features/builder/shareText";
import { fittedGrants, syncManifest } from "../../src/features/builder/simple/manifestSync";
import { addBlock, addStep, assignTable, type DefaultTexts, findTable, fromRuntime, removeAssignment, removeStep, type Screens, setStepPhoto, stepColumns, toRuntime, updateStep } from "../../src/features/builder/simple/model";
import { present } from "../utils";

const TEXTS = { entries: "Entries", accepted: "Accepted", done: "Done", form: "New", submit: "Save" } as unknown as DefaultTexts;
const EMPTY: Screens = { version: 1, screens: [{ id: "main", title: "Main", blocks: [] }] };
const EVERYTHING = { read: true, insert: true, update: true, delete: true };
const valid = (screens: Screens): unknown => {
  const result = validateScreens(toRuntime(screens));
  return result.ok ? [] : result.errors;
};
const table = (screens: Screens) => present(findTable(screens, "entries"));

describe("the building block", () => {
  const first = addBlock(EMPTY, "main", "assignments", TEXTS);
  const both = addBlock(first.screens, "main", "assignments", TEXTS).screens;

  it("brings the steps along, and the second one is the list to assign from", () => {
    expect(both.screens[0]?.blocks.map((b) => (b.type === "assignments" ? b.view : b.type))).toEqual(["mine", "all"]);
    expect(table(both).assignment?.steps).toEqual([
      { label: "Accepted", column: "accepted" },
      { label: "Done", column: "done" },
    ]);
    expect(valid(both)).toEqual([]);
  });

  it("a form of the table never asks for what the person confirms", () => {
    const { screens } = addBlock(both, "main", "form", TEXTS);
    const form = screens.screens[0]?.blocks.at(-1);
    expect(form?.type === "form" ? form.fields.map((f) => f.column) : []).toEqual(["title"]);
    expect(valid(screens)).toEqual([]);
  });

  it("steps are added, renamed, get a photo and go; their columns stay", () => {
    let screens = addStep(both, "entries", "Loaded");
    screens = updateStep(screens, "entries", 2, "On board");
    screens = setStepPhoto(screens, "entries", 1, "Photo: Done");
    expect([...stepColumns(table(screens))]).toEqual(["accepted", "done", "photo_done", "loaded"]);
    expect(table(screens).columns.find((c) => c.name === "loaded")?.label).toBe("On board");
    expect(valid(screens)).toEqual([]);
    screens = removeStep(removeStep(removeStep(screens, "entries", 0), "entries", 0), "entries", 0);
    expect(table(screens).assignment?.steps.map((s) => s.label)).toEqual(["On board"]); // one stays
    expect(table(screens).columns.map((c) => c.name)).toContain("accepted");
    expect(table(removeAssignment(screens, "entries")).assignment).toBeUndefined();
  });

  it("another table gets steps when the block points to it", () => {
    const orders = { name: "orders", columns: [{ name: "customer", type: "text" as const }, { name: "due", type: "date" as const }] };
    const screens = assignTable({ ...first.screens, tables: [table(first.screens), orders] }, present(first.id), "orders", TEXTS);
    expect(screens.screens[0]?.blocks[0]).toMatchObject({ table: "orders", dateColumn: "due" });
    expect(valid(screens)).toEqual([]);
  });
});

const manifestFor = (screens: Screens, grants?: unknown): string => {
  const base = stringify({ apiVersion: "papaia-studio/v1", kind: "App", metadata: { slug: "orders" }, spec: { visibility: { reach: "private" }, permissions: [], store: { tables: [{ name: "orders", columns: [], ...(grants === undefined ? {} : { grants }) }] } } });
  return present(syncManifest(base, screens));
};
interface WrittenTable {
  readonly assignment?: unknown;
  readonly grants?: unknown;
}
const tableIn = (text: string): WrittenTable => present((parse(text) as { spec: { store: { tables: WrittenTable[] } } }).spec.store.tables[0]);
const ORDERS = fromRuntime(starterScreens("orders", { locale: "en" }));

describe("the rights", () => {
  it("sharing the starter lets everybody see their own and assigned entries, and the owners assign", () => {
    const manifest = manifestFor(ORDERS);
    expect(tableIn(manifest).assignment).toEqual({
      confirm: ["accepted_at", "done_at", "done_photo"],
      screen: "mine",
      // "Done" goes on to dispatch's process, with a link to the entry (ADR-0113).
      handover: [{ step: "done_at", target: "driver-order-done", fields: { customer: "customer", delivery: "delivery", due_on: "due_on", done_at: "done_at" }, link: { field: "order_link", screen: "assign" } }],
    });
    const [orders] = ownTables(manifest, JSON.stringify(ORDERS));
    const people = sharedWith("org", []);
    expect(initialRights(present(orders), people, [])).toBe("own");
    const shared = present(setTableRights(manifest, { orders: "own" }, people));
    expect(tableIn(shared).grants).toEqual([
      { who: { kind: "owner" }, ...EVERYTHING, assign: true },
      { who: { kind: "audience" }, ...EVERYTHING, rows: "involved" },
    ]);
    expect(rightsOf(present(ownTables(shared, JSON.stringify(ORDERS))[0]), people)).toBe("own");
    // The next change in the builder keeps them.
    expect(syncManifest(shared, ORDERS)).toBe(shared);
  });

  it("rights chosen before follow when entries start and stop being assigned", () => {
    const before = [
      { who: { kind: "owner" }, ...EVERYTHING },
      { who: { kind: "group", id: "drivers" }, ...EVERYTHING, rows: "own" },
      { who: { kind: "group", id: "clerks" }, read: true },
    ];
    const after = fittedGrants(before, true);
    expect(after).toEqual([{ ...before[0], assign: true }, { ...before[1], rows: "involved" }, before[2]]);
    expect(fittedGrants(after, false)).toEqual(before);
    // Somebody named in the file who assigns: nobody else gets it.
    const named = [before[0], { ...before[2], assign: true }];
    expect(fittedGrants(named, true)).toEqual(named);
  });

  it("the settings form gives a group the right to assign: with all entries, whatever the others see", () => {
    let choices = grantChoices({ assignment: { confirm: ["done_at"] } });
    choices = toggle(choices, "drivers", "write", true, "Drivers");
    choices = setOwnRows(choices, true);
    choices = setAssign(choices, "dispatch", true, "Dispatch");
    const grants = present(grantsFor(choices));
    expect(grants).toEqual([
      { who: { kind: "owner" }, ...EVERYTHING, assign: true },
      { who: { kind: "group", id: "drivers", label: "Drivers" }, ...EVERYTHING, rows: "involved" },
      { who: { kind: "group", id: "dispatch", label: "Dispatch" }, read: true, assign: true },
    ]);
    const again = grantChoices({ assignment: { confirm: ["done_at"] }, grants });
    expect(again.assign).toEqual([OWNER, "dispatch"]);
    // Taken back, the group falls under the choice for everybody else.
    expect(present(grantsFor(setAssign(again, "dispatch", false)))[2]).toEqual({ who: { kind: "group", id: "dispatch", label: "Dispatch" }, read: true, rows: "involved" });
    expect(grantsFor(toggle(grantChoices({}), AUDIENCE, "read", true))).toEqual([{ who: { kind: "owner" }, ...EVERYTHING }, { who: { kind: "audience" }, read: true }]);
  });

  it("says in words what a right allows", () => {
    const t = (key: string, params?: Record<string, unknown>): string => (params === undefined ? key : `${key}(${String(params["operations"])})`);
    const words = rightsWords({ t } as unknown as Parameters<typeof rightsWords>[0], ["read"], "involved", true);
    expect(words).toBe("share.rights.involvedRows(share.rights.operations.read, share.rights.operations.assign)");
  });
});
