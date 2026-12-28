/** A traffic light from the customer's own limits (ADR-0103). */
import { describe, expect, it } from "vitest";

import { judge, sameUnit, type LimitValue } from "../src/checks/limits.js";
import type { LimitRule } from "../src/types.js";

const RULES: readonly LimitRule[] = [
  { field: "lead", op: "gt", value: 700, unit: "mg/kg", tone: "bad", text: "Too much lead" },
  { field: "lead", op: "gt", value: 140, unit: "mg/kg", tone: "warn", text: "More lead than usual" },
  { field: "zinc", op: "gt", value: 1500, unit: "mg/kg", tone: "bad", text: "Too much zinc" },
  { field: "lead", op: "lte", value: 140, unit: "mg/kg", tone: "good", text: "Within the limits" },
];
const mg = (value: number | null, unit = "mg/kg"): LimitValue => ({ value, unit });
const state = (values: Record<string, LimitValue>) => judge(RULES, values).state;

describe("limits", () => {
  it("lets the first rule that matches decide and names the later ones", () => {
    const result = judge(RULES, { lead: mg(800), zinc: mg(2000) });
    expect([result.state, result.decided?.text]).toEqual(["bad", "Too much lead"]);
    expect(result.also.map((r) => r.text)).toEqual(["More lead than usual", "Too much zinc"]);
    expect(state({ lead: mg(200), zinc: mg(2000) })).toBe("warn");
    expect(state({ lead: mg(140), zinc: mg(1500) })).toBe("good");
  });

  it.each<[string, Record<string, LimitValue>]>([
    ["a value is missing", { lead: mg(null), zinc: mg(10) }],
    ["a later value is missing", { lead: mg(10), zinc: mg(null) }],
    ["a field is missing", { lead: mg(10) }],
    ["there is no unit", { lead: mg(10), zinc: { value: 10 } }],
    ["the unit is empty", { lead: mg(10, " "), zinc: mg(10) }],
    ["the unit is another one", { lead: mg(10, "µg/kg"), zinc: mg(10) }],
    ["the unit is only alike", { lead: mg(10, "Mg/kg"), zinc: mg(10) }],
    ["the unit says more", { lead: mg(10, "mg/kg TS"), zinc: mg(10) }],
    ["the value is no number", { lead: { value: "<10", unit: "mg/kg" }, zinc: mg(10) }],
    ["nothing is there", {}],
  ])("is not decidable when %s", (_, values) => {
    const result = judge(RULES, values);
    expect(result.state).toBe("undecided");
    expect(result.open.length).toBeGreaterThan(0);
  });

  it("does not hide what is already known behind a missing value", () => {
    const result = judge(RULES, { lead: mg(null), zinc: mg(2000) });
    expect([result.state, result.also.map((r) => r.text)]).toEqual(["undecided", ["Too much zinc"]]);
  });

  it("does not name a good rule next to an exceeded limit", () => {
    const rules: LimitRule[] = [...RULES, { field: "ph", op: "gte", value: 1, tone: "good", text: "Fine" }];
    expect(judge(rules, { lead: mg(800), zinc: mg(10), ph: { value: 7 } }).also.map((r) => r.text)).toEqual(["More lead than usual"]);
    expect(judge(rules, { lead: mg(null), zinc: mg(10), ph: { value: 7 } }).also).toEqual([]);
  });

  it("needs every rule for a good result, wherever the good rule stands", () => {
    const first: LimitRule[] = [{ field: "ph", op: "gte", value: 6, tone: "good", text: "Fine" }, ...RULES];
    expect(judge(first, { ph: { value: 7 }, lead: mg(10) }).state).toBe("undecided");
    expect(judge(first, { ph: { value: 7 }, lead: mg(10), zinc: mg(10) }).state).toBe("good");
  });

  it("is never good without a rule", () => {
    expect(judge([], { ph: { value: 7 } })).toEqual({ state: "undecided", open: [], also: [] });
  });

  it("is not decidable when no rule fits", () => {
    expect(judge([{ field: "ph", op: "lt", value: 5, tone: "bad", text: "Acidic" }], { ph: { value: 7 } })).toMatchObject({ state: "undecided", open: [], also: [] });
  });

  it("compares choices and yes/no", () => {
    const rules: LimitRule[] = [
      { field: "smell", op: "eq", value: true, tone: "bad", text: "Smells" },
      { field: "kind", op: "eq", value: "soil", tone: "good", text: "Soil" },
    ];
    expect(judge(rules, { smell: { value: false }, kind: { value: "soil" } }).state).toBe("good");
    expect(judge(rules, { smell: { value: true }, kind: { value: "soil" } }).state).toBe("bad");
    expect(judge(rules, { smell: { value: null }, kind: { value: "soil" } }).state).toBe("undecided");
  });

  it("does not decide on a value nobody confirmed, good or bad", () => {
    const rules: LimitRule[] = [
      { field: "lead", op: "gt", value: 1000, unit: "mg/kg", tone: "bad", text: "Too much" },
      { field: "lead", op: "lte", value: 1000, unit: "mg/kg", tone: "good", text: "Fine" },
    ];
    for (const value of [2.35, 2350]) {
      expect(judge(rules, { lead: { value, unit: "mg/kg", unsure: true } })).toMatchObject({ state: "undecided", open: [{ gap: "unsure" }, { gap: "unsure" }] });
    }
    expect(judge(rules, { lead: { value: 2350, unit: "mg/kg" } }).state).toBe("bad");
  });

  it("knows two ways to write a unit, and no conversion", () => {
    expect(sameUnit("µg / l", "μg/l")).toBe(true);
    expect(sameUnit("m³", "m3")).toBe(true);
    expect(sameUnit("mg", "Mg")).toBe(false);
    expect(sameUnit("g/kg", "mg/kg")).toBe(false);
  });
});
