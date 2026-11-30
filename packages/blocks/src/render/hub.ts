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
const MAX_ROWS = 2000;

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

/** What listeners hear when every Data metric is read again ("Aktualisieren"). */
export const DATA_REFRESH = "\u0000data";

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
  private readonly cache = new Map<string, Promise<DataRow[]>>();
  /** Data answers of this frame only, per binding; "Aktualisieren" drops them all. */
  private readonly metrics = new Map<string, Promise<DataMetricResult>>();
  private readonly listeners = new Set<(table: string) => void>();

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

  rows(id: string): Promise<DataRow[]> {
    const source = this.source(id);
    if (source === undefined) {
      return Promise.reject(new Error(`unknown source ${id}`));
    }
    const key = JSON.stringify(source);
    let pending = this.cache.get(key);
    if (pending === undefined) {
      pending =
        source.kind === "view"
          ? this.client.data.view(source.view, {}).then(viewRows)
          : source.kind === "tool"
            ? this.callTool(id, {})
            : source.kind === "data"
              ? this.metric(id).then((answer) => answer.rows as DataRow[])
              : this.tableRows(source.table);
      // A failed load is not cached, so "try again" really tries again.
      pending.catch(() => this.cache.delete(key));
      this.cache.set(key, pending);
    }
    return pending;
  }

  /** Whether the app shows figures of papaia Data. */
  hasData(): boolean {
    return Object.values(this.screens.sources ?? {}).some((source) => source.kind === "data");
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
      pending = this.client.data.metric(selection(source)).catch((error: unknown) => {
        throw dataError(error);
      });
      pending.catch(() => this.metrics.delete(key));
      this.metrics.set(key, pending);
    }
    return pending;
  }

  /** Read every Data metric again and tell the blocks ("Aktualisieren", automatic refresh). */
  refreshData(): void {
    this.metrics.clear();
    for (const key of [...this.cache.keys()]) {
      if ((JSON.parse(key) as Source).kind === "data") this.cache.delete(key);
    }
    for (const listener of this.listeners) {
      listener(DATA_REFRESH);
    }
  }

  /**
   * Calls the tool of a tool source with its fixed arguments plus `input`
   * (search text, a question). Not cached: the input changes per call. Input
   * never overrides a fixed argument.
   */
  async callTool(id: string, input: Readonly<Record<string, string>>): Promise<DataRow[]> {
    const source = this.source(id);
    if (source?.kind !== "tool") throw new Error(`source ${id} is not a tool source`);
    const result = await this.client.data.call(source.connector, source.tool, { ...input, ...(source.args ?? {}) });
    return toolRows(result, source.rows);
  }

  async tableRows(table: string): Promise<DataRow[]> {
    const rows: DataRow[] = [];
    let pageToken: string | undefined;
    do {
      const page = await this.client.store.query(table, { limit: PAGE, ...(pageToken === undefined ? {} : { pageToken }) });
      rows.push(...page.rows);
      pageToken = page.nextPageToken ?? undefined;
    } while (pageToken !== undefined && rows.length < MAX_ROWS);
    return rows.slice(0, MAX_ROWS);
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
