/**
 * Writes into connections wait for the shell's confirmation (S-04 no. 3,
 * STU-03-A3, PLT-72). The app asks once; the bridge shows the shell's dialog
 * and repeats the call with the gateway's token only after a confirmation.
 */
import { afterEach, describe, expect, it, vi } from "vitest";

import { buildRpcBody, createFetchTransport, type BridgeTransport, type GatewayCall, type TransportResponse, type WriteConfirmRequest, type WriteDone } from "../src/bridge/index.js";
import { parseConfirmation } from "../src/bridge/write.js";
import type { BridgeError } from "../src/index.js";
import { flush, harness, type Harness } from "./helpers.js";

let h: Harness | undefined;

afterEach(() => {
  h?.close();
  h = undefined;
});

const TOKEN = "t".repeat(60);
const UNDO_TOKEN = "u".repeat(60);
const DIALOG = { connection: "paperless", function: "Kennzeichen setzen", object: "D7", writeClass: "reversible", affects: [] } as const;

/** Gateway double: a write needs the token it handed out, once. */
function gateway(options: { denied?: boolean } = {}): BridgeTransport & { calls: GatewayCall[] } {
  const calls: GatewayCall[] = [];
  return {
    calls,
    call(call: GatewayCall): Promise<TransportResponse> {
      calls.push(call);
      if (call.confirm === undefined) {
        return Promise.resolve({
          ok: false,
          error: { code: "confirmation_required", message_key: "gateway.confirmation_required" },
          confirmation: { ...DIALOG, token: TOKEN, expiresIn: 60 },
        });
      }
      if (options.denied === true) {
        return Promise.resolve({ ok: false, error: { code: "downstream_denied", message_key: "gateway.write_no_right" } });
      }
      return Promise.resolve({
        ok: true,
        result: { document_id: "D7" },
        receipt: { executedAt: "2026-11-23T10:05:00+00:00", id: "dec-1", undo: { tool: "remove_tag", token: UNDO_TOKEN, expiresIn: 15 } },
      });
    },
  };
}

function writeHost(answer: boolean) {
  const asked: WriteConfirmRequest[] = [];
  const done: WriteDone[] = [];
  const refused: WriteConfirmRequest[] = [];
  return {
    asked,
    done,
    refused,
    confirmWrite: vi.fn((request: WriteConfirmRequest) => {
      asked.push(request);
      return Promise.resolve(answer);
    }),
    onWriteDone: (d: WriteDone) => done.push(d),
    onWriteRefused: (r: WriteConfirmRequest) => refused.push(r),
  };
}

describe("writes into connections", () => {
  it("sends the write only after the shell's confirmation, with the token in the envelope", async () => {
    const transport = gateway();
    const host = writeHost(true);
    h = harness({ host, bridge: { transport } });
    await expect(h.client.data.call("paperless", "set_tag", { document_id: "D7", tag: "ok" })).resolves.toEqual({ document_id: "D7" });
    expect(host.asked).toEqual([DIALOG]);
    expect(transport.calls.map((c) => c.confirm)).toEqual([undefined, TOKEN]);
    expect(transport.calls[1]?.params).toEqual(transport.calls[0]?.params);
    expect(host.done).toHaveLength(1);
    expect(host.done[0]).toMatchObject({ ...DIALOG, id: "dec-1", executedAt: "2026-11-23T10:05:00+00:00", undoSeconds: 15 });
  });

  it("sends nothing when the person cancels, and the app learns only that", async () => {
    const transport = gateway();
    const host = writeHost(false);
    h = harness({ host, bridge: { transport } });
    const error = await h.client.data.call("paperless", "set_tag", { document_id: "D7" }).catch((e: unknown) => e);
    expect((error as BridgeError).code).toBe("confirmation_required");
    expect(transport.calls).toHaveLength(1);
    expect(transport.calls[0]?.confirm).toBeUndefined();
    expect(host.done).toEqual([]);
  });

  it("refuses writes when the shell has no dialog", async () => {
    const transport = gateway();
    h = harness({ bridge: { transport } });
    const error = await h.client.data.call("paperless", "set_tag", {}).catch((e: unknown) => e);
    expect((error as BridgeError).code).toBe("confirmation_required");
    expect(transport.calls).toHaveLength(1);
  });

  it("never hands the token, the receipt or the undo token to the app", async () => {
    const transport = gateway();
    h = harness({ host: writeHost(true), bridge: { transport } });
    const posted: unknown[] = [];
    // Everything the bridge posts on the app's port.
    const deliver = h.shell.deliver.bind(h.shell);
    h.shell.deliver = (init) => {
      for (const port of init.ports ?? []) {
        const send = port.postMessage.bind(port);
        port.postMessage = (message: unknown) => {
          posted.push(message);
          send(message);
        };
      }
      return deliver(init);
    };
    await h.client.data.call("paperless", "set_tag", { document_id: "D7" });
    const shellToApp = posted.filter((m) => typeof m === "object" && m !== null && (m as { type?: string }).type === "response");
    expect(shellToApp).toHaveLength(1);
    const text = JSON.stringify(posted);
    expect(text).not.toContain(TOKEN);
    expect(text).not.toContain(UNDO_TOKEN);
    expect(text).not.toContain("dec-1");
    expect(shellToApp[0]).toEqual({ ns: expect.any(String) as string, type: "response", id: expect.any(String) as string, ok: true, result: { document_id: "D7" } });
  });

  it("undo calls the reversing function once with the same arguments and the undo token", async () => {
    const transport = gateway();
    const host = writeHost(true);
    h = harness({ host, bridge: { transport } });
    await h.client.data.call("paperless", "set_tag", { document_id: "D7", tag: "ok" });
    const undo = host.done[0]?.undo;
    expect(undo).toBeDefined();
    await expect(undo?.()).resolves.toBe(true);
    await expect(undo?.()).resolves.toBe(false);
    const last = transport.calls.at(-1);
    expect(last?.confirm).toBe(UNDO_TOKEN);
    expect(last?.params).toEqual({ connector: "paperless", tool: "remove_tag", args: { document_id: "D7", tag: "ok" } });
    expect(transport.calls).toHaveLength(3);
  });

  it("tells the shell when the connection refused the person", async () => {
    const transport = gateway({ denied: true });
    const host = writeHost(true);
    h = harness({ host, bridge: { transport } });
    const error = await h.client.data.call("paperless", "set_tag", {}).catch((e: unknown) => e);
    expect((error as BridgeError).code).toBe("downstream_denied");
    await flush();
    expect(host.refused).toEqual([DIALOG]);
  });
});

describe("fetch transport and the write parts", () => {
  const call: GatewayCall = { id: "r1", method: "data.call", params: {}, app: { appId: "a", appSlug: "s", version: "v" } };

  it("puts the confirmation beside the params, never inside", () => {
    const body = JSON.parse(buildRpcBody({ ...call, confirm: TOKEN })) as Record<string, unknown>;
    expect(body["confirm"]).toBe(TOKEN);
    expect(body["params"]).toEqual({});
    expect(JSON.parse(buildRpcBody(call))).not.toHaveProperty("confirm");
  });

  it("reads the dialog content and the receipt, and drops malformed ones", async () => {
    const answers: unknown[] = [
      { ok: false, error: { code: "confirmation_required", message_key: "k", confirmation: { connection: "paperless", function: "Kennzeichen setzen", object: "D7", class: "reversible", affects: [], token: TOKEN, expires_in: 60 } } },
      { ok: true, result: 1, receipt: { executed_at: "2026-11-23T10:05:00+00:00", id: "dec-1" } },
      { ok: false, error: { code: "confirmation_required", message_key: "k", confirmation: { connection: "p", token: "short" } } },
    ];
    const fetchStub = vi.fn(() => Promise.resolve(new Response(JSON.stringify(answers.shift()), { headers: { "Content-Type": "application/json" } })));
    const transport = createFetchTransport({ csrfToken: "c", fetch: fetchStub });
    const signal = new AbortController().signal;
    const asked = await transport.call(call, signal);
    expect(asked.ok ? undefined : asked.confirmation).toEqual({ ...DIALOG, token: TOKEN, expiresIn: 60 });
    const done = await transport.call(call, signal);
    expect(done.ok ? done.receipt : undefined).toEqual({ executedAt: "2026-11-23T10:05:00+00:00", id: "dec-1" });
    const malformed = await transport.call(call, signal);
    expect(malformed.ok ? "ok" : malformed.confirmation).toBeUndefined();
  });

  const RAW = { connection: "erp", function: "Book", object: null, class: "affects_others", affects: [], token: TOKEN, expires_in: 60 };

  it("passes on what is sent to a connection and what the list leaves out", () => {
    const details = [{ name: "amount", value: "12" }, { name: "note", value: `${"y".repeat(299)}…`, more: 101 }];
    expect(parseConfirmation({ ...RAW, details, details_more: 2 })).toMatchObject({ details, detailsMore: 2 });
    expect(parseConfirmation({ ...RAW, details, details_more: 2 })).not.toHaveProperty("operation");
    // Half an answer must not look like a whole one.
    expect(parseConfirmation({ ...RAW, details })).toBeUndefined();
    expect(parseConfirmation({ ...RAW, details: [{ name: "a", value: "b", more: 0 }], details_more: 0 })).toBeUndefined();
    expect(parseConfirmation({ ...RAW, details: [{ name: "a", value: "b", more: "1" }], details_more: 0 })).toBeUndefined();
  });

  it("measures texts in characters, as the gateway does", () => {
    const emoji = (count: number): string => "😀".repeat(count);
    const effect = { ...RAW, operation: "store.update/orders", details_more: 0 };
    const full = { ...effect, object: emoji(200), object_title: emoji(120), details: [{ name: "note", value: emoji(300), label: emoji(120) }] };
    expect(parseConfirmation(full)?.details?.[0]?.value).toBe(emoji(300));
    expect(parseConfirmation({ ...full, details: [{ name: "note", value: emoji(301) }] })).toBeUndefined();
    expect(parseConfirmation({ ...full, object: emoji(201) })).toBeUndefined();
    expect(parseConfirmation({ ...full, object_title: emoji(121) })).toBeUndefined();
  });

  it("says why it asks when the entry is not what the person typed", () => {
    const effect = { ...RAW, operation: "flow.submit", details: [], details_more: 0 };
    expect(parseConfirmation({ ...effect, reason: "changed" })).toMatchObject({ reason: "changed" });
    // A reason of a newer gateway: the dialog still shows target and content.
    expect(parseConfirmation({ ...effect, reason: "other" })).not.toHaveProperty("reason");
  });
});
