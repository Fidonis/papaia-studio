/**
 * Sample rows of the builder's preview: they have to suit what the blocks do
 * with them, so that a new dashboard, display or voice app looks finished.
 */
import type { Row } from "@papaia-studio/sdk";
import { describe, expect, it } from "vitest";

import { neutralScreens, sampleClient, STARTER_KINDS, starterScreens, type ScreensV1 } from "../src/index.js";
import { DataHub } from "../src/render/hub.js";

const DAY = /^\d{4}-\d{2}-\d{2}$/u;

async function viewRows(screens: ScreensV1, view: string): Promise<Row[]> {
  return (await sampleClient(screens).data.view<{ rows: Row[] }>(view)).rows;
}

function daysBack(value: unknown): number {
  return Math.round((Date.now() - new Date(`${String(value)}T12:00:00`).getTime()) / 86_400_000);
}

describe("sample rows", () => {
  it("cover several months, never the future, when a table is shown over time", async () => {
    const { rows } = await sampleClient(starterScreens("dashboard")).store.query("orders", { limit: 500 });
    const ages = rows.map((r) => daysBack(r["ordered_on"]));
    expect(rows.length).toBeGreaterThan(30);
    expect(Math.min(...ages)).toBeGreaterThanOrEqual(0);
    expect(Math.max(...ages)).toBeGreaterThan(90);
    // Forms and lists keep the short list.
    expect((await sampleClient(starterScreens("list")).store.query("inventory", { limit: 500 })).rows).toHaveLength(8);
  });

  it("show every state of the starters' status blocks", async () => {
    for (const kind of STARTER_KINDS) {
      const screens = starterScreens(kind, { locale: "en" });
      for (const block of screens.screens.flatMap((s) => s.blocks)) {
        if (block.type !== "status") continue;
        const source = screens.sources?.[block.source];
        const { rows } = await sampleClient(screens, { locale: "en" }).store.query(source?.kind === "table" ? source.table : "", { limit: 500 });
        const values = new Set(rows.map((r) => r[block.valueField]));
        expect(block.rules.every((rule) => values.has(rule.value as string)), `${kind}/${block.id}`).toBe(true);
      }
    }
  });

  it("fill the fields that figures, filters and rules of a view need", async () => {
    const screens: ScreensV1 = {
      version: 1,
      sources: { stock: { kind: "view", view: "stock-levels" } },
      screens: [
        {
          id: "main",
          title: "Stock",
          blocks: [
            { id: "pick", type: "filter", fields: [{ field: "warehouse", control: "select" }, { field: "counted", control: "daterange" }] },
            { id: "level", type: "kpi", source: "stock", label: "On hand", aggregate: "sum", field: "on_hand", compare: { field: "counted", period: "month" } },
            { id: "split", type: "chart", source: "stock", x: "month", series: "area" },
            { id: "state", type: "status", source: "stock", labelField: "item", valueField: "reserve", rules: [{ op: "lt", value: 20, tone: "bad", text: "Order" }, { op: "gte", value: 20, tone: "good", text: "Enough" }] },
          ],
        },
      ],
    };
    const rows = await viewRows(screens, "stock-levels");
    for (const row of rows) {
      expect(Object.keys(row).sort()).toEqual(["area", "counted", "item", "month", "on_hand", "reserve", "warehouse"]);
      expect(typeof row["on_hand"]).toBe("number");
      expect(row["counted"]).toMatch(DAY);
      expect((row["month"] as string) <= new Date().toISOString().slice(0, 7)).toBe(true);
    }
    const reserves = rows.map((r) => Number(r["reserve"]));
    expect(reserves.some((n) => n < 20)).toBe(true);
    expect(reserves.some((n) => n >= 20)).toBe(true);
  });

  it("stand in for the answer of a function, at the place the source names", async () => {
    const screens: ScreensV1 = {
      version: 1,
      sources: { a: { kind: "tool", connector: "demo", tool: "list_invoices", rows: "items" }, b: { kind: "tool", connector: "demo", tool: "other" } },
      screens: [
        {
          id: "m",
          title: "M",
          blocks: [
            { id: "k", type: "kpi", source: "a", label: "Net", aggregate: "sum", field: "net", compare: { field: "issue_date", period: "month" } },
            { id: "t", type: "table", source: "a", action: { label: "Pay", connector: "demo", tool: "pay", args: { id: { field: "id" } } } },
            { id: "d", type: "documents", source: "b", titleField: "title", textField: "body" },
          ],
        },
      ],
    };
    const client = sampleClient(screens, { toolFields: { "demo/list_invoices": [{ name: "status", type: "choice", options: ["open", "paid"] }] } });
    const rows = await new DataHub(client, screens).rows("a");
    expect(rows.length).toBeGreaterThan(12);
    expect(rows.every((r) => typeof r["net"] === "number" && /^"\d{4}-/u.test(JSON.stringify(r["issue_date"])) && (r["status"] === "open" || r["status"] === "paid"))).toBe(true);
    expect(Object.keys((await new DataHub(client, screens).rows("b"))[0] ?? {})).toEqual(["title", "body"]);
    await expect(client.data.call("demo", "pay", {})).rejects.toMatchObject({ code: "unsupported" });
  });

  it("do not invent a filter field for a view when a table of the app has it", async () => {
    const screens: ScreensV1 = {
      version: 1,
      sources: { own: { kind: "table", table: "own" }, sales: { kind: "view", view: "sales" } },
      tables: [{ name: "own", columns: [{ name: "region", type: "text" }] }],
      screens: [
        {
          id: "main",
          title: "Main",
          blocks: [
            { id: "pick", type: "filter", fields: [{ field: "region", control: "select" }] },
            { id: "rows", type: "table", source: "own" },
            { id: "sum", type: "kpi", source: "sales", label: "Sum", aggregate: "sum", field: "amount" },
          ],
        },
      ],
    };
    expect(Object.keys((await viewRows(screens, "sales"))[0] ?? {})).toEqual(["amount"]);
  });

  it("the preview never records and never speaks", async () => {
    const client = sampleClient(neutralScreens("voice"));
    await expect(client.media.listen()).rejects.toMatchObject({ code: "unsupported" });
    await expect(client.ui.speak("Hello")).resolves.toEqual({ spoken: false });
  });
});
