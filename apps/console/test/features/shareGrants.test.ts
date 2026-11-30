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
