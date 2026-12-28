/**
 * Bridge transport wrapper that sends offline-capable inserts to the shell's
 * queue instead of failing when the device has no connection (contract C2).
 *
 * Only `store.insert` into a table of `spec.offline.tables` (the launch's
 * `offline_tables`) is ever queued, and only while the shell's bound of the
 * frame label is at or below `internal`: a frame that may hold more sensitive
 * data never writes it to the device. Everything else fails as it would
 * without the queue. The app learns the outcome as `{ids: [], queued: true}`.
 *
 * An insert the gateway refuses because the platform is being updated is kept
 * the same way (ADR-0100): nothing was stored, the lock ends by itself, and
 * the queue tries again every 30 seconds.
 *
 * Idempotent end to end: the queue entry id is chosen before the first
 * attempt and sent as `idempotency_key` with the online call. When the
 * connection drops after the gateway stored the rows but before the answer
 * arrived, the queued entry keeps that id and its replay (`offline.entry_id`)
 * finds the gateway's receipt instead of inserting again. The online call
 * stays an ordinary insert: no offline ceiling, not marked offline.
 *
 * An entry that is handed over to a process (ADR-0104) brings the id its form
 * chose, and takes the process with it into the queue: the replay stores the
 * row and starts the process, both once. An attempt without any answer for
 * {@link ANSWER_MS} counts as a lost connection: in a dead spot the browser
 * still says "online", and nobody waits minutes for a form.
 */
import type { BridgeTransport, GatewayCall, RpcResponse, TransportResponse } from "@papaia-studio/sdk/bridge";

import type { DataClass } from "../../api/types";
import { type OfflineState } from "./OfflineProvider";
import { offlineClassAllowed } from "./queue";

export interface OfflineQueueOptions {
  /** Tables the release may queue (`LaunchOut.offline_tables`). */
  readonly tables: readonly string[];
  readonly offline: Pick<OfflineState, "available" | "enqueue">;
  readonly app: { readonly appId: string; readonly appSlug: string; readonly releaseId: string };
  /** Current upper bound of the frame label (`FlowBound.current`). */
  readonly bound: () => DataClass;
  /** Whether the browser believes it is online; tests inject it. */
  readonly isOnline?: () => boolean;
  /** Entry ids (random UUIDs); tests inject them. */
  readonly newId?: () => string;
  /** {@link ANSWER_MS}; tests shorten it. */
  readonly answerMs?: number;
}

const TRANSPORT_ERROR: RpcResponse = { ok: false, error: { code: "transport_error", message_key: "error.transport_error" } };

/** Longest wait for the answer to an insert that can go into the queue. */
export const ANSWER_MS = 20_000;

/** Message key of a refusal while the platform is updated. */
const UPDATE_KEY = "gateway.platform_update";

function keepsForLater(response: RpcResponse): boolean {
  if (response.ok) return false;
  const { code, message_key: key } = response.error;
  return code === "transport_error" || (code === "unavailable" && key === UPDATE_KEY);
}

/** The id a form chose for an entry with a process; the bridge has checked its shape. */
function keyOf(process: unknown): string | undefined {
  const key = typeof process === "object" && process !== null && "key" in process ? process.key : undefined;
  return typeof key === "string" ? key : undefined;
}

function online(): boolean {
  return typeof navigator === "undefined" || navigator.onLine;
}

/** Wraps `inner` so that offline-capable inserts are queued when there is no connection. */
export function withOfflineQueue(inner: BridgeTransport, options: OfflineQueueOptions): BridgeTransport {
  const tables = new Set(options.tables);
  const isOnline = options.isOnline ?? online;

  const newId = options.newId ?? (() => crypto.randomUUID());

  async function queue(id: string, table: string, rows: unknown, process: unknown, fallback: RpcResponse): Promise<RpcResponse> {
    const label = options.bound();
    if (!offlineClassAllowed(label) || !Array.isArray(rows)) return fallback;
    try {
      await options.offline.enqueue({
        id,
        appId: options.app.appId,
        appSlug: options.app.appSlug,
        releaseId: options.app.releaseId,
        table,
        rows: rows as Readonly<Record<string, unknown>>[],
        label,
        ...(process === undefined ? {} : { process }),
      });
    } catch {
      // Queue full or storage refused: the app gets the network error.
      return fallback;
    }
    return { ok: true, result: { ids: [], queued: true } };
  }

  /** The answer, or a transport error when none came in time. */
  async function answered(call: GatewayCall, signal: AbortSignal): Promise<TransportResponse> {
    const limit = AbortSignal.timeout(options.answerMs ?? ANSWER_MS);
    try {
      return await inner.call(call, AbortSignal.any([signal, limit]));
    } catch (error) {
      if (limit.aborted && !signal.aborted) return TRANSPORT_ERROR;
      throw error;
    }
  }

  return {
    async call(call, signal) {
      const table = call.params["table"];
      const eligible =
        options.offline.available && call.method === "store.insert" && typeof table === "string" && tables.has(table);
      if (!eligible) return inner.call(call, signal);
      const { rows, process } = call.params;
      const id = keyOf(process) ?? newId();
      if (!isOnline()) return queue(id, table, rows, process, TRANSPORT_ERROR);
      const response = await answered({ ...call, params: { ...call.params, idempotency_key: id } }, signal);
      // A person confirms in the shell's dialog first; what they are asked about is not stored yet.
      return keepsForLater(response) ? queue(id, table, rows, process, response) : response;
    },
  };
}
