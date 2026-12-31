/** Plan beside actual in the chart block (usability review): second data set, deviation, "better". */
import { afterEach, describe, expect, it } from "vitest";

import { chartData, planDeviation, showsPlan, withPlan } from "../src/render/chart.js";
import { translator } from "../src/render/i18n.js";
import { renderApp, sampleClient, type ScreensV1 } from "../src/index.js";
import type { ChartBlock } from "../src/types.js";
import { flush } from "./helpers.js";

const t = translator("en");
const block: ChartBlock = { id: "c", type: "chart", source: "s", x: "month", y: "actual", aggregate: "sum", plan: "plan" };
const rows = [
  { month: "Jan", actual: 120, plan: 100 },
  { month: "Feb", actual: 80, plan: 100 },
  { month: "Mar", actual: null, plan: 100 },
];

describe("plan beside actual", () => {
  afterEach(() => {
    delete (globalThis as { Chart?: unknown }).Chart;
  });

  it("is shown only beside a sum or average without series or slices", () => {
    expect(showsPlan(block)).toBe(true);
    expect(showsPlan({ ...block, series: "s" })).toBe(false);
    expect(showsPlan({ ...block, chart: "pie" })).toBe(false);
    expect(showsPlan({ ...block, aggregate: "count" })).toBe(false);
  });

  it("lines up the plan with the actual categories and works out the deviation", () => {
    const actual = chartData(block, rows, "en", t);
    const plan = chartData({ ...block, y: "plan" }, rows, "en", t);
    const data = withPlan(actual, plan, { actual: "Actual", plan: "Plan" });
    const at = (label: string): [number | null | undefined, number | null | undefined] => {
      const i = data.categories.findIndex((c) => c.label === label);
      return [data.sets[0]?.values[i], data.sets[1]?.values[i]];
    };
    expect(at("Jan")).toEqual([120, 100]);
    expect(at("Feb")).toEqual([80, 100]);
    expect(at("Mar")).toEqual([null, 100]);
    // Only months with both values count.
    expect(planDeviation(data, "up")).toEqual({ actual: 200, plan: 200, difference: 0, ratio: 0, judgement: "none" });
    const one = [{ month: "Jan", actual: 125, plan: 100 }];
    const over = withPlan(chartData(block, one, "en", t), chartData({ ...block, y: "plan" }, one, "en", t), { actual: "A", plan: "P" });
    expect(planDeviation(over, "up")?.judgement).toBe("good");
    expect(planDeviation(over, "down")).toMatchObject({ difference: 25, ratio: 0.25, judgement: "bad" });
    expect(planDeviation(over, "neutral")?.judgement).toBe("neutral");
  });

  it("finds the plan of every category shown, also beyond the limit and in another order", () => {
    const many = Array.from({ length: 8 }, (_, i) => ({ month: `k${String(i)}`, actual: 100 - i, plan: i * 10 }));
    const limited: ChartBlock = { ...block, limit: 4 };
    const actual = chartData(limited, many, "en", t);
    const plan = chartData({ ...limited, y: "plan", limit: 100_000 }, many, "en", t);
    const data = withPlan(actual, plan, { actual: "A", plan: "P" }, 4);
    const labels = data.categories.map((c) => c.label);
    expect(labels.slice(0, 3)).toEqual(["k0", "k1", "k2"]);
    expect(data.sets[1]?.values.slice(0, 3)).toEqual([0, 10, 20]);
    expect(data.categories).toHaveLength(actual.categories.length);
  });

  it("compares averages as a mean, not as a sum of averages", () => {
    const avg: ChartBlock = { ...block, aggregate: "avg" };
    const two = [{ month: "Jan", actual: 10, plan: 8 }, { month: "Feb", actual: 20, plan: 16 }];
    const data = withPlan(chartData(avg, two, "en", t), chartData({ ...avg, y: "plan" }, two, "en", t), { actual: "A", plan: "P" });
    expect(planDeviation(data, "up", true)).toMatchObject({ actual: 15, plan: 12, difference: 3, ratio: 0.25 });
  });

  it("draws the plan dashed and says the deviation after better", async () => {
    let config: { data: { datasets: { label: string; borderDash?: number[] }[] } } | undefined;
    (globalThis as { Chart?: unknown }).Chart = class {
      constructor(_: unknown, given: typeof config) {
        config = given;
      }
      destroy(): void {
        // Nothing is held.
      }
    };
    const screens = {
      version: 1,
      sources: { v: { kind: "view", view: "v" } },
      screens: [{ id: "m", title: "M", blocks: [{ ...block, source: "v", title: "Costs", better: "down" }] }],
    } as ScreensV1;
    const root = document.createElement("div");
    document.body.replaceChildren(root);
    const handle = renderApp(root, screens, { client: sampleClient(screens, { viewSamples: { v: [{ month: "Jan", actual: 125, plan: 100 }] } }), locale: "en" });
    await flush();
    expect(root.textContent).toContain("worse than planned.");
    expect(root.textContent).toContain("+25");
    expect(root.querySelector("thead")?.textContent).toContain("Deviation from plan");
    expect(config?.data.datasets.map((d) => d.borderDash ?? [])).toEqual([[], [6, 4]]);
    handle.destroy();
  });
});
