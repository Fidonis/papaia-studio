/** Staff data in the simple builder (usability review, ADR-0122): the class "employee" is proposed. */
import { describe, expect, it } from "vitest";

import { namesEmployees } from "../../src/features/builder/simple/infer";
import type { Table } from "../../src/features/builder/simple/model";

const table = (...labels: string[]): Table => ({ name: "t", class: "internal", columns: labels.map((label, i) => ({ name: `c${String(i)}`, label, type: "text" })) });

describe("namesEmployees", () => {
  it("knows leave, working time, cover and staff numbers", () => {
    for (const label of ["Mitarbeiter", "Urlaub von", "Resturlaub", "Arbeitszeit", "Vertretung", "Personalnummer", "Krankmeldung", "Employee", "Sick leave", "Overtime"]) {
      expect(namesEmployees(table("Titel", label)), label).toBe(true);
    }
  });

  it("leaves visitors, customers and counts alone", () => {
    expect(namesEmployees(table("Besucher", "Kunde", "Gerät"))).toBe(false);
    expect(namesEmployees({ name: "t", columns: [{ name: "n", label: "Anzahl Mitarbeiter", type: "integer" }] })).toBe(false);
  });
});
