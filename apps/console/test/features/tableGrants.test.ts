/** The builder's table grants keep finer rights it did not touch (STU-08, spec S-10). */
import { describe, expect, it } from "vitest";

import { grantChoices, grantsFor, OWNER, setOwnRows, toggle } from "../../src/features/builder/manifest/grants";

const owner = { who: { kind: "owner" }, read: true, insert: true, update: true, delete: true };
const insertOnly = { who: { kind: "group", id: "field", label: "Field staff" }, insert: true, rows: "own" };
const office = { who: { kind: "group", id: "office", label: "Office" }, read: true, update: true };

describe("table grants in the builder", () => {
  const table = { name: "visits", grants: [owner, insertOnly, office] };

  it("keeps grants written in the file when another subject is toggled", () => {
    const next = grantsFor(toggle(grantChoices(table), "finance", "read", true, "Finance"));
    expect(next).toEqual([
      owner,
      insertOnly,
      office,
      // The form shows "only their own entries" as on (one group has it), so a new group gets it.
      { who: { kind: "group", id: "finance", label: "Finance" }, read: true, rows: "own" },
    ]);
  });

  it("normalises only the subject that was toggled", () => {
    const next = grantsFor(toggle(grantChoices(table), "office", "write", true));
    expect(next).toEqual([
      owner,
      insertOnly,
      { who: { kind: "group", id: "office", label: "Office" }, read: true, insert: true, update: true, delete: true },
    ]);
  });

  it("keeps the operations of untouched grants when own rows is switched", () => {
    const off = grantsFor(setOwnRows(grantChoices(table), false));
    expect(off).toEqual([owner, { who: insertOnly.who, insert: true }, office]);
    const on = grantsFor(setOwnRows(grantChoices(table), true));
    expect(on).toEqual([owner, insertOnly, { ...office, rows: "own" }]);
  });

  it("drops a subject that is switched off completely", () => {
    const next = grantsFor(toggle(grantChoices(table), "field", "read", false));
    expect(next).toEqual([owner, office]);
    expect(grantChoices({ grants: next }).read).toEqual([OWNER, "office"]);
  });
});
