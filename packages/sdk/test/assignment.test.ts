/** Entries assigned to a person (ADR-0104). */
import { afterEach, describe, expect, it } from "vitest";

import { validateParams, type BridgeTransport, type GatewayCall } from "../src/bridge/index.js";
import { createMockTransport } from "../src/mock/index.js";
import { harness, type Harness } from "./helpers.js";

let h: Harness | undefined;

afterEach(() => {
  h?.close();
  h = undefined;
});

const ROW = "22222222-2222-4222-8222-222222222222";
const REF = "33333333-3333-4333-8333-333333333333";

function answering(result: unknown): BridgeTransport & { calls: GatewayCall[] } {
  const calls: GatewayCall[] = [];
  return { calls, call: (call) => (calls.push(call), Promise.resolve({ ok: true, result })) };
}

describe("assignments", () => {
  it("translates people and steps, and leaves out a step it does not know", async () => {
    const at = "2027-01-04T07:00:00+00:00";
    const transport = answering({
      items: [
        {
          id: ROW,
          assignee: { me: true },
          created_by: null,
          steps: [
            { kind: "assigned", at, by: { me: false, ref: REF, name: "Dora" }, to: { me: true } },
            { kind: "confirmed", at, by: { me: true }, columns: ["done_at"] },
            { kind: "archived", at, by: { me: false } },
          ],
        },
      ],
    });
    h = harness({ bridge: { transport } });
    await expect(h.client.store.assignments("orders", [ROW])).resolves.toEqual([
      {
        id: ROW,
        assignee: { me: true },
        steps: [
          { kind: "assigned", at, by: { me: false, ref: REF, name: "Dora" }, to: { me: true } },
          { kind: "confirmed", at, by: { me: true }, columns: ["done_at"] },
        ],
      },
    ]);
    await expect(h.client.store.assignments("orders", [])).resolves.toEqual([]);
    expect(transport.calls).toHaveLength(1);
  });

  it.each([
    ["store.assign", { table: "orders", id: ROW, assignee: REF }, true],
    ["store.assign", { table: "orders", id: ROW, assignee: null }, true],
    ["store.assign", { table: "orders", id: ROW, assignee: "Dora" }, false],
    ["store.assign", { table: "orders", id: ROW }, false],
    ["store.assign", { table: "orders", id: ROW, assignee: REF, by: REF }, false],
    ["store.assignees", { table: "orders" }, true],
    ["store.assignees", { table: "orders", search: "x".repeat(101) }, false],
    ["store.assignments", { table: "orders", ids: [] }, false],
    ["store.assignments", { table: "orders", ids: Array.from({ length: 51 }, () => ROW) }, false],
    ["store.query", { table: "orders", where: { _assigned: "me" } }, true],
  ] as const)("the bridge checks %s %j", (method, params, valid) => {
    expect(validateParams(method, params, 1000)).toBe(valid);
  });

  it("the mock assigns, filters and remembers", async () => {
    h = harness({ transport: createMockTransport({ store: { orders: [{ id: ROW, customer: "A", done_at: null }, { id: REF, customer: "B", done_at: null }] } }) });
    const { store } = h.client;
    const [me, other] = (await store.assignees("orders")).people;
    await expect(store.assignees("orders", "alex")).resolves.toEqual({ people: [other], more: false });
    await store.assign("orders", ROW, me?.ref ?? null);
    await store.assign("orders", REF, other?.ref ?? null);
    const names = async (whom: string): Promise<unknown[]> => (await store.query("orders", { where: { _assigned: whom } })).rows.map((r) => r["customer"]);
    await expect(names("me")).resolves.toEqual(["A"]);
    await expect(names("somebody")).resolves.toEqual(["A", "B"]);
    await store.assign("orders", REF, null);
    await expect(names("nobody")).resolves.toEqual(["B"]);
    await store.update("orders", { id: ROW, _assigned: "me" }, { done_at: "2027-01-04T07:00:00Z" });
    const [state] = await store.assignments("orders", [ROW]);
    expect(state?.steps.map((s) => s.kind)).toEqual(["assigned", "confirmed"]);
  });
});
