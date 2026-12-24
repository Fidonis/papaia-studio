/**
 * Data access of the blocks: loads sources through the SDK, caches them per
 * source definition and tells blocks when one of the app's tables changed (a
 * form insert refreshes the list and the key figures next to it).
 */
import type { DataMetricResult, StudioClient } from "@papaia-studio/sdk";

import type { DataSource, ScreensV1, Source } from "../types.js";
import type { DataRow } from "./format.js";

/** Rows read per `store.query` page, and the most rows a block works with. */
const PAGE = 500;
export const MAX_ROWS = 2000;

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

/**
 * Rows of a tool result. With `path` the list found there; without, the
 * result itself, its `rows`, or, for a single object (a page, an answer), that
 * object as the only row.
 */
export function toolRows(result: unknown, path?: string): DataRow[] {
  const value = path === undefined ? result : at(result, path);
  if (Array.isArray(value) || (typeof value === "object" && value !== null && Array.isArray((value as { rows?: unknown }).rows))) {
    return viewRows(value);
  }
  return typeof value === "object" && value !== null ? [value as DataRow] : [];
}

/** What listeners hear when every source is read again ("Aktualisieren"). */
export const REFRESH_ALL = "\u0000all";

/** Rows of a source and what has to be said about them. */
export interface LoadedRows {
  readonly rows: DataRow[];
  /** The source has more rows than were loaded: every figure made from these is incomplete. */
  readonly cut: boolean;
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

/** The error codes a block shows for a Data metric (S-16, codes STUDIO-DATA-001 to -003). */
const DATA_KEYS: Readonly<Record<string, string>> = {
  "gateway.data_withdrawn": "data_withdrawn",
  "gateway.data_refused": "data_refused",
};
/** Codes that keep their own state: the preview, the kill switch, an ended session, a limit. */
const KEPT = new Set(["data_metric", "killed", "session_expired", "rate_limited", "quota_exceeded"]);

/**
 * The failure of a Data metric as the block shows it. Everything that is not
 * a decision (withdrawn, refused) or one of the kept states means Data could
 * not answer: "not reachable, try again", never old values.
 */
function dataError(error: unknown): Error {
  const record = typeof error === "object" && error !== null ? (error as { code?: unknown; messageKey?: unknown }) : {};
  const code = typeof record.code === "string" ? record.code : "";
  if (KEPT.has(code) && error instanceof Error) return error;
  const key = typeof record.messageKey === "string" ? DATA_KEYS[record.messageKey] : undefined;
  return Object.assign(new Error("data metric not available"), { code: key ?? "data_unavailable" });
}

/** The selection of a Data source as the app's screens bind it. */
function selection(source: DataSource): Parameters<StudioClient["data"]["metric"]>[0] {
  return { metric: source.metric, dimensions: source.dimensions ?? [], filters: source.filters ?? [] };
}

export class DataHub {
  private readonly cache = new Map<string, Promise<LoadedRows>>();
  /** Data answers of this frame only, per binding; "Aktualisieren" drops them all. */
  private readonly metrics = new Map<string, Promise<DataMetricResult>>();
  private readonly listeners = new Set<(table: string) => void>();
  private running: Promise<boolean> | undefined;
  /** Sources whose last load failed, by definition. */
  private readonly failures = new Set<string>();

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
    const pending = this.read(id, source);
    this.cache.set(key, pending);
    pending.then(
      () => {
        this.failures.delete(key);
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
        return { rows: viewRows(result), cut: saysCut(result), ...(typeof asOf === "string" ? { asOf } : {}) };
      }
      case "tool": {
        const result = await this.toolResult(id, {});
        return { rows: toolRows(result, source.rows), cut: saysCut(result) };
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

  /** Whether the last load of every source brought rows. */
  get complete(): boolean {
    return this.failures.size === 0;
  }

  /**
   * Waits until every load that has begun has ended, also those begun in the
   * meantime. Resolves to whether all of them brought rows; never rejects.
   */
  async settled(): Promise<boolean> {
    const seen = new Set<Promise<LoadedRows>>();
    let complete = true;
    for (;;) {
      const open = [...this.cache.values()].filter((pending) => !seen.has(pending));
      if (open.length === 0) return complete;
      for (const pending of open) seen.add(pending);
      const results = await Promise.allSettled(open);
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
      this.failures.clear();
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

  /** At most `MAX_ROWS` rows of a table; `cut` when it has more. */
  private async tableRows(table: string): Promise<LoadedRows> {
    const rows: DataRow[] = [];
    let pageToken: string | undefined;
    do {
      const page = await this.client.store.query(table, { limit: PAGE, ...(pageToken === undefined ? {} : { pageToken }) });
      rows.push(...page.rows);
      pageToken = page.nextPageToken ?? undefined;
    } while (pageToken !== undefined && rows.length < MAX_ROWS);
    return { rows: rows.slice(0, MAX_ROWS), cut: pageToken !== undefined || rows.length > MAX_ROWS };
  }

  /** Forget the cached rows of one source (after a row action wrote into its connection). */
  forget(id: string): void {
    this.cache.delete(this.sourceKey(id));
  }

  /** Forget cached rows of a table and tell every block that reads it. */
  changed(table: string): void {
    for (const key of [...this.cache.keys()]) {
      const source = JSON.parse(key) as Source;
      if (source.kind === "table" && source.table === table) {
        this.cache.delete(key);
      }
    }
    for (const listener of this.listeners) {
      listener(table);
    }
  }

  subscribe(listener: (table: string) => void): () => void {
    this.listeners.add(listener);
    return () => {
      this.listeners.delete(listener);
    };
  }
}
