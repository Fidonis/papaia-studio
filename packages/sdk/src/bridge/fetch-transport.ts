/**
 * Production transport: forwards bridge calls to the gateway SDK endpoint
 * (`POST /gw/v1/rpc`, spec §9) with the session cookie and the CSRF header.
 */
import { errorPayload } from "../errors.js";
import { ERROR_CODES, PROTOCOL_VERSION, isPlainObject, parseRpcResponse, type RpcResponse } from "../protocol.js";
import type { BridgeTransport, GatewayCall } from "./types.js";
import { parseConfirmation, parseReceipt, type TransportResponse } from "./write.js";

/** Name of the double-submit CSRF header (spec §4). */
export const CSRF_HEADER = "X-Papaia-Studio-CSRF";

/** Default gateway endpoint, relative to the shell origin. */
export const DEFAULT_RPC_ENDPOINT = "/gw/v1/rpc";

/** Options for {@link createFetchTransport}. */
export interface FetchTransportOptions {
  /** Endpoint URL. Must be same-origin with the shell. Default `/gw/v1/rpc`. */
  readonly endpoint?: string;
  /**
   * CSRF token, or a function returning the current one. A function is preferred
   * because the token can rotate when the session is renewed.
   */
  readonly csrfToken: string | (() => string);
  /** `fetch` implementation; defaults to the global one. */
  readonly fetch?: typeof fetch;
  /**
   * Frame token of the mounted app iframe (`POST /gw/v1/frames`, ADR-0020).
   * The function is awaited before every call and should return the same
   * memoised promise for the whole life of one iframe document. When it
   * rejects, every call fails with `unavailable`: falling back to a call
   * without a frame, or creating a second frame for the same document, would
   * let the app shed the information-flow label it has collected.
   */
  readonly frame?: () => Promise<string>;
}

/**
 * Parses a `Retry-After` header (delta seconds or HTTP date) into seconds.
 *
 * @returns `undefined` when the header is absent or malformed.
 */
export function parseRetryAfter(header: string | null, now: number = Date.now()): number | undefined {
  if (header === null || header.trim() === "") {
    return undefined;
  }
  const trimmed = header.trim();
  if (/^\d+$/.test(trimmed)) {
    return Number(trimmed);
  }
  const date = Date.parse(trimmed);
  return Number.isNaN(date) ? undefined : Math.max(0, Math.ceil((date - now) / 1000));
}

function failure(code: string, retryAfter?: number): RpcResponse {
  return { ok: false, error: errorPayload(code, retryAfter) };
}

function statusFailure(response: Response): RpcResponse {
  switch (response.status) {
    case 401:
      return failure(ERROR_CODES.sessionExpired);
    // The gateway answers 403 only for a failed CSRF or origin check.
    case 403:
      return failure(ERROR_CODES.csrfFailed);
    case 413:
      return failure(ERROR_CODES.payloadTooLarge);
    case 429:
      return failure(ERROR_CODES.rateLimited, parseRetryAfter(response.headers.get("Retry-After")) ?? 1);
    // Fail-closed states (stale kill switches, unreachable control plane).
    case 503:
      return failure(ERROR_CODES.unavailable, parseRetryAfter(response.headers.get("Retry-After")));
    default:
      return failure(ERROR_CODES.transportError);
  }
}

/**
 * Builds the JSON body for the gateway.
 *
 * `app_id`, `app_slug` and `version` come from the shell's `AppContext`, which the
 * bridge sets when it creates the call. They are placed beside, never inside,
 * `params`, so an app cannot influence them.
 */
export function buildRpcBody(call: GatewayCall, frame?: string): string {
  return JSON.stringify({
    v: PROTOCOL_VERSION,
    id: call.id,
    app_id: call.app.appId,
    app_slug: call.app.appSlug,
    version: call.app.version,
    method: call.method,
    params: call.params,
    // The frame token is shell state, like the app context: never from the app.
    ...(frame === undefined ? {} : { frame }),
    // So is the confirmation of a write (S-04 no. 3).
    ...(call.confirm === undefined ? {} : { confirm: call.confirm }),
  });
}

/** Adds the shell-only parts of a write (confirmation request, receipt) to `parsed`. */
function withWriteParts(parsed: RpcResponse, body: unknown): TransportResponse {
  if (!isPlainObject(body)) return parsed;
  if (parsed.ok) {
    const receipt = body["receipt"] === undefined ? undefined : parseReceipt(body["receipt"]);
    return receipt === undefined ? parsed : { ...parsed, receipt };
  }
  const error = body["error"];
  if (parsed.error.code !== ERROR_CODES.confirmationRequired || !isPlainObject(error)) return parsed;
  const confirmation = parseConfirmation(error["confirmation"]);
  return confirmation === undefined ? parsed : { ...parsed, confirmation };
}

/** Creates the production transport. */
export function createFetchTransport(options: FetchTransportOptions): BridgeTransport {
  const endpoint = options.endpoint ?? DEFAULT_RPC_ENDPOINT;
  const doFetch = options.fetch ?? globalThis.fetch.bind(globalThis);
  const token = typeof options.csrfToken === "function" ? options.csrfToken : () => options.csrfToken as string;

  return {
    async call(call: GatewayCall, signal: AbortSignal): Promise<TransportResponse> {
      let frame: string | undefined;
      if (options.frame !== undefined) {
        try {
          frame = await options.frame();
        } catch {
          return failure(ERROR_CODES.unavailable);
        }
      }
      let response: Response;
      try {
        response = await doFetch(endpoint, {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            Accept: "application/json",
            [CSRF_HEADER]: token(),
          },
          body: buildRpcBody(call, frame),
          credentials: "same-origin",
          mode: "same-origin",
          cache: "no-store",
          // A redirect here would be a login page or a misconfigured proxy, never
          // a valid RPC answer.
          redirect: "error",
          signal,
        });
      } catch (error) {
        if (signal.aborted) {
          throw error;
        }
        return failure(ERROR_CODES.transportError);
      }

      const contentType = response.headers.get("Content-Type") ?? "";
      if (contentType.toLowerCase().startsWith("application/json")) {
        let body: unknown;
        try {
          body = await response.json();
        } catch {
          return response.ok ? failure(ERROR_CODES.protocolError) : statusFailure(response);
        }
        const parsed = parseRpcResponse(body);
        if (parsed !== undefined) {
          // A 429 envelope without retry_after still gets the header value.
          if (!parsed.ok && parsed.error.retry_after === undefined && response.status === 429) {
            const retry = parseRetryAfter(response.headers.get("Retry-After"));
            return retry === undefined ? parsed : { ok: false, error: { ...parsed.error, retry_after: retry } };
          }
          return withWriteParts(parsed, body);
        }
      }
      return response.ok ? failure(ERROR_CODES.protocolError) : statusFailure(response);
    },
  };
}
