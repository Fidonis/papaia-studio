/**
 * Offline queue (C2): encryption bound to its metadata, per-person
 * separation, expiry, class ceiling, and the transport wrapper that decides
 * what may be queued at all.
 */
import type { BridgeTransport, GatewayCall, GatewayMethod, RpcResponse } from "@papaia-studio/sdk/bridge";
import { describe, expect, it, vi } from "vitest";

import { withOfflineQueue } from "../../src/features/offline/transport";
import { MAX_AGE_MS, MAX_ENTRIES, MemoryQueueStore, OfflineQueue } from "../../src/features/offline/queue";

const ROW = { title: "Leak in hall 2", note: "secret-marker-42" };
const BASE = { appId: "app-1", appSlug: "checks", releaseId: "rel-1", table: "checks", rows: [ROW], label: "internal" as const };

function queueAt(now: { t: number }, store = new MemoryQueueStore()) {
  return { store, queue: new OfflineQueue(store, () => now.t) };
}

describe("offline queue", () => {
  it("stores rows encrypted and decrypts them for the same entry only", async () => {
    const now = { t: Date.parse("2026-11-16T08:00:00Z") };
    const { store, queue } = queueAt(now);
    const meta = await queue.enqueue({ ...BASE, person: "aa".repeat(16) });
    const [stored] = await store.all();
    if (stored === undefined) throw new Error("nothing stored");
    expect(stored.id).toBe(meta.id);
    expect(meta.queuedAt).toBe("2026-11-16T08:00:00.000Z");
    const bytes = new TextDecoder().decode(stored.ciphertext);
    expect(bytes).not.toContain("secret-marker-42");
    expect(await queue.rows(stored)).toEqual([ROW]);
    // Metadata is authenticated: moving the entry to another table breaks it.
    await expect(queue.rows({ ...stored, table: "other" })).rejects.toBeDefined();
    await expect(queue.rows({ ...stored, person: "bb".repeat(16) })).rejects.toBeDefined();
  });

  it("refuses data above internal and a full queue", async () => {
    const { queue } = queueAt({ t: 0 });
    await expect(queue.enqueue({ ...BASE, person: "aa".repeat(16), label: "personal" })).rejects.toThrow(RangeError);
    const store = new MemoryQueueStore();
    const full = new OfflineQueue(store);
    for (let i = 0; i < MAX_ENTRIES; i += 1) await store.put({ ...(await full.enqueue({ ...BASE, person: "cc".repeat(16) })), iv: new Uint8Array(12), ciphertext: new ArrayBuffer(0) });
    await expect(full.enqueue({ ...BASE, person: "cc".repeat(16) })).rejects.toThrow("full");
  });

  it("prunes entries of other people and entries older than 72 hours", async () => {
    const now = { t: Date.parse("2026-11-16T08:00:00Z") };
    const { store, queue } = queueAt(now);
    await queue.enqueue({ ...BASE, person: "aa".repeat(16) });
    await queue.enqueue({ ...BASE, person: "bb".repeat(16) });
    now.t += MAX_AGE_MS + 1;
    await queue.enqueue({ ...BASE, person: "aa".repeat(16) });
    expect(await queue.prune("aa".repeat(16))).toEqual({ person: 1, expired: 1 });
    expect((await store.all()).map((e) => e.person)).toEqual(["aa".repeat(16)]);
  });

  it("keeps the id the shell sent online, and refuses malformed or repeated ids", async () => {
    const { queue } = queueAt({ t: 0 });
    const id = "0b5c7a7e-1d2f-4c3b-9a8e-7f6d5c4b3a21";
    expect((await queue.enqueue({ ...BASE, id, person: "aa".repeat(16) })).id).toBe(id);
    await expect(queue.enqueue({ ...BASE, id, person: "aa".repeat(16) })).rejects.toThrow("already queued");
    await expect(queue.enqueue({ ...BASE, id: "not-a-uuid", person: "aa".repeat(16) })).rejects.toThrow(RangeError);
  });

  it("drops one app's entries on a kill switch and everything on sign-out", async () => {
    const { store, queue } = queueAt({ t: 0 });
    await queue.enqueue({ ...BASE, person: "aa".repeat(16) });
    await queue.enqueue({ ...BASE, appId: "app-2", person: "aa".repeat(16) });
    expect(await queue.removeApp("app-1")).toBe(1);
    expect(await queue.clear()).toBe(1);
    expect(await store.all()).toEqual([]);
  });
});

describe("offline transport", () => {
  const call = (method: GatewayMethod, params: Record<string, unknown>): GatewayCall => ({
    id: "r1",
    method,
    params,
    app: { appId: "app-1", appSlug: "checks", version: "rel-1" },
  });

  function setup(options: { online: boolean; bound?: "public" | "internal" | "personal"; inner?: RpcResponse; available?: boolean }) {
    const innerCall = vi.fn((): Promise<RpcResponse> => Promise.resolve(options.inner ?? { ok: true, result: { ids: ["x"] } }));
    const inner: BridgeTransport = { call: innerCall };
    const enqueue = vi.fn(() => Promise.resolve({} as never));
    const transport = withOfflineQueue(inner, {
      tables: ["checks"],
      offline: { available: options.available ?? true, enqueue },
      app: { appId: "app-1", appSlug: "checks", releaseId: "rel-1" },
      bound: () => options.bound ?? "internal",
      isOnline: () => options.online,
      newId: () => ENTRY,
    });
    return { transport, innerCall, enqueue };
  }

  const signal = new AbortController().signal;
  const ENTRY = "6f0e2d1c-3b4a-4596-8778-695a4b3c2d1e";

  it("queues an insert into an offline table while offline", async () => {
    const { transport, innerCall, enqueue } = setup({ online: false });
    const answer = await transport.call(call("store.insert", { table: "checks", rows: [ROW] }), signal);
    expect(answer).toEqual({ ok: true, result: { ids: [], queued: true } });
    expect(innerCall).not.toHaveBeenCalled();
    expect(enqueue).toHaveBeenCalledWith(expect.objectContaining({ table: "checks", rows: [ROW], label: "internal", appId: "app-1" }));
  });

  it("queues when the connection drops during the call, under the id the online attempt carried", async () => {
    const { transport, innerCall, enqueue } = setup({ online: true, inner: { ok: false, error: { code: "transport_error", message_key: "x" } } });
    expect(await transport.call(call("store.insert", { table: "checks", rows: [ROW] }), signal)).toMatchObject({ ok: true, result: { queued: true } });
    expect(enqueue).toHaveBeenCalledTimes(1);
    // The gateway may have stored the rows before the answer was lost: the
    // replay must carry the same key so it is not inserted twice (C2).
    const sent = (innerCall.mock.calls[0] as unknown as [GatewayCall])[0];
    expect(sent.params).toEqual({ table: "checks", rows: [ROW], idempotency_key: ENTRY });
    expect(enqueue).toHaveBeenCalledWith(expect.objectContaining({ id: ENTRY, rows: [ROW] }));
    // The queued rows are the app's rows, without the shell's key.
    expect(enqueue).toHaveBeenCalledWith(expect.not.objectContaining({ rows: [expect.objectContaining({ idempotency_key: ENTRY })] }));
  });

  it("sends inserts into other tables without a key", async () => {
    const { transport, innerCall } = setup({ online: true });
    await transport.call(call("store.insert", { table: "other", rows: [ROW] }), signal);
    expect((innerCall.mock.calls[0] as unknown as [GatewayCall])[0].params).toEqual({ table: "other", rows: [ROW] });
  });

  it("never queues other tables, other methods, a frame above internal or without a queue", async () => {
    for (const [options, method, table] of [
      [{ online: false }, "store.insert", "other"],
      [{ online: false }, "store.update", "checks"],
      [{ online: false }, "store.query", "checks"],
      [{ online: false, bound: "personal" }, "store.insert", "checks"],
      [{ online: false, available: false }, "store.insert", "checks"],
    ] as const) {
      const { transport, enqueue } = setup(options);
      const answer = await transport.call(call(method, { table, rows: [ROW] }), signal);
      expect(enqueue).not.toHaveBeenCalled();
      if (options.bound === "personal") expect(answer).toMatchObject({ ok: false, error: { code: "transport_error" } });
    }
  });

  it("passes refusals of the gateway through unchanged", async () => {
    const refusal: RpcResponse = { ok: false, error: { code: "data_class", message_key: "x" } };
    const { transport, enqueue } = setup({ online: true, inner: refusal });
    expect(await transport.call(call("store.insert", { table: "checks", rows: [ROW] }), signal)).toEqual(refusal);
    expect(enqueue).not.toHaveBeenCalled();
  });
});
