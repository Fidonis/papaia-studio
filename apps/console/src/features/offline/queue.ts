/**
 * The shell's offline queue for store inserts (contract §6 C2, ADR-0042).
 *
 * What it is for: field staff lose the connection while an app is open. For
 * tables the app lists under `spec.offline.tables`, the shell keeps new rows
 * on the device and sends them once the device is online again and the same
 * person is signed in. Only inserts, never reads, updates or deletes.
 *
 * What it protects, and what not (said plainly in the UI and the docs):
 *
 * - Every entry is encrypted with AES-GCM under a non-extractable key that
 *   lives in IndexedDB of the shell origin. Copying the browser's files gives
 *   ciphertext; the key cannot be exported by script either.
 * - Someone who uses the unlocked device and browser profile can still make
 *   the shell decrypt and send the entries; that is the person's own session.
 * - Entries are tagged with a keyed hash of the person (`person_tag` of the
 *   gateway session), never the subject id. Entries of another person are
 *   never sent and are discarded when someone else signs in.
 * - The metadata (entry id, person tag, app, table, time, label) is bound to
 *   the ciphertext as additional authenticated data, so editing it in storage
 *   makes the entry undecryptable instead of redirecting it.
 * - Entries older than 72 hours are discarded (the gateway refuses them too).
 *
 * The app frame stores nothing: the queue lives in the shell document, on
 * the shell origin, which the sandboxed app frame cannot reach.
 */
import { DATA_CLASSES, type DataClass } from "../../api/types";

/** Name of the IndexedDB database of the shell. */
export const DB_NAME = "papaia-studio-shell";
/** Object store of queued entries (contract C2). */
export const QUEUE_STORE = "offline-queue";
const KEY_STORE = "offline-keys";
const KEY_ID = "aes-gcm";

/** Entries older than this are discarded (gateway `offline.MAX_QUEUE_AGE`). */
export const MAX_AGE_MS = 72 * 60 * 60 * 1000;

/** Highest frame label the shell queues; the preset floor of `offline_max_class` (contract §2.2). */
export const OFFLINE_MAX_CLASS: DataClass = "internal";

/** Most entries kept per person; beyond it the shell refuses to queue and the app gets the network error. */
export const MAX_ENTRIES = 500;

/** Lower-case UUID, the form the gateway accepts as `offline.entry_id` and `idempotency_key`. */
const ENTRY_ID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/u;

/** Why entries were discarded; each has a text in `device.offline.reasons`. */
export type DiscardReason = "expired" | "refused" | "killed" | "person" | "signout";

/** Everything about an entry except its rows. */
export interface EntryMeta {
  /** Random UUID, sent as `offline.entry_id`; the gateway's receipt key. */
  readonly id: string;
  /** Keyed hash of the person (`person_tag` of the session). */
  readonly person: string;
  readonly appId: string;
  readonly appSlug: string;
  readonly releaseId: string;
  readonly table: string;
  /** ISO 8601 time with offset, sent as `offline.queued_at`. */
  readonly queuedAt: string;
  /** Upper bound of the frame label when queued (at most `internal`). */
  readonly label: DataClass;
}

/** An entry as stored: metadata in clear, rows encrypted. */
export interface StoredEntry extends EntryMeta {
  readonly iv: Uint8Array<ArrayBuffer>;
  readonly ciphertext: ArrayBuffer;
}

/** Persistence of entries and the key. IndexedDB in browsers; a map in tests. */
export interface QueueStore {
  all(): Promise<StoredEntry[]>;
  put(entry: StoredEntry): Promise<void>;
  remove(ids: readonly string[]): Promise<void>;
  /** The device key; created (non-extractable) on first use. */
  key(): Promise<CryptoKey>;
}

/** True when `cls` may be kept offline. */
export function offlineClassAllowed(cls: DataClass): boolean {
  return DATA_CLASSES.indexOf(cls) <= DATA_CLASSES.indexOf(OFFLINE_MAX_CLASS);
}

function additionalData(meta: EntryMeta): Uint8Array<ArrayBuffer> {
  return new TextEncoder().encode(
    JSON.stringify([meta.id, meta.person, meta.appId, meta.appSlug, meta.releaseId, meta.table, meta.queuedAt, meta.label]),
  );
}

/** Creates a non-extractable AES-GCM key. */
export function createDeviceKey(subtle: SubtleCrypto = crypto.subtle): Promise<CryptoKey> {
  return subtle.generateKey({ name: "AES-GCM", length: 256 }, false, ["encrypt", "decrypt"]);
}

/** What the runner hands to the queue. */
export interface NewEntry {
  /**
   * The id the shell already sent as `idempotency_key` with the first
   * (online) attempt, so a replay after a lost answer is recognised by the
   * gateway (C2). A fresh random UUID when absent.
   */
  readonly id?: string;
  readonly person: string;
  readonly appId: string;
  readonly appSlug: string;
  readonly releaseId: string;
  readonly table: string;
  readonly rows: readonly Readonly<Record<string, unknown>>[];
  readonly label: DataClass;
  /** The process the row is handed over to once it is stored (ADR-0104), as the app asked for it. */
  readonly process?: unknown;
}

/** What an entry holds, decrypted. */
export interface EntryContent {
  readonly rows: Record<string, unknown>[];
  readonly process?: unknown;
}

/** The queue: encryption, ageing and per-person separation over a {@link QueueStore}. */
export class OfflineQueue {
  constructor(
    private readonly store: QueueStore,
    private readonly now: () => number = () => Date.now(),
    private readonly subtle: SubtleCrypto = crypto.subtle,
    private readonly newId: () => string = () => crypto.randomUUID(),
  ) {}

  /** Encrypts and stores an insert. Refuses labels above `internal` and a full queue. */
  async enqueue(entry: NewEntry): Promise<EntryMeta> {
    if (!offlineClassAllowed(entry.label)) {
      throw new RangeError("label above the offline ceiling");
    }
    const existing = (await this.store.all()).filter((e) => e.person === entry.person);
    if (existing.length >= MAX_ENTRIES) {
      throw new RangeError("offline queue full");
    }
    if (entry.id !== undefined && !ENTRY_ID.test(entry.id)) {
      throw new RangeError("entry id is not a UUID");
    }
    if (entry.id !== undefined && (await this.store.all()).some((e) => e.id === entry.id)) {
      throw new RangeError("entry already queued");
    }
    const meta: EntryMeta = {
      id: entry.id ?? this.newId(),
      person: entry.person,
      appId: entry.appId,
      appSlug: entry.appSlug,
      releaseId: entry.releaseId,
      table: entry.table,
      queuedAt: new Date(this.now()).toISOString(),
      label: entry.label,
    };
    const iv = crypto.getRandomValues(new Uint8Array(12));
    const plain = new TextEncoder().encode(JSON.stringify(entry.process === undefined ? entry.rows : { rows: entry.rows, process: entry.process }));
    const ciphertext = await this.subtle.encrypt({ name: "AES-GCM", iv, additionalData: additionalData(meta) }, await this.store.key(), plain);
    await this.store.put({ ...meta, iv, ciphertext });
    return meta;
  }

  /** Decrypts the rows of an entry; throws when the entry was altered. */
  async rows(entry: StoredEntry): Promise<Record<string, unknown>[]> {
    return (await this.content(entry)).rows;
  }

  /** Decrypts an entry; throws when it was altered. */
  async content(entry: StoredEntry): Promise<EntryContent> {
    const plain = await this.subtle.decrypt(
      { name: "AES-GCM", iv: entry.iv, additionalData: additionalData(entry) },
      await this.store.key(),
      entry.ciphertext,
    );
    const stored: unknown = JSON.parse(new TextDecoder().decode(plain));
    const { rows, process } = (Array.isArray(stored) || typeof stored !== "object" || stored === null ? { rows: stored } : stored) as { rows?: unknown; process?: unknown };
    if (!Array.isArray(rows)) throw new TypeError("queued rows are not a list");
    return { rows: rows as Record<string, unknown>[], ...(process === undefined ? {} : { process }) };
  }

  /** Entries of `person`, oldest first. */
  async entriesOf(person: string): Promise<StoredEntry[]> {
    return (await this.store.all()).filter((e) => e.person === person).sort((a, b) => a.queuedAt.localeCompare(b.queuedAt));
  }

  /**
   * Discards what must never be sent: entries of other people and entries
   * older than 72 hours. Returns how many went for which reason.
   */
  async prune(person: string): Promise<Partial<Record<DiscardReason, number>>> {
    const all = await this.store.all();
    const limit = this.now() - MAX_AGE_MS;
    const other = all.filter((e) => e.person !== person).map((e) => e.id);
    const expired = all.filter((e) => e.person === person && Date.parse(e.queuedAt) < limit).map((e) => e.id);
    await this.store.remove([...other, ...expired]);
    return { ...(other.length > 0 ? { person: other.length } : {}), ...(expired.length > 0 ? { expired: expired.length } : {}) };
  }

  /** Removes the given entries. */
  async remove(ids: readonly string[]): Promise<void> {
    await this.store.remove(ids);
  }

  /** Removes every entry of one app (kill switch). Returns the count. */
  async removeApp(appId: string): Promise<number> {
    const ids = (await this.store.all()).filter((e) => e.appId === appId).map((e) => e.id);
    await this.store.remove(ids);
    return ids.length;
  }

  /** Removes every entry on the device (sign-out). Returns the count. */
  async clear(): Promise<number> {
    const ids = (await this.store.all()).map((e) => e.id);
    await this.store.remove(ids);
    return ids.length;
  }
}

/** In-memory store for tests and for browsers without IndexedDB (nothing survives a reload). */
export class MemoryQueueStore implements QueueStore {
  readonly entries = new Map<string, StoredEntry>();
  private deviceKey: Promise<CryptoKey> | undefined;

  constructor(private readonly subtle: SubtleCrypto = crypto.subtle) {}

  all(): Promise<StoredEntry[]> {
    return Promise.resolve([...this.entries.values()]);
  }

  put(entry: StoredEntry): Promise<void> {
    this.entries.set(entry.id, entry);
    return Promise.resolve();
  }

  remove(ids: readonly string[]): Promise<void> {
    for (const id of ids) this.entries.delete(id);
    return Promise.resolve();
  }

  key(): Promise<CryptoKey> {
    this.deviceKey ??= createDeviceKey(this.subtle);
    return this.deviceKey;
  }
}

function request<T>(req: IDBRequest<T>): Promise<T> {
  return new Promise((resolve, reject) => {
    req.onsuccess = () => {
      resolve(req.result);
    };
    req.onerror = () => {
      reject(req.error ?? new Error("IndexedDB request failed"));
    };
  });
}

function done(tx: IDBTransaction): Promise<void> {
  return new Promise((resolve, reject) => {
    tx.oncomplete = () => {
      resolve();
    };
    tx.onerror = () => {
      reject(tx.error ?? new Error("IndexedDB transaction failed"));
    };
    tx.onabort = () => {
      reject(tx.error ?? new Error("IndexedDB transaction aborted"));
    };
  });
}

/** IndexedDB on the shell origin: store `offline-queue` plus the device key. */
export class IndexedDbQueueStore implements QueueStore {
  private db: Promise<IDBDatabase> | undefined;

  constructor(
    private readonly factory: IDBFactory = indexedDB,
    private readonly subtle: SubtleCrypto = crypto.subtle,
  ) {}

  private open(): Promise<IDBDatabase> {
    this.db ??= new Promise<IDBDatabase>((resolve, reject) => {
      const req = this.factory.open(DB_NAME, 1);
      req.onupgradeneeded = () => {
        const db = req.result;
        if (!db.objectStoreNames.contains(QUEUE_STORE)) db.createObjectStore(QUEUE_STORE, { keyPath: "id" });
        if (!db.objectStoreNames.contains(KEY_STORE)) db.createObjectStore(KEY_STORE);
      };
      req.onsuccess = () => {
        resolve(req.result);
      };
      req.onerror = () => {
        reject(req.error ?? new Error("IndexedDB unavailable"));
      };
    });
    return this.db;
  }

  async all(): Promise<StoredEntry[]> {
    const db = await this.open();
    return request(db.transaction(QUEUE_STORE, "readonly").objectStore(QUEUE_STORE).getAll() as IDBRequest<StoredEntry[]>);
  }

  async put(entry: StoredEntry): Promise<void> {
    const db = await this.open();
    const tx = db.transaction(QUEUE_STORE, "readwrite");
    tx.objectStore(QUEUE_STORE).put(entry);
    await done(tx);
  }

  async remove(ids: readonly string[]): Promise<void> {
    if (ids.length === 0) return;
    const db = await this.open();
    const tx = db.transaction(QUEUE_STORE, "readwrite");
    const store = tx.objectStore(QUEUE_STORE);
    for (const id of ids) store.delete(id);
    await done(tx);
  }

  async key(): Promise<CryptoKey> {
    const db = await this.open();
    const existing = await request(db.transaction(KEY_STORE, "readonly").objectStore(KEY_STORE).get(KEY_ID) as IDBRequest<CryptoKey | undefined>);
    if (existing !== undefined) return existing;
    // CryptoKey objects are structured-cloneable: IndexedDB keeps the key
    // without it ever being exportable to script.
    const created = await createDeviceKey(this.subtle);
    const tx = db.transaction(KEY_STORE, "readwrite");
    const store = tx.objectStore(KEY_STORE);
    const raced = await request(store.get(KEY_ID) as IDBRequest<CryptoKey | undefined>);
    if (raced !== undefined) return raced;
    store.put(created, KEY_ID);
    await done(tx);
    return created;
  }
}

/** The browser's store, or a memory store when IndexedDB is missing (private modes of some engines). */
export function browserQueueStore(): QueueStore {
  return typeof indexedDB === "undefined" ? new MemoryQueueStore() : new IndexedDbQueueStore();
}
