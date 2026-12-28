/**
 * Data access of the blocks: loads sources through the SDK, caches them per
 * source definition and tells blocks when one of the app's tables changed (a
 * form insert refreshes the list and the key figures next to it).
 */
import type { DataMetricResult, StoreAggregateQuery, StoreAggregateResult, StudioClient, Where } from "@papaia-studio/sdk";

import type { DataSource, ScreensV1, Source } from "../types.js";
import { ColorSlots } from "./colors.js";
import type { DataRow } from "./format.js";

/** Rows read per `store.query` page, and the most rows a block works with. */
const PAGE = 500;
export const MAX_ROWS = 2000;
/** Answers about whole tables kept at a time; choices made long ago are asked again. */
const MAX_ANSWERS = 64;

/** Rows of a `data.view` result: `{rows}` (gateway table shape) or a plain array. */
export function viewRows(result: unknown): DataRow[] {
  const rows = Array.isArray(result)
    ? (result as unknown[])
    : typeof result === "object" && result !== null && Array.isArray((result as { rows?: unknown }).rows)
      ? (result as { rows: unknown[] }).rows
      : [];
  return rows.filter((r): r is DataRow => typeof r === "object" && r !== null && !Array.isArray(r));
}

/** Value at a dotted path (`results`, `data.items`); `undefined` when absent. */
function at(value: unknown, path: string): unknown {
  let current = value;
  for (const part of path.split(".")) {
    if (typeof current !== "object" || current === null || Array.isArray(current)) return undefined;
    if (!Object.prototype.hasOwnProperty.call(current, part)) return undefined;
    current = (current as Record<string, unknown>)[part];
  }
  return current;
}

/** Usual names of the list in an answer; an empty list is only recognised by its name. */
const LIST_NAMES: ReadonlySet<string> = new Set(["items", "results", "data", "rows", "records", "entries", "values", "hits"]);

function isList(key: string, value: unknown): value is unknown[] {
  return Array.isArray(value) && (value.length === 0 ? LIST_NAMES.has(key) : value.every((item) => typeof item === "object" && item !== null && !Array.isArray(item)));
}

/** Whether a field next to the list says something about the list and is no content of its own. */
function isAboutList(key: string, value: unknown): boolean {
  if (value === null || value === undefined || value === "" || typeof value === "number" || typeof value === "boolean") return true;
  if (typeof value === "string") return /token|page|next|prev/iu.test(key);
  return !Array.isArray(value) && /^(?:meta|metadata|paging|pagination|page_?info|links?)$/iu.test(key);
}

/** Path to the one list an answer wraps (`items`, `data.items`); `undefined` when the answer is something else. */
function wrappedList(value: unknown, depth = 0): string | undefined {
  const entries = Object.entries(record(value));
  const lists = entries.filter(([key, v]) => isList(key, v));
  const [first] = lists;
  if (first !== undefined) return lists.length === 1 && entries.every(([key, v]) => key === first[0] || isAboutList(key, v)) ? first[0] : undefined;
  const content = entries.filter(([key, v]) => !isAboutList(key, v));
  const [only] = content;
  if (depth > 0 || content.length !== 1 || only === undefined) return undefined;
  const inner = wrappedList(only[1], depth + 1);
  return inner === undefined ? undefined : `${only[0]}.${inner}`;
}

interface ToolAnswer {
  readonly rows: DataRow[];
  readonly cut: boolean;
  /** The answer is one object that holds lists, and it is not clear which one is meant. */
  readonly unclear: boolean;
}

/** Rows of a tool result and what the objects around them say about the list. */
export function readTool(result: unknown, path?: string): ToolAnswer {
  const way = path ?? (Array.isArray(record(result)["rows"]) ? undefined : wrappedList(result));
  const value = way === undefined ? result : at(result, way);
  // The mark "there is more" stands next to the list or anywhere above it.
  const parts = way?.split(".") ?? [];
  const cut = [result, ...parts.map((_, i) => at(result, parts.slice(0, i + 1).join(".")))].some(saysCut);
  if (Array.isArray(value) || Array.isArray(record(value)["rows"])) return { rows: viewRows(value), cut, unclear: false };
  if (typeof value !== "object" || value === null) return { rows: [], cut, unclear: false };
  return { rows: [value as DataRow], cut, unclear: Object.entries(value).some(([key, v]) => isList(key, v)) };
}

/**
 * Rows of a tool result. With `path` the list found there; without, the
 * result itself, its `rows`, the one list it wraps, or, for a single object
 * (a page, an answer), that object as the only row.
 */
export function toolRows(result: unknown, path?: string): DataRow[] {
  return readTool(result, path).rows;
}

/** What listeners hear when every source is read again ("Aktualisieren"). */
export const REFRESH_ALL = "\u0000all";

const REQUEST_SENT = "\u0000flow:";

/** What listeners hear when a request was sent through the flow target `target`. */
export function requestKey(target: string): string {
  return `${REQUEST_SENT}${target}`;
}

/** Rows of a source and what has to be said about them. */
export interface LoadedRows {
  readonly rows: DataRow[];
  /** The source has more rows than were loaded: every figure made from these is incomplete. */
  readonly cut: boolean;
  /** The only row is an answer with several lists: nothing can be counted from it. */
  readonly unclear?: boolean | undefined;
  /** The source leaves out groups below a minimum size. */
  readonly smallGroups?: boolean | undefined;
  /** Time of the file behind the rows, when the platform named one. */
  readonly asOf?: string | undefined;
  /** Data's answer, for a `data` source. */
  readonly meta?: DataMetricResult | undefined;
}

function record(value: unknown): Readonly<Record<string, unknown>> {
  return typeof value === "object" && value !== null && !Array.isArray(value) ? (value as Record<string, unknown>) : {};
}

/** Whether an answer says itself that it holds only a part of the rows. */
function saysCut(value: unknown): boolean {
  const answer = record(value);
  if (answer["truncated"] === true || answer["has_more"] === true || answer["hasMore"] === true) return true;
  return ["next_page_token", "nextPageToken", "nextCursor"].some((key) => typeof answer[key] === "string" && answer[key] !== "");
}

/** The error codes a block shows for a Data metric (S-16, codes STUDIO-DATA-001 to -003 and -005). */
const DATA_KEYS: Readonly<Record<string, string>> = {
  "gateway.data_withdrawn": "data_withdrawn",
  "gateway.data_refused": "data_refused",
  "gateway.data_selection": "data_selection",
};
/** Codes that keep their own state: the preview, the kill switch, an ended session, a limit. */
const KEPT = new Set(["data_metric", "killed", "session_expired", "rate_limited", "quota_exceeded"]);

/**
 * The failure of a Data metric as the block shows it. Everything that is not
 * a decision (withdrawn, refused, a selection Data cannot deliver) or one of
 * the kept states means Data could
 * not answer: "not reachable, try again", never old values.
 */
function dataError(error: unknown): Error {
  const record = typeof error === "object" && error !== null ? (error as { code?: unknown; messageKey?: unknown }) : {};
  const code = typeof record.code === "string" ? record.code : "";
  if (KEPT.has(code) && error instanceof Error) return error;
  const key = typeof record.messageKey === "string" ? DATA_KEYS[record.messageKey] : undefined;
  // A gateway of an older version names no reason when Data refuses the selection.
  return Object.assign(new Error("data metric not available"), { code: key ?? (code === "invalid_params" ? "data_selection" : "data_unavailable") });
}

/** The selection of a Data source as the app's screens bind it. */
function selection(source: DataSource): Parameters<StudioClient["data"]["metric"]>[0] {
  return { metric: source.metric, dimensions: source.dimensions ?? [], filters: source.filters ?? [] };
}

export class DataHub {
  private readonly cache = new Map<string, Promise<LoadedRows>>();
  /** Data answers of this frame only, per binding; "Aktualisieren" drops them all. */
  private readonly metrics = new Map<string, Promise<DataMetricResult>>();
  /** Answers about whole tables: figures, and the newest entries that meet a condition. */
  private readonly answers = new Map<string, { readonly table: string; readonly pending: Promise<unknown> }>();
  /** They hear the name of a table, the key of a source or `REFRESH_ALL`. */
  private readonly listeners = new Set<(changed: string) => void>();
  private running: Promise<boolean> | undefined;
  /** Sources whose last load failed, by definition. */
  private readonly failures = new Set<string>();
  /** When the rows in the cache were read, by definition. */
  private readonly times = new Map<string, Date>();
  /** Lists that blocks read themselves (requests, entries), by block; `false` when the last reading failed. */
  private readonly lists = new Map<string, Promise<boolean>>();
  /** Colours of the values in the charts of this app. */
  readonly colors = new ColorSlots();

  constructor(
    readonly client: StudioClient,
    public screens: ScreensV1,
  ) {}

  source(id: string): Source | undefined {
    return this.screens.sources?.[id];
  }

  /** Stable key of a source definition; a changed definition loads again. */
  sourceKey(id: string): string {
    return JSON.stringify(this.source(id) ?? null);
  }

  /** Table a source reads, if it is one of the app's tables. */
  tableOf(id: string): string | undefined {
    const source = this.source(id);
    return source?.kind === "table" ? source.table : undefined;
  }

  /** Rows of a source, without what `load` says about them. */
  rows(id: string): Promise<DataRow[]> {
    return this.load(id).then((loaded) => loaded.rows);
  }

  /** Rows of a source with the marks a block has to show. Blocks with the same source share one load. */
  load(id: string): Promise<LoadedRows> {
    const source = this.source(id);
    if (source === undefined) {
      return Promise.reject(new Error(`unknown source ${id}`));
    }
    const key = JSON.stringify(source);
    const cached = this.cache.get(key);
    if (cached !== undefined) return cached;
    // Rows and the figures over the whole table are read together: neither is older than the other.
    if (source.kind === "table") this.dropAnswers(source.table);
    const pending = this.read(id, source);
    this.cache.set(key, pending);
    pending.then(
      () => {
        if (this.cache.get(key) !== pending) return;
        this.failures.delete(key);
        this.times.set(key, new Date());
      },
      () => {
        // A failed load is not cached, so "try again" really tries again. A newer load keeps its place.
        if (this.cache.get(key) !== pending) return;
        this.cache.delete(key);
        this.failures.add(key);
      },
    );
    return pending;
  }

  private async read(id: string, source: Source): Promise<LoadedRows> {
    switch (source.kind) {
      case "view": {
        const result: unknown = await this.client.data.view(source.view, {});
        const asOf = record(record(result)["meta"])["as_of"];
        const smallGroups = record(record(result)["meta"])["small_groups_hidden"] === true;
        return { rows: viewRows(result), cut: saysCut(result), ...(smallGroups ? { smallGroups } : {}), ...(typeof asOf === "string" ? { asOf } : {}) };
      }
      case "tool": {
        const result = await this.toolResult(id, {});
        return readTool(result, source.rows);
      }
      case "data": {
        const meta = await this.metric(id);
        return { rows: meta.rows as DataRow[], cut: false, meta };
      }
      case "table":
        return this.tableRows(source.table);
    }
  }

  /**
   * The answer of Data for a `data` source, read with the viewer's identity.
   * Blocks with the same binding share one query per load.
   */
  metric(id: string): Promise<DataMetricResult> {
    const source = this.source(id);
    if (source?.kind !== "data") return Promise.reject(new Error(`source ${id} is not a Data metric`));
    const key = JSON.stringify(selection(source));
    let pending = this.metrics.get(key);
    if (pending === undefined) {
      const asked = this.client.data.metric(selection(source)).catch((error: unknown) => {
        throw dataError(error);
      });
      asked.catch(() => {
        if (this.metrics.get(key) === asked) this.metrics.delete(key);
      });
      this.metrics.set(key, asked);
      pending = asked;
    }
    return pending;
  }

  /**
   * A block reads a list of its own: the one line about the last refresh counts it
   * like a source. Returns `pending`, which says whether the list is there.
   */
  reads(block: string, pending: Promise<boolean>): Promise<boolean> {
    this.lists.set(block, pending);
    const key = `list:${block}`;
    void pending.then((done) => {
      if (this.lists.get(block) !== pending) return;
      if (done) {
        this.failures.delete(key);
        this.times.set(key, new Date());
      } else this.failures.add(key);
    });
    return pending;
  }

  /** The block is gone, and its list with it. */
  forget(block: string): void {
    this.lists.delete(block);
    this.failures.delete(`list:${block}`);
    this.times.delete(`list:${block}`);
  }

  /** Whether the last load of every source brought rows. */
  get complete(): boolean {
    return this.failures.size === 0;
  }

  /** When the rows of a source were read; `undefined` while they are not there. */
  readAt(id: string): Date | undefined {
    return this.times.get(this.sourceKey(id));
  }

  /** When the oldest of the rows that are shown was read; `undefined` before anything was. */
  get oldest(): Date | undefined {
    return [...this.times.values()].reduce<Date | undefined>((min, time) => (min === undefined || time < min ? time : min), undefined);
  }

  /**
   * Waits until every load that has begun has ended, also those begun in the
   * meantime. Resolves to whether all of them brought rows; never rejects.
   * Without the figures over a whole table a block shows what it loaded and
   * says so, which is no failure of the refresh.
   */
  async settled(): Promise<boolean> {
    const seen = new Set<Promise<unknown>>();
    let complete = true;
    for (;;) {
      const fresh = <T>(all: Iterable<Promise<T>>): Promise<T>[] => [...all].filter((pending) => !seen.has(pending));
      const open = fresh(this.cache.values());
      const answers = fresh([...this.answers.values()].map((answer) => answer.pending));
      const lists = fresh(this.lists.values());
      if (open.length === 0 && answers.length === 0 && lists.length === 0) return complete && ![...this.failures].some((key) => key.startsWith("list:"));
      for (const pending of [...open, ...answers, ...lists]) seen.add(pending);
      const [results] = await Promise.all([Promise.allSettled(open), Promise.allSettled(answers), Promise.allSettled(lists)]);
      complete = complete && results.every((result) => result.status === "fulfilled");
    }
  }

  /**
   * Reads every source the shown blocks use again ("Aktualisieren", automatic
   * refresh); sources of other screens are read when their screen is opened.
   * While a refresh runs, another call joins it instead of starting a second
   * one. Resolves to whether everything could be read; never rejects.
   */
  refreshAll(): Promise<boolean> {
    if (this.running === undefined) {
      this.cache.clear();
      this.metrics.clear();
      this.answers.clear();
      this.failures.clear();
      this.times.clear();
      for (const listener of [...this.listeners]) {
        listener(REFRESH_ALL);
      }
      this.running = this.settled().finally(() => {
        this.running = undefined;
      });
    }
    return this.running;
  }

  private toolResult(id: string, input: Readonly<Record<string, string>>): Promise<unknown> {
    const source = this.source(id);
    if (source?.kind !== "tool") return Promise.reject(new Error(`source ${id} is not a tool source`));
    return this.client.data.call(source.connector, source.tool, { ...input, ...(source.args ?? {}) });
  }

  /**
   * Calls the tool of a tool source with its fixed arguments plus `input`
   * (search text, a question). Not cached: the input changes per call. Input
   * never overrides a fixed argument.
   */
  async callTool(id: string, input: Readonly<Record<string, string>>): Promise<DataRow[]> {
    const result = await this.toolResult(id, input);
    const source = this.source(id);
    return toolRows(result, source?.kind === "tool" ? source.rows : undefined);
  }

  /**
   * Counts and sums over every entry of a table the person may read, calculated
   * by the platform. The same questions share one request; a failed one is not kept.
   */
  figures(table: string, queries: readonly StoreAggregateQuery[]): Promise<readonly StoreAggregateResult[]> {
    return this.answer(table, "figures", queries, () => {
      const { timeZone } = new Intl.DateTimeFormat().resolvedOptions();
      return this.client.store.aggregate(table, queries, { timeZone });
    });
  }

  /** The newest entries of a table that meet a condition; at most as many as a block loads. */
  matching(table: string, where: Where): Promise<LoadedRows> {
    return this.answer(table, "rows", where, () => this.tableRows(table, where));
  }

  private answer<T>(table: string, what: string, asked: unknown, ask: () => Promise<T>): Promise<T> {
    const key = JSON.stringify([table, what, asked]);
    const known = this.answers.get(key);
    if (known !== undefined) return known.pending as Promise<T>;
    // A client of an older platform may lack the method altogether.
    const pending = Promise.resolve().then(ask);
    this.answers.set(key, { table, pending });
    pending.catch(() => {
      if (this.answers.get(key)?.pending === pending) this.answers.delete(key);
    });
    const [oldest] = this.answers.keys();
    if (this.answers.size > MAX_ANSWERS && oldest !== undefined) this.answers.delete(oldest);
    return pending;
  }

  private dropAnswers(table: string): void {
    for (const [key, answer] of [...this.answers]) {
      if (answer.table === table) this.answers.delete(key);
    }
  }

  /** At most `MAX_ROWS` rows of a table, the newest first; `cut` when it has more. */
  private async tableRows(table: string, where?: Where): Promise<LoadedRows> {
    const rows: DataRow[] = [];
    // Entries deleted while the pages are read can bring one a second time (ADR-0096).
    const seen = new Set<unknown>();
    const options = { limit: PAGE, ...(where === undefined ? {} : { where }) };
    let newestFirst = true;
    let pageToken: string | undefined;
    const read = (): ReturnType<StudioClient["store"]["query"]> => this.client.store.query(table, { ...options, ...(newestFirst ? { newestFirst } : {}), ...(pageToken === undefined ? {} : { pageToken }) });
    do {
      const page = await read().catch((error: unknown) => {
        // An older platform does not know this order; it has no figures over the table either, so the note stays.
        if (!newestFirst || pageToken !== undefined || record(error)["code"] !== "invalid_params") throw error;
        newestFirst = false;
        return read();
      });
      const fresh = page.rows.filter((row) => row["id"] === undefined || !seen.has(row["id"]));
      for (const row of fresh) seen.add(row["id"]);
      rows.push(...fresh);
      pageToken = page.nextPageToken ?? undefined;
    } while (pageToken !== undefined && rows.length < MAX_ROWS);
    return { rows: rows.slice(0, MAX_ROWS), cut: pageToken !== undefined || rows.length > MAX_ROWS };
  }

  private drop(key: string): void {
    this.cache.delete(key);
    this.times.delete(key);
  }

  /**
   * A row action wrote into a connection: every block that shows the source, or
   * another function of the same connection, reads it again.
   */
  written(id: string, connector: string): void {
    const keys = new Set([this.sourceKey(id)]);
    for (const [other, source] of Object.entries(this.screens.sources ?? {})) {
      if (source.kind === "tool" && source.connector === connector) keys.add(this.sourceKey(other));
    }
    for (const key of keys) this.drop(key);
    for (const key of keys) {
      for (const listener of [...this.listeners]) listener(key);
    }
  }

  /** Whether what a listener heard is about this source. */
  concerns(id: string, changed: string): boolean {
    return changed === REFRESH_ALL || changed === this.sourceKey(id) || changed === this.tableOf(id);
  }

  /** Forget cached rows of a table and tell every block that reads it. */
  changed(table: string): void {
    this.dropAnswers(table);
    for (const key of [...this.cache.keys()]) {
      const source = JSON.parse(key) as Source;
      if (source.kind === "table" && source.table === table) {
        this.drop(key);
      }
    }
    for (const listener of this.listeners) {
      listener(table);
    }
  }

  /** A request was sent through a flow target: "My requests" for the same target reads again. */
  requested(target: string): void {
    for (const listener of [...this.listeners]) listener(requestKey(target));
  }

  subscribe(listener: (changed: string) => void): () => void {
    this.listeners.add(listener);
    return () => {
      this.listeners.delete(listener);
    };
  }
}
