/**
 * Entries handed over to a process, and the shell's dialog for every effect
 * after a model answer (ADR-0104).
 */
import { afterEach, describe, expect, it, vi } from "vitest";

import { parseConfirmation, validateParams, type BridgeTransport, type GatewayCall, type TransportResponse, type WriteConfirmRequest } from "../src/bridge/index.js";
import type { BridgeError } from "../src/index.js";
import { createMockTransport } from "../src/mock/index.js";
import { harness, type Harness } from "./helpers.js";

let h: Harness | undefined;

afterEach(() => {
  h?.close();
  h = undefined;
  vi.restoreAllMocks();
});

const KEY = "11111111-1111-4111-8111-111111111111";
const ROW = "22222222-2222-4222-8222-222222222222";
const PROCESS = { target: "driver-orders", fields: { customer: "customer" }, link: { field: "order", screen: "orders" } };

function answering(result: unknown): BridgeTransport & { calls: GatewayCall[] } {
  const calls: GatewayCall[] = [];
  return {
    calls,
    call: (call) => {
      calls.push(call);
      return Promise.resolve({ ok: true, result });
    },
  };
}

describe("store.insert with a process", () => {
  it.each([
    [{ status: "started", run_id: "7" }, { status: "started", runId: "7" }],
    [
      { status: "open", code: "invalid_params", message_key: "gateway.flow_input_invalid", fields: [{ field: "customer", rule: "required" }] },
      { status: "open", code: "invalid_params", messageKey: "gateway.flow_input_invalid", fields: [{ field: "customer", rule: "required" }] },
    ],
    [{ status: "unclear", repeatable: true }, { status: "unclear", repeatable: true }],
    // What this version does not know may have started something: never "open".
    [{ status: "postponed" }, { status: "unclear", repeatable: false }],
    [{ status: "started" }, { status: "unclear", repeatable: false }],
  ])("says what became of the start: %j", async (wire, process) => {
    const transport = answering({ ids: [ROW], process: wire });
    h = harness({ bridge: { transport } });
    await expect(h.client.store.insert("orders", { customer: "A" }, { process: { ...PROCESS, key: KEY } })).resolves.toEqual({ ids: [ROW], process });
    expect(transport.calls[0]?.params).toEqual({ table: "orders", rows: [{ customer: "A" }], process: { ...PROCESS, key: KEY } });
  });

  it("starts one run per entry in the mock, like the platform", async () => {
    h = harness({ transport: createMockTransport({ store: { orders: [] } }) });
    const options = { process: { ...PROCESS, key: KEY } };
    const first = await h.client.store.insert("orders", { customer: "A" }, options);
    await expect(h.client.store.insert("orders", { customer: "A" }, options)).resolves.toEqual(first);
    const [id = ""] = first.ids;
    await expect(h.client.flow.submit("orders", id, PROCESS)).resolves.toEqual(first.process);
    await expect(h.client.flow.entries("orders", [id, ROW], "driver-orders")).resolves.toMatchObject([{ id, own: true, status: "waiting", runId: "1" }]);
    await expect(h.client.flow.runs("driver-orders")).resolves.toHaveLength(1);
  });

  it("takes one row, names and columns, and nothing of the shell", () => {
    const insert = (process: unknown, rows: unknown[] = [{ a: 1 }]) => validateParams("store.insert", { table: "orders", rows, process }, 4096);
    expect(insert({ ...PROCESS, key: KEY })).toBe(true);
    expect(insert({ ...PROCESS, key: KEY }, [{ a: 1 }, { a: 2 }])).toBe(false);
    expect(insert(PROCESS)).toBe(false);
    expect(insert({ ...PROCESS, key: "1" })).toBe(false);
    expect(insert({ ...PROCESS, key: KEY, target: "https://flow.example" })).toBe(false);
    expect(insert({ ...PROCESS, key: KEY, input: { customer: "B" } })).toBe(false);
    expect(insert({ ...PROCESS, key: KEY, fields: { customer: 3 } })).toBe(false);
    expect(insert({ ...PROCESS, key: KEY, link: { field: "order", screen: "../admin" } })).toBe(false);
    expect(insert({ ...PROCESS, key: KEY, link: { field: "order", screen: "orders", url: "https://evil.example" } })).toBe(false);
    expect(validateParams("store.insert", { table: "orders", rows: [{ a: 1 }], idempotency_key: KEY }, 4096)).toBe(false);
    expect(validateParams("flow.submit", { table: "orders", id: ROW, ...PROCESS }, 4096)).toBe(true);
    expect(validateParams("flow.submit", { table: "orders", id: ROW, ...PROCESS, key: KEY }, 4096)).toBe(false);
    expect(validateParams("flow.entries", { table: "orders", target: "a", ids: [ROW] }, 4096)).toBe(true);
    expect(validateParams("flow.entries", { table: "orders", target: "a", ids: [] }, 4096)).toBe(false);
    expect(validateParams("flow.entries", { table: "orders", target: "a", ids: Array.from({ length: 51 }, () => ROW) }, 4096)).toBe(false);
  });
});

const TOKEN = "t".repeat(60);
const SHOWN: WriteConfirmRequest = {
  connection: "papaia Flow",
  function: "egress.flow",
  object: "driver-orders",
  writeClass: "affects_others",
  affects: [],
  operation: "egress.flow",
  details: [{ name: "customer", value: "A" }],
  detailsMore: 0,
  objectMore: 2,
  connectionMore: 1,
  objectTitle: "Order 1",
};

/** Asks once for every call without a token, like the gateway after a model answer. */
function asking(shown: (n: number) => WriteConfirmRequest = () => SHOWN): BridgeTransport & { calls: GatewayCall[] } {
  const calls: GatewayCall[] = [];
  let asked = 0;
  return {
    calls,
    call(call): Promise<TransportResponse> {
      calls.push(call);
      if (call.confirm !== undefined) return Promise.resolve({ ok: true, result: { count: 1, delivered: true, completed: true, task_id: "1", ids: [ROW], status: "started", run_id: "1" } });
      asked += 1;
      return Promise.resolve({ ok: false, error: { code: "confirmation_required", message_key: "k" }, confirmation: { ...shown(asked), token: `${TOKEN}${String(asked)}`, expiresIn: 60 } });
    },
  };
}

describe("effects after a model answer", () => {
  const effects: [string, (x: Harness) => Promise<unknown>][] = [
    ["store.update", (x) => x.client.store.update("orders", { id: ROW }, { customer: "B" })],
    ["store.delete", (x) => x.client.store.delete("orders", { id: ROW })],
    ["store.assign", (x) => x.client.store.assign("orders", ROW, null)],
    ["store.insert", (x) => x.client.store.insert("orders", { customer: "A" }, { process: { ...PROCESS, key: KEY } })],
    ["egress.send", (x) => x.client.flow.start("driver-orders", { customer: "A" })],
    ["flow.submit", (x) => x.client.flow.submit("orders", ROW, PROCESS)],
    ["task.complete", (x) => x.client.task.complete({ decision: "approve" })],
  ];

  it.each(effects)("%s runs with the shell's token after the person agreed, and not otherwise", async (method, run) => {
    for (const agreed of [true, false]) {
      const transport = asking();
      const confirmWrite = vi.fn(() => Promise.resolve(agreed));
      h = harness({ host: { confirmWrite }, bridge: { transport } });
      const outcome = await run(h).then(
        () => "done",
        (e: unknown) => (e as BridgeError).code,
      );
      expect(outcome).toBe(agreed ? "done" : "confirmation_required");
      expect(confirmWrite).toHaveBeenCalledWith(SHOWN, expect.anything());
      expect(transport.calls.map((c) => [c.method, c.confirm])).toEqual(agreed ? [[method, undefined], [method, `${TOKEN}1`]] : [[method, undefined]]);
      h.close();
    }
  });

  it("renews the token when the person read for long, but only for the same content", async () => {
    let clock = 1_000_000;
    vi.spyOn(Date, "now").mockImplementation(() => clock);
    const host = {
      confirmWrite: () => {
        clock += 70_000;
        return Promise.resolve(true);
      },
    };
    const same = asking();
    h = harness({ host, bridge: { transport: same } });
    await h.client.store.update("orders", { id: ROW }, { customer: "B" });
    expect(same.calls.map((c) => c.confirm)).toEqual([undefined, undefined, `${TOKEN}2`]);
    h.close();
    const other = asking((n) => ({ ...SHOWN, object: `target-${String(n)}` }));
    h = harness({ host, bridge: { transport: other } });
    await expect(h.client.store.update("orders", { id: ROW }, { customer: "B" })).rejects.toMatchObject({ code: "confirmation_required" });
    expect(other.calls.every((c) => c.confirm === undefined)).toBe(true);
  });

  it("reads the gateway's request strictly", () => {
    const wire = { connection: "papaia Flow", function: "egress.flow", object: "x", class: "affects_others", affects: [], token: TOKEN, expires_in: 60, kind: "send", target: "x" };
    expect(parseConfirmation(wire)).toMatchObject({ connection: "papaia Flow" });
    const effect = { ...wire, operation: "store.update/orders", details: [{ name: "a", value: "b", label: "A", text: "B", kind: "photo" }], details_more: 2, object_more: 3, connection_more: 1, object_title: "Title" };
    expect(parseConfirmation(effect)).toMatchObject({ operation: "store.update/orders", details: [{ name: "a", value: "b", label: "A", text: "B", kind: "photo" }], objectTitle: "Title", detailsMore: 2, objectMore: 3, connectionMore: 1 });
    for (const broken of [{ operation: "<b>" }, { details: undefined }, { details: [{ name: "a" }] }, { details_more: -1 }, { object_title: "" }, { object_title: "x".repeat(121) }, { details: [{ name: "a", value: "b", label: 1 }] }, { object_more: -1 }, { connection_more: "1" }, { details: [{ name: "a", value: "x".repeat(301) }] }]) {
      expect(parseConfirmation({ ...effect, ...broken })).toBeUndefined();
    }
  });
});

describe("confirmations handed over to a process (ADR-0113)", () => {
  it("says what became of each start of an update", async () => {
    const transport = answering({ count: 1, handovers: [{ id: ROW, step: "done_at", status: "started", run_id: "4" }, { id: ROW, step: "x", status: "later" }] });
    h = harness({ bridge: { transport } });
    await expect(h.client.store.update("orders", { id: ROW }, { done_at: "2027-01-04T10:00:00Z" })).resolves.toEqual({
      count: 1,
      handovers: [
        { id: ROW, step: "done_at", status: "started", runId: "4" },
        { id: ROW, step: "x", status: "unclear", repeatable: false },
      ],
    });
  });

  it("hands a confirmation over again by its step, never with a target of the app", async () => {
    const transport = answering({ status: "started", run_id: "4" });
    h = harness({ bridge: { transport } });
    await expect(h.client.flow.submitStep("orders", ROW, "done_at")).resolves.toEqual({ status: "started", runId: "4" });
    expect(transport.calls[0]?.params).toEqual({ table: "orders", id: ROW, step: "done_at" });
    expect(validateParams("flow.submit", { table: "orders", id: ROW, step: "done_at" }, 4096)).toBe(true);
    expect(validateParams("flow.submit", { table: "orders", id: ROW, step: "done_at", target: "other" }, 4096)).toBe(false);
  });

  it("reads the hand-over states of the list", async () => {
    const transport = answering({ items: [{ id: ROW, assignee: null, created_by: null, steps: [], handovers: [{ step: "done_at", mine: true, status: "unclear", repeatable: true }, { step: "a", mine: false, status: "new" }] }] });
    h = harness({ bridge: { transport } });
    await expect(h.client.store.assignments("orders", [ROW])).resolves.toEqual([
      {
        id: ROW,
        steps: [],
        handovers: [
          { step: "done_at", mine: true, status: "unclear", repeatable: true },
          { step: "a", mine: false, status: "unclear", repeatable: false },
        ],
      },
    ]);
  });

  it("reads the state, decision and notes of the person's own run, and nobody else's", async () => {
    const run = { status: "approved", run_id: "4", decision: "approve", notes: { dispatch: "Invoice tomorrow.", "Bad Name": "x" } };
    const transport = answering({
      items: [
        {
          id: ROW,
          assignee: null,
          created_by: null,
          steps: [],
          handovers: [
            { step: "done_at", mine: true, ...run },
            { step: "accepted_at", mine: false, ...run },
            { step: "later", mine: true, status: "unknown", run_id: "5", decision: null },
          ],
        },
      ],
    });
    h = harness({ bridge: { transport } });
    const [state] = await h.client.store.assignments("orders", [ROW]);
    expect(state?.handovers).toEqual([
      { step: "done_at", mine: true, status: "approved", runId: "4", decision: "approve", notes: { dispatch: "Invoice tomorrow." } },
      { step: "accepted_at", mine: false, status: "approved" },
      { step: "later", mine: true, status: "unknown", runId: "5" },
    ]);
  });
});
