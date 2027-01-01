/**
 * `@papaia-studio/sdk/mock`: an in-memory stand-in for the gateway.
 *
 * Used by the local development runner (`papaia-studio dev`), by template tests and by
 * app unit tests. It speaks exactly the wire format of `POST /gw/v1/rpc`, so code
 * that works against the mock works against the gateway, minus policy: the mock
 * only emulates the "undeclared scope" decision when `scopes` is given. It is not a
 * security boundary and must never be wired to real data.
 */
import { errorPayload } from "../errors.js";
import { ERROR_CODES, NO_IMAGE_MODEL_KEY, isPlainObject, isRpcErrorPayload, type RpcErrorPayload, type RpcResponse } from "../protocol.js";
import type { BridgeHost, BridgeTransport, GatewayCall, ListenOutcome, SpeakRequest } from "../bridge/types.js";
import type { Assignee, JsonValue, Row, Where } from "../types.js";
import { matchesWhere } from "../where.js";
import { aggregateRows, InvalidQuery, MOCK_COLUMN_TYPES, type MockColumnType } from "./aggregate.js";

export type { MockColumnType } from "./aggregate.js";

/** Programmatic handler; its return value becomes the `result`. */
export type MockHandler = (params: Readonly<Record<string, unknown>>, call: GatewayCall) => unknown;

/** One argument-matched answer. `match` compares top-level arguments for equality. */
export interface MockCase {
  readonly match?: Readonly<Record<string, JsonValue>>;
  readonly result?: JsonValue;
  readonly error?: RpcErrorPayload;
}

/** How the mock answers one tool or view. All but `MockHandler` are JSON-friendly. */
export type MockEntry =
  | { readonly result: JsonValue }
  | { readonly error: RpcErrorPayload }
  | { readonly cases: readonly MockCase[]; readonly fallback?: MockCase }
  | MockHandler;

/** Fixture set for {@link createMockTransport}; JSON-serialisable unless handlers are used. */
export interface MockFixtures {
  /** Result of `user.me` (wire format). */
  readonly user?: { readonly display_name: string; readonly locale: string };
  /** Result of `app.info` (wire format). */
  readonly app?: { readonly slug: string; readonly name: string; readonly version: string; readonly status: "draft" | "team" | "reviewed"; readonly image_models?: readonly string[]; readonly tables?: Readonly<Record<string, readonly string[]>> };
  /** Connector tools keyed by `"<connector>/<tool>"`. */
  readonly data?: Readonly<Record<string, MockEntry>>;
  /** Data views keyed by view name. */
  readonly views?: Readonly<Record<string, MockEntry>>;
  /**
   * Answers of `data.metric` (wire format) keyed by `"<metric id>@<version>"`.
   * Cases match the selection's `dimensions` and `filters`.
   */
  readonly metrics?: Readonly<Record<string, MockEntry>>;
  /** Answer for `llm.chat` (a wire `ChatResult`). Default: a deterministic echo. */
  readonly llm?: MockEntry;
  /** Answer for `document.read` (wire format). Without it no model reads images. */
  readonly document?: MockEntry;
  /** Initial rows per store table. Only listed tables exist. */
  readonly store?: Readonly<Record<string, readonly Row[]>>;
  /**
   * Column types per store table, as in the manifest. `store.aggregate` then
   * refuses unknown columns and sums over text exactly as the gateway does;
   * for tables not listed here it judges by the values of the rows.
   */
  readonly columns?: Readonly<Record<string, Readonly<Record<string, MockColumnType>>>>;
  /**
   * Declared scopes, as in the manifest (`tool:<c>/<t>:<access>`, `view:<v>`,
   * `llm:<model>`, `store:<table>`, `export:<format>`). When set, calls outside
   * these scopes fail with `undeclared`, mirroring the gateway's rule 2.
   */
  readonly scopes?: readonly string[];
  /** People of `store.assignees`; the first one is the mock's own person. */
  readonly people?: readonly Assignee[];
  /** Artificial latency per call in milliseconds. */
  readonly latencyMs?: number;
  /**
   * Stored photos for `media.read`, keyed by attachment id: base64 JPEG data
   * and size. A mock capture host adds more with {@link MockTransport.addPhoto}.
   */
  readonly media?: Readonly<Record<string, MockPhoto>>;
  /**
   * Stored files for `files.info` and `files.open`, keyed by attachment id. A
   * mock file dialog adds more with {@link MockFileStore.addFile}.
   */
  readonly files?: Readonly<Record<string, MockFile>>;
  /**
   * What the person "says", for {@link createMockSpeech}: one entry per
   * `media.listen`, in order; the last one repeats. Without it speech
   * recognition is not set up.
   */
  readonly speech?: readonly MockSpeech[];
}

/** One answer of the mock recording dialog. */
export type MockSpeech = { readonly text: string; readonly language?: string } | { readonly cancelled: true } | { readonly error: string };

/** Shell side of the mock: the `listen` and `speak` hooks of a bridge host. */
export interface MockSpeechHost extends Required<Pick<BridgeHost, "listen" | "speak">> {
  /** Every text the app had read aloud, in order. Nothing is played. */
  readonly spoken: readonly SpeakRequest[];
}

/** A stored photo of the mock gateway (wire format of `media.read`, without the id). */
export interface MockPhoto {
  /** Base64 JPEG bytes. */
  readonly data: string;
  readonly width: number;
  readonly height: number;
}

/** A stored file of the mock gateway (wire format of `files.info`, without the id). */
export interface MockFile {
  readonly name: string;
  readonly bytes: number;
  readonly mime: string;
  /** Default `clean`; only clean files open. */
  readonly status?: "pending" | "clean" | "infected";
}

/** The mock transport plus test helpers. */
export interface MockTransport extends BridgeTransport {
  /** Every call received, in order. */
  readonly calls: readonly GatewayCall[];
  /** Current contents of a store table (a copy). */
  table(name: string): Row[];
}

/** Photo storage of the mock gateway, for a mock capture host. */
export interface MockPhotoStore {
  /** Stores a photo as the gateway's attachment upload would; returns its id. */
  addPhoto(photo: MockPhoto): string;
}

/** File storage of the mock gateway, for a mock file dialog. */
export interface MockFileStore {
  /** Stores a file as the gateway's file upload would; returns its id. */
  addFile(file: MockFile): string;
}

/** The mock's own person and a colleague. */
const MOCK_PEOPLE: readonly Assignee[] = [
  { ref: "00000000-0000-4000-9000-000000000001", name: "Demo User" },
  { ref: "00000000-0000-4000-9000-000000000002", name: "Alex Example" },
];
const DEFAULT_USER = { display_name: "Demo User", locale: "en" } as const;
const DEFAULT_APP = { slug: "demo-app", name: "Demo app", version: "dev", status: "draft" } as const;
const DEFAULT_QUERY_LIMIT = 100;

function ok(result: unknown): RpcResponse {
  return { ok: true, result };
}

function fail(code: string): RpcResponse {
  return { ok: false, error: errorPayload(code) };
}

function abortable(ms: number, signal: AbortSignal): Promise<void> {
  return new Promise((resolve, reject) => {
    const onAbort = (): void => {
      clearTimeout(timer);
      reject(signal.reason as Error);
    };
    const timer = setTimeout(() => {
      signal.removeEventListener("abort", onAbort);
      resolve();
    }, ms);
    signal.addEventListener("abort", onAbort, { once: true });
  });
}

function caseMatches(c: MockCase, args: Readonly<Record<string, unknown>>): boolean {
  return Object.entries(c.match ?? {}).every(([k, v]) => JSON.stringify(args[k]) === JSON.stringify(v));
}

function fromCase(c: MockCase): RpcResponse {
  return c.error === undefined ? ok(c.result ?? null) : { ok: false, error: c.error };
}

async function answer(
  entry: MockEntry | undefined,
  args: Readonly<Record<string, unknown>>,
  call: GatewayCall,
): Promise<RpcResponse> {
  if (entry === undefined) {
    return fail(ERROR_CODES.notFound);
  }
  if (typeof entry === "function") {
    return ok(await entry(args, call));
  }
  if ("cases" in entry) {
    const hit = entry.cases.find((c) => caseMatches(c, args)) ?? entry.fallback;
    return hit === undefined ? fail(ERROR_CODES.notFound) : fromCase(hit);
  }
  return "error" in entry ? { ok: false, error: entry.error } : ok(entry.result);
}

/** Scope string a call needs, or `undefined` for calls that need none. */
function requiredScope(call: GatewayCall): string | undefined {
  const p = call.params;
  switch (call.method) {
    case "data.call":
      return `tool:${String(p["connector"])}/${String(p["tool"])}:`;
    case "data.view":
      return `view:${String(p["view"])}`;
    case "llm.chat":
    case "document.read":
      return `llm:${String(p["model"])}`;
    case "store.query":
    case "store.aggregate":
    case "store.insert":
    case "store.update":
    case "store.delete":
    case "store.assign":
    case "store.assignees":
    case "store.assignments":
      return `store:${String(p["table"])}`;
    case "export.create":
      return `export:${String(p["format"])}`;
    case "media.read":
      return "media:photo";
    case "files.info":
    case "files.open":
      return "media:file";
    case "egress.send":
      return `egress:${String(p["channel"])}/${String(p["target"])}`;
    case "flow.run":
    case "flow.runs":
    case "flow.submit":
    case "flow.entries":
      return `egress:flow/${String(p["target"])}`;
    default:
      return undefined;
  }
}

function covered(scopes: readonly string[], needed: string): boolean {
  // Tool scopes carry an access suffix; the mock does not know a tool's access
  // level, so any declared access for the tool counts. `llm:<m>:data` covers `llm:<m>`.
  return scopes.some((s) => s === needed || s.startsWith(needed.endsWith(":") ? needed : `${needed}:`));
}

const FORMULA_PREFIX = /^[=+\-@\t\r]/u;

/** CSV cell with spreadsheet formula-injection escaping, as the platform exporter does. */
function csvCell(value: unknown): string {
  let text: string;
  if (value === null || value === undefined) {
    text = "";
  } else if (typeof value === "string") {
    text = value;
  } else if (typeof value === "number" || typeof value === "boolean") {
    text = String(value);
  } else {
    text = JSON.stringify(value);
  }
  if (FORMULA_PREFIX.test(text)) {
    text = `'${text}`;
  }
  return /[",\n\r]/u.test(text) ? `"${text.replaceAll('"', '""')}"` : text;
}

/** Renders rows as RFC 4180 CSV with a header line. */
export function toCsv(rows: readonly Row[], columns?: readonly string[]): string {
  const cols = columns ?? Object.keys(rows[0] ?? {});
  const lines = [cols.map(csvCell).join(","), ...rows.map((r) => cols.map((c) => csvCell(r[c])).join(","))];
  return `${lines.join("\r\n")}\r\n`;
}

function lastUserMessage(params: Readonly<Record<string, unknown>>): string {
  const messages = Array.isArray(params["messages"]) ? (params["messages"] as unknown[]) : [];
  for (let i = messages.length - 1; i >= 0; i -= 1) {
    const m = messages[i];
    if (isPlainObject(m) && m["role"] === "user" && typeof m["content"] === "string") {
      return m["content"];
    }
  }
  return "";
}

/** Rows at the end of a page that a token of `newest_first` names, as in the gateway. */
const ANCHORS = 8;

/** The count of rows shown and the ids at the end of the page, the last one last; no token shows the first page. */
function newestToken(token: unknown): { readonly count: number; readonly ids: readonly unknown[] } {
  const [, count = "0", ids = "[]"] = typeof token === "string" ? (/^n(\d+):(\[.*\])$/su.exec(token) ?? []) : [];
  return { count: Number(count), ids: JSON.parse(ids) as unknown[] };
}

/**
 * A page of `newest_first`: the row added last comes first. As in the gateway
 * the token names the rows at the end of the page, so that rows added in
 * between neither repeat nor hide another one. The page starts behind the last
 * of them that is left; when none is, paging starts again at the newest row.
 */
function newestPage(rows: readonly Row[], matches: (row: Row) => boolean, limit: number, token: unknown): { rows: Row[]; next_page_token: string | null } {
  const newest = [...rows].reverse();
  const { count, ids } = newestToken(token);
  const last = newest.findLastIndex((r) => ids.includes(r["id"]));
  // Rows without an id cannot be named: only the count is left.
  const shown = ids.length > 0 ? 0 : count;
  const rest = last < 0 ? newest.filter(matches).slice(shown) : newest.slice(last + 1).filter(matches);
  const page = rest.slice(0, limit);
  const named = page.slice(-ANCHORS).flatMap((r) => (typeof r["id"] === "string" ? [r["id"]] : []));
  return { rows: page, next_page_token: rest.length > limit ? `n${String((last < 0 ? shown : count) + limit)}:${JSON.stringify(named)}` : null };
}

/**
 * Creates an in-memory gateway transport.
 *
 * @param fixtures answers per tool/view, store seed data and optional scope list.
 */
export function createMockTransport(fixtures: MockFixtures = {}): MockTransport & MockPhotoStore & MockFileStore {
  const calls: GatewayCall[] = [];
  const tables = new Map<string, Row[]>(
    Object.entries(fixtures.store ?? {}).map(([name, rows]) => [name, rows.map((r) => ({ ...r }))]),
  );
  let nextId = 1;
  /** The step every run of the mock waits at, as papaia Flow names it (ADR-0123). */
  const waitingStep = { title: "Freigabe", kind: "approval" } as const;
  /** Runs started through a flow target, newest first. */
  const flowRuns = new Map<string, { readonly run_id: string; readonly started_at: string; readonly status: string; readonly decision: null; readonly waiting_step: typeof waitingStep }[]>();
  /** Run of each row handed over with `process` or `flow.submit`. */
  const entryRuns = new Map<string, { readonly run_id: string; readonly at: string }>();
  const startRun = (target: string): string => {
    const runId = String((flowRuns.get(target)?.length ?? 0) + 1);
    flowRuns.set(target, [{ run_id: runId, started_at: new Date().toISOString(), status: "waiting", decision: null, waiting_step: waitingStep }, ...(flowRuns.get(target) ?? [])]);
    return runId;
  };
  /** One row, one run: a second hand-over names the first one. */
  const handOver = (id: string, target: string): { status: "started"; run_id: string } => {
    const known = entryRuns.get(id) ?? { run_id: startRun(target), at: new Date().toISOString() };
    entryRuns.set(id, known);
    return { status: "started", run_id: known.run_id };
  };
  const insertKeys = new Map<string, string>();
  const photos = new Map<string, MockPhoto>(Object.entries(fixtures.media ?? {}));
  const files = new Map<string, MockFile>(Object.entries(fixtures.files ?? {}));
  let exportCount = 0;
  const people = fixtures.people ?? MOCK_PEOPLE;
  /** Person of each assigned row, and what happened to it. The mock's own person is the first one. */
  const assigned = new Map<string, string>();
  const history = new Map<string, Record<string, unknown>[]>();
  const mark = (ref: string): Record<string, unknown> => ({ me: ref === people[0]?.ref, ref, name: people.find((x) => x.ref === ref)?.name ?? "" });
  const record = (id: string, step: Record<string, unknown>): void => {
    history.set(id, [...(history.get(id) ?? []), { at: new Date().toISOString(), by: mark(people[0]?.ref ?? ""), ...step }]);
  };
  const idOf = (row: Row): string => (typeof row["id"] === "string" ? row["id"] : "");
  const matches = (row: Row, where: Where): boolean => {
    const { _assigned: whom, ...rest } = where;
    const holder = assigned.get(idOf(row));
    const fits = whom === undefined || (whom === "me" ? holder !== undefined && holder === people[0]?.ref : (whom === "nobody") === (holder === undefined));
    return fits && matchesWhere(row, rest);
  };

  const withTable = (name: unknown, fn: (rows: Row[]) => RpcResponse): RpcResponse => {
    const rows = typeof name === "string" ? tables.get(name) : undefined;
    return rows === undefined ? fail(ERROR_CODES.notFound) : fn(rows);
  };

  async function dispatch(call: GatewayCall): Promise<RpcResponse> {
    const p = call.params;
    switch (call.method) {
      case "user.me":
        return ok(fixtures.user ?? DEFAULT_USER);
      case "app.info":
        return ok(fixtures.app ?? DEFAULT_APP);
      case "data.call":
        return answer(fixtures.data?.[`${String(p["connector"])}/${String(p["tool"])}`], p["args"] as Record<string, unknown>, call);
      case "data.view":
        return answer(fixtures.views?.[String(p["view"])], p["params"] as Record<string, unknown>, call);
      case "data.metric": {
        const metric = p["metric"] as Readonly<Record<string, unknown>>;
        return answer(fixtures.metrics?.[`${String(metric["id"])}@${String(metric["version"])}`], p, call);
      }
      case "llm.chat": {
        if (fixtures.llm !== undefined) {
          return answer(fixtures.llm, p, call);
        }
        const content = `Mock reply to: ${lastUserMessage(p).slice(0, 200)}`;
        return ok({
          message: { role: "assistant", content },
          model: p["model"],
          finish_reason: "stop",
          usage: { prompt_tokens: 0, completion_tokens: content.split(/\s+/u).length },
        });
      }
      case "store.query":
        return withTable(p["table"], (rows) => {
          const where = (p["where"] ?? {}) as Where;
          const order = (p["order_by"] ?? []) as readonly { column: string; direction?: "asc" | "desc" }[];
          const limit = typeof p["limit"] === "number" ? p["limit"] : DEFAULT_QUERY_LIMIT;
          if (p["newest_first"] === true) {
            return order.length > 0 || p["order_by"] !== undefined
              ? fail(ERROR_CODES.invalidParams)
              : ok(newestPage(rows, (r) => matches(r, where), limit, p["page_token"]));
          }
          const matched = rows.filter((r) => matches(r, where));
          matched.sort((a, b) => {
            for (const o of order) {
              const x = a[o.column];
              const y = b[o.column];
              if (x !== y) {
                const cmp = x === null || x === undefined ? -1 : y === null || y === undefined ? 1 : x < y ? -1 : 1;
                return o.direction === "desc" ? -cmp : cmp;
              }
            }
            return 0;
          });
          const offset = typeof p["page_token"] === "string" ? Number.parseInt(p["page_token"], 10) || 0 : 0;
          const page = matched.slice(offset, offset + limit);
          const next = offset + limit < matched.length ? String(offset + limit) : null;
          return ok({ rows: page, next_page_token: next });
        });
      case "store.aggregate":
        return withTable(p["table"], (rows) => {
          try {
            return ok({ results: aggregateRows(rows, p, fixtures.columns?.[String(p["table"])]) });
          } catch (error) {
            if (error instanceof InvalidQuery) {
              return fail(ERROR_CODES.invalidParams);
            }
            throw error;
          }
        });
      case "store.insert":
        return withTable(p["table"], (rows) => {
          const process = p["process"] as { readonly target: string; readonly key: string } | undefined;
          if (process !== undefined) {
            // Row ids are UUIDs on the platform, and `flow.submit` takes nothing else.
            const id = insertKeys.get(process.key) ?? `00000000-0000-4000-8000-${String(nextId++).padStart(12, "0")}`;
            if (!insertKeys.has(process.key)) rows.push({ ...(p["rows"] as Row[])[0], id });
            insertKeys.set(process.key, id);
            return ok({ ids: [id], process: handOver(id, process.target) });
          }
          const ids: string[] = [];
          for (const row of p["rows"] as Row[]) {
            const id = typeof row["id"] === "string" ? row["id"] : `mock-${String(nextId++)}`;
            rows.push({ ...row, id });
            ids.push(id);
          }
          return ok({ ids });
        });
      case "store.update":
        return withTable(p["table"], (rows) => {
          let count = 0;
          rows.forEach((row, i) => {
            if (matches(row, p["where"] as Where)) {
              rows[i] = { ...row, ...(p["set"] as Row) };
              if (assigned.has(idOf(row))) record(idOf(row), { kind: "confirmed", columns: Object.keys(p["set"] as Row) });
              count += 1;
            }
          });
          return ok({ count });
        });
      case "store.delete":
        return withTable(p["table"], (rows) => {
          const keep = rows.filter((r) => !matches(r, p["where"] as Where));
          const count = rows.length - keep.length;
          rows.splice(0, rows.length, ...keep);
          return ok({ count });
        });
      case "store.assignees": {
        const search = (typeof p["search"] === "string" ? p["search"] : "").toLowerCase();
        return ok({ people: people.filter((x) => x.name.toLowerCase().includes(search)), more: false });
      }
      case "store.assign":
        return withTable(p["table"], (rows) => {
          const id = String(p["id"]);
          const ref = typeof p["assignee"] === "string" ? p["assignee"] : null;
          if (!rows.some((r) => r["id"] === id)) return ok({ count: 0 });
          if (ref === null) {
            assigned.delete(id);
            record(id, { kind: "withdrawn" });
          } else if (people.some((x) => x.ref === ref)) {
            assigned.set(id, ref);
            record(id, { kind: "assigned", to: mark(ref) });
          } else return fail(ERROR_CODES.invalidParams);
          return ok({ count: 1 });
        });
      case "store.assignments":
        return withTable(p["table"], (rows) =>
          ok({
            items: (p["ids"] as string[])
              .filter((id) => rows.some((r) => r["id"] === id))
              .map((id) => {
                const ref = assigned.get(id);
                return { id, assignee: ref === undefined ? null : mark(ref), created_by: mark(people[0]?.ref ?? ""), steps: history.get(id) ?? [] };
              }),
          }),
        );
      case "egress.send":
        // The mock never sends anything; it answers like a delivered send.
        if (p["channel"] === "flow") {
          const signal = typeof (p["payload"] as Record<string, unknown> | undefined)?.["correlation"] === "string";
          if (signal) return ok({ delivered: true, woken: 1 });
          return ok({ delivered: true, run_id: startRun(String(p["target"])), state: "running" });
        }
        return ok(p["channel"] === "mail" ? { delivered: true, recipients: 1 } : { delivered: true, status: 204 });
      case "flow.run":
        return ok({ run_id: String(p["run_id"]), state: "waiting", status: "waiting", waiting_step: waitingStep });
      case "flow.runs":
        return ok({ items: (flowRuns.get(String(p["target"])) ?? []).slice(0, 20) });
      case "flow.submit":
        return withTable(p["table"], (rows) => (rows.some((r) => r["id"] === p["id"]) ? ok(handOver(String(p["id"]), String(p["target"]))) : fail(ERROR_CODES.notFound)));
      case "flow.entries":
        return withTable(p["table"], (rows) => {
          const items = (p["ids"] as string[]).filter((id) => rows.some((r) => r["id"] === id));
          return ok({
            items: items.map((id) => {
              const run = entryRuns.get(id);
              return run === undefined ? { id, own: true, status: "open" } : { id, own: true, status: "waiting", decision: null, waiting_step: waitingStep, ...run };
            }),
          });
        });
      case "task.context":
        // A mock approval step; the shell binds a real frame to one Flow task.
        return ok({
          task_id: "1",
          run_id: "1",
          workflow: "mock-workflow",
          kind: "approval",
          state: "open",
          title: "Mock approval",
          outcomes: ["approve", "reject"],
          form: null,
          input: {},
          due_at: null,
        });
      case "task.complete":
        return ok({ completed: true, task_id: "1" });
      case "document.read":
        return fixtures.document === undefined
          ? { ok: false, error: { code: ERROR_CODES.methodNotAllowed, message_key: NO_IMAGE_MODEL_KEY } }
          : answer(fixtures.document, p, call);
      case "media.read": {
        const id = String(p["attachment_id"]);
        const photo = photos.get(id);
        return photo === undefined
          ? fail(ERROR_CODES.notFound)
          : ok({ attachment_id: id, mime: "image/jpeg", width: photo.width, height: photo.height, bytes: Math.floor((photo.data.length * 3) / 4), data: photo.data });
      }
      case "files.info": {
        const id = String(p["attachment_id"]);
        const file = files.get(id);
        return file === undefined ? fail(ERROR_CODES.notFound) : ok({ attachment_id: id, name: file.name, bytes: file.bytes, mime: file.mime, status: file.status ?? "clean" });
      }
      case "files.open": {
        const id = String(p["attachment_id"]);
        const file = files.get(id);
        if (file === undefined) return fail(ERROR_CODES.notFound);
        // Like the gateway: a file still being checked is not ready yet.
        if ((file.status ?? "clean") !== "clean") return fail(ERROR_CODES.conflict);
        // Nothing is served: the mock has no download route, the host decides what to do with the URL.
        return ok({ download_url: `/gw/v1/exports/mock-file-${id}`, filename: file.name, mime: file.mime, bytes: file.bytes });
      }
      case "export.create": {
        if (p["format"] !== "csv") {
          // Producing real XLSX/PDF needs the server-side exporter; the mock only
          // emulates CSV and says so instead of returning a fake file.
          return fail(ERROR_CODES.unsupported);
        }
        const source =
          p["table"] === undefined
            ? ok(p["rows"])
            : withTable(p["table"], (rows) => ok(rows.filter((r) => matches(r, (p["where"] ?? {}) as Where))));
        if (!source.ok) {
          return source;
        }
        const csv = toCsv(source.result as Row[], p["columns"] as string[] | undefined);
        const filename = typeof p["filename"] === "string" ? p["filename"] : "export.csv";
        exportCount += 1;
        return ok({
          filename: filename.endsWith(".csv") ? filename : `${filename}.csv`,
          format: "csv",
          size: new TextEncoder().encode(csv).byteLength,
          download_url: `data:text/csv;charset=utf-8,${encodeURIComponent(csv)}`,
          export_id: `mock-export-${String(exportCount).padStart(8, "0")}`,
        });
      }
    }
  }

  async function handle(call: GatewayCall, signal: AbortSignal): Promise<RpcResponse> {
    calls.push(call);
    if (fixtures.latencyMs !== undefined && fixtures.latencyMs > 0) {
      await abortable(fixtures.latencyMs, signal);
    }
    if (signal.aborted) {
      throw signal.reason as Error;
    }
    const needed = requiredScope(call);
    if (fixtures.scopes !== undefined && needed !== undefined && !covered(fixtures.scopes, needed)) {
      return fail(ERROR_CODES.undeclared);
    }
    return dispatch(call);
  }

  return {
    calls,
    table: (name) => (tables.get(name) ?? []).map((r) => ({ ...r })),
    addPhoto: (photo) => {
      const n = String(nextId++).padStart(12, "0");
      const id = `00000000-0000-4000-8000-${n}`;
      photos.set(id, photo);
      return id;
    },
    addFile: (file) => {
      const n = String(nextId++).padStart(12, "0");
      const id = `00000000-0000-4000-8000-${n}`;
      files.set(id, file);
      return id;
    },
    call: handle,
    async stream(call, signal, onChunk): Promise<RpcResponse> {
      const response = await handle(call, signal);
      if (response.ok && isPlainObject(response.result)) {
        const message = response.result["message"];
        const content = isPlainObject(message) && typeof message["content"] === "string" ? message["content"] : "";
        for (const piece of content.match(/\S+\s*/gu) ?? []) {
          if (signal.aborted) {
            throw signal.reason as Error;
          }
          onChunk({ delta: piece });
        }
      }
      return response;
    },
  };
}

/**
 * `listen` and `speak` for a bridge host, answered from the fixtures. It never
 * touches a microphone or a loudspeaker. With `scopes`, listening needs
 * `media:speech`, as in the shell.
 */
export function createMockSpeech(fixtures: Pick<MockFixtures, "speech" | "scopes"> = {}): MockSpeechHost {
  const spoken: SpeakRequest[] = [];
  const entries = fixtures.speech ?? [];
  let next = 0;
  return {
    spoken,
    listen: (request): Promise<ListenOutcome> => {
      if (fixtures.scopes !== undefined && !fixtures.scopes.includes("media:speech")) {
        return Promise.resolve({ status: "refused", code: ERROR_CODES.undeclared });
      }
      const entry = entries[Math.min(next, entries.length - 1)];
      next += 1;
      if (entry === undefined) {
        return Promise.resolve({ status: "not_set_up" });
      }
      if ("cancelled" in entry) {
        return Promise.resolve({ status: "cancelled" });
      }
      return Promise.resolve(
        "error" in entry
          ? { status: "refused", code: entry.error }
          : { status: "heard", text: entry.text, language: entry.language ?? request.language ?? "en" },
      );
    },
    speak: (request): boolean => {
      spoken.push(request);
      return true;
    },
  };
}

function isMockSpeech(value: unknown): boolean {
  return (
    isPlainObject(value) &&
    (value["cancelled"] === true ||
      typeof value["error"] === "string" ||
      (typeof value["text"] === "string" && (value["language"] === undefined || typeof value["language"] === "string")))
  );
}

function fixtureError(path: string, expected: string): TypeError {
  return new TypeError(`Invalid mock fixtures at ${path}: expected ${expected}.`);
}

function checkEntry(value: unknown, path: string): void {
  if (!isPlainObject(value)) {
    throw fixtureError(path, "an object with result, error or cases");
  }
  const checkCase = (c: unknown, p: string): void => {
    if (!isPlainObject(c) || (c["match"] !== undefined && !isPlainObject(c["match"])) || (c["error"] !== undefined && !isRpcErrorPayload(c["error"]))) {
      throw fixtureError(p, "a case {match?, result?, error?}");
    }
  };
  if ("cases" in value) {
    if (!Array.isArray(value["cases"])) {
      throw fixtureError(`${path}.cases`, "an array");
    }
    value["cases"].forEach((c: unknown, i) => {
      checkCase(c, `${path}.cases[${String(i)}]`);
    });
    if (value["fallback"] !== undefined) {
      checkCase(value["fallback"], `${path}.fallback`);
    }
  } else if ("error" in value) {
    if (!isRpcErrorPayload(value["error"])) {
      throw fixtureError(`${path}.error`, "{code, message_key, retry_after?}");
    }
  } else if (!("result" in value)) {
    throw fixtureError(path, "an object with result, error or cases");
  }
}

/**
 * Validates fixtures loaded from JSON (for example by the development runner) and
 * returns them typed. Throws a `TypeError` naming the offending path.
 */
export function parseMockFixtures(json: unknown): MockFixtures {
  if (!isPlainObject(json)) {
    throw fixtureError("$", "an object");
  }
  for (const key of ["data", "views"] as const) {
    const section = json[key];
    if (section === undefined) {
      continue;
    }
    if (!isPlainObject(section)) {
      throw fixtureError(`$.${key}`, "an object");
    }
    for (const [name, entry] of Object.entries(section)) {
      checkEntry(entry, `$.${key}["${name}"]`);
    }
  }
  if (json["llm"] !== undefined) {
    checkEntry(json["llm"], "$.llm");
  }
  if (json["document"] !== undefined) {
    checkEntry(json["document"], "$.document");
  }
  const store = json["store"];
  if (store !== undefined) {
    if (!isPlainObject(store)) {
      throw fixtureError("$.store", "an object of row arrays");
    }
    for (const [name, rows] of Object.entries(store)) {
      if (!Array.isArray(rows) || !rows.every(isPlainObject)) {
        throw fixtureError(`$.store["${name}"]`, "an array of row objects");
      }
    }
  }
  const columns = json["columns"];
  if (columns !== undefined) {
    if (!isPlainObject(columns)) {
      throw fixtureError("$.columns", "an object of column types per table");
    }
    for (const [name, types] of Object.entries(columns)) {
      if (!isPlainObject(types) || !Object.values(types).every((t) => (MOCK_COLUMN_TYPES as readonly unknown[]).includes(t))) {
        throw fixtureError(`$.columns["${name}"]`, "an object of column types");
      }
    }
  }
  const scopes = json["scopes"];
  if (scopes !== undefined && (!Array.isArray(scopes) || !scopes.every((s) => typeof s === "string"))) {
    throw fixtureError("$.scopes", "an array of strings");
  }
  const latency = json["latencyMs"];
  if (latency !== undefined && (typeof latency !== "number" || latency < 0)) {
    throw fixtureError("$.latencyMs", "a non-negative number");
  }
  const user = json["user"];
  if (user !== undefined && (!isPlainObject(user) || typeof user["display_name"] !== "string" || typeof user["locale"] !== "string")) {
    throw fixtureError("$.user", "{display_name, locale}");
  }
  const app = json["app"];
  if (
    app !== undefined &&
    (!isPlainObject(app) ||
      typeof app["slug"] !== "string" ||
      typeof app["name"] !== "string" ||
      typeof app["version"] !== "string" ||
      !["draft", "team", "reviewed"].includes(app["status"] as string))
  ) {
    throw fixtureError("$.app", "{slug, name, version, status}");
  }
  const speech = json["speech"];
  if (speech !== undefined && (!Array.isArray(speech) || !speech.every(isMockSpeech))) {
    throw fixtureError("$.speech", "an array of {text, language?}, {cancelled: true} or {error}");
  }
  const media = json["media"];
  if (media !== undefined) {
    if (!isPlainObject(media)) {
      throw fixtureError("$.media", "an object of photos");
    }
    for (const [id, photo] of Object.entries(media)) {
      if (
        !isPlainObject(photo) ||
        typeof photo["data"] !== "string" ||
        typeof photo["width"] !== "number" ||
        typeof photo["height"] !== "number"
      ) {
        throw fixtureError(`$.media["${id}"]`, "{data, width, height}");
      }
    }
  }
  const stored = json["files"];
  if (stored !== undefined) {
    if (!isPlainObject(stored)) {
      throw fixtureError("$.files", "an object of files");
    }
    for (const [id, file] of Object.entries(stored)) {
      if (
        !isPlainObject(file) ||
        typeof file["name"] !== "string" ||
        typeof file["bytes"] !== "number" ||
        typeof file["mime"] !== "string" ||
        (file["status"] !== undefined && !["pending", "clean", "infected"].includes(file["status"] as string))
      ) {
        throw fixtureError(`$.files["${id}"]`, "{name, bytes, mime, status?}");
      }
    }
  }
  return json;
}
