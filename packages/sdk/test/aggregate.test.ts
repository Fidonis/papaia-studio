import { readFileSync } from "node:fs";
import { join } from "node:path";

import { afterEach, describe, expect, it } from "vitest";

import type { BridgeTransport, GatewayCall, RpcResponse } from "../src/bridge/index.js";
import { validateParams } from "../src/bridge/validate.js";
import { BridgeError, ValidationError, type Row } from "../src/index.js";
import { createMockTransport, parseMockFixtures, type MockColumnType } from "../src/mock/index.js";
import { isWhere, matchesWhere } from "../src/where.js";
import { APP_CONTEXT, harness, type Harness } from "./helpers.js";

/** The list the gateway runs as well (services/gateway/tests/test_store_aggregate_postgres.py). */
interface SharedCases {
  readonly table: string;
  readonly columns: Readonly<Record<string, MockColumnType>>;
  readonly rows: readonly Row[];
  readonly cases: readonly { readonly name: string; readonly params: Record<string, unknown>; readonly results?: unknown; readonly error?: string }[];
}

const shared = JSON.parse(readFileSync(join(import.meta.dirname, "fixtures/store-aggregate.json"), "utf8")) as SharedCases;
const signal = new AbortController().signal;

function call(method: GatewayCall["method"], params: Record<string, unknown>): GatewayCall {
  return { id: "1", method, params, app: APP_CONTEXT };
}

let h: Harness | undefined;

afterEach(() => {
  h?.close();
  h = undefined;
});

describe("store.aggregate: cases shared with the gateway", () => {
  const transport = createMockTransport({ store: { [shared.table]: shared.rows }, columns: { [shared.table]: shared.columns } });

  it.each(shared.cases.map((c) => [c.name, c] as const))("%s", async (_name, c) => {
    // As in the shell: the bridge looks first, then the gateway answers.
    const answer: RpcResponse = validateParams("store.aggregate", c.params, 1000)
      ? await transport.call(call("store.aggregate", c.params), signal)
      : { ok: false, error: { code: "invalid_params", message_key: "" } };
    if (c.error === undefined) {
      expect(answer).toEqual({ ok: true, result: { results: c.results } });
    } else {
      expect(answer).toMatchObject({ ok: false, error: { code: c.error } });
    }
  });
});

describe("store.aggregate in the client", () => {
  it("translates names and maps the answer", async () => {
    h = harness({ fixtures: { store: { sales: [{ region: "North", sold: "2026-03-31T22:30:00Z", price: "1.10" }, { region: "North", sold: "2026-03-01T10:00:00Z", price: "2.20" }] } } });
    const [months, all] = await h.client.store.aggregate(
      "sales",
      [{ column: "price", groupBy: [{ column: "sold", period: "month" }], limit: 12 }, { where: { region: "North" } }],
      { timeZone: "Europe/Berlin" },
    );
    expect(h.transport.calls[0]?.params).toEqual({
      table: "sales",
      time_zone: "Europe/Berlin",
      queries: [{ column: "price", group_by: [{ column: "sold", period: "month" }], limit: 12 }, { where: { region: "North" } }],
    });
    expect(months).toEqual({
      groups: [
        { keys: ["2026-04-01"], rows: 1, n: 1, sum: "1.10", min: "1.10", max: "1.10" },
        { keys: ["2026-03-01"], rows: 1, n: 1, sum: "2.20", min: "2.20", max: "2.20" },
      ],
      truncated: false,
      total: { rows: 2, n: 2, sum: "3.30", min: "1.10", max: "2.20" },
    });
    expect(all?.total.rows).toBe(2);
  });

  it("refuses unknown keys before the gateway is asked", async () => {
    h = harness({ fixtures: { store: { sales: [] } } });
    const query = { having: 1 } as unknown as Record<string, never>;
    await expect(h.client.store.aggregate("sales", [query])).rejects.toBeInstanceOf(ValidationError);
    await expect(h.client.store.aggregate("sales", [])).rejects.toBeInstanceOf(ValidationError);
    expect(h.transport.calls).toHaveLength(0);
  });

  it.each([
    [{ results: [] }],
    [{ results: [{ groups: [], truncated: false, total: { rows: "1", n: 0, sum: null, min: null, max: null } }] }],
    [{ results: [{ groups: [], truncated: false, total: { rows: 1, n: 0, sum: true, min: null, max: null } }] }],
    [{ results: [{ groups: [{ keys: [{}], rows: 1, n: 0, sum: null, min: null, max: null }], truncated: false, total: {} }] }],
    [{ results: [{ groups: [], total: {} }] }],
  ])("does not pass on a malformed answer: %j", async (result) => {
    const mock = createMockTransport();
    const broken: BridgeTransport = { call: () => Promise.resolve({ ok: true, result }), stream: () => Promise.resolve({ ok: true, result }) };
    h = harness({ transport: { ...mock, ...broken } });
    const error = await h.client.store.aggregate("t", [{}]).catch((e: unknown) => e);
    expect(error).toBeInstanceOf(BridgeError);
    expect((error as BridgeError).code).toBe("protocol_error");
  });
});

describe("mock without column types", () => {
  const rows = [{ name: "x", n: 1.5, on: "2026-01-05", box: { a: 1 } }, { name: "y", n: 2, on: "2026-02-05", box: null }];
  const ask = (query: Record<string, unknown>, store: readonly Row[] = rows): Promise<RpcResponse> =>
    createMockTransport({ store: { t: store } }).call(call("store.aggregate", { table: "t", queries: [query] }), signal);

  it("judges by the values", async () => {
    await expect(ask({ column: "n", group_by: [{ column: "on", period: "month" }] })).resolves.toMatchObject({ result: { results: [{ total: { sum: "3.5" } }] } });
    for (const query of [{ column: "name" }, { column: "nope" }, { group_by: [{ column: "box" }] }, { group_by: [{ column: "name", period: "day" }] }]) {
      await expect(ask(query)).resolves.toMatchObject({ error: { code: "invalid_params" } });
    }
    await expect(ask({ column: "n" }, [])).resolves.toMatchObject({ result: { results: [{ total: { rows: 0, sum: null } }] } });
  });

  it("needs a known table and the table's scope", async () => {
    const t = createMockTransport({ store: { t: [], other: [] }, scopes: ["store:t"] });
    await expect(t.call(call("store.aggregate", { table: "other", queries: [{}] }), signal)).resolves.toMatchObject({ error: { code: "undeclared" } });
    await expect(createMockTransport().call(call("store.aggregate", { table: "t", queries: [{}] }), signal)).resolves.toMatchObject({ error: { code: "not_found" } });
  });

  it("checks column types in a fixture file", () => {
    expect(parseMockFixtures({ columns: { t: { a: "date" } } }).columns).toEqual({ t: { a: "date" } });
    expect(() => parseMockFixtures({ columns: { t: { a: "money" } } })).toThrow('$.columns["t"]');
    expect(() => parseMockFixtures({ columns: [] })).toThrow("$.columns");
  });
});

describe("store.query newest first", () => {
  const names = (rows: readonly Row[]): unknown[] => rows.map((r) => r["name"]);

  it("starts with the entry added last and pages past new and deleted entries", async () => {
    h = harness({ fixtures: { store: { t: [] } } });
    const { store } = h.client;
    await store.insert("t", ["a", "b", "c", "d", "e"].map((name) => ({ name })));
    const first = await store.query("t", { newestFirst: true, limit: 2 });
    expect(names(first.rows)).toEqual(["e", "d"]);
    expect(h.transport.calls.at(-1)?.params).toEqual({ table: "t", newest_first: true, limit: 2 });

    await store.insert("t", { name: "f" });
    const pageToken = first.nextPageToken ?? "";
    expect(names((await store.query("t", { newestFirst: true, limit: 2, pageToken })).rows)).toEqual(["c", "b"]);

    await store.delete("t", { name: { in: ["d", "f"] } });
    expect(names((await store.query("t", { newestFirst: true, pageToken })).rows)).toEqual(["c", "b", "a"]);
  });

  it("leaves nothing out when several entries of the page were deleted", async () => {
    const all = Array.from({ length: 20 }, (_, i) => `r${String(i + 1)}`);
    const later = async (limit: number, gone: (page: readonly string[]) => readonly string[]): Promise<unknown[]> => {
      h = harness({ fixtures: { store: { t: [] } } });
      const { store } = h.client;
      await store.insert("t", all.map((name) => ({ name })));
      const first = await store.query("t", { newestFirst: true, limit });
      await store.delete("t", { name: { in: gone(names(first.rows) as string[]) } });
      return names((await store.query("t", { newestFirst: true, limit, pageToken: first.nextPageToken ?? "" })).rows);
    };
    const next = ["r15", "r14", "r13", "r12", "r11"];
    expect(await later(5, () => ["r16", "r17", "r18"])).toEqual(next);
    expect(await later(5, (page) => page)).toEqual(next);
    // More than a token names: the page starts again at the newest entry, r20 comes twice.
    expect(await later(10, (page) => page.slice(1))).toEqual(["r20", ...all.slice(1, 10).reverse()]);
  });

  it("is not combined with an order of its own", async () => {
    h = harness({ fixtures: { store: { t: [] } } });
    await expect(h.client.store.query("t", { newestFirst: true, orderBy: [{ column: "a" }] })).rejects.toBeInstanceOf(ValidationError);
    await expect(h.client.store.query("t", { newestFirst: false, orderBy: [{ column: "a" }] })).resolves.toMatchObject({ rows: [] });
    expect(validateParams("store.query", { table: "t", newest_first: false }, 10)).toBe(false);
  });
});

describe("ranges in a filter", () => {
  it.each([
    [{ gte: 1, lt: 5 }, true],
    [{ lte: 5, gt: 1 }, true],
    [{ gt: 1, gte: 1 }, false],
    [{ lt: 1, lte: 1 }, false],
    [{ gte: 1, eq: 1 }, false],
    [{ gte: 1, lt: null }, false],
    [{ gte: 1, lt: 5, lte: 6 }, false],
    [{}, false],
  ])("%j is valid: %s", (condition, valid) => {
    expect(isWhere({ a: condition })).toBe(valid);
  });

  it("matches between the bounds", () => {
    const hits = [1, 2, 3, 4].filter((a) => matchesWhere({ a }, { a: { gt: 1, lte: 3 } }));
    expect(hits).toEqual([2, 3]);
  });
});
