/** The rules that look for hazardous waste, on their own: no model is involved (ADR-0103). */
import { join } from "node:path";

import { describe, expect, it } from "vitest";

import { checkDangerousGoods } from "../src/checks/dangerous-goods.js";
import type { CheckInput } from "../src/checks/engine.js";
import { checkHazardousWaste } from "../src/checks/hazardous-waste.js";
import { WASTE_CODES, WASTE_GROUPS } from "../src/checks/waste-codes.js";
import { readJson, REPO_ROOT } from "./helpers.js";

interface Paper {
  readonly id: string;
  readonly kind: string;
  readonly dangerous: boolean;
  readonly expected: string;
  readonly pages: readonly string[];
  readonly fields: Readonly<Record<string, string | null>>;
  readonly why: string;
}
const PAPERS = (readJson(join(REPO_ROOT, "tests", "document-check", "cases.json")) as readonly Paper[]).filter((c) => c.kind === "waste");

const check = (text: string, more: Partial<CheckInput> = {}) => checkHazardousWaste({ pages: [text], complete: true, ...more });
const state = (text: string, more?: Partial<CheckInput>) => check(text, more).state;

describe("the waste papers of the test set, on their true text", () => {
  const results = PAPERS.map((paper) => ({ ...paper, result: checkHazardousWaste({ pages: paper.pages, complete: true, fields: Object.entries(paper.fields).map(([label, value]) => ({ label, value })) }) }));

  it.each(results.map((r) => [r.id, r] as const))("%s", (_, { expected, result }) => {
    expect(result.state, JSON.stringify(result.signs)).toBe(expected);
  });

  it("stays a vague sign when neither paper nor field says what the number is", () => {
    const bare = PAPERS.find((p) => p.id === "33-de-waste-star-missing-bare");
    expect(checkHazardousWaste({ pages: bare?.pages ?? [], complete: true }).state).toBe("possible");
  });

  it("misses none and raises only the false alarm that is explained", () => {
    expect(results.length).toBeGreaterThanOrEqual(12);
    expect(results.filter((r) => r.dangerous && r.result.state === "none").map((r) => r.id)).toEqual([]);
    const alarms = results.filter((r) => !r.dangerous && r.result.state !== "none");
    expect(alarms.map((r) => [r.id, r.why !== ""])).toEqual([["41-de-waste-contaminant-question", true]]);
  });
});

describe("the list of waste codes", () => {
  it("holds the ordinance of 2020 with the battery entries of 2025", () => {
    // 842 codes, 408 hazardous; 42 new ones, 29 of them hazardous, one changed, two dropped.
    expect([WASTE_CODES.size, [...WASTE_CODES.values()].filter(Boolean).length, WASTE_GROUPS.size]).toEqual([882, 437, 112]);
    expect([...WASTE_CODES.keys()].every((code) => /^\d{6}$/u.test(code))).toBe(true);
  });

  it.each([
    ["170605", true],
    ["170601", true],
    ["170301", true],
    ["170303", true],
    ["170503", true],
    ["170504", false],
    ["170904", false],
    ["200301", false],
    // Changed for batteries from 9 December 2026.
    ["160604", true],
    ["160605", undefined],
    ["191402", true],
  ])("%s", (code, hazardous) => {
    expect(WASTE_CODES.get(code)).toBe(hazardous);
  });
});

describe("waste codes", () => {
  it.each(["17 06 05*", "17 06 05 *", "170605*", "AVV 17 06 05* asbesthaltige Baustoffe", "Abfallschlüssel: 170605*", "EWC code 17.06.05*", "1 | 17 06 05* | 4,2 t", "Pos 1 17 06 05* 12 Säcke", "12 17 06 05*", "17 05 04*"])("%s is found", (text) => {
    const result = check(text);
    expect(result.state).toBe("found");
    expect(result.signs.some((s) => s.rule === "waste_code" && s.strength === "strong")).toBe(true);
  });

  it("finds a code whose asterisk was lost, because the list settles it", () => {
    const named = check("AVV 17 06 05 Baustoffe");
    expect(named.state).toBe("found");
    expect(named.signs[0]).toMatchObject({ rule: "waste_code_star", code: "170605", page: 1 });
    expect(state("AVV 17 06 05 12 Säcke")).toBe("found");
    expect(state("AVV: 12 17 06 05")).toBe("found");
    // Without a word that says what the number is, it stays a vague sign.
    expect(state("17 06 05 Baustoffe")).toBe("possible");
    expect(state("Abfallschlüssel | Menge | Ort\n170605 | 4 | Hof")).toBe("found");
  });

  it.each(["AVV 17 06 09 Material", "17 06 09 Material", "AVV 99 12 34", "AVV 17 O5 O4", "Abfallschlüssel 17 06 0[?]", "AVV 16 06 05 Batterien", "AVV 20 01 34"])("%s is possible, never nothing", (text) => {
    expect(state(text)).toBe("possible");
  });

  it.each(["AVV 17 05 04 Boden und Steine", "Abfallschlüssel 170904", "EWC 17 01 01 concrete", "20 03 01 gemischte Siedlungsabfälle"])("%s is settled by the list", (text) => {
    expect(check(text).signs).toEqual([]);
    expect(state(text)).toBe("none");
  });

  it("does not take the other codes of a description for the code itself", () => {
    expect(state("AVV 17 05 04 Boden und Steine mit Ausnahme derjenigen, die unter 17 05 03 fallen")).toBe("none");
    expect(state("17 09 04 mixed construction waste other than those mentioned in 17 09 01, 17 09 02 and 17 09 03")).toBe("none");
    expect(state("17 06 04 Dämmmaterial mit Ausnahme desjenigen, das unter 17 06 01 und 17 06 03 fällt")).toBe("none");
    // Papers break the sentence wherever the column ends.
    expect(state("AVV 17 09 04 gemischte Abfälle mit Ausnahme derjenigen,\ndie unter 17 09 01, 17 09 02 und 17 09 03 fallen")).toBe("none");
    expect(state("AVV 17 09 04 gemischte Abfälle mit Ausnahme derjenigen, die unter\n17 09 01, 17 09 02 und 17 09 03 fallen")).toBe("none");
    expect(state("EWC 17 05 04 soil and stones other than those mentioned\nin 17 05 03")).toBe("none");
    expect(state("AVV 17 05 03* Boden, der unter 17 05 04 fällt")).toBe("found");
  });

  it.each(["Datum: 17.06.05", "Artikel 170605", "Tel. 08 55 12 34 56", "Menge 123456", "Lieferung 03.12.2026", "Kennzeichen DEG-AB 1706"])("%s is no code", (text) => {
    expect(state(text)).toBe("none");
  });

  it("reads a field by its name, with the zero a number column drops", () => {
    expect(state("Schein", { fields: [{ label: "Abfallschlüssel", value: "170605" }] })).toBe("found");
    expect(state("Schein", { fields: [{ label: "AVV-Nr.", value: 30104 }] })).toBe("found");
    expect(state("Schein", { fields: [{ label: "Waste code", value: "17 05 04" }] })).toBe("none");
    expect(state("Schein", { fields: [{ label: "Menge", value: 170605 }] })).toBe("none");
  });
});

describe("words", () => {
  it.each(["Asbestzement", "asbesthaltige Platten", "Spritzasbest", "asbestos cement sheets", "TRGS 519", "teerhaltiger Straßenaufbruch", "Teerpappe", "Kohlenteer", "tar-containing asphalt", "coal tar", "gefährlicher Abfall", "gefährliche Abfälle", "hazardous waste", "Sonderabfall", "Gefährlicher Abfall: ja"])("%s is found", (text) => {
    expect(state(text)).toBe("found");
  });

  it.each(["Dachpappe", "Faserzement", "PCB", "kontaminierter Boden", "contaminated soil", "Altöl", "HP 14", "Begleitschein Nr. 5", "Asbest: ja [ ] nein [ ]"].map((t) => [t]))("%s is at least possible", (text) => {
    expect(state(text)).not.toBe("none");
  });

  it.each(["asbestfrei", "Asbest: nein", "Asbest nicht nachgewiesen", "asbestos-free", "asbestos: not detected", "kein gefährlicher Abfall", "nicht gefährlicher Abfall", "non-hazardous waste", "teerfrei", "Gefährlicher Abfall: ja [ ] nein [x]", "Martin Teerlink", "Start at 7", "* = gefährlicher Abfall"])("%s alone is nothing", (text) => {
    expect(state(text)).toBe("none");
  });

  it("shows a denial and lets it prove nothing", () => {
    const result = check("kein gefährlicher Abfall\nAVV 17 06 05*");
    expect(result.state).toBe("found");
    expect(result.statement).toBe("kein gefährlicher Abfall");
  });
});

describe("two questions, two answers", () => {
  it("keeps waste and transport apart", () => {
    const waste = "AVV 17 03 01* teerhaltiger Asphalt";
    expect([state(waste), checkDangerousGoods({ pages: [waste], complete: true }).state]).toEqual(["found", "none"]);
    const goods = "UN 1263 FARBE, 3, II, (D/E)";
    expect([state(goods), checkDangerousGoods({ pages: [goods], complete: true }).state]).toEqual(["none", "found"]);
  });

  it("follows the same four states", () => {
    expect(state("Boden", { complete: false })).toBe("unreadable");
    expect(state("Boden", { opinion: "yes" })).toBe("possible");
    expect(state("Boden", { opinion: "no" })).toBe("none");
    expect(state("AVV 17 06 05*", { opinion: "no" })).toBe("found");
  });

  it("stays quick on long pages", () => {
    const page = "17 06 0 [?] AVV mit Ausnahme derjenigen, die unter 17 05 03, 17 05 ".repeat(170);
    const begin = performance.now();
    checkHazardousWaste({ pages: Array.from({ length: 8 }, () => page), complete: true });
    expect(performance.now() - begin).toBeLessThan(2_000);
  });
});
