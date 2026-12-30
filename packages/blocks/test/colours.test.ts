/** Contrast of the colours that carry meaning (WCAG 1.4.3 and 1.4.11), and signs that work without colour. */
import { readFileSync } from "node:fs";
import { join } from "node:path";

import { afterEach, describe, expect, it, vi } from "vitest";

import { renderApp, sampleClient, type ScreensV1 } from "../src/index.js";
import { flush, PACKAGE_ROOT } from "./helpers.js";

const css = readFileSync(join(PACKAGE_ROOT, "src", "blocks.css"), "utf8").replace(/\/\*[\s\S]*?\*\//gu, "");

/** Custom properties of every rule with exactly this selector, later ones last. */
function tokens(selector: string): Map<string, string> {
  const found = new Map<string, string>();
  for (const [, name, body] of css.matchAll(/([^{}]+)\{([^{}]*)\}/gu)) {
    if (name?.trim() !== selector) continue;
    for (const [, key, value] of (body ?? "").matchAll(/(--pb-[\w-]+):\s*(#[0-9a-f]{6})/gu)) if (key !== undefined && value !== undefined) found.set(key, value);
  }
  return found;
}
const light = tokens(".pb-root");
const themes = {
  light,
  "dark by choice": new Map([...light, ...tokens(':root[data-theme="dark"] .pb-root')]),
  "dark by system": new Map([...light, ...tokens(':root:not([data-theme="light"]) .pb-root')]),
};

function luminance(hex: string): number {
  const [r = 0, g = 0, b = 0] = [1, 3, 5].map((i) => {
    const c = Number.parseInt(hex.slice(i, i + 2), 16) / 255;
    return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}
function contrast(a: string, b: string): number {
  const [high = 0, low = 0] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (high + 0.05) / (low + 0.05);
}

describe.each(Object.entries(themes))("colours, %s", (_, theme) => {
  const at = (name: string): string => theme.get(name) ?? "missing";
  const surface = at("--pb-surface");

  it("graphs stand out from the card", () => {
    for (const name of ["--pb-chart-1", "--pb-series-1", "--pb-series-2", "--pb-series-3", "--pb-series-4", "--pb-series-5", "--pb-series-6", "--pb-series-other"]) {
      expect([name, contrast(at(name), surface) >= 3]).toEqual([name, true]);
    }
  });

  it("states can be read as text", () => {
    for (const name of ["--pb-success-text", "--pb-danger-text", "--pb-text-muted", ...(theme === light ? [] : ["--pb-accent"])]) {
      expect([name, contrast(at(name), surface) >= 4.5]).toEqual([name, true]);
    }
    // Light "warn" has a colour of its own.
    expect(css).toContain(".pb-tone-warn {\n  color: #9a6a00;");
    expect(contrast("#9a6a00", light.get("--pb-surface") ?? "")).toBeGreaterThanOrEqual(4.5);
  });
});

interface Config {
  data: { datasets: { pointStyle?: string; borderDash?: number[]; backgroundColor: string | string[] }[] };
  options: { plugins: { legend: { labels: { usePointStyle?: boolean } } }; scales: { y?: { ticks: { precision?: number } } } };
}

describe("charts", () => {
  afterEach(() => {
    delete (globalThis as { Chart?: unknown }).Chart;
    vi.restoreAllMocks();
  });
  const drawn = async (block: object): Promise<Config> => {
    let config: Config | undefined;
    (globalThis as { Chart?: unknown }).Chart = class {
      constructor(_: unknown, given: Config) {
        config = given;
      }
      destroy(): void {
        // Nothing is held.
      }
    };
    const screens = { version: 1, sources: { v: { kind: "view", view: "v" } }, screens: [{ id: "m", title: "M", blocks: [{ id: "c", type: "chart", source: "v", x: "x", ...block }] }] } as ScreensV1;
    const rows = ["open", "overdue", "paid"].flatMap((s, i) => [{ x: "a", s, y: i + 1 }, { x: "b", s, y: 1 }]);
    const root = document.createElement("div");
    document.body.replaceChildren(root);
    const handle = renderApp(root, screens, { client: sampleClient(screens, { viewSamples: { v: rows } }), locale: "en" });
    await flush();
    const region = root.querySelector(".pb-table-wrap");
    expect([region?.getAttribute("tabindex"), region?.getAttribute("role"), region?.getAttribute("aria-label")]).toEqual(["0", "region", "Figures: x"]);
    handle.destroy();
    if (config === undefined) throw new Error("not drawn");
    return config;
  };

  it("lines are told apart by sign and pattern too, and the legend shows the sign", async () => {
    const { data, options } = await drawn({ chart: "line", series: "s" });
    expect(new Set(data.datasets.map((d) => d.pointStyle)).size).toBe(3);
    expect(new Set(data.datasets.map((d) => JSON.stringify(d.borderDash))).size).toBe(3);
    expect(options.plugins.legend.labels.usePointStyle).toBe(true);
  });

  it("counts have whole numbers on the axis, other figures do not have to", async () => {
    expect((await drawn({})).options.scales.y?.ticks.precision).toBe(0);
    expect((await drawn({ aggregate: "sum", y: "y" })).options.scales.y?.ticks.precision).toBeUndefined();
  });
});
