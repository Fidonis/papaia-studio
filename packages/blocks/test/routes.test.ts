/** Acceptance routes checked in order (ADR-0112). Every limit here is made up. */
import { join } from "node:path";

import { describe, expect, it } from "vitest";

import type { LimitValue } from "../src/checks/limits.js";
import { judgeRoutes } from "../src/checks/routes.js";
import { starterScreens } from "../src/starters.js";
import type { AcceptanceRoute } from "../src/types.js";
import { readJson, REPO_ROOT } from "./helpers.js";

const ROUTES: readonly AcceptanceRoute[] = [
  { name: "Recycling", tone: "good", limits: [{ field: "lead", max: 100, unit: "mg/kg" }, { field: "zinc", max: 300, unit: "mg/kg" }, { field: "ph", min: 6, max: 12 }] },
  { name: "Backfilling", tone: "good", limits: [{ field: "lead", max: 200, unit: "mg/kg" }, { field: "zinc", max: 600, unit: "mg/kg" }, { field: "ph", min: 5.5, max: 12 }] },
  { name: "Other landfill", tone: "warn", price: "45 EUR/t", limits: [{ field: "lead", max: 1000, unit: "mg/kg" }, { field: "zinc", max: 3000, unit: "mg/kg" }] },
];
const mg = (value: number | string | null, unit = "mg/kg"): LimitValue => ({ value, unit });
const values = (lead: LimitValue, zinc: LimitValue = mg(50), ph: LimitValue = { value: 8 }): Record<string, LimitValue> => ({ lead, zinc, ph });

describe("acceptance routes", () => {
  it("names the first route whose limits all hold", () => {
    const result = judgeRoutes(ROUTES, values(mg(80)));
    expect([result.state, result.route?.name, result.verdicts.length]).toEqual(["good", "Recycling", 1]);
    expect(result.missing).toEqual([]);
  });

  it("goes on to the next route when a confirmed value is above a limit and says which", () => {
    const result = judgeRoutes(ROUTES, values(mg(150)));
    expect([result.state, result.route?.name]).toEqual(["good", "Backfilling"]);
    const [first] = result.verdicts;
    expect(first?.state).toBe("out");
    expect(first?.checks.filter((c) => c.state === "exceeded").map((c) => [c.limit.field, c.value, c.side])).toEqual([["lead", 150, "max"]]);
  });

  it("names an external route with its tone and price", () => {
    const result = judgeRoutes(ROUTES, values(mg(500)));
    expect([result.state, result.route?.name, result.route?.price]).toEqual(["warn", "Other landfill", "45 EUR/t"]);
  });

  it("is bad when every route is ruled out", () => {
    const result = judgeRoutes(ROUTES, values(mg(5000)));
    expect([result.state, result.route, result.verdicts.map((v) => v.state)]).toEqual(["bad", undefined, ["out", "out", "out"]]);
  });

  it("takes both ends of a limit as fitting", () => {
    expect(judgeRoutes(ROUTES, values(mg(100), mg(300), { value: 12 })).route?.name).toBe("Recycling");
    expect(judgeRoutes(ROUTES, values(mg(100), mg(300), { value: 6 })).route?.name).toBe("Recycling");
    expect(judgeRoutes(ROUTES, values(mg(100), mg(300), { value: 5.9 })).route?.name).toBe("Backfilling");
    const below = judgeRoutes(ROUTES, values(mg(100), mg(300), { value: 5.9 })).verdicts[0]?.checks.find((c) => c.state === "exceeded");
    expect([below?.limit.field, below?.side]).toEqual(["ph", "min"]);
  });

  it.each<[string, LimitValue]>([
    ["missing", mg(null)],
    ["empty", mg("")],
    ["no number", mg("<10")],
    ["not confirmed", { value: 80, unit: "mg/kg", unsure: true }],
    ["without unit", { value: 80 }],
    ["in another unit", mg(80, "µg/kg")],
    ["in a unit that only looks alike", mg(80, "Mg/kg")],
  ])("is not decidable when a value the best route needs is %s", (_, lead) => {
    const result = judgeRoutes(ROUTES, values(lead));
    expect([result.state, result.route, result.verdicts.map((v) => v.state)]).toEqual(["undecided", undefined, ["open"]]);
    expect(result.missing.map((m) => m.field)).toEqual(["lead"]);
  });

  it("never skips an open route to name a later one", () => {
    // Zinc rules out nothing, lead is not confirmed: the later route would fit, but the first might as well.
    const result = judgeRoutes(ROUTES, values({ value: 80, unit: "mg/kg", unsure: true }, mg(50)));
    expect(result.state).toBe("undecided");
    expect(result.verdicts.map((v) => v.route.name)).toEqual(["Recycling"]);
  });

  it("rules a route out by a confirmed value even while another value is missing", () => {
    const result = judgeRoutes(ROUTES, values(mg(150), mg(null)));
    expect(result.verdicts.map((v) => v.state)).toEqual(["out", "open"]);
    expect(result.state).toBe("undecided");
    expect(result.missing).toEqual([{ field: "zinc", gap: "missing" }]);
  });

  it("does not rule a route out by a value nobody confirmed", () => {
    const result = judgeRoutes(ROUTES, values({ value: 5000, unit: "mg/kg", unsure: true }));
    expect([result.state, result.verdicts.map((v) => v.state)]).toEqual(["undecided", ["open"]]);
  });

  it("lists every missing value once, also of routes it did not get to", () => {
    const result = judgeRoutes(ROUTES, { lead: mg(80), zinc: mg(50) });
    expect(result.missing).toEqual([{ field: "ph", gap: "missing" }]);
    expect(result.state).toBe("undecided");
  });

  it("compares units without spaces and with either sign for micro", () => {
    const micro: AcceptanceRoute[] = [{ name: "A", tone: "good", limits: [{ field: "eox", max: 1, unit: "µg/l" }] }];
    expect(judgeRoutes(micro, { eox: mg(0.5, "µg / l") }).state).toBe("good");
    expect(judgeRoutes(micro, { eox: mg(0.5, "μg/l") }).state).toBe("good");
  });

  it("never fits a route without limits, and is undecided without routes", () => {
    expect(judgeRoutes([{ name: "Anything", tone: "good", limits: [] }], {}).state).toBe("undecided");
    expect(judgeRoutes([], { lead: mg(1) })).toEqual({ state: "undecided", verdicts: [], missing: [] });
  });
});

describe("the acceptance reports of the test set, with the template's example routes", () => {
  interface Report {
    readonly id: string;
    readonly kind: string;
    readonly light: string;
    readonly fields: Readonly<Record<string, string | number | null>>;
  }
  const reports = (readJson(join(REPO_ROOT, "tests", "document-check", "cases.json")) as readonly Report[]).filter((c) => c.kind === "acceptance");
  const block = starterScreens("acceptance", { locale: "de" })
    .screens.flatMap((s) => s.blocks)
    .find((b) => b.type === "document");
  const routes = block?.type === "document" ? (block.routes?.routes ?? []) : [];

  it.each(reports.map((r) => [r.id, r] as const))("%s", (_, report) => {
    const values: Record<string, LimitValue> = {};
    for (const [name, value] of Object.entries(report.fields)) {
      if (name.endsWith("_unit")) continue;
      const unit = report.fields[`${name}_unit`];
      values[name] = { value: typeof value === "number" ? value : null, ...(typeof unit === "string" ? { unit } : {}) };
    }
    const result = judgeRoutes(routes, values);
    expect(result.state).toBe(report.light);
    // The other landfill comes with its price.
    if (result.state === "warn") expect(result.route?.price).toBeTruthy();
  });

  it("shows all four results", () => {
    expect(new Set(reports.map((r) => r.light))).toEqual(new Set(["good", "warn", "bad", "undecided"]));
  });
});
