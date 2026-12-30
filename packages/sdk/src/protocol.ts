/**
 * Wire protocol shared by the in-app client and the shell-side bridge.
 *
 * This module is the single source of truth for message shapes, method names and
 * error codes. `PROTOCOL.md` documents the same contract in prose for implementers
 * in other languages; both must change together.
 *
 * Everything here is plain data plus small type guards. Guards are deliberately
 * strict because messages cross a trust boundary in both directions: the shell must
 * not trust the app, and the app should not crash on unexpected input from a newer
 * shell.
 */

/** Current protocol major version spoken by this package. */
export const PROTOCOL_VERSION = 1;

/**
 * Protocol versions this package can speak, newest first.
 *
 * The compatibility rule is N-1: a shell supports the current and the previous major
 * version. Version 1 has no predecessor, so the list contains a single entry.
 */
export const SUPPORTED_PROTOCOLS: readonly number[] = [1];

/** Namespace marker present on every message, used to ignore unrelated traffic. */
export const NAMESPACE = "papaia-studio";

/** Methods that the bridge forwards to the gateway (`POST /gw/v1/rpc`). */
export const GATEWAY_METHODS = [
  "data.call",
  "data.view",
  "data.metric",
  "llm.chat",
  "store.query",
  "store.aggregate",
  "store.insert",
  "store.update",
  "store.delete",
  "store.assign",
  "store.assignees",
  "store.assignments",
  "export.create",
  "user.me",
  "app.info",
  "media.read",
  "files.info",
  "files.open",
  "document.read",
  "egress.send",
  "flow.run",
  "flow.runs",
  "flow.submit",
  "flow.entries",
  "task.context",
  "task.complete",
] as const;

/** Methods that the bridge handles in the shell itself without a gateway round trip. */
export const SHELL_METHODS = [
  "ui.copy",
  "ui.notify",
  "ui.setTitle",
  "ui.navigate",
  "ui.openLink",
  "ui.speak",
  "media.capture",
  "media.document",
  "media.listen",
  "files.pick",
] as const;

/** A method the gateway answers. */
export type GatewayMethod = (typeof GATEWAY_METHODS)[number];
/** A method the shell answers locally. */
export type ShellMethod = (typeof SHELL_METHODS)[number];
/** Every method defined by protocol v1. */
export type Method = GatewayMethod | ShellMethod;

/** All protocol v1 methods. Anything else is rejected with `method_not_allowed`. */
export const ALL_METHODS: readonly Method[] = [...GATEWAY_METHODS, ...SHELL_METHODS];

/**
 * Error codes defined by protocol v1.
 *
 * Policy codes mirror the gateway's `reason_code` values (spec §5.3) so that the SDK
 * can map them to typed errors. Bridge codes are produced by the shell or the client
 * without involving the gateway.
 */
export const ERROR_CODES = {
  // Policy decisions (gateway).
  killed: "killed",
  undeclared: "undeclared",
  unapproved: "unapproved",
  userForbidden: "user_forbidden",
  authorCeiling: "author_ceiling",
  dataClass: "data_class",
  constraint: "constraint",
  /** No grant of the app table allows this operation to the user (table rights per role). */
  forbiddenOrNotFound: "forbidden_or_not_found",
  schemaDrift: "schema_drift",
  /** The platform service behind a connector is no longer offered (fail closed). */
  sourceMissing: "source_missing",
  rateLimited: "rate_limited",
  quotaExceeded: "quota_exceeded",
  // Request problems (gateway or bridge).
  invalidParams: "invalid_params",
  notFound: "not_found",
  conflict: "conflict",
  sessionExpired: "session_expired",
  /** The shell's double-submit token did not match (the shell reloads its session). */
  csrfFailed: "csrf_failed",
  /** An effect was not confirmed in the shell's dialog; nothing was written or sent. */
  confirmationRequired: "confirmation_required",
  /** The platform is temporarily unable to decide (fail closed); retry after `retry_after`. */
  unavailable: "unavailable",
  // Bridge and transport problems.
  methodNotAllowed: "method_not_allowed",
  payloadTooLarge: "payload_too_large",
  unsupported: "unsupported",
  timeout: "timeout",
  cancelled: "cancelled",
  /** The person closed the shell's dialog without a photo, a file or a spoken text (`media.capture`, `media.document`, `media.listen`, `files.pick`). */
  mediaCancelled: "media_cancelled",
  notEmbedded: "not_embedded",
  protocolError: "protocol_error",
  transportError: "transport_error",
  internal: "internal",
} as const;

/**
 * Message key of the `unsupported` answer to `media.listen` when the platform has
 * no speech recognition set up. Apps then offer typing instead of the microphone.
 */
export const SPEECH_NOT_SET_UP_KEY = "error.speech_not_set_up";

/** Message key of the refusal of `document.read` when no backend of the model reads images (ADR-0103). */
export const NO_IMAGE_MODEL_KEY = "gateway.document_no_image_model";

/** Any error code defined by protocol v1. Receivers must tolerate unknown codes. */
export type ErrorCode = (typeof ERROR_CODES)[keyof typeof ERROR_CODES];

/**
 * A rule an entry of the call broke, as papaia Flow found it. `field` is a name
 * the app sent or the form of its task has; it is empty for a rule about the
 * whole input or about a field the app did not send.
 */
export interface FieldError {
  readonly field: string;
  /** One of `required`, `type`, `range`, `length`, `date`, `choice`, `unknown`, `invalid`. */
  readonly rule: string;
  readonly min?: number;
  readonly max?: number;
}

/** Field errors carried by one answer at most. */
const MAX_FIELD_ERRORS = 50;
const FIELD_RULES: ReadonlySet<string> = new Set(["required", "type", "range", "length", "date", "choice", "unknown", "invalid"]);

/** Error payload carried in a failed response. */
export interface RpcErrorPayload {
  /** Machine-readable code; unknown codes must be treated as a generic failure. */
  readonly code: string;
  /** i18n key for a plain-language message. Never contains resource names. */
  readonly message_key: string;
  /** Seconds after which a retry may succeed (rate limits, quotas). */
  readonly retry_after?: number;
  /** Entries that broke a rule (additive; absent from older gateways and shells). */
  readonly fields?: readonly FieldError[];
}

/** Response envelope used both by the gateway and on the port. */
export type RpcResponse =
  | { readonly ok: true; readonly result: unknown }
  | { readonly ok: false; readonly error: RpcErrorPayload };

// ---------------------------------------------------------------------------
// Window-level handshake (app -> shell, via window.parent.postMessage)
// ---------------------------------------------------------------------------

/** First and only window-level message: the app offers a port and its protocol versions. */
export interface HelloMessage {
  readonly ns: typeof NAMESPACE;
  readonly type: "hello";
  /** Protocol versions the app can speak. */
  readonly protocols: readonly number[];
  /** SDK package version, informational only. */
  readonly sdk: string;
  /**
   * Frame nonce: the value the shell put into the iframe's `name` as `ty:<nonce>`.
   * Shells that set a nonce accept only hellos that carry it.
   */
  readonly nonce?: string;
  /**
   * `<tenant>/<digest>` of the document that sent the hello, as read by the
   * platform prelude from the real location. Shells that know the bundle they
   * framed accept only a hello for that bundle.
   */
  readonly bundle?: string;
}

/**
 * APIs the platform prelude disables and reports. A closed vocabulary: the
 * bridge drops reports naming anything else, so a report never carries app data.
 * Kept in sync with `papaia_studio_core.checks.runtime.REPORTED_APIS` by a test.
 */
export const BLOCKED_APIS = [
  "fetch",
  "XMLHttpRequest",
  "WebSocket",
  "WebSocketStream",
  "EventSource",
  "WebTransport",
  "RTCPeerConnection",
  "webkitRTCPeerConnection",
  "mozRTCPeerConnection",
  "RTCDataChannel",
  "RTCRtpSender",
  "RTCRtpReceiver",
  "RTCIceTransport",
  "RTCSctpTransport",
  "RTCDtlsTransport",
  "Worker",
  "SharedWorker",
  "BroadcastChannel",
  "PresentationRequest",
  "PaymentRequest",
  "Notification",
  "open",
  "print",
  "sendBeacon",
  "serviceWorker",
  "mediaDevices",
  "clipboard",
  "share",
  "registerProtocolHandler",
  "nested-frame",
  "setHTMLUnsafe",
  "parseHTMLUnsafe",
  "document.write",
  "document.open",
  "execCommand",
  "navigation",
  "csp.default-src",
  "csp.connect-src",
  "csp.img-src",
  "csp.media-src",
  "csp.font-src",
  "csp.style-src",
  "csp.style-src-elem",
  "csp.style-src-attr",
  "csp.script-src",
  "csp.script-src-elem",
  "csp.script-src-attr",
  "csp.frame-src",
  "csp.child-src",
  "csp.worker-src",
  "csp.object-src",
  "csp.manifest-src",
  "csp.form-action",
  "csp.base-uri",
  "csp.trusted-types",
  "csp.require-trusted-types-for",
] as const;

/** An API name the prelude may report. */
export type BlockedApi = (typeof BLOCKED_APIS)[number];

/**
 * Window-level report from the platform prelude: app code tried a blocked API.
 * Sent with the shell origin as target origin, never `"*"`.
 */
export interface ReportMessage {
  readonly ns: typeof NAMESPACE;
  readonly type: "report";
  readonly kind: "blocked_api";
  readonly api: BlockedApi;
  readonly nonce: string;
}

// ---------------------------------------------------------------------------
// Port messages
// ---------------------------------------------------------------------------

/** Shell -> app: handshake accepted, the port is live. */
export interface WelcomeMessage {
  readonly ns: typeof NAMESPACE;
  readonly type: "welcome";
  /** Negotiated protocol version. */
  readonly protocol: number;
}

/** Shell -> app: handshake refused (no common protocol version). */
export interface RejectMessage {
  readonly ns: typeof NAMESPACE;
  readonly type: "reject";
  readonly reason: "unsupported_protocol";
  /** Versions the shell supports, so the app can report a useful error. */
  readonly protocols: readonly number[];
}

/** App -> shell: invoke a method. */
export interface RequestMessage {
  readonly ns: typeof NAMESPACE;
  readonly type: "request";
  /** Correlation id, unique among the requests in flight on this port. */
  readonly id: string;
  readonly method: string;
  readonly params: Readonly<Record<string, unknown>>;
}

/** App -> shell: the app no longer needs the result of a request. */
export interface CancelMessage {
  readonly ns: typeof NAMESPACE;
  readonly type: "cancel";
  readonly id: string;
}

/**
 * App -> shell: the person used the app (pointer, key, touch or wheel input).
 *
 * Sent by the platform prelude (or the SDK when no prelude is present) at most
 * once per {@link ACTIVITY_INTERVAL_MS}. It carries nothing and never reaches the
 * gateway: the shell only restarts its idle timer (kiosk sessions), because input
 * inside the sandboxed frame does not reach the shell document.
 */
export interface ActivityMessage {
  readonly ns: typeof NAMESPACE;
  readonly type: "activity";
}

/** Minimum gap between two activity messages from one app document. */
export const ACTIVITY_INTERVAL_MS = 5000;

/** Input events that count as activity inside the app frame. */
export const ACTIVITY_EVENTS = ["pointerdown", "keydown", "touchstart", "wheel"] as const;

/** Shell -> app: final answer to a request. */
export type ResponseMessage = {
  readonly ns: typeof NAMESPACE;
  readonly type: "response";
  readonly id: string;
} & RpcResponse;

/** Shell -> app: partial result of a streaming request, sent before the response. */
export interface ChunkMessage {
  readonly ns: typeof NAMESPACE;
  readonly type: "chunk";
  readonly id: string;
  readonly data: unknown;
}

/** Shell -> app: unsolicited notification. */
export interface EventMessage {
  readonly ns: typeof NAMESPACE;
  readonly type: "event";
  readonly event: ShellEventName;
  readonly data: unknown;
}

/** Events the shell may push to the app. */
export type ShellEventName = "navigate" | "killed";

/** Messages the app may send on the port. */
export type AppPortMessage = RequestMessage | CancelMessage | ActivityMessage;
/** Messages the shell may send on the port. */
export type ShellPortMessage =
  | WelcomeMessage
  | RejectMessage
  | ResponseMessage
  | ChunkMessage
  | EventMessage;

// ---------------------------------------------------------------------------
// Guards
// ---------------------------------------------------------------------------

/** True for non-null, non-array objects whose prototype is Object or null. */
export function isPlainObject(value: unknown): value is Record<string, unknown> {
  if (typeof value !== "object" || value === null || Array.isArray(value)) {
    return false;
  }
  const proto: unknown = Object.getPrototypeOf(value);
  return proto === Object.prototype || proto === null;
}

function hasNamespace(value: unknown): value is Record<string, unknown> {
  return isPlainObject(value) && value["ns"] === NAMESPACE;
}

/** Maximum length of a correlation id; keeps bookkeeping maps bounded. */
export const MAX_ID_LENGTH = 64;

function isId(value: unknown): value is string {
  return typeof value === "string" && value.length > 0 && value.length <= MAX_ID_LENGTH;
}

const NONCE = /^[A-Za-z0-9_-]{16,64}$/u;
const BUNDLE = /^[A-Za-z0-9][A-Za-z0-9_-]{0,63}\/[0-9a-f]{64}$/u;
const BLOCKED_API_SET: ReadonlySet<string> = new Set(BLOCKED_APIS);

/** True for a frame nonce as carried in the frame name (`ty:<nonce>`). */
export function isNonce(value: unknown): value is string {
  return typeof value === "string" && NONCE.test(value);
}

/** Validates a window-level hello message. */
export function isHelloMessage(value: unknown): value is HelloMessage {
  return (
    hasNamespace(value) &&
    value["type"] === "hello" &&
    Array.isArray(value["protocols"]) &&
    value["protocols"].length > 0 &&
    value["protocols"].length <= 16 &&
    value["protocols"].every((p: unknown) => Number.isInteger(p)) &&
    typeof value["sdk"] === "string" &&
    value["sdk"].length <= 64 &&
    (value["nonce"] === undefined || value["nonce"] === "" || isNonce(value["nonce"])) &&
    (value["bundle"] === undefined || value["bundle"] === "" ||
      (typeof value["bundle"] === "string" && BUNDLE.test(value["bundle"])))
  );
}

/** Validates a window-level report of the platform prelude. */
export function parseReportMessage(value: unknown): ReportMessage | undefined {
  if (
    !hasNamespace(value) ||
    value["type"] !== "report" ||
    value["kind"] !== "blocked_api" ||
    typeof value["api"] !== "string" ||
    !BLOCKED_API_SET.has(value["api"]) ||
    !(value["nonce"] === "" || isNonce(value["nonce"]))
  ) {
    return undefined;
  }
  return { ns: NAMESPACE, type: "report", kind: "blocked_api", api: value["api"] as BlockedApi, nonce: value["nonce"] };
}

/** Validates an app-to-shell port message. */
export function parseAppPortMessage(value: unknown): AppPortMessage | undefined {
  if (hasNamespace(value) && value["type"] === "activity") {
    // Rebuilt without any other field: an activity signal carries no data.
    return { ns: NAMESPACE, type: "activity" };
  }
  if (!hasNamespace(value) || !isId(value["id"])) {
    return undefined;
  }
  if (value["type"] === "cancel") {
    return { ns: NAMESPACE, type: "cancel", id: value["id"] };
  }
  if (
    value["type"] === "request" &&
    typeof value["method"] === "string" &&
    isPlainObject(value["params"])
  ) {
    // Re-create the message from known fields only: anything else the app put on
    // the envelope (for example an `app_id`) is dropped here and never seen again.
    return {
      ns: NAMESPACE,
      type: "request",
      id: value["id"],
      method: value["method"],
      params: value["params"],
    };
  }
  return undefined;
}

/** Validates an error payload received from the gateway or the shell. */
export function isRpcErrorPayload(value: unknown): value is RpcErrorPayload {
  if (!isPlainObject(value)) {
    return false;
  }
  const retry = value["retry_after"];
  return (
    typeof value["code"] === "string" &&
    typeof value["message_key"] === "string" &&
    (retry === undefined || (typeof retry === "number" && Number.isFinite(retry) && retry >= 0))
  );
}

/** The well-formed field errors of a payload; anything else is dropped. */
export function fieldErrors(value: unknown): readonly FieldError[] | undefined {
  if (!Array.isArray(value)) return undefined;
  const found: FieldError[] = [];
  for (const item of value.slice(0, MAX_FIELD_ERRORS) as unknown[]) {
    if (!isPlainObject(item)) continue;
    const { field, rule, min, max } = item;
    if (typeof field !== "string" || field.length > 128 || typeof rule !== "string" || !FIELD_RULES.has(rule)) continue;
    found.push({
      field,
      rule,
      ...(typeof min === "number" && Number.isFinite(min) ? { min } : {}),
      ...(typeof max === "number" && Number.isFinite(max) ? { max } : {}),
    });
  }
  return found.length === 0 ? undefined : found;
}

/** Validates a `{ok, result}` / `{ok:false, error}` envelope. */
export function parseRpcResponse(value: unknown): RpcResponse | undefined {
  if (!isPlainObject(value)) {
    return undefined;
  }
  if (value["ok"] === true) {
    return { ok: true, result: value["result"] };
  }
  if (value["ok"] === false && isRpcErrorPayload(value["error"])) {
    const e = value["error"];
    const fields = fieldErrors(e.fields);
    return {
      ok: false,
      error: {
        code: e.code,
        message_key: e.message_key,
        ...(e.retry_after === undefined ? {} : { retry_after: e.retry_after }),
        ...(fields === undefined ? {} : { fields }),
      },
    };
  }
  return undefined;
}

/** Validates a shell-to-app port message. */
export function parseShellPortMessage(value: unknown): ShellPortMessage | undefined {
  if (!hasNamespace(value)) {
    return undefined;
  }
  switch (value["type"]) {
    case "welcome":
      return Number.isInteger(value["protocol"])
        ? { ns: NAMESPACE, type: "welcome", protocol: value["protocol"] as number }
        : undefined;
    case "reject": {
      const protocols = value["protocols"];
      return Array.isArray(protocols) && protocols.every((p: unknown) => Number.isInteger(p))
        ? {
            ns: NAMESPACE,
            type: "reject",
            reason: "unsupported_protocol",
            protocols: protocols as number[],
          }
        : undefined;
    }
    case "response": {
      if (!isId(value["id"])) {
        return undefined;
      }
      const body = parseRpcResponse(value);
      return body === undefined ? undefined : { ns: NAMESPACE, type: "response", id: value["id"], ...body };
    }
    case "chunk":
      return isId(value["id"])
        ? { ns: NAMESPACE, type: "chunk", id: value["id"], data: value["data"] }
        : undefined;
    case "event":
      return value["event"] === "navigate" || value["event"] === "killed"
        ? { ns: NAMESPACE, type: "event", event: value["event"], data: value["data"] }
        : undefined;
    default:
      return undefined;
  }
}

/** Picks the highest protocol version both sides support, if any. */
export function negotiateProtocol(
  offered: readonly number[],
  supported: readonly number[] = SUPPORTED_PROTOCOLS,
): number | undefined {
  const common = offered.filter((v) => supported.includes(v));
  return common.length === 0 ? undefined : Math.max(...common);
}
