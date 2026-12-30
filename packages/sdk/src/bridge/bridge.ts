/**
 * Shell-side bridge between one app iframe and the gateway.
 *
 * Security properties (spec §3, ADR-0003), each covered by a test:
 *
 * 1. Only window messages whose `source` is the iframe's `contentWindow` and whose
 *    `origin` is allowed (default: the opaque origin `"null"`) are considered.
 * 2. Exactly one handshake is accepted per bridge. Later hellos are ignored and
 *    their ports closed, so a script that gains control of the frame later cannot
 *    open a second channel.
 * 3. After the handshake only the dedicated `MessagePort` is used.
 * 4. `app_id`, `app_slug` and `version` are taken from the shell's `AppContext`;
 *    the request envelope is rebuilt from known fields only.
 * 5. Methods outside the allowlist, non-JSON params, params beyond the size limit,
 *    malformed params, duplicate ids and request floods are rejected locally.
 * 6. When the shell knows the frame nonce and the framed bundle, only a hello that
 *    carries both is accepted: the platform prelude sends it before app code runs,
 *    so app code can neither open its own channel nor obtain one after navigating
 *    the frame to another bundle. Mismatching hellos do not use up the handshake.
 * 7. Request ids are never reused (replay window) and requests are rate limited
 *    per frame (token bucket), on top of the concurrency limit.
 * 8. Prelude reports (`blocked_api`) are accepted only from the frame, only with
 *    the frame nonce, only for the closed API vocabulary and at most 64 times.
 * 9. `ui.openLink` is decided by the tenant link policy (`link.ts`); the shell
 *    host shows the decision and opens confirmed links itself.
 * 10. The app navigating its own frame (the shell only ever changes the
 *    fragment) is noticed from the prelude's `navigation` report (sent when the
 *    framed document is unloaded) or from a second document load after the
 *    handshake. The bridge reports `frame_navigation` once and closes the
 *    channel; whatever the frame shows next gets no access to the app's identity.
 * 12. `media.capture` is answered by the shell's own dialog (`host.capturePhoto`);
 *    the app receives only the stored attachment's id and size. Refusal codes
 *    from the host pass only when they belong to the protocol's vocabulary.
 *    `media.document` likewise (`host.captureDocument`), with several pages;
 *    `files.pick` likewise (`host.pickFile`): the shell's file dialog uploads
 *    the file and the app receives the stored attachment's id, name, size,
 *    type and check status. `files.open` hands the file to the person through
 *    the gateway's one-time download (`host.download`), like an export; the
 *    download URL never reaches the app.
 * 14. `media.listen` is answered by the shell's own recording dialog
 *    (`host.listen`); only the recognised text reaches the app. `ui.speak` is a
 *    quiet no-op unless this frame got a text from `media.listen` within the last
 *    60 seconds, so an app cannot talk to people on its own.
 * 13. A writing `data.call`, and every other effect the gateway holds back
 *    after a model answer (ADR-0104), is sent only after the shell's own confirmation
 *    (`host.confirmWrite`, S-04 no. 3): the gateway's first answer carries the
 *    dialog's content and a sealed token, which the bridge keeps; the call is
 *    repeated with the token in the envelope only when the person confirmed.
 *    The token, the receipt and its undo token never reach the app; answers
 *    on the port carry only `ok`, `result` and the error's public fields.
 * 11. Activity signals (`type: "activity"`) and every valid request or cancel on
 *    the port call `host.onActivity` (at most once per second), so the shell's
 *    idle timer sees input inside the sandboxed frame. They never reach the
 *    transport and use no request token.
 */
import { errorPayload } from "../errors.js";
import {
  ALL_METHODS,
  ERROR_CODES,
  GATEWAY_METHODS,
  NAMESPACE,
  SPEECH_NOT_SET_UP_KEY,
  fieldErrors,
  isHelloMessage,
  isPlainObject,
  negotiateProtocol,
  parseAppPortMessage,
  parseReportMessage,
  type BlockedApi,
  type GatewayMethod,
  type Method,
  type RequestMessage,
  type RpcResponse,
  type ShellEventName,
  type ShellMethod,
  type ShellPortMessage,
  SUPPORTED_PROTOCOLS,
} from "../protocol.js";
import type { ExportFormat, FileKind, NotifyLevel, SpeechLanguage } from "../types.js";
import type { Bridge, BridgeHost, BridgeOptions, CapturedAttachment, CaptureOutcome, DocumentOutcome, GatewayCall, ListenOutcome, MessageTarget, PickedFile, PickFileOutcome, SecurityEventKind } from "./types.js";
import { SPEAK_WINDOW_MS } from "./types.js";
import { DENY_ALL_LINKS, evaluateLink } from "./link.js";
import { validateParams } from "./validate.js";
import { shownPart, type TransportResponse, type WriteReceipt } from "./write.js";

const DEFAULT_MAX_PAYLOAD_BYTES = 1024 * 1024;
const DEFAULT_MAX_IN_FLIGHT = 32;
const DEFAULT_TRANSPORT_TIMEOUT_MS = 130_000;
/** Longest wait for one request of an effect; the person's time in the dialog does not count. */
const EFFECT_TIMEOUT_MS = 30_000;
/** A token this close to its end is renewed before it is used (seconds). */
const TOKEN_MARGIN_S = 5;
/** Calls the gateway may answer with a request for the person's confirmation; the same list as its `EFFECT_METHODS`. */
const EFFECT_METHODS: ReadonlySet<string> = new Set<GatewayMethod>(["data.call", "store.insert", "store.update", "store.delete", "store.assign", "egress.send", "flow.submit", "task.complete"]);
const DEFAULT_RATE = { perSecond: 20, burst: 60 } as const;
const DEFAULT_REPLAY_WINDOW = 4096;
const MAX_PRELUDE_REPORTS = 64;
/** Minimum gap between two `onActivity` calls. */
const ACTIVITY_HOST_INTERVAL_MS = 1000;

const GATEWAY_METHOD_SET: ReadonlySet<string> = new Set(GATEWAY_METHODS);
const KNOWN_ERROR_CODES: ReadonlySet<string> = new Set(Object.values(ERROR_CODES));
/** Default longest edge of a captured photo (contract S6). */
const DEFAULT_MAX_EDGE = 2048;
/** Default number of pages of `media.document` (ADR-0103). */
const DEFAULT_DOCUMENT_PAGES = 4;
/** Default longest recording of `media.listen` (ADR-0090). */
const DEFAULT_LISTEN_SECONDS = 15;

/** Message keys of the gateway's own refusals that may reach the app. */
const GATEWAY_KEY = /^gateway\.[a-z][a-z0-9_]{0,63}$/u;

/** Export ids are opaque URL-safe tokens of the gateway (contract S12). */
const EXPORT_ID = /^[A-Za-z0-9_-]{16,128}$/u;

function withoutKey(params: Readonly<Record<string, unknown>>, key: string): Readonly<Record<string, unknown>> {
  return Object.fromEntries(Object.entries(params).filter(([k]) => k !== key));
}

function wirePhoto(p: CapturedAttachment): Readonly<Record<string, unknown>> {
  return { attachment_id: p.attachmentId, width: p.width, height: p.height, bytes: p.bytes, mime: "image/jpeg" };
}

function wireFile(f: PickedFile): Readonly<Record<string, unknown>> {
  return { attachment_id: f.attachmentId, name: f.name, bytes: f.bytes, mime: f.mime, status: f.status };
}

function isGatewayMethod(method: Method): method is GatewayMethod {
  return GATEWAY_METHOD_SET.has(method);
}

function failure(code: string, retryAfter?: number): RpcResponse {
  return { ok: false, error: errorPayload(code, retryAfter) };
}

function defaultWindow(): MessageTarget {
  const w = (globalThis as { window?: MessageTarget }).window;
  if (w === undefined) {
    throw new TypeError("createBridge needs a window; pass options.window outside a browser.");
  }
  return w;
}

/** Byte length of the UTF-8 JSON serialisation, or `undefined` if not serialisable. */
function jsonByteLength(value: unknown): number | undefined {
  try {
    return new TextEncoder().encode(JSON.stringify(value)).byteLength;
  } catch {
    return undefined;
  }
}

/**
 * Creates a bridge for one app iframe.
 *
 * Create it *before* the iframe starts loading and create a new bridge (and a new
 * iframe element) for every app document: the bridge accepts exactly one handshake.
 */
export function createBridge(options: BridgeOptions): Bridge {
  const target = options.window ?? defaultWindow();
  const host: BridgeHost = options.host ?? {};
  const maxPayload = options.maxPayloadBytes ?? DEFAULT_MAX_PAYLOAD_BYTES;
  const maxInFlight = options.maxInFlight ?? DEFAULT_MAX_IN_FLIGHT;
  const allowedOrigins = options.allowedOrigins ?? ["null"];
  const transportTimeout = options.transportTimeoutMs ?? DEFAULT_TRANSPORT_TIMEOUT_MS;
  const allowed: ReadonlySet<Method> = new Set(
    (options.allowedMethods ?? ALL_METHODS).filter((m) => ALL_METHODS.includes(m)),
  );
  // Freeze a private copy: later mutation of the caller's object must not change
  // the identity attached to calls.
  const app = Object.freeze({ ...options.appContext });
  const linkPolicy = options.linkPolicy ?? DENY_ALL_LINKS;
  const rate = options.rateLimit ?? DEFAULT_RATE;
  const replayWindow = options.replayWindow ?? DEFAULT_REPLAY_WINDOW;
  const now = options.now ?? ((): number => Date.now());

  const inFlight = new Map<string, AbortController>();
  /** Ids of completed requests, oldest first (bounded by `replayWindow`). */
  const seenIds = new Set<string>();
  let tokens: number = rate.burst;
  let refilledAt = now();
  let preludeReports = 0;
  let activityAt = Number.NEGATIVE_INFINITY;
  let port: MessagePort | undefined;
  let handshakeDone = false;
  let disposed = false;
  let killedReported = false;
  /** When this frame last got a spoken text; `ui.speak` depends on it. */
  let heardAt = Number.NEGATIVE_INFINITY;
  /** Requests to listen that are open: the microphone may be on. */
  let listening = 0;
  /** Document loads of the frame seen after the handshake. */
  let loadsAfterHandshake = 0;
  let navigated = false;

  const report = (kind: SecurityEventKind, method?: string, extra?: { api?: BlockedApi; host?: string }): void => {
    const known = method !== undefined && (ALL_METHODS as readonly string[]).includes(method);
    try {
      host.onSecurityEvent?.({ kind, ...(known ? { method: method as Method } : {}), ...extra });
    } catch {
      // Reporting must never break the bridge.
    }
  };

  /** Token bucket: true when one more request may pass now. */
  const takeToken = (): boolean => {
    const current = now();
    const elapsed = Math.max(0, current - refilledAt) / 1000;
    refilledAt = current;
    tokens = Math.min(rate.burst, tokens + elapsed * rate.perSecond);
    if (tokens < 1) {
      return false;
    }
    tokens -= 1;
    return true;
  };

  const remember = (id: string): void => {
    seenIds.add(id);
    if (seenIds.size > replayWindow) {
      const oldest = seenIds.values().next();
      if (oldest.done !== true) {
        seenIds.delete(oldest.value);
      }
    }
  };

  const post = (message: ShellPortMessage): void => {
    if (disposed || port === undefined) {
      return;
    }
    try {
      port.postMessage(message);
    } catch {
      // The app side is gone.
    }
  };

  const respond = (id: string, response: RpcResponse): void => {
    // Rebuilt from the public fields only: shell state of a write (tokens,
    // receipts) or any other extra member never reaches the app.
    let body: RpcResponse;
    if (response.ok) {
      body = { ok: true, result: response.result };
    } else {
      const { code, message_key: messageKey, retry_after: retryAfter } = response.error;
      const fields = fieldErrors(response.error.fields);
      body = {
        ok: false,
        error: { code, message_key: messageKey, ...(retryAfter === undefined ? {} : { retry_after: retryAfter }), ...(fields === undefined ? {} : { fields }) },
      };
    }
    post({ ns: NAMESPACE, type: "response", id, ...body });
  };

  const onKilled = (): void => {
    if (killedReported) {
      return;
    }
    killedReported = true;
    post({ ns: NAMESPACE, type: "event", event: "killed", data: null });
    try {
      host.onKilled?.();
    } catch {
      // Host errors must not affect the app channel.
    }
  };

  async function capture(params: Readonly<Record<string, unknown>>, signal: AbortSignal): Promise<RpcResponse> {
    if (host.capturePhoto === undefined) {
      return failure(ERROR_CODES.unsupported);
    }
    const maxEdge = typeof params["max_edge"] === "number" ? params["max_edge"] : DEFAULT_MAX_EDGE;
    const outcome: CaptureOutcome = await host.capturePhoto({ maxEdge }, signal);
    switch (outcome.status) {
      case "captured":
        return { ok: true, result: wirePhoto(outcome.photo) };
      case "cancelled":
        return failure(ERROR_CODES.mediaCancelled);
      case "refused":
        if (outcome.code === ERROR_CODES.killed) {
          onKilled();
        }
        return refusal(outcome);
    }
  }

  async function captureDocument(params: Readonly<Record<string, unknown>>, signal: AbortSignal): Promise<RpcResponse> {
    if (host.captureDocument === undefined) {
      return failure(ERROR_CODES.unsupported);
    }
    const maxEdge = typeof params["max_edge"] === "number" ? params["max_edge"] : DEFAULT_MAX_EDGE;
    const maxPages = typeof params["max_pages"] === "number" ? params["max_pages"] : DEFAULT_DOCUMENT_PAGES;
    const outcome: DocumentOutcome = await host.captureDocument({ maxEdge, maxPages }, signal);
    switch (outcome.status) {
      case "captured":
        return { ok: true, result: { pages: outcome.pages.map(wirePhoto) } };
      case "cancelled":
        return failure(ERROR_CODES.mediaCancelled);
      case "refused":
        if (outcome.code === ERROR_CODES.killed) {
          onKilled();
        }
        return refusal(outcome);
    }
  }

  function refusal(outcome: { readonly code: string; readonly retryAfter?: number; readonly messageKey?: string }): RpcResponse {
    const known = KNOWN_ERROR_CODES.has(outcome.code);
    const response = failure(known ? outcome.code : ERROR_CODES.internal, outcome.retryAfter);
    // The gateway's own reason (for example `gateway.file_unsafe`) tells the app why; nothing else passes.
    if (known && !response.ok && outcome.messageKey !== undefined && GATEWAY_KEY.test(outcome.messageKey)) {
      return { ok: false, error: { ...response.error, message_key: outcome.messageKey } };
    }
    return response;
  }

  async function pickFile(params: Readonly<Record<string, unknown>>, signal: AbortSignal): Promise<RpcResponse> {
    if (host.pickFile === undefined) {
      return failure(ERROR_CODES.unsupported);
    }
    const accept = Array.isArray(params["accept"]) ? (params["accept"] as FileKind[]) : [];
    const outcome: PickFileOutcome = await host.pickFile({ accept }, signal);
    switch (outcome.status) {
      case "picked":
        return { ok: true, result: wireFile(outcome.file) };
      case "cancelled":
        return failure(ERROR_CODES.mediaCancelled);
      case "refused":
        if (outcome.code === ERROR_CODES.killed) {
          onKilled();
        }
        return refusal(outcome);
    }
  }

  async function listen(params: Readonly<Record<string, unknown>>, signal: AbortSignal): Promise<RpcResponse> {
    if (host.listen === undefined) {
      return failure(ERROR_CODES.unsupported);
    }
    const language = params["language"] as SpeechLanguage | undefined;
    const maxSeconds = typeof params["max_seconds"] === "number" ? params["max_seconds"] : DEFAULT_LISTEN_SECONDS;
    listening += 1;
    let outcome: ListenOutcome;
    try {
      outcome = await host.listen({ maxSeconds, ...(language === undefined ? {} : { language }) }, signal);
    } finally {
      listening -= 1;
    }
    switch (outcome.status) {
      case "heard":
        heardAt = now();
        return { ok: true, result: { text: outcome.text, language: outcome.language } };
      case "cancelled":
        return failure(ERROR_CODES.mediaCancelled);
      case "not_set_up":
        return { ok: false, error: { code: ERROR_CODES.unsupported, message_key: SPEECH_NOT_SET_UP_KEY } };
      case "refused":
        if (outcome.code === ERROR_CODES.killed) {
          onKilled();
        }
        return refusal(outcome);
    }
  }

  async function speak(params: Readonly<Record<string, unknown>>, signal: AbortSignal): Promise<RpcResponse> {
    const language = params["language"] as SpeechLanguage | undefined;
    // An open microphone must not hear the device: its words would count as the person's.
    if (host.speak === undefined || killedReported || listening > 0 || now() - heardAt > SPEAK_WINDOW_MS) {
      return { ok: true, result: { spoken: false } };
    }
    const spoken = await host.speak({ text: params["text"] as string, ...(language === undefined ? {} : { language }) }, signal);
    return { ok: true, result: { spoken } };
  }

  async function runShellMethod(method: ShellMethod, params: Readonly<Record<string, unknown>>, signal: AbortSignal): Promise<RpcResponse> {
    switch (method) {
      case "ui.copy":
        if (host.copy === undefined) {
          return failure(ERROR_CODES.unsupported);
        }
        await host.copy(params["text"] as string);
        return { ok: true, result: null };
      case "ui.notify":
        if (host.notify === undefined) {
          return failure(ERROR_CODES.unsupported);
        }
        host.notify({
          message: params["message"] as string,
          level: (params["level"] as NotifyLevel | undefined) ?? "info",
        });
        return { ok: true, result: null };
      case "ui.setTitle":
        if (host.setTitle === undefined) {
          return failure(ERROR_CODES.unsupported);
        }
        host.setTitle((params["title"] as string).trim());
        return { ok: true, result: null };
      case "ui.navigate":
        if (host.navigate === undefined) {
          return failure(ERROR_CODES.unsupported);
        }
        host.navigate(params["path"] as string);
        return { ok: true, result: null };
      case "ui.openLink":
        return openLink(params);
      case "media.capture":
        return capture(params, signal);
      case "media.document":
        return captureDocument(params, signal);
      case "media.listen":
        return listen(params, signal);
      case "files.pick":
        return pickFile(params, signal);
      case "ui.speak":
        return speak(params, signal);
    }
  }

  async function openLink(params: Readonly<Record<string, unknown>>): Promise<RpcResponse> {
    if (host.openLink === undefined) {
      return failure(ERROR_CODES.unsupported);
    }
    const requested = params["url"] as string;
    const reason = params["reason"] as string | undefined;
    const decision = evaluateLink(requested, linkPolicy);
    const opened = await host.openLink({ decision, requested, ...(reason === undefined ? {} : { reason }) });
    const linkHost = decision.host ?? undefined;
    if (decision.decision === "block") {
      report("link_blocked", "ui.openLink", linkHost === undefined ? {} : { host: linkHost });
      return { ok: true, result: { opened: false } };
    }
    if (opened) {
      report("link_opened", "ui.openLink", { host: decision.host });
    }
    return { ok: true, result: { opened: opened } };
  }

  /**
   * Hands a fresh export to the person, or, with `attach`, keeps it for the
   * app's own `egress.send` and returns its id instead (the shell does not
   * download it, because attaching uses the one-time download up). The
   * download URL never reaches the app either way.
   */
  async function deliverExport(response: RpcResponse, attach: boolean): Promise<RpcResponse> {
    if (!response.ok) {
      return response;
    }
    const r = response.result;
    const formats: readonly string[] = ["xlsx", "csv", "pdf"];
    if (
      !isPlainObject(r) ||
      typeof r["download_url"] !== "string" ||
      typeof r["filename"] !== "string" ||
      typeof r["format"] !== "string" ||
      !formats.includes(r["format"]) ||
      typeof r["size"] !== "number"
    ) {
      return failure(ERROR_CODES.protocolError);
    }
    const replaced = r["replaced"];
    const file = { filename: r["filename"], format: r["format"] as ExportFormat, size: r["size"], ...(typeof replaced === "number" ? { replaced } : {}) };
    if (attach) {
      const exportId = r["export_id"];
      if (typeof exportId !== "string" || !EXPORT_ID.test(exportId)) {
        return failure(ERROR_CODES.protocolError);
      }
      return { ok: true, result: { ...file, export_id: exportId } };
    }
    if (host.download === undefined) {
      return failure(ERROR_CODES.unsupported);
    }
    await host.download({ url: r["download_url"], ...file });
    // The download URL is session-bound and useless inside the sandbox; keep it out.
    return { ok: true, result: file };
  }

  /** Hands a stored file to the person (`files.open`); the app learns name, size and type only. */
  async function deliverFile(response: RpcResponse): Promise<RpcResponse> {
    if (!response.ok) {
      return response;
    }
    const r = response.result;
    if (
      !isPlainObject(r) ||
      typeof r["download_url"] !== "string" ||
      typeof r["filename"] !== "string" ||
      typeof r["mime"] !== "string" ||
      typeof r["bytes"] !== "number"
    ) {
      return failure(ERROR_CODES.protocolError);
    }
    if (host.download === undefined) {
      return failure(ERROR_CODES.unsupported);
    }
    await host.download({ url: r["download_url"], filename: r["filename"], format: "file", size: r["bytes"] });
    // The download URL is session-bound and useless inside the sandbox; keep it out.
    return { ok: true, result: { name: r["filename"], bytes: r["bytes"], mime: r["mime"] } };
  }

  /** Undo of a confirmed write: the reversing function with the same arguments. */
  function undoOf(call: GatewayCall, receipt: WriteReceipt): (() => Promise<boolean>) | undefined {
    const undo = receipt.undo;
    if (undo === undefined) return undefined;
    let used = false;
    return async (): Promise<boolean> => {
      if (used || disposed) return false;
      used = true;
      const params = { ...call.params, tool: undo.tool };
      try {
        const response = await options.transport.call(
          { id: `${call.id}-undo`, method: "data.call", params, app, confirm: undo.token },
          AbortSignal.timeout(transportTimeout),
        );
        return response.ok;
      } catch {
        return false;
      }
    };
  }

  /**
   * A call that may write or send: asks the shell's dialog when the gateway
   * says so and repeats the call with the token only after a confirmation.
   *
   * `signal` ends with the app's cancel only: the dialog waits for a person.
   * Each request has a time limit of its own.
   */
  async function effectCall(call: GatewayCall, signal: AbortSignal): Promise<TransportResponse> {
    const limit = call.method === "data.call" ? transportTimeout : Math.min(transportTimeout, EFFECT_TIMEOUT_MS);
    const send = async (confirm?: string): Promise<TransportResponse> => {
      const timeout = AbortSignal.timeout(limit);
      try {
        return await options.transport.call(confirm === undefined ? call : { ...call, confirm }, AbortSignal.any([signal, timeout]));
      } catch (error) {
        if (timeout.aborted && !signal.aborted) return failure(ERROR_CODES.timeout);
        throw error;
      }
    };
    const asked = await send();
    let confirmation = asked.ok ? undefined : asked.confirmation;
    if (confirmation === undefined) {
      return asked;
    }
    const shown = shownPart(confirmation);
    const askedAt = Date.now();
    if (host.confirmWrite === undefined || !(await host.confirmWrite(shown, signal))) {
      // Cancelled (button, Escape, a click beside the dialog): nothing is sent.
      return failure(ERROR_CODES.confirmationRequired);
    }
    if (Date.now() - askedAt > (confirmation.expiresIn - TOKEN_MARGIN_S) * 1000) {
      // Read for longer than the token lives. A new one is taken only for what the person confirmed.
      const renewed = await send();
      confirmation = renewed.ok ? undefined : renewed.confirmation;
      if (confirmation === undefined || JSON.stringify(shownPart(confirmation)) !== JSON.stringify(shown)) {
        return renewed.ok || confirmation === undefined ? renewed : failure(ERROR_CODES.confirmationRequired);
      }
    }
    const response = await send(confirmation.token);
    try {
      if (response.ok && response.receipt !== undefined) {
        const undo = undoOf(call, response.receipt);
        host.onWriteDone?.({
          ...shown,
          executedAt: response.receipt.executedAt,
          id: response.receipt.id,
          ...(undo === undefined || response.receipt.undo === undefined ? {} : { undo, undoSeconds: response.receipt.undo.expiresIn }),
        });
      } else if (!response.ok && response.error.code === "downstream_denied") {
        host.onWriteRefused?.(shown);
      }
    } catch {
      // Host errors must not affect the app channel.
    }
    return response;
  }

  async function runEffect(call: GatewayCall, signal: AbortSignal): Promise<RpcResponse> {
    const response = await effectCall(call, signal);
    if (!response.ok && response.error.code === ERROR_CODES.killed) {
      onKilled();
    }
    return response;
  }

  async function runGatewayMethod(
    requested: GatewayCall,
    signal: AbortSignal,
    id: string,
  ): Promise<RpcResponse> {
    const transport = options.transport;
    const attachExport = requested.method === "export.create" && requested.params["attach"] === true;
    if (((requested.method === "export.create" && !attachExport) || requested.method === "files.open") && host.download === undefined) {
      return failure(ERROR_CODES.unsupported);
    }
    // `attach` is the shell's instruction, not a gateway parameter.
    const call: GatewayCall =
      requested.method === "export.create" ? { ...requested, params: withoutKey(requested.params, "attach") } : requested;
    const streaming = call.method === "llm.chat" && call.params["stream"] === true;
    const onChunk = (data: unknown): void => {
      if (!signal.aborted) {
        post({ ns: NAMESPACE, type: "chunk", id, data });
      }
    };
    let response: RpcResponse;
    if (streaming && transport.stream !== undefined) {
      response = await transport.stream(call, signal, onChunk);
    } else {
      response = await transport.call(call, signal);
      if (streaming && response.ok && isPlainObject(response.result)) {
        const message = response.result["message"];
        if (isPlainObject(message) && typeof message["content"] === "string") {
          onChunk({ delta: message["content"] });
        }
      }
    }
    if (!response.ok && response.error.code === ERROR_CODES.killed) {
      onKilled();
    }
    if (call.method === "files.open") {
      return deliverFile(response);
    }
    return call.method === "export.create" ? deliverExport(response, attachExport) : response;
  }

  async function handleRequest(request: RequestMessage): Promise<void> {
    const { id, method } = request;
    if (inFlight.has(id)) {
      // Answering would settle the *first* request with this id; drop instead.
      report("duplicate_id");
      return;
    }
    if (seenIds.has(id)) {
      // A completed id again: a replayed message. Answering would hand the app a
      // second result under an id it has already settled.
      report("replayed_id");
      return;
    }
    remember(id);
    if (!(ALL_METHODS as readonly string[]).includes(method) || !allowed.has(method as Method)) {
      report("method_not_allowed", method);
      respond(id, failure(ERROR_CODES.methodNotAllowed));
      return;
    }
    const known = method as Method;
    if (inFlight.size >= maxInFlight) {
      report("too_many_in_flight", known);
      respond(id, failure(ERROR_CODES.rateLimited, 1));
      return;
    }
    if (!takeToken()) {
      report("request_rate", known);
      respond(id, failure(ERROR_CODES.rateLimited, Math.max(1, Math.ceil(1 / rate.perSecond))));
      return;
    }
    const size = jsonByteLength(request.params);
    if (size !== undefined && size > maxPayload) {
      report("payload_too_large", known);
      respond(id, failure(ERROR_CODES.payloadTooLarge));
      return;
    }
    if (size === undefined || !validateParams(known, request.params, maxPayload)) {
      report("invalid_params", known);
      respond(id, failure(ERROR_CODES.invalidParams));
      return;
    }

    const controller = new AbortController();
    inFlight.set(id, controller);
    const signal = AbortSignal.any([controller.signal, AbortSignal.timeout(transportTimeout)]);
    let response: RpcResponse;
    try {
      response = isGatewayMethod(known)
        ? EFFECT_METHODS.has(known)
          ? await runEffect({ id, method: known, params: request.params, app }, controller.signal)
          : await runGatewayMethod({ id, method: known, params: request.params, app }, signal, id)
        : // Shell methods wait for the person (dialogs), so only the app's own
          // cancel ends them, not the upstream transport timeout.
          await runShellMethod(known, request.params, controller.signal);
    } catch {
      response = signal.aborted && !controller.signal.aborted
        ? failure(ERROR_CODES.timeout)
        : failure(signal.aborted ? ERROR_CODES.cancelled : ERROR_CODES.internal);
    }
    // A cancelled request is already settled on the app side; stay silent.
    if (inFlight.get(id) === controller && !controller.signal.aborted) {
      inFlight.delete(id);
      respond(id, response);
    }
  }

  /** Tells the shell the person is using the app (throttled; never forwarded upstream). */
  const noteActivity = (): void => {
    const current = now();
    if (current - activityAt < ACTIVITY_HOST_INTERVAL_MS) {
      return;
    }
    activityAt = current;
    try {
      host.onActivity?.();
    } catch {
      // Host errors must not affect the app channel.
    }
  };

  const onPortMessage = (event: MessageEvent): void => {
    const message = parseAppPortMessage(event.data);
    if (message === undefined) {
      report("malformed_message");
      return;
    }
    noteActivity();
    if (message.type === "activity") {
      return;
    }
    if (message.type === "cancel") {
      const controller = inFlight.get(message.id);
      if (controller !== undefined) {
        inFlight.delete(message.id);
        controller.abort();
      }
      return;
    }
    void handleRequest(message);
  };

  const onWindowMessage = (event: MessageEvent): void => {
    if (disposed) {
      return;
    }
    const namespaced = isPlainObject(event.data) && event.data["ns"] === NAMESPACE;
    if (event.source === null && namespaced && event.data["type"] === "report" && isNavigationReport(event)) {
      // Sent while the framed document was being unloaded: by delivery time its
      // window is gone and some engines no longer name a source. The frame
      // nonce identifies it; a forged one could only close this app's own channel.
      frameNavigated();
      return;
    }
    if (event.source !== options.iframe.contentWindow || event.source === null) {
      if (namespaced) {
        report("foreign_source");
      }
      return;
    }
    if (namespaced && event.data["type"] === "report") {
      onPreludeReport(event);
      return;
    }
    if (!isHelloMessage(event.data)) {
      if (namespaced) {
        report("malformed_message");
      }
      return;
    }
    const offered = event.ports;
    if (!allowedOrigins.includes(event.origin)) {
      report("foreign_origin");
      offered.forEach((p) => {
        p.close();
      });
      return;
    }
    if (
      (options.nonce !== undefined && event.data.nonce !== options.nonce) ||
      (options.expectedBundle !== undefined && event.data.bundle !== options.expectedBundle)
    ) {
      // Not the prelude of the framed bundle: app code trying its own channel, or
      // a document the frame was navigated to. Does not use up the handshake.
      report("handshake_mismatch");
      offered.forEach((p) => {
        p.close();
      });
      return;
    }
    if (handshakeDone) {
      report("duplicate_handshake");
      offered.forEach((p) => {
        p.close();
      });
      return;
    }
    const [candidate] = offered;
    if (offered.length !== 1 || candidate === undefined) {
      report("malformed_message");
      return;
    }
    handshakeDone = true;
    const protocol = negotiateProtocol(event.data.protocols);
    if (protocol === undefined) {
      report("unsupported_protocol");
      candidate.postMessage({ ns: NAMESPACE, type: "reject", reason: "unsupported_protocol", protocols: SUPPORTED_PROTOCOLS });
      candidate.close();
      return;
    }
    port = candidate;
    port.addEventListener("message", onPortMessage);
    port.start();
    post({ ns: NAMESPACE, type: "welcome", protocol });
  };

  function onPreludeReport(event: MessageEvent): void {
    const message = parseReportMessage(event.data);
    if (
      message === undefined ||
      !allowedOrigins.includes(event.origin) ||
      (options.nonce !== undefined && message.nonce !== options.nonce)
    ) {
      report("malformed_message");
      return;
    }
    if (message.api === "navigation") {
      // The framed document is being replaced: the app navigated its frame.
      frameNavigated();
      return;
    }
    if (preludeReports >= MAX_PRELUDE_REPORTS) {
      return;
    }
    preludeReports += 1;
    report("blocked_api", undefined, { api: message.api });
  }

  function isNavigationReport(event: MessageEvent): boolean {
    const message = parseReportMessage(event.data);
    return (
      options.nonce !== undefined &&
      message?.api === "navigation" &&
      message.nonce === options.nonce &&
      allowedOrigins.includes(event.origin)
    );
  }

  /** Reports a self-navigation once and closes the channel for good. */
  function frameNavigated(): void {
    if (disposed || navigated) {
      return;
    }
    navigated = true;
    report("frame_navigation");
    for (const controller of inFlight.values()) {
      controller.abort();
    }
    inFlight.clear();
    port?.removeEventListener("message", onPortMessage);
    port?.close();
    port = undefined;
    // No later hello is accepted: whatever the frame shows now is not the app.
    handshakeDone = true;
  }

  const onFrameLoad = (): void => {
    if (disposed || !handshakeDone) {
      return;
    }
    loadsAfterHandshake += 1;
    if (loadsAfterHandshake >= 2) {
      // The first load after the handshake is the bundle document's own (the
      // prelude's hello is sent while it is still parsing). A navigation
      // started before that load completes is caught by the prelude report.
      frameNavigated();
    }
  };

  target.addEventListener("message", onWindowMessage);
  options.iframe.addEventListener?.("load", onFrameLoad);

  return {
    get connected(): boolean {
      return port !== undefined && !disposed;
    },
    emit(event: ShellEventName, data: unknown): void {
      post({ ns: NAMESPACE, type: "event", event, data });
    },
    dispose(): void {
      if (disposed) {
        return;
      }
      disposed = true;
      target.removeEventListener("message", onWindowMessage);
      options.iframe.removeEventListener?.("load", onFrameLoad);
      for (const controller of inFlight.values()) {
        controller.abort();
      }
      inFlight.clear();
      port?.removeEventListener("message", onPortMessage);
      port?.close();
    },
  };
}
