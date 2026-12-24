/** Plain-language sentence for a change of who may read or write an app table (STU-08-A4). */
import { describe, expect, it } from "vitest";

import { plainChanges } from "../../src/features/builder/shareText";
import { createTranslator } from "../../src/i18n";

describe("table grant changes in plain language", () => {
  it("names the table, never the group id", () => {
    const change = {
      kind: "store_grant",
      op: "changed",
      subject: "vermerke:group:vertrieb",
      tier: "T",
      before: null,
      after: null,
    } as const;
    expect(
      plainChanges(createTranslator("de"), [change], {
        tables: { vermerke: "Vermerke" },
      }),
    ).toEqual(["Wer „Vermerke“ lesen oder schreiben darf, ändert sich."]);
    expect(plainChanges(createTranslator("en"), [change])).toEqual([
      "Who may read or write “vermerke” changes.",
    ]);
  });
});

describe("rights in the change list (ADR-0093)", () => {
  const grant = (subject: string, op: "added" | "changed" | "removed", after: string | null, before: string | null = null) => ({ kind: "store_grant", op, subject, tier: "T", before, after }) as const;
  const labels = { tables: { requests: "Requests" }, teams: { purchasing: "Purchasing" } };

  it("says who gets which right, so a wider right is visible to author and reviewer", () => {
    const own = '{"ops":["delete","insert","read","update"],"rows":"own"}';
    expect(plainChanges(createTranslator("en"), [grant("requests:audience", "added", own)], labels)).toEqual([
      "Everyone who may open the app – rights to “Requests”: read, add, change, delete (only their own entries).",
    ]);
    expect(plainChanges(createTranslator("de"), [grant("requests:group:purchasing", "changed", '{"ops":["read"],"rows":"all"}')], labels)).toEqual([
      "Gruppe Purchasing – Rechte an „Requests“: lesen (alle Einträge).",
    ]);
    expect(plainChanges(createTranslator("en"), [grant("requests:audience", "removed", null, own)], labels)).toEqual([
      "Everyone who may open the app – no rights to “Requests” any more.",
    ]);
  });

  it("does not list the owners' own full right", () => {
    expect(plainChanges(createTranslator("en"), [grant("requests:owner", "added", '{"ops":["delete","insert","read","update"],"rows":"all"}')], labels)).toEqual([]);
  });
});
