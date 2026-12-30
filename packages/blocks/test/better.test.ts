/** Which direction of a key figure counts as an improvement. */
import { describe, expect, it } from "vitest";

import { betterOf, namesCosts } from "../src/better.js";

describe("the direction of a key figure", () => {
  it("knows costs and expenses by whole words or the end of a compound", () => {
    for (const name of ["Kosten", "material_kosten", "Materialkosten", "Reiseaufwand", "Ausgaben 2026", "cost", "travel_expenses", "Total spend"]) {
      expect(namesCosts(name), name).toBe(true);
    }
    for (const name of ["Kostenstelle", "kostenart", "cost_center", "Cost type", "Kosten-Art", "Umsatz", "costumer_no", "Ergebnis", undefined, ""]) {
      expect(namesCosts(name), String(name)).toBe(false);
    }
  });

  it("keeps the app's choice, else neutral for costs and up for the rest", () => {
    expect(betterOf({ better: "up", field: "kosten" })).toBe("up");
    expect(betterOf({ field: "kosten" })).toBe("neutral");
    expect(betterOf({ field: "betrag" }, "Reisekosten")).toBe("neutral");
    expect(betterOf({ field: "betrag", label: "Summe: Kostenstelle" })).toBe("up");
  });
});
