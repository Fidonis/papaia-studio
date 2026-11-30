import { describe, expect, it } from "vitest";

import type { GatewayCall } from "../src/bridge/index.js";
import { createMockTransport, parseMockFixtures, toCsv } from "../src/mock/index.js";
import { matchesWhere } from "../src/where.js";
import { APP_CONTEXT } from "./helpers.js";

function call(method: GatewayCall["method"], params: Record<string, unknown>): GatewayCall {
  return { id: "1", method, params, app: APP_CONTEXT };
}

const signal = new AbortController().signal;

describe("createMockTransport", () => {
  it("enforces declared scopes like gateway rule 2", async () => {
    const t = createMockTransport({
      scopes: ["tool:erp/get_order:read", "store:requests", "llm:default:data", "export:csv"],
      data: { "erp/get_order": { result: 1 }, "erp/delete_order": { result: 2 } },
      store: { requests: [], other: [] },
    });
    await expect(t.call(call("data.call", { connector: "erp", tool: "get_order", args: {} }), signal)).resolves.toEqual({ ok: true, result: 1 });
    await expect(t.call(call("data.call", { connector: "erp", tool: "delete_order", args: {} }), signal)).resolves.toMatchObject({ error: { code: "undeclared" } });
    await expect(t.call(call("store.query", { table: "other" }), signal)).resolves.toMatchObject({ error: { code: "undeclared" } });
    await expect(t.call(call("llm.chat", { model: "default", messages: [] }), signal)).resolves.toMatchObject({ ok: true });
    await expect(t.call(call("llm.chat", { model: "big", messages: [] }), signal)).resolves.toMatchObject({ error: { code: "undeclared" } });
    await expect(t.call(call("user.me", {}), signal)).resolves.toMatchObject({ ok: true });
  });

  it("answers cases, fallbacks, errors and handlers", async () => {
    const t = createMockTransport({
      data: {
        "c/cases": { cases: [{ match: { id: 1 }, result: "one" }, { match: { id: 2 }, error: { code: "not_found", message_key: "k" } }], fallback: { result: "other" } },
        "c/fn": (args, c) => ({ echo: args, app: c.app.appSlug }),
      },
    });
    const run = (tool: string, args: Record<string, unknown>) => t.call(call("data.call", { connector: "c", tool, args }), signal);
    await expect(run("cases", { id: 1 })).resolves.toEqual({ ok: true, result: "one" });
    await expect(run("cases", { id: 2 })).resolves.toMatchObject({ ok: false, error: { code: "not_found" } });
    await expect(run("cases", { id: 3 })).resolves.toEqual({ ok: true, result: "other" });
    await expect(run("fn", { x: 1 })).resolves.toEqual({ ok: true, result: { echo: { x: 1 }, app: "purchase-requests" } });
    await expect(run("missing", {})).resolves.toMatchObject({ error: { code: "not_found" } });
  });

  it("only emulates CSV exports", async () => {
    const t = createMockTransport();
    await expect(t.call(call("export.create", { format: "xlsx", rows: [] }), signal)).resolves.toMatchObject({ error: { code: "unsupported" } });
  });

  it("exports store tables with filters", async () => {
    const t = createMockTransport({ store: { r: [{ a: 1 }, { a: 2 }] } });
    const res = await t.call(call("export.create", { format: "csv", table: "r", where: { a: 2 } }), signal);
    expect(res.ok && decodeURIComponent((res.result as { download_url: string }).download_url)).toContain("a\r\n2\r\n");
  });

  it("honours abort during latency", async () => {
    const t = createMockTransport({ latencyMs: 1000 });
    const controller = new AbortController();
    const pending = t.call(call("user.me", {}), controller.signal);
    controller.abort();
    await expect(pending).rejects.toBeDefined();
  });
});

describe("toCsv", () => {
  it("escapes formulas, quotes and separators", () => {
    expect(toCsv([{ a: "=SUM(A1)", b: 'say "hi", ok', c: null, d: { x: 1 } }])).toBe(
      'a,b,c,d\r\n\'=SUM(A1),"say ""hi"", ok",,"{""x"":1}"\r\n',
    );
    expect(toCsv([{ a: "-1", b: "@x", c: "+1", d: "\tx" }], ["a", "b"])).toBe("a,b\r\n'-1,'@x\r\n");
  });
});

describe("matchesWhere", () => {
  const row = { name: "Desk", amount: 900, note: null, tag: "Office" };
  it.each([
    [{ name: "Desk" }, true],
    [{ name: { ne: "Desk" } }, false],
    [{ amount: { gt: 500 } }, true],
    [{ amount: { lte: 899 } }, false],
    [{ amount: { lt: "z" } }, false],
    [{ name: { in: ["Desk", "Lamp"] } }, true],
    [{ note: { is_null: true } }, true],
    [{ missing: { is_null: true } }, true],
    [{ tag: { contains: "off" } }, true],
    [{ name: "Desk", amount: { gte: 1000 } }, false],
  ])("%j -> %s", (where, expected) => {
    expect(matchesWhere(row, where)).toBe(expected);
  });
});

describe("parseMockFixtures", () => {
  it("accepts a JSON fixture file", () => {
    const fixtures = parseMockFixtures(
      JSON.parse(
        JSON.stringify({
          user: { display_name: "A", locale: "de" },
          app: { slug: "s", name: "n", version: "1", status: "draft" },
          data: { "c/t": { result: [1] } },
          views: { v: { cases: [{ match: { a: 1 }, result: 1 }] } },
          llm: { result: { message: { role: "assistant", content: "x" }, model: "m", finish_reason: "stop", usage: null } },
          store: { r: [{ a: 1 }] },
          scopes: ["view:v"],
          latencyMs: 5,
        }),
      ),
    );
    expect(fixtures.scopes).toEqual(["view:v"]);
  });

  it.each([
    [[], "$"],
    [{ data: { "c/t": 5 } }, '$.data["c/t"]'],
    [{ data: { "c/t": {} } }, '$.data["c/t"]'],
    [{ views: { v: { error: { code: 1 } } } }, '$.views["v"].error'],
    [{ views: { v: { cases: [{ match: 3 }] } } }, '$.views["v"].cases[0]'],
    [{ store: { r: [1] } }, '$.store["r"]'],
    [{ scopes: [1] }, "$.scopes"],
    [{ latencyMs: -1 }, "$.latencyMs"],
    [{ user: { display_name: "x" } }, "$.user"],
    [{ app: { slug: "s", name: "n", version: "1", status: "live" } }, "$.app"],
  ])("rejects %j at %s", (json, path) => {
    expect(() => parseMockFixtures(json)).toThrow(path);
  });
});
