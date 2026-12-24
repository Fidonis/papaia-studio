/** How numbers are written: by the format of their field, else by the language (ADR-0097). */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { renderApp, type AppHandle } from "../src/render/app.js";
import { cellText } from "../src/render/env.js";
import { errorKey, formatCell, formatNumberAs, isNumeric, type DataRow } from "../src/render/format.js";
import { translator } from "../src/render/i18n.js";
import { sampleClient } from "../src/sample.js";
import type { Block, FieldFormat, ScreensV1, Source } from "../src/types.js";
import { flush } from "./helpers.js";

const NBSP = " ";
/** Intl separates with no-break spaces; the tests read better with plain ones. */
const plain = (text: string | null | undefined): string => (text ?? "").replaceAll(NBSP, " ").trim();

describe("a value in the format of its field", () => {
  const text = (value: DataRow[string], format: FieldFormat | undefined, locale: "de" | "en" = "de"): string =>
    plain(cellText({ screens: { version: 1, screens: [], ...(format === undefined ? {} : { formats: { f: format } }) }, locale, t: translator(locale) }, "f", value, undefined));

  it.each([
    ["26455.43", { kind: "currency", unit: "EUR" }, "26.455,43 €", "€26,455.43"],
    [26455.43, { kind: "currency" }, "26.455,43 €", "€26,455.43"],
    ["1200.000000000", { kind: "currency", unit: "CHF", decimals: 0 }, "1.200 CHF", "CHF 1,200"],
    [0.25, { kind: "percent" }, "25 %", "25%"],
    ["0.12345", { kind: "percent", decimals: 2 }, "12,35 %", "12.35%"],
    ["12.5", { kind: "number", unit: "kg" }, "12,50 kg", "12.50 kg"],
    [1234.5, { kind: "number", decimals: 3 }, "1.234,500", "1,234.500"],
    ["1200", { kind: "integer", unit: "Stück" }, "1.200 Stück", "1,200 Stück"],
    ["01067", { kind: "text" }, "01067", "01067"],
    [2026, { kind: "text" }, "2026", "2026"],
  ] as [string | number, FieldFormat, string, string][])("%j as %j", (value, format, de, en) => {
    expect([text(value, format), text(value, format, "en")]).toEqual([de, en]);
  });

  it("says nothing about empty cells, words, truth values and notations of programs", () => {
    const format: FieldFormat = { kind: "currency" };
    expect([null, "", "on request", "0x1F", true].map((v) => text(v, format))).toEqual(["", "", "on request", "0x1F", "Ja"]);
  });

  it("without a format decimals as text show at least two places and no zeros beyond", () => {
    expect(["19.000000000", "0.123456789012", "1.250000", "3.5", "01067", "1067", "1.1234567890123"].map((v) => text(v, undefined))).toEqual(["19,00", "0,123456789012", "1,25", "3,50", "01067", "1067", "1.1234567890123"]);
    expect([isNumeric("19.000000000"), isNumeric("01067")]).toEqual([true, false]);
    expect(formatCell("26455.43", undefined, "en", translator("en"))).toBe("26,455.43");
  });

  it("an axis takes the places it needs", () => {
    expect([10000, 0.5].map((v) => plain(formatNumberAs(v, { kind: "currency", unit: "EUR", decimals: 2 }, "en", true)))).toEqual(["€10,000", "€0.5"]);
  });
});

describe("formats in the blocks", () => {
  let root: HTMLElement;
  let handle: AppHandle | undefined;

  beforeEach(() => {
    vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue(null);
    root = document.createElement("div");
    document.body.replaceChildren(root);
  });

  afterEach(() => {
    handle?.destroy();
    delete (globalThis as { Chart?: unknown }).Chart;
  });

  const ROWS = [
    { shop: "01067", net: "26455.430000000", rate: 0.5, n: 3 },
    { shop: "80331", net: "19.000000000", rate: 0.25, n: 4 },
  ];
  const FORMATS: NonNullable<ScreensV1["formats"]> = { net: { kind: "currency", unit: "EUR" }, rate: { kind: "percent" }, shop: { kind: "text" }, n: { kind: "integer", unit: "pcs" } };

  async function mount(blocks: Block[], more: Partial<ScreensV1> = { formats: FORMATS }, sources: Record<string, Source> = { v: { kind: "view", view: "v" } }): Promise<void> {
    const screens: ScreensV1 = { version: 1, sources, screens: [{ id: "main", title: "Main", blocks }], ...more };
    const client = sampleClient(screens, { viewSamples: { v: ROWS } });
    vi.spyOn(client.data, "call").mockResolvedValue({ answer: 1234.5 });
    handle = renderApp(root, screens, { client, locale: "en" });
    await flush();
  }
  const block = (id: string): HTMLElement => {
    const element = root.querySelector<HTMLElement>(`[data-block-id="${id}"]`);
    if (element === null) throw new Error(`block ${id} not rendered`);
    return element;
  };
  const texts = (scope: ParentNode, selector: string): string[] => [...scope.querySelectorAll(selector)].map((e) => plain(e.textContent));
  const value = (id: string): string => plain(block(id).querySelector(".pb-kpi-value")?.textContent);

  it("tables follow them in text and alignment, a label goes before", async () => {
    await mount([{ id: "t", type: "table", source: "v" }], { formats: FORMATS, labels: { shop: { "80331": "Munich" } } });
    expect(texts(block("t"), "tbody tr:nth-child(1) > *")).toEqual(["01067", "€26,455.43", "50%", "3 pcs"]);
    expect(texts(block("t"), "tbody tr:nth-child(2) > *")).toEqual(["Munich", "€19.00", "25%", "4 pcs"]);
    expect([...block("t").querySelectorAll("tbody tr:first-child > *")].map((c) => c.classList.contains("pb-num"))).toEqual([false, true, true, true]);
  });

  it("key figures take them unless they have a format or a unit of their own; a count has none", async () => {
    await mount([
      { id: "sum", type: "kpi", source: "v", label: "A", aggregate: "sum", field: "net", target: 30000 },
      { id: "own", type: "kpi", source: "v", label: "B", aggregate: "sum", field: "net", format: "number" },
      { id: "unit", type: "kpi", source: "v", label: "C", aggregate: "sum", field: "net", unit: "k" },
      { id: "count", type: "kpi", source: "v", label: "D", field: "net" },
      { id: "mean", type: "kpi", source: "v", label: "E", aggregate: "avg", field: "n" },
      { id: "rate", type: "kpi", source: "v", label: "F", aggregate: "max", field: "rate" },
    ]);
    expect(["sum", "own", "unit", "count", "mean", "rate"].map(value)).toEqual(["€26,474.43", "26,474.43", "26,474.43 k", "2", "3.5 pcs", "50%"]);
    expect(plain(block("sum").querySelector(".pb-kpi-target")?.textContent)).toContain("€30,000.00");
  });

  it("charts use them in the table, on the axis and in the readout; categories too", async () => {
    const configs: { options: { scales: { y: { ticks: { callback?: (v: number) => string } } }; plugins: { tooltip?: { callbacks: { label: (item: object) => string } } } } }[] = [];
    (globalThis as { Chart?: unknown }).Chart = class {
      constructor(_canvas: unknown, config: (typeof configs)[number]) {
        configs.push(config);
      }
      destroy(): void {
        // Nothing to free here.
      }
    };
    await mount([{ id: "c", type: "chart", source: "v", x: "shop", y: "net", aggregate: "sum" }]);
    expect(texts(block("c"), "tbody tr")).toEqual(["01067€26,455.43", "80331€19.00"]);
    expect(block("c").querySelector("canvas")?.getAttribute("aria-label")).toContain("€26,455.43");
    const options = configs[configs.length - 1]?.options;
    expect(plain(options?.scales.y.ticks.callback?.(20000))).toBe("€20,000");
    expect(plain(options?.plugins.tooltip?.callbacks.label({ raw: 19, dataset: { label: "net" } }))).toBe("net: €19.00");
    // Another format draws the chart again.
    const drawn = configs.length;
    const screens: ScreensV1 = { version: 1, sources: { v: { kind: "view", view: "v" } }, formats: { net: { kind: "currency", unit: "CHF" } }, screens: [{ id: "main", title: "Main", blocks: [{ id: "c", type: "chart", source: "v", x: "shop", y: "net", aggregate: "sum" }] }] };
    handle?.update(screens);
    await flush();
    expect(configs.length).toBeGreaterThan(drawn);
  });

  it("status lists, filters, documents, pages and answers follow them", async () => {
    await mount(
      [
        { id: "f", type: "filter", fields: [{ field: "net", control: "select" }] },
        { id: "s", type: "status", source: "v", labelField: "shop", valueField: "net", rules: [{ op: "gt", value: 100, tone: "good", text: "Much" }] },
        { id: "d", type: "documents", source: "v", titleField: "shop", textField: "net" },
        { id: "p", type: "page", source: "v", field: "net", titleField: "shop" },
        { id: "a", type: "ask", source: "q", questionArg: "q", answerField: "answer" },
      ],
      { formats: { ...FORMATS, answer: { kind: "currency", unit: "EUR" } } },
      { v: { kind: "view", view: "v" }, q: { kind: "tool", connector: "c", tool: "t" } },
    );
    expect(texts(block("f"), "option")).toEqual(["All", "€19.00", "€26,455.43"]);
    expect(texts(block("s"), ".pb-states-value")).toEqual(["€19.00", "€26,455.43"]);
    expect(texts(block("d"), ".pb-doc-title, .pb-doc-text")).toEqual(["01067", "€26,455.43", "80331", "€19.00"]);
    expect(texts(block("p"), "h2, .pb-text p")).toEqual(["01067", "€26,455.43"]);
    const question = block("a").querySelector("textarea");
    if (question === null) throw new Error("no question box");
    question.value = "How much?";
    question.dispatchEvent(new Event("input", { bubbles: true }));
    await flush();
    block("a").querySelector("form")?.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true }));
    await flush();
    expect(texts(block("a"), ".pb-answer p")).toEqual(["€1,234.50"]);
  });

  it("without formats texts stay as the source sent them", async () => {
    await mount([{ id: "p", type: "page", source: "v", field: "net" }, { id: "t", type: "table", source: "v" }], {});
    expect(texts(block("p"), ".pb-text p")).toEqual(["26455.430000000"]);
    expect(texts(block("t"), "tbody tr:nth-child(1) > *")).toEqual(["01067", "26,455.43", "0.5", "3"]);
  });
});

describe("while the platform is being updated", () => {
  it("a refused change says so and that nothing was saved", () => {
    const error = Object.assign(new Error("update"), { code: "unavailable", messageKey: "gateway.platform_update" });
    expect(errorKey(error, "error.save")).toBe("error.update");
    expect(errorKey({ code: "unavailable" }, "error.save")).toBe("error.offline");
    expect(translator("en")("error.update")).toBe("The platform is being updated. Your change was not saved. Please try again in a few minutes.");
    expect(translator("de")("error.update")).toContain("nicht gespeichert");
  });
});
