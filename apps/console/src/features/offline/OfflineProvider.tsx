/**
 * Offline queue state for the whole shell (contract §6 C2): what waits, when
 * it is sent, and when it is thrown away.
 *
 * - Sending ("replay") happens when the browser reports `online`, when the
 *   shell starts with a session, every 30 seconds while entries wait, and on
 *   "Send now". Only the signed-in person's entries are sent, through the
 *   gateway with that person's session, each insert in a fresh frame of its
 *   app release and with `offline.entry_id` (idempotent at the gateway).
 * - Discarding: entries of another person (session change), entries older
 *   than 72 hours, entries the gateway refuses (for example the table is no
 *   longer offline-capable or the class ceiling was lowered), entries of an
 *   app under a kill switch, and everything on sign-out. The person is told
 *   how many and why; the rows are never shown again.
 * - Kiosk sessions never queue (contract C2: no kiosk devices).
 */
import { createFetchTransport, type RpcResponse } from "@papaia-studio/sdk/bridge";
import { createContext, type ReactNode, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";

import { useApi, useConfig, useCsrfToken, useFetchImpl, useSession } from "../../api/context";
import { kioskOf } from "../../api/contract02";
import { useToast } from "../../components/Toasts";
import { useI18n } from "../../i18n";
import { clearDeviceData } from "../../lib/deviceData";
import {
  browserQueueStore,
  type DiscardReason,
  type EntryContent,
  type EntryMeta,
  type NewEntry,
  OfflineQueue,
  type QueueStore,
  type StoredEntry,
} from "./queue";

/** Where the kit frame's sign-out form goes. */
const SIGN_OUT_ACTION = "/auth/logout";
/** Longest wait for the storage before the sign-out goes on. */
const SIGN_OUT_WAIT_MS = 2_000;

/** How often waiting entries are retried while the browser says it is online. */
export const RETRY_INTERVAL_MS = 30_000;

/** Error codes after which an entry stays queued and the flush stops (try again later). */
const RETRY_CODES: ReadonlySet<string> = new Set([
  "transport_error",
  "unavailable",
  "rate_limited",
  "timeout",
  "session_expired",
  "csrf_failed",
  "internal",
  // The app's storage budget is full (ADR-0118): the entry waits until there is
  // room again instead of being dropped.
  "quota_exceeded",
]);

/** Whether the answer to an entry with a process says that the process runs. */
function isHandedOver(result: unknown): boolean {
  const process = typeof result === "object" && result !== null && "process" in result ? result.process : undefined;
  return typeof process === "object" && process !== null && "status" in process && process.status === "started";
}

/** Sends one queued insert; the default goes through the gateway RPC endpoint. */
export type OfflineSender = (entry: EntryMeta, rows: Record<string, unknown>[], process?: unknown) => Promise<RpcResponse>;

export interface OfflineState {
  /** False in kiosk sessions and when the gateway sends no person tag. */
  readonly available: boolean;
  /** Entries of the signed-in person waiting on this device. */
  readonly pending: number;
  readonly online: boolean;
  readonly sending: boolean;
  /** Queues an insert for the signed-in person. */
  readonly enqueue: (entry: Omit<NewEntry, "person">) => Promise<EntryMeta>;
  /** Sends what waits now. */
  readonly flush: () => Promise<void>;
  /** Drops every entry of one app (kill switch). */
  readonly discardApp: (appId: string) => Promise<void>;
  /** Drops every entry on this device (sign-out). */
  readonly discardAll: (reason: DiscardReason) => Promise<void>;
}

const UNAVAILABLE: OfflineState = {
  available: false,
  pending: 0,
  online: true,
  sending: false,
  enqueue: () => Promise.reject(new Error("offline queue unavailable")),
  flush: () => Promise.resolve(),
  discardApp: () => Promise.resolve(),
  discardAll: () => Promise.resolve(),
};

const OfflineContext = createContext<OfflineState>(UNAVAILABLE);

/** The offline queue state; without a provider the queue is unavailable. */
export function useOffline(): OfflineState {
  return useContext(OfflineContext);
}

/** `person_tag` of the session answer (C2); `null` from gateways that do not send it. */
export function personTagOf(session: unknown): string | null {
  const value = typeof session === "object" && session !== null ? (session as Record<string, unknown>)["person_tag"] : undefined;
  return typeof value === "string" && /^[0-9a-f]{16,64}$/u.test(value) ? value : null;
}

function isOnline(): boolean {
  return typeof navigator === "undefined" || navigator.onLine;
}

export interface OfflineProviderProps {
  readonly children: ReactNode;
  /** Storage; tests inject a memory store. */
  readonly store?: QueueStore;
  /** Upstream for queued inserts; tests inject a fake. */
  readonly sender?: OfflineSender;
}

/** Provides the queue below the session gate. */
export function OfflineProvider({ children, store, sender }: OfflineProviderProps): ReactNode {
  const session = useSession();
  const person = personTagOf(session);
  const kiosk = kioskOf(session) !== null;
  if (person === null || kiosk) {
    return <OfflineContext.Provider value={UNAVAILABLE}>{children}</OfflineContext.Provider>;
  }
  return (
    <ActiveOfflineProvider person={person} {...(store === undefined ? {} : { store })} {...(sender === undefined ? {} : { sender })}>
      {children}
    </ActiveOfflineProvider>
  );
}

function useGatewaySender(): OfflineSender {
  const api = useApi();
  const config = useConfig();
  const csrfToken = useCsrfToken();
  const fetchImpl = useFetchImpl();
  return useCallback<OfflineSender>(
    (entry, rows, process) => {
      // A fresh frame per insert: the entry's own label travels with it
      // (`offline.label`), so the row is never labelled below the frame that
      // queued it, and nothing from another app's frame mixes in.
      let frame: Promise<string> | undefined;
      const transport = createFetchTransport({
        endpoint: `${config.gatewayBase}/v1/rpc`,
        csrfToken,
        frame: () => {
          frame ??= api.createFrame(entry.appSlug, entry.releaseId).then((f) => f.frame);
          return frame;
        },
        ...(fetchImpl === undefined ? {} : { fetch: fetchImpl }),
      });
      return transport.call(
        {
          id: `offline-${entry.id.slice(0, 8)}`,
          method: "store.insert",
          params: {
            table: entry.table,
            rows,
            ...(process === undefined ? {} : { process }),
            offline: { entry_id: entry.id, queued_at: entry.queuedAt, label: entry.label },
          },
          app: { appId: entry.appId, appSlug: entry.appSlug, version: entry.releaseId },
        },
        AbortSignal.timeout(30_000),
      );
    },
    [api, config.gatewayBase, csrfToken, fetchImpl],
  );
}

function ActiveOfflineProvider({ person, children, store, sender }: OfflineProviderProps & { readonly person: string }): ReactNode {
  const tr = useI18n();
  const toast = useToast();
  const gatewaySender = useGatewaySender();
  const send = sender ?? gatewaySender;
  const [queue] = useState(() => new OfflineQueue(store ?? browserQueueStore()));
  const [pending, setPending] = useState(0);
  const [online, setOnline] = useState(isOnline);
  const [sending, setSending] = useState(false);
  const busy = useRef(false);

  const refresh = useCallback(async () => {
    setPending((await queue.entriesOf(person)).length);
  }, [queue, person]);

  const announce = useCallback(
    (counts: Partial<Record<DiscardReason, number>>) => {
      for (const [reason, count] of Object.entries(counts) as [DiscardReason, number][]) {
        if (count > 0) {
          toast.show(tr.tp("device.offline.discarded", count, { reason: tr.t(`device.offline.reasons.${reason}`) }), "warning");
        }
      }
    },
    [toast, tr],
  );

  const flush = useCallback(async () => {
    if (busy.current || !isOnline()) return;
    busy.current = true;
    setSending(true);
    const discarded: Partial<Record<DiscardReason, number>> = {};
    const count = (reason: DiscardReason, n = 1): void => {
      discarded[reason] = (discarded[reason] ?? 0) + n;
    };
    let sent = 0;
    /** Stored, but the process of the entry has not started for certain. */
    let kept = 0;
    try {
      const pruned = await queue.prune(person);
      for (const [reason, n] of Object.entries(pruned) as [DiscardReason, number][]) count(reason, n);
      const killedApps = new Set<string>();
      for (const entry of await queue.entriesOf(person)) {
        if (killedApps.has(entry.appId)) continue;
        let content: EntryContent;
        try {
          content = await queue.content(entry);
        } catch {
          // Altered in storage or encrypted under a key that no longer exists.
          await queue.remove([entry.id]);
          count("refused");
          continue;
        }
        const response = await (content.process === undefined ? send(entry, content.rows) : send(entry, content.rows, content.process));
        if (response.ok) {
          await queue.remove([entry.id]);
          sent += 1;
          if (content.process !== undefined && !isHandedOver(response.result)) kept += 1;
          continue;
        }
        const code = response.error.code;
        if (RETRY_CODES.has(code)) break;
        if (code === "killed") {
          killedApps.add(entry.appId);
          count("killed", await queue.removeApp(entry.appId));
          continue;
        }
        await queue.remove([entry.id]);
        count(code === "offline_entry_expired" ? "expired" : "refused");
      }
    } finally {
      busy.current = false;
      setSending(false);
      announce(discarded);
      if (sent > 0) toast.show(tr.t("device.offline.sent"), "success");
      if (kept > 0) toast.show(tr.tp("device.offline.notHandedOver", kept), "warning");
      await refresh();
    }
  }, [queue, person, send, announce, refresh, toast, tr]);

  // Start: drop what must never be sent, then try to send the rest.
  useEffect(() => {
    void flush();
  }, [flush]);

  useEffect(() => {
    const up = (): void => {
      setOnline(true);
      void flush();
    };
    const down = (): void => {
      setOnline(false);
    };
    window.addEventListener("online", up);
    window.addEventListener("offline", down);
    return () => {
      window.removeEventListener("online", up);
      window.removeEventListener("offline", down);
    };
  }, [flush]);

  // The sign-out form belongs to the kit frame, outside React (ADR-0084): the
  // device (queue and caches) is emptied first, then the form goes its way. A storage that does not
  // answer must not keep anybody signed in.
  useEffect(() => {
    const onSubmit = (event: SubmitEvent): void => {
      const form = event.target;
      if (event.defaultPrevented || !(form instanceof HTMLFormElement) || form.getAttribute("action") !== SIGN_OUT_ACTION) return;
      event.preventDefault();
      const limit = new Promise<void>((resolve) => {
        window.setTimeout(resolve, SIGN_OUT_WAIT_MS);
      });
      void Promise.race([Promise.all([queue.clear().catch(() => 0), clearDeviceData()]), limit]).then(() => {
        // Without another submit event.
        HTMLFormElement.prototype.submit.call(form);
      });
    };
    document.addEventListener("submit", onSubmit);
    return () => {
      document.removeEventListener("submit", onSubmit);
    };
  }, [queue]);

  useEffect(() => {
    if (pending === 0) return undefined;
    const timer = window.setInterval(() => {
      void flush();
    }, RETRY_INTERVAL_MS);
    return () => {
      window.clearInterval(timer);
    };
  }, [pending, flush]);

  const value = useMemo<OfflineState>(
    () => ({
      available: true,
      pending,
      online,
      sending,
      enqueue: async (entry) => {
        const meta = await queue.enqueue({ ...entry, person });
        await refresh();
        return meta;
      },
      flush,
      discardApp: async (appId) => {
        const n = await queue.removeApp(appId);
        if (n > 0) announce({ killed: n });
        await refresh();
      },
      discardAll: async (reason) => {
        const n = await queue.clear();
        if (n > 0 && reason !== "signout") announce({ [reason]: n });
        await refresh();
      },
    }),
    [pending, online, sending, queue, person, refresh, flush, announce],
  );

  return <OfflineContext.Provider value={value}>{children}</OfflineContext.Provider>;
}

/** Entry ids for tests and diagnostics, never shown to people. */
export type { StoredEntry };
