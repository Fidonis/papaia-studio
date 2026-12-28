/**
 * HTTP client for the control-plane API and the gateway.
 *
 * Every request:
 *
 * - stays on the shell origin (`credentials: same-origin`, `mode: same-origin`),
 *   so the HttpOnly session cookie is the only credential and no IdP token ever
 *   reaches the browser (spec §4);
 * - refuses redirects: a redirect is a login page or a proxy fault, never an
 *   API answer, and following it would hide an expired session;
 * - sends the double-submit CSRF header on state-changing methods;
 * - sends an `Idempotency-Key` on POST so that a retried request after a
 *   network error cannot create a second release, kill switch or erasure;
 * - turns RFC 9457 problem documents, and the gateway's `{ ok: false, error }`
 *   envelopes, into {@link ApiError}. The gateway answers some policy denials
 *   with HTTP 200 and an error envelope (PROTOCOL.md section 5); treating such
 *   a body as data would show a denial as an empty result.
 */
import { CSRF_HEADER } from "@papaia-studio/sdk/bridge";

import { KIT_TIMING } from "../i18n/kit";

/** RFC 9457 problem document as returned by the control plane. */
export interface Problem {
  readonly type?: string;
  readonly title?: string;
  readonly status?: number;
  readonly detail?: string;
  readonly instance?: string;
  /** Stable reason code, e.g. `separation_of_duties` or a `policy.*` key suffix. */
  readonly code?: string;
  /** i18n key for a plain-language message (`policy.*` or `check.*`). */
  readonly message_key?: string;
  /** Support code for the helpdesk; no personal data. */
  readonly support_code?: string;
  /** Core reason code of a policy denial (control plane). */
  readonly reason_code?: string;
  /** Every reason code of a gateway denial (core rule first, then information-flow reasons). */
  readonly reason_codes?: readonly string[];
  /** Id of the gateway decision-log record; users may quote it in a problem report. */
  readonly decision_id?: string;
  /** Same-origin sign-in URL when the action needs a fresh sign-in (`step_up_required`). */
  readonly step_up_url?: string;
  /** Maximum sign-in age in seconds for a step-up. */
  readonly max_age?: number;
  /** Seconds to wait before retrying (rate limits). */
  readonly retry_after?: number;
  /**
   * Names of the request fields that failed schema validation
   * (`validation_failed`), taken from the last part of each error's `loc`.
   * The server's English `msg` is never kept.
   */
  readonly invalid_fields?: readonly string[];
  /** The way back to papaia Data with a refused handover (`https:` only, S-15). */
  readonly return_url?: string;
  /** Module code of the shared error table (`STUDIO-SOURCE-004`, `PK-AUTH-001` ...). */
  readonly module_code?: string;
  /**
   * Correlation id of the failed request: the id the operators find in the
   * logs and audit rows. Taken from the response header, else from the body,
   * else the id the console sent.
   */
  readonly correlation_id?: string;
}

/** Problem code of a read the console gave up after the kit's abort time (pattern 7). */
export const LOAD_TIMEOUT_CODE = "load_timeout";

/** Header of the correlation id (kit `papaia_kit.correlation`). */
export const CORRELATION_HEADER = "X-Papaia-Correlation-Id";
/** Marks a read nobody caused. */
export const BACKGROUND_HEADER = "X-Papaia-Studio-Background";
/** Kit rule for a correlation id: 1 to 64 characters out of letters, digits and `-`. */
const CORRELATION_ID = /^[A-Za-z0-9-]{1,64}$/u;
/** Kit rule for a module code: `<MODULE>-<AREA>-<NR>` with a known module, at most 64 characters. */
const MODULE_CODE = /^(?:PK|FLOW|DATA|STUDIO|ASSIST|ME|CONNECT|WORK|MCP)(?:-[A-Z0-9]{1,24}){1,5}$/u;

/** A failed API call. `messageKey` is safe to show; `problem.detail` is not localised. */
export class ApiError extends Error {
  override readonly name = "ApiError";

  constructor(
    readonly status: number,
    readonly problem: Problem,
  ) {
    super(problem.title ?? `HTTP ${String(status)}`);
  }

  /** Stable code, falling back to a status-derived one. */
  get code(): string {
    if (this.problem.code !== undefined) {
      return this.problem.code;
    }
    return statusCode(this.status);
  }

  /** i18n key for the user-facing message. */
  get messageKey(): string | undefined {
    return this.problem.message_key;
  }

  /** Every reason code the server named, most specific first; never empty. */
  get reasonCodes(): readonly string[] {
    const codes = [...(this.problem.reason_codes ?? [])];
    if (this.problem.reason_code !== undefined && !codes.includes(this.problem.reason_code)) {
      codes.unshift(this.problem.reason_code);
    }
    return codes.length > 0 ? codes : [this.code];
  }

  /** Module code of the shared error table, if the server named one. */
  get moduleCode(): string | undefined {
    return this.problem.module_code;
  }

  /** The id the operators find in the logs for this failure. */
  get correlationId(): string | undefined {
    return this.problem.correlation_id;
  }

  /** True when the server asks for a fresh interactive sign-in before retrying. */
  get stepUpRequired(): boolean {
    return this.problem.code === "step_up_required";
  }
}

function statusCode(status: number): string {
  switch (status) {
    case 0:
      return "network";
    case 401:
      return "session_expired";
    case 403:
      return "forbidden";
    case 404:
      return "not_found";
    case 409:
      return "conflict";
    case 413:
      return "payload_too_large";
    case 422:
      return "invalid";
    case 429:
      return "rate_limited";
    default:
      return status >= 500 ? "server" : "request";
  }
}

/** Query parameters; `undefined`, `null` and empty strings are omitted. */
export type Query = Readonly<Record<string, string | number | boolean | null | undefined>>;

export interface RequestOptions {
  readonly query?: Query;
  readonly body?: unknown;
  /**
   * Multipart body (bundle import, M5). Sent as-is: the browser sets the
   * `Content-Type` with its boundary, so the client must not set one.
   */
  readonly form?: FormData;
  /** Raw body with an explicit media type (photo upload, S6). */
  readonly raw?: { readonly data: Blob; readonly type: string };
  /** Extra headers (for example the frame binding of an upload); cannot override the ones set here. */
  readonly headers?: Readonly<Record<string, string>>;
  readonly signal?: AbortSignal;
  /** Overrides the generated idempotency key, e.g. to reuse one across retries. */
  readonly idempotencyKey?: string;
}

export interface ApiClientOptions {
  /** Base path on the shell origin, e.g. `/api/v1`. */
  readonly baseUrl: string;
  /** Current CSRF token. */
  readonly csrfToken: () => string | undefined;
  readonly fetch?: typeof fetch;
  /** Called on every 401 so that the shell can show the sign-in screen. */
  readonly onUnauthorized?: () => void;
  /** Source of idempotency keys; defaults to `crypto.randomUUID`. */
  readonly newKey?: () => string;
  /** Source of correlation ids; defaults to `crypto.randomUUID`. */
  readonly newCorrelationId?: () => string;
  /** Whether somebody uses the page; reads sent while nobody does do not renew the session (ADR-0111). */
  readonly inUse?: () => boolean;
}

const UNSAFE = new Set(["POST", "PUT", "PATCH", "DELETE"]);

/**
 * Builds a path from a template, percent-encoding every interpolated value so
 * that an identifier can never add path segments or a query.
 *
 * @example path`apps/${id}/commits/${commitId}`
 */
export function path(strings: TemplateStringsArray, ...values: readonly (string | number)[]): string {
  return strings.reduce((acc, part, index) => {
    const value = index < values.length ? encodeURIComponent(String(values[index])) : "";
    return acc + part + value;
  }, "");
}

/** Serialises a query, skipping empty values. */
export function toSearch(query: Query | undefined): string {
  if (query === undefined) {
    return "";
  }
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) {
    if (value !== undefined && value !== null && value !== "") {
      params.set(key, String(value));
    }
  }
  const text = params.toString();
  return text === "" ? "" : `?${text}`;
}

const PROBLEM_STRINGS = [
  "type",
  "title",
  "detail",
  "instance",
  "code",
  "message_key",
  "support_code",
  "reason_code",
  "decision_id",
  "step_up_url",
  "return_url",
] as const;
const PROBLEM_NUMBERS = ["max_age", "retry_after"] as const;
const MAX_PROBLEM_FIELD = 1000;
const MAX_REASON_CODES = 16;
const REASON_CODE = /^[a-z][a-z0-9_.]{0,79}$/u;

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

/**
 * Keeps only well-typed RFC 9457 fields. A proxy error page or a malformed
 * body must never inject arbitrary values into the UI, so strings are length
 * capped, reason codes must look like codes and a step-up URL must stay on
 * the shell origin.
 *
 * Accepts the gateway's error envelope (`{ ok: false, error: {...} }`) too.
 */
export function parseProblem(body: unknown, status: number): Problem {
  const problem: Record<string, string | number | readonly string[]> = { status };
  const record = isRecord(body) && body["ok"] === false && isRecord(body["error"]) ? body["error"] : body;
  if (isRecord(record)) {
    for (const key of PROBLEM_STRINGS) {
      const value = record[key];
      if (typeof value === "string" && value.length <= MAX_PROBLEM_FIELD) {
        problem[key] = value;
      }
    }
    for (const key of PROBLEM_NUMBERS) {
      const value = record[key];
      if (typeof value === "number" && Number.isFinite(value) && value >= 0) {
        problem[key] = value;
      }
    }
    const codes = record["reason_codes"];
    if (Array.isArray(codes)) {
      problem["reason_codes"] = codes
        .filter((c): c is string => typeof c === "string" && REASON_CODE.test(c))
        .slice(0, MAX_REASON_CODES);
    }
    const errors = record["errors"];
    if (Array.isArray(errors)) {
      problem["invalid_fields"] = errors
        .map((e) => (isRecord(e) && Array.isArray(e["loc"]) ? (e["loc"] as unknown[]).at(-1) : undefined))
        .filter((f): f is string => typeof f === "string" && REASON_CODE.test(f))
        .slice(0, MAX_REASON_CODES);
    }
    for (const [key, rule] of [["module_code", MODULE_CODE], ["correlation_id", CORRELATION_ID]] as const) {
      const value = record[key];
      if (typeof value === "string" && rule.test(value)) {
        problem[key] = value;
      }
    }
    const back = problem["return_url"];
    if (typeof back === "string" && !back.startsWith("https://")) {
      delete problem["return_url"];
    }
    const stepUp = problem["step_up_url"];
    if (typeof stepUp === "string" && !(stepUp.startsWith("/") && !stepUp.startsWith("//"))) {
      delete problem["step_up_url"];
    }
  }
  return problem;
}

/** Status for a gateway error envelope that arrived with HTTP 200. */
function envelopeStatus(code: string | undefined): number {
  switch (code) {
    case "not_found":
      return 404;
    case "rate_limited":
    case "quota_exceeded":
      return 429;
    case "invalid_params":
      return 422;
    case "unavailable":
      return 503;
    case "internal":
      return 500;
    case "conflict":
      return 409;
    default:
      return 403;
  }
}

async function readProblem(response: Response, sent: string): Promise<Problem> {
  const type = (response.headers.get("Content-Type") ?? "").toLowerCase();
  let problem: Problem = { status: response.status };
  if (type.startsWith("application/problem+json") || type.startsWith("application/json")) {
    try {
      problem = parseProblem(await response.json(), response.status);
    } catch {
      // Keep the status-only problem.
    }
  }
  return { ...problem, correlation_id: answeredCorrelationId(response) ?? problem.correlation_id ?? sent };
}

/** The correlation id the server echoed, if it follows the kit rule. */
function answeredCorrelationId(response: Response): string | undefined {
  const value = response.headers.get(CORRELATION_HEADER);
  return value !== null && CORRELATION_ID.test(value) ? value : undefined;
}

/** Typed JSON client. One instance per session. */
export class ApiClient {
  private readonly doFetch: typeof fetch;
  private readonly newKey: () => string;
  private readonly newCorrelationId: () => string;

  constructor(private readonly options: ApiClientOptions) {
    this.doFetch = options.fetch ?? globalThis.fetch.bind(globalThis);
    this.newKey = options.newKey ?? (() => crypto.randomUUID());
    this.newCorrelationId = options.newCorrelationId ?? (() => crypto.randomUUID());
  }

  /** Absolute path for links (downloads) that the browser fetches itself. */
  url(relative: string, query?: Query): string {
    return `${this.options.baseUrl}/${relative}${toSearch(query)}`;
  }

  get<T>(relative: string, options?: RequestOptions): Promise<T> {
    return this.request<T>("GET", relative, options);
  }

  post<T>(relative: string, options?: RequestOptions): Promise<T> {
    return this.request<T>("POST", relative, options);
  }

  put<T>(relative: string, options?: RequestOptions): Promise<T> {
    return this.request<T>("PUT", relative, options);
  }

  delete<T>(relative: string, options?: RequestOptions): Promise<T> {
    return this.request<T>("DELETE", relative, options);
  }

  /** Sends one request. Resolves with the parsed body (or `undefined` for 204). */
  async request<T>(method: string, relative: string, options: RequestOptions = {}): Promise<T> {
    const headers: Record<string, string> = { ...options.headers, Accept: "application/json, application/problem+json" };
    if (options.body !== undefined) {
      headers["Content-Type"] = "application/json";
    } else if (options.raw !== undefined) {
      headers["Content-Type"] = options.raw.type;
    }
    if (UNSAFE.has(method)) {
      const token = this.options.csrfToken();
      if (token !== undefined && token !== "") {
        headers[CSRF_HEADER] = token;
      }
    }
    if (method === "GET" && this.options.inUse?.() === false) {
      headers[BACKGROUND_HEADER] = "1";
    }
    if (method === "POST") {
      headers["Idempotency-Key"] = options.idempotencyKey ?? this.newKey();
    }
    // One id per request: the gateway keeps a valid one, writes it into the
    // audit rows and logs of the request and echoes it; a failure shows it.
    const correlationId = this.newCorrelationId();
    headers[CORRELATION_HEADER] = correlationId;

    let response: Response;
    try {
      const init: RequestInit = {
        method,
        headers,
        credentials: "same-origin",
        mode: "same-origin",
        cache: "no-store",
        redirect: "error",
      };
      if (options.body !== undefined) {
        init.body = JSON.stringify(options.body);
      } else if (options.form !== undefined) {
        init.body = options.form;
      } else if (options.raw !== undefined) {
        init.body = options.raw.data;
      }
      // A read that does not answer is given up after the kit's abort time
      // (pattern 7: no endless loading). Writes run as long as they need.
      const timeout = method === "GET" ? new AbortController() : null;
      const caller = options.signal;
      const stopFollowing = (): void => {
        timeout?.abort();
      };
      if (timeout !== null) {
        caller?.addEventListener("abort", stopFollowing, { once: true });
        init.signal = timeout.signal;
      } else if (caller !== undefined) {
        init.signal = caller;
      }
      const timer = timeout === null ? undefined : setTimeout(() => {
        timeout.abort();
      }, KIT_TIMING.abortAfterMs);
      try {
        const sent = this.doFetch(this.url(relative, options.query), init);
        response = await (timeout === null
          ? sent
          : Promise.race([
              sent,
              new Promise<never>((_resolve, reject) => {
                timeout.signal.addEventListener("abort", () => {
                  reject(new DOMException("aborted", "AbortError"));
                });
              }),
            ]));
      } finally {
        clearTimeout(timer);
        caller?.removeEventListener("abort", stopFollowing);
      }
    } catch (error) {
      if (options.signal?.aborted === true) {
        throw error;
      }
      if (method === "GET" && error instanceof DOMException && error.name === "AbortError") {
        throw new ApiError(0, { status: 0, code: LOAD_TIMEOUT_CODE, correlation_id: correlationId });
      }
      throw new ApiError(0, { status: 0, correlation_id: correlationId });
    }

    if (!response.ok) {
      const problem = await readProblem(response, correlationId);
      // A step-up 401 means "sign in again for this action", not "signed out":
      // the session stays valid for everything else.
      if (response.status === 401 && problem.code !== "step_up_required") {
        this.options.onUnauthorized?.();
      }
      throw new ApiError(response.status, problem);
    }
    if (response.status === 204) {
      return undefined as T;
    }
    let body: unknown;
    try {
      body = await response.json();
    } catch {
      throw new ApiError(response.status, { status: response.status, code: "protocol_error" });
    }
    if (isRecord(body) && body["ok"] === false && isRecord(body["error"])) {
      const problem = parseProblem(body, response.status);
      const status = envelopeStatus(problem.code);
      const answered = answeredCorrelationId(response) ?? problem.correlation_id ?? correlationId;
      throw new ApiError(status, { ...problem, status, correlation_id: answered });
    }
    return body as T;
  }
}

/** Reads a cookie value by name (the gateway's readable CSRF cookie). */
export function readCookie(name: string, cookieString: string = document.cookie): string | undefined {
  for (const part of cookieString.split(";")) {
    const index = part.indexOf("=");
    if (index === -1) {
      continue;
    }
    if (part.slice(0, index).trim() === name) {
      try {
        return decodeURIComponent(part.slice(index + 1).trim());
      } catch {
        return undefined;
      }
    }
  }
  return undefined;
}
