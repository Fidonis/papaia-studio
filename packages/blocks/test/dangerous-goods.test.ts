/** The rules that look for dangerous goods, on their own: no model is involved (ADR-0103). */
import { join } from "node:path";

import { describe, expect, it } from "vitest";

import { checkDangerousGoods } from "../src/checks/dangerous-goods.js";
import type { CheckInput, CheckState } from "../src/checks/engine.js";
import { readJson, REPO_ROOT } from "./helpers.js";

interface Case {
  readonly id: string;
  readonly kind: string;
  readonly dangerous: boolean;
  readonly expected: CheckState;
  readonly pages: readonly string[];
  readonly fields: Readonly<Record<string, string | number | null>>;
  readonly why: string;
}

const CASES = (readJson(join(REPO_ROOT, "tests", "document-check", "cases.json")) as readonly Case[]).filter((c) => c.kind === "note");

const check = (text: string, more: Partial<CheckInput> = {}) => checkDangerousGoods({ pages: [text], complete: true, ...more });
const state = (text: string, more?: Partial<CheckInput>) => check(text, more).state;
const rules = (text: string) => check(text).signs.map((s) => `${s.rule}:${s.strength}`);

describe("the test set, on its true text", () => {
  const results = CASES.map((c) => ({
    ...c,
    result: checkDangerousGoods({ pages: c.pages, complete: !c.pages.join("").includes("[?]"), fields: Object.entries(c.fields).map(([label, value]) => ({ label, value })) }),
  }));

  it.each(results.map((r) => [r.id, r] as const))("%s", (_, { expected, result }) => {
    expect(result.state, JSON.stringify(result.signs)).toBe(expected);
  });

  it("holds enough notes of both kinds", () => {
    expect(CASES.length).toBeGreaterThanOrEqual(20);
    expect(CASES.filter((c) => !c.dangerous).length).toBeGreaterThanOrEqual(8);
  });

  it("misses none and raises only the false alarms that are explained", () => {
    expect(results.filter((r) => r.dangerous && r.result.state === "none").map((r) => r.id)).toEqual([]);
    const alarms = results.filter((r) => !r.dangerous && r.result.state !== "none");
    expect(alarms.map((r) => r.id)).toEqual(["22-de-article-like-un", "26-de-injection-harmless"]);
    expect(alarms.every((r) => r.result.state === "possible" && r.why !== "")).toBe(true);
  });
});

describe("UN numbers", () => {
  it.each(["UN 1263", "UN1263", "UN-1263", "UN-Nr. 1263", "UN-Nr.: 1263", "UN No. 1263", "UN Nummer 1263", "U.N. 1263", "un-nr 1263", "(UN 1263)", "2x UN 1263 Farbe", "UN-Nr.:\n1263", "Farbe UN 1263", "Farbe UN–1263"])("%s is found", (text) => {
    const result = check(text);
    expect(result.state).toBe("found");
    expect(result.signs[0]).toMatchObject({ rule: "un_number", code: "1263", page: 1 });
  });

  it.each(["UN I263", "UN 12S3", "UN 9001", "UN1263-RAL", "X-UN1263", "UN 12[?]3", "UN-Nr.: [?]"])("%s is possible", (text) => {
    expect(state(text)).toBe("possible");
  });

  it.each(["Art.-Nr. 1263", "RUN 1263", "SUN-1950", "UN 12634", "Menge 1263", "UNO 2030", "UN | 1263 Stück", "UN BOIS"])("%s is nothing", (text) => {
    expect(state(text)).toBe("none");
  });

  it("reads them from their column, whatever stands between the rows", () => {
    const result = check("Pos | UN-Nr. | Menge\n1 | 1170 | 4\nzerbrechlich\n2 |  | 1263\n3 | 1203 | 2");
    expect(result.signs.map((s) => s.code)).toEqual(["1170", "1203"]);
  });

  it("does not take an empty column for a sign", () => {
    expect(state("Pos | UN-Nr. | Klasse | VG | Gefahrgut\n1 |  |  |  | nein")).toBe("none");
  });

  it("reads a value next to its name", () => {
    expect(check("UN-Nr. | 1263").state).toBe("found");
    expect(check("Gefahrgut | ja").state).toBe("found");
  });

  it("gives no name to a number", () => {
    expect(JSON.stringify(check("UN 1263").signs)).toBe('[{"rule":"un_number","strength":"strong","text":"UN 1263","page":1,"code":"1263"}]');
  });
});

describe("the other rules", () => {
  it.each([
    ["FARBE, 3, II, (D/E)", "transport_entry:strong"],
    ["STOFF, 6.1 (3), II, (D/E)", "transport_entry:strong"],
    ["ADR-Klasse 3", "adr_class:strong"],
    ["Klasse 4.1", "adr_class:weak"],
    ["Verpackungsgruppe II", "packing_group:strong"],
    ["Packing group: III", "packing_group:strong"],
    ["VG II", "packing_group:weak"],
    ["Tunnelbeschränkungscode (D/E)", "tunnel_code:strong"],
    ["(B1000C)", "tunnel_code:weak"],
    ["LQ", "limited_quantity:weak"],
    ["LIMITED QUANTITIES", "limited_quantity:weak"],
    ["in begrenzter Menge", "limited_quantity:weak"],
    ["Gefahrgut", "declaration:strong"],
    ["GEFAEHRLICHE GUETER", "declaration:strong"],
    ["Gefahr-\ngut", "declaration:strong"],
    ["Beförderung nach ADR", "declaration:strong"],
    ["Dangerous goods note", "declaration:strong"],
    ["Punkte nach 1.1.3.6: 200", "declaration:strong"],
    ["leicht entzündbar", "hazard_word:weak"],
    ["Leichtentzündlich", "hazard_word:weak"],
    ["ÄTZEND", "hazard_word:weak"],
    ["Highly flammable", "hazard_word:weak"],
    ["Schwefelsäure 96 %", "hazard_word:weak"],
    ["Li-Ion-Akku", "hazard_word:weak"],
    ["[Symbol: Flamme]", "hazard_word:weak"],
    ["H225", "hazard_statement:weak"],
    ["GHS02", "hazard_statement:strong"],
    ["non-flammable gas", "hazard_word:weak"],
  ])("%s", (text, rule) => {
    expect(rules(text)).toContain(rule);
  });

  it("takes a vague sign for a clear one next to words of the transport rules", () => {
    expect(rules("LQ nach ADR 3.4")).toContain("limited_quantity:strong");
  });

  it.each(["Güteklasse 2", "Handelsklasse 1", "Festigkeitsklasse 8.8", "Klasse 8.8", "Laser class 1", "Class 1 laser product", "Klasse I", "säurefrei", "acid-free paper", "schwer entflammbar", "nicht brennbar", "ungiftig", "non-toxic", "Regal H200 mm", "LQ-200", "Gefahrgutbeauftragter: M. Muster", "ADR.: Hafenstraße 1", "Paket (A/B)"])("%s is nothing", (text) => {
    expect(state(text)).toBe("none");
  });
});

describe("denials", () => {
  it.each(["Kein Gefahrgut", "keine gefährlichen Güter", "Gefahrgut: nein", "ADR: nein", "Not classified as dangerous goods", "non-hazardous", "No dangerous goods", "unterliegt nicht den Vorschriften des ADR", "Gefahrgut: ja [ ] nein [x]", "Gefahrgut ☐ ja ☒ nein", "Dangerous goods: no"])("%s is reported and proves nothing", (text) => {
    const result = check(text);
    expect(result.state).toBe("none");
    expect(result.statement).toBe(text);
    expect(state(`${text}\nUN 1263`)).toBe("found");
  });

  it.each(["Gefahrgut: ja [x] nein [ ]", "Gefahrgut: ja", "Dangerous goods no. 1263 enclosed", "Gefahrgut - Lack", "Kein Gefahrgut, aber UN 1845"])("%s is no denial of everything", (text) => {
    expect(state(text)).toBe("found");
  });

  it("asks when a printed question has no answer", () => {
    expect(rules("Gefahrgut: ja [ ] nein [ ]")).toEqual(["open_question:weak"]);
    expect(rules("Gefahrgut ja / nein")).toEqual(["open_question:weak"]);
  });
});

describe("what goes in besides the text", () => {
  it("raises the result with the view of the model and never lowers it", () => {
    expect(state("Tische", { opinion: "yes" })).toBe("possible");
    expect(state("Tische", { opinion: "unclear" })).toBe("possible");
    expect(state("Tische", { opinion: "no" })).toBe("none");
    expect(state("UN 1263", { opinion: "no" })).toBe("found");
  });

  it("reads the confirmed fields too", () => {
    expect(check("Tische", { fields: [{ label: "UN-Nr.", value: "1263" }] }).signs[0]).toMatchObject({ rule: "un_number", field: "UN-Nr.", code: "1263" });
    expect(state("Tische", { fields: [{ label: "un_nr", value: 1263 }] })).toBe("found");
    expect(state("Tische", { fields: [{ label: "Gefahrgut", value: true }] })).toBe("found");
    expect(state("Tische", { fields: [{ label: "Gefahrgut", value: false }] })).toBe("none");
    expect(state("Tische", { fields: [{ label: "Ware", value: "Salzsäure" }] })).toBe("possible");
    expect(state("Tische", { fields: [{ label: "Menge", value: 1263 }, { label: "Ort", value: null }] })).toBe("none");
  });

  it("finds articles of the customer's list however they are written", () => {
    const articles = [{ article: "LK-4711/2", un: "UN 1263" }, { article: "100", un: "1203" }, { article: "OHNE", un: "" }];
    expect(check("1 | lk 4711 / 2 | 5", { articles }).signs).toEqual([{ rule: "article_list", strength: "strong", text: "1 | lk 4711 / 2 | 5", page: 1, code: "1263" }]);
    expect(state("1 | LK-4711 | 5", { articles })).toBe("none");
    expect(state("Menge 100", { articles })).toBe("possible");
    expect(state("ohne", { articles })).toBe("none");
  });
});

describe("what could not be read", () => {
  it.each<[string, CheckInput]>([
    ["no page", { pages: [], complete: true }],
    ["an empty page", { pages: [" "], complete: true }],
    ["a text with gaps", { pages: ["Tische"], complete: false }],
    ["a list that was not read in full", { pages: ["Tische"], complete: true, articlesMissing: true }],
  ])("%s never becomes 'no indication'", (_, input) => {
    expect(checkDangerousGoods(input).state).toBe("unreadable");
  });

  it("does not hide a sign, and names the gap next to it", () => {
    expect(check("UN 1263", { complete: false })).toMatchObject({ state: "found", gaps: ["text"] });
  });
});

describe("size", () => {
  it("shortens long lines around the sign and shows clear signs first", () => {
    const long = `${"Tisch ".repeat(60)}UN 1263 ${"Stuhl ".repeat(60)}`;
    const [sign] = check(`Diesel\n${long}`).signs;
    expect(sign?.text).toContain("UN 1263");
    expect(sign?.text.length).toBeLessThan(170);
  });

  it("stays fast on eight full pages and a long list", () => {
    const page = "Gefahr ".repeat(2800);
    const articles = Array.from({ length: 10_000 }, (_, i) => ({ article: `A-${String(i)}`, un: "1263" }));
    const started = performance.now();
    checkDangerousGoods({ pages: Array.from({ length: 8 }, () => page), complete: true, articles });
    expect(performance.now() - started).toBeLessThan(3000);
  });
});
