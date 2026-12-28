/** The shell offers Flow's page for the delegation, also when an entry was saved and only its hand-over waits (ADR-0104). */
import type { BridgeTransport, GatewayCall, TransportResponse } from "@papaia-studio/sdk/bridge";
import { describe, expect, it, vi } from "vitest";

import { type DelegationNeed, withDelegationWatch } from "../../src/features/runner/RunnerPage";

const MISSING = "gateway.flow_delegation_required";

async function told(method: string, response: unknown): Promise<string[]> {
  const onChange = vi.fn<(change: DelegationNeed) => void>();
  const inner: BridgeTransport = { call: () => Promise.resolve(response as TransportResponse) };
  await withDelegationWatch(inner, onChange).call({ method, params: {} } as unknown as GatewayCall, new AbortController().signal);
  return onChange.mock.calls.map(([change]) => change);
}

describe("withDelegationWatch", () => {
  it.each([
    ["a refused start", "egress.send", { ok: false, error: { code: "downstream_denied", message_key: MISSING } }, ["send"]],
    ["an entry saved while its hand-over waits", "store.insert", { ok: true, result: { ids: ["r-1"], process: { status: "open", code: "downstream_denied", message_key: MISSING } } }, ["saved"]],
    ["a refused later hand-over", "flow.submit", { ok: false, error: { code: "downstream_denied", message_key: MISSING } }, ["saved"]],
    ["a start that went through", "egress.send", { ok: true, result: { delivered: true } }, ["none"]],
    ["an entry handed over", "store.insert", { ok: true, result: { ids: ["r-1"], process: { status: "started", run_id: "1" } } }, ["none"]],
    ["a later hand-over that went through", "flow.submit", { ok: true, result: { status: "started", run_id: "1" } }, ["none"]],
    ["an entry that waits for another reason", "store.insert", { ok: true, result: { ids: ["r-1"], process: { status: "open", code: "unavailable", message_key: "gateway.flow_not_connected" } } }, []],
    ["an entry without a process", "store.insert", { ok: true, result: { ids: ["r-1"] } }, []],
    ["rows that carry the same words", "store.query", { ok: true, result: { rows: [], status: "started" } }, []],
  ])("%s", async (_what, method, response, expected) => {
    expect(await told(method, response)).toEqual(expected);
  });
});
