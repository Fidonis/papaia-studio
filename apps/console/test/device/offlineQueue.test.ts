/**
 * Offline queue (C2): encryption bound to its metadata, per-person
 * separation, expiry, class ceiling, and the transport wrapper that decides
 * what may be queued at all.
 */
import type { BridgeTransport, GatewayCall, GatewayMethod, RpcResponse } from "@papaia-studio/sdk/bridge";
import { act, waitFor } from "@testing-library/react";
import { createElement } from "react";
import { describe, expect, it, vi } from "vitest";

import type { Session } from "../../src/api/types";
import { OfflineProvider, type OfflineState, useOffline } from "../../src/features/offline/OfflineProvider";
import { type EntryMeta, MAX_AGE_MS, MAX_ENTRIES, MemoryQueueStore, OfflineQueue } from "../../src/features/offline/queue";
import { withOfflineQueue } from "../../src/features/offline/transport";
import { renderWithProviders, SESSION } from "../utils";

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

  const UPDATE: RpcResponse = { ok: false, error: { code: "unavailable", message_key: "gateway.platform_update", retry_after: 60 } };

  it("keeps an insert that a platform update refused, under the id of the attempt", async () => {
    const { transport, innerCall, enqueue } = setup({ online: true, inner: UPDATE });
    expect(await transport.call(call("store.insert", { table: "checks", rows: [ROW] }), signal)).toEqual({ ok: true, result: { ids: [], queued: true } });
    expect((innerCall.mock.calls[0] as unknown as [GatewayCall])[0].params["idempotency_key"]).toBe(ENTRY);
    expect(enqueue).toHaveBeenCalledTimes(1);
    expect(enqueue).toHaveBeenCalledWith(expect.objectContaining({ id: ENTRY, rows: [ROW] }));
  });

  it("does not keep what an update refused elsewhere, nor another outage", async () => {
    const outage: RpcResponse = { ok: false, error: { code: "unavailable", message_key: "gateway.unavailable" } };
    for (const [options, table, answer] of [
      [{ online: true, inner: UPDATE }, "other", UPDATE],
      [{ online: true, inner: UPDATE, bound: "personal" }, "checks", UPDATE],
      [{ online: true, inner: outage }, "checks", outage],
    ] as const) {
      const { transport, enqueue } = setup(options);
      expect(await transport.call(call("store.insert", { table, rows: [ROW] }), signal)).toEqual(answer);
      expect(enqueue).not.toHaveBeenCalled();
    }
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

  const PROCESS = { target: "driver-orders", fields: { customer: "customer" }, key: "11111111-1111-4111-8111-111111111111" };

  it("keeps the process with the entry, under the id its form chose (ADR-0104)", async () => {
    for (const online of [true, false]) {
      const { transport, innerCall, enqueue } = setup({ online, inner: { ok: false, error: { code: "transport_error", message_key: "x" } } });
      expect(await transport.call(call("store.insert", { table: "checks", rows: [ROW], process: PROCESS }), signal)).toMatchObject({ ok: true, result: { queued: true } });
      expect(enqueue).toHaveBeenCalledWith(expect.objectContaining({ id: PROCESS.key, rows: [ROW], process: PROCESS }));
      if (online) expect((innerCall.mock.calls[0] as unknown as [GatewayCall])[0].params["idempotency_key"]).toBe(PROCESS.key);
    }
  });

  it("queues an insert that gets no answer in time, but not one the app gave up", async () => {
    const silent = (_call: GatewayCall, stop: AbortSignal) => new Promise<RpcResponse>((_resolve, reject) => {
      stop.addEventListener("abort", () => { reject(new Error("aborted")); });
    });
    const enqueue = vi.fn(() => Promise.resolve({} as never));
    const transport = withOfflineQueue({ call: silent }, { tables: ["checks"], offline: { available: true, enqueue }, app: { appId: "app-1", appSlug: "checks", releaseId: "rel-1" }, bound: () => "internal", isOnline: () => true, answerMs: 20 });
    expect(await transport.call(call("store.insert", { table: "checks", rows: [ROW] }), signal)).toMatchObject({ ok: true, result: { queued: true } });
    const gone = new AbortController();
    const pending = transport.call(call("store.insert", { table: "checks", rows: [ROW] }), gone.signal);
    gone.abort();
    await expect(pending).rejects.toThrow("aborted");
    expect(enqueue).toHaveBeenCalledTimes(1);
  });

  it("passes refusals of the gateway through unchanged", async () => {
    const refusal: RpcResponse = { ok: false, error: { code: "data_class", message_key: "x" } };
    const { transport, enqueue } = setup({ online: true, inner: refusal });
    expect(await transport.call(call("store.insert", { table: "checks", rows: [ROW] }), signal)).toEqual(refusal);
    expect(enqueue).not.toHaveBeenCalled();
  });
});

describe("an entry with a process on the device", () => {
  const PERSON = "ab".repeat(16);
  const PROCESS = { target: "driver-orders", fields: { title: "title" }, key: "11111111-1111-4111-8111-111111111111" };

  it("is encrypted with its process, and entries of an older shell still open", async () => {
    const { store, queue } = queueAt({ t: 0 });
    await queue.enqueue({ ...BASE, person: PERSON, process: PROCESS });
    await queue.enqueue({ ...BASE, person: PERSON });
    const contents = await Promise.all((await store.all()).map((e) => queue.content(e)));
    expect(contents).toEqual([{ rows: [ROW], process: PROCESS }, { rows: [ROW] }]);
    expect((await store.all()).every((e) => !new TextDecoder().decode(e.ciphertext).includes("driver-orders"))).toBe(true);
  });

  it.each([
    [{ status: "started", run_id: "1" }, false],
    [{ status: "open", code: "unavailable" }, true],
  ])("goes out with its process, and the person hears when that did not start: %j", async (process, told) => {
    const sender = vi.fn(() => Promise.resolve<RpcResponse>({ ok: true, result: { ids: ["row-1"], process } }));
    const store = new MemoryQueueStore();
    await new OfflineQueue(store).enqueue({ ...BASE, person: PERSON, process: PROCESS });
    const view = renderWithProviders(createElement(OfflineProvider, { store, sender, children: null }), { session: { ...SESSION, person_tag: PERSON } as Session });
    await waitFor(() => { expect(store.entries.size).toBe(0); });
    expect(sender).toHaveBeenCalledWith(expect.objectContaining({ table: "checks" }), [ROW], PROCESS);
    await waitFor(() => { expect(document.body.textContent).toContain("Saved entries were sent."); });
    expect(document.body.textContent.includes("1 entry is saved, but not handed over yet.")).toBe(told);
    view.unmount();
  });
});

describe("an entry refused during a platform update", () => {
  const PERSON = "ab".repeat(16);
  const REFUSED: RpcResponse = { ok: false, error: { code: "unavailable", message_key: "gateway.platform_update", retry_after: 60 } };

  it("stays on the device and is stored exactly once afterwards", async () => {
    let updating = true;
    const stored: { id: string; rows: unknown }[] = [];
    const sender = vi.fn((entry: EntryMeta, rows: Record<string, unknown>[]): Promise<RpcResponse> => {
      if (updating) return Promise.resolve(REFUSED);
      stored.push({ id: entry.id, rows });
      return Promise.resolve({ ok: true, result: { ids: ["row-1"] } });
    });
    const store = new MemoryQueueStore();
    const kept = await new OfflineQueue(store).enqueue({ ...BASE, person: PERSON });
    let state: OfflineState | undefined;
    function Probe(): null {
      state = useOffline();
      return null;
    }
    renderWithProviders(createElement(OfflineProvider, { store, sender, children: createElement(Probe) }), { session: { ...SESSION, person_tag: PERSON } as Session });

    await waitFor(() => {
      expect(sender).toHaveBeenCalledTimes(1);
      expect(state).toMatchObject({ pending: 1, sending: false });
    });
    expect(await store.all()).toHaveLength(1);

    updating = false;
    await act(async () => {
      await state?.flush();
    });
    await act(async () => {
      await state?.flush();
    });
    expect(stored).toEqual([{ id: kept.id, rows: [ROW] }]);
    expect(sender).toHaveBeenCalledTimes(2);
    expect(await store.all()).toEqual([]);
    expect(state?.pending).toBe(0);
  });
});
