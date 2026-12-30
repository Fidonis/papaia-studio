/**
 * Types of the shell-side bridge.
 */
import type { BlockedApi, GatewayMethod, Method, RpcResponse, ShellEventName } from "../protocol.js";
import type { ExportFormat, FileKind, FileStatus, NotifyLevel, SpeechLanguage } from "../types.js";
import type { LinkDecision, LinkPolicy } from "./link.js";
import type { TransportResponse, WriteConfirmRequest, WriteDone } from "./write.js";

/**
 * Identity of the app release running in the iframe, as resolved by the shell.
 * This is the only source of `app_id`/`version` the bridge ever sends upstream.
 */
export interface AppContext {
  readonly appId: string;
  readonly appSlug: string;
  /** Release identifier. */
  readonly version: string;
}

/** A call the bridge forwards to the gateway. */
export interface GatewayCall {
  /** Correlation id chosen by the app; unique among in-flight calls on the port. */
  readonly id: string;
  readonly method: GatewayMethod;
  /** Validated, JSON-only parameters. */
  readonly params: Readonly<Record<string, unknown>>;
  /** Injected from the bridge's {@link AppContext}, never from the app. */
  readonly app: AppContext;
  /** The shell's confirmation token of a write (envelope `confirm`); never from the app. */
  readonly confirm?: string;
}

/**
 * Upstream of the bridge. Production uses `createFetchTransport`; tests and the
 * local runner use `createMockTransport`.
 *
 * Implementations resolve with an error envelope for every expected failure and
 * reject only when `signal` was aborted or on programming errors.
 */
export interface BridgeTransport {
  /** May carry the shell-only parts of a write (`confirmation`, `receipt`). */
  call(call: GatewayCall, signal: AbortSignal): Promise<TransportResponse>;
  /**
   * Optional streaming variant used for `llm.chat` with `stream: true`. Chunks are
   * passed to `onChunk` before the promise resolves with the final envelope. When
   * absent, the bridge falls back to `call` and emits the whole answer as a single
   * chunk.
   */
  stream?(call: GatewayCall, signal: AbortSignal, onChunk: (data: unknown) => void): Promise<RpcResponse>;
}

/** A file produced by `export.create`, ready to hand to the user. */
export interface ExportDownload {
  /** Download URL on the gateway origin (session-bound, short-lived). */
  readonly url: string;
  readonly filename: string;
  /** Format of an export, or `file` for a stored file (`files.open`, ADR-0117). */
  readonly format: ExportFormat | "file";
  readonly size: number;
}

/**
 * Shell services the bridge delegates to. Every member is optional; a method
 * whose handler is missing fails with `unsupported`.
 */
export interface BridgeHost {
  copy?(text: string): Promise<void> | void;
  notify?(notification: { readonly message: string; readonly level: NotifyLevel }): void;
  setTitle?(title: string): void;
  /** Receives a validated inner path that starts with a single `/`. */
  navigate?(innerPath: string): void;
  /** Delivers an export to the user. Required for `export.create`. */
  download?(file: ExportDownload): Promise<void> | void;
  /**
   * Shows the link request to the user and opens confirmed links in a new tab
   * without opener and referrer. Receives the policy decision; for `block` the
   * shell only explains why. Resolves `true` when a tab was opened. Required for
   * `ui.openLink`.
   */
  openLink?(request: LinkRequest): Promise<boolean> | boolean;
  /**
   * Opens the shell's own photo dialog for `media.capture` (contract S6,
   * ADR-0042): live camera on the shell origin or a file chooser, scaling and
   * JPEG re-encoding in the shell (which drops EXIF data such as the
   * location), upload to the gateway. The app frame never touches the
   * camera. `signal` aborts when the app cancels the request; the dialog
   * then closes. Required for `media.capture`.
   */
  capturePhoto?(request: CaptureRequest, signal: AbortSignal): Promise<CaptureOutcome>;
  /**
   * Opens the shell's document dialog for `media.document` (ADR-0103): several
   * photos, or a PDF whose pages the shell turns into JPEGs. Every page is
   * uploaded like a photo. A document with more than `maxPages` pages is refused
   * in the dialog, never shortened. Required for `media.document`.
   */
  captureDocument?(request: DocumentRequest, signal: AbortSignal): Promise<DocumentOutcome>;
  /**
   * Opens the shell's own file dialog for `files.pick` (ADR-0117). The frame
   * never gets a file input that reaches the device; the shell uploads the
   * file and the app receives the stored attachment only.
   */
  pickFile?(request: PickFileRequest, signal: AbortSignal): Promise<PickFileOutcome>;
  /**
   * Opens the shell's own recording dialog for `media.listen` (ADR-0090):
   * visible recording state, start and stop by button, stop at `maxSeconds`,
   * recognition through the gateway. Audio never reaches the app frame.
   * `signal` aborts when the app cancels; recording then stops at once.
   * Required for `media.listen`.
   */
  listen?(request: ListenRequest, signal: AbortSignal): Promise<ListenOutcome>;
  /**
   * Reads a text aloud for `ui.speak`, only with a voice of the device
   * (`localService`); resolves `false` when there is none. The bridge calls it
   * only within {@link SPEAK_WINDOW_MS} after a successful `listen` of the same
   * frame. Optional: without it `ui.speak` answers `{spoken: false}`.
   */
  speak?(request: SpeakRequest, signal: AbortSignal): Promise<boolean> | boolean;
  /**
   * Shows the shell's own confirmation of a write into a connection (pattern
   * 4, pattern 5 for deletes), or of another effect after a model answer
   * (`request.operation`, ADR-0104), outside the app frame. Resolves `true` only
   * when the person confirmed; without it nothing is sent (S-04 no. 3). `signal`
   * aborts when the app gives up waiting. Required for writing `data.call`s.
   */
  confirmWrite?(request: WriteConfirmRequest, signal: AbortSignal): Promise<boolean>;
  /** A confirmed write was carried out: show the receipt and, if offered, "Undo". */
  onWriteDone?(done: WriteDone): void;
  /** The connection refused the person ("Dafür fehlt Ihnen das Recht in <connection>"). */
  onWriteRefused?(refused: WriteConfirmRequest): void;
  /** Called once when the gateway reports `killed` for this app. */
  onKilled?(): void;
  /** Receives security-relevant observations; never contains payloads. */
  onSecurityEvent?(event: SecurityEvent): void;
  /**
   * The person used the app: an activity signal from the frame (input events
   * inside the sandbox) or any valid message on the port. Called at most once
   * per second; kiosk shells restart their idle timer with it.
   */
  onActivity?(): void;
}

/** What the app asked for in `media.capture`. */
export interface CaptureRequest {
  /** Longest edge of the stored photo in pixels (640 to 4096; default 2048). */
  readonly maxEdge: number;
}

/** A stored photo as the gateway confirmed it. */
export interface CapturedAttachment {
  readonly attachmentId: string;
  readonly width: number;
  readonly height: number;
  readonly bytes: number;
}

/**
 * Result of the shell's capture dialog. `refused` carries a protocol error
 * code (for example `undeclared` without the `media` permission, `killed`
 * under a kill switch, or the gateway's refusal of the upload).
 */
export type CaptureOutcome =
  | { readonly status: "captured"; readonly photo: CapturedAttachment }
  | { readonly status: "cancelled" }
  | { readonly status: "refused"; readonly code: string; readonly retryAfter?: number };

/** What the app asked for in `media.document`. */
export interface DocumentRequest {
  /** Longest edge of a stored page in pixels (640 to 4096; default 2048). */
  readonly maxEdge: number;
  /** Most pages (1 to 8; default 4). */
  readonly maxPages: number;
}

/** Result of the shell's document dialog, see {@link CaptureOutcome}; `pages` is never empty. */
export type DocumentOutcome =
  | { readonly status: "captured"; readonly pages: readonly CapturedAttachment[] }
  | { readonly status: "cancelled" }
  | { readonly status: "refused"; readonly code: string; readonly retryAfter?: number };

/** What the app asked for in `files.pick`. */
export interface PickFileRequest {
  /** Kinds the chooser offers; empty: all. */
  readonly accept: readonly FileKind[];
}

/** A stored file as the gateway confirmed it. */
export interface PickedFile {
  readonly attachmentId: string;
  readonly name: string;
  readonly bytes: number;
  readonly mime: string;
  readonly status: FileStatus;
}

/**
 * Result of the shell's file dialog, see {@link CaptureOutcome}. `messageKey`
 * of a refusal names the gateway's reason (for example `gateway.file_unsafe`).
 */
export type PickFileOutcome =
  | { readonly status: "picked"; readonly file: PickedFile }
  | { readonly status: "cancelled" }
  | { readonly status: "refused"; readonly code: string; readonly retryAfter?: number; readonly messageKey?: string };

/** How long after a successful `listen` an app may have a text read aloud. */
export const SPEAK_WINDOW_MS = 60_000;

/** What the app asked for in `media.listen`. */
export interface ListenRequest {
  /** Spoken language; absent: the shell takes the person's language. */
  readonly language?: SpeechLanguage;
  /** Longest recording in seconds (1 to 60; default 15). */
  readonly maxSeconds: number;
}

/**
 * Result of the shell's recording dialog. `refused` carries a protocol error
 * code like {@link CaptureOutcome}; `not_set_up` means that the platform has
 * no speech recognition and becomes `unsupported` with its own message key.
 */
export type ListenOutcome =
  | { readonly status: "heard"; readonly text: string; readonly language: string }
  | { readonly status: "cancelled" }
  | { readonly status: "not_set_up" }
  | { readonly status: "refused"; readonly code: string; readonly retryAfter?: number };

/** What the app asked for in `ui.speak` (app-controlled text, at most 500 characters). */
export interface SpeakRequest {
  readonly text: string;
  readonly language?: SpeechLanguage;
}

/** A link request after policy evaluation, as shown to the user. */
export interface LinkRequest {
  readonly decision: LinkDecision;
  /** The URL as requested by the app (for display only; never opened when blocked). */
  readonly requested: string;
  /** The app's explanation, if any (app-controlled text). */
  readonly reason?: string;
}

/** Kinds of security observations reported by the bridge. */
export type SecurityEventKind =
  | "foreign_source"
  | "foreign_origin"
  | "duplicate_handshake"
  | "handshake_mismatch"
  | "malformed_message"
  | "unsupported_protocol"
  | "method_not_allowed"
  | "payload_too_large"
  | "invalid_params"
  | "too_many_in_flight"
  | "request_rate"
  | "duplicate_id"
  | "replayed_id"
  | "blocked_api"
  | "link_blocked"
  | "link_opened"
  | "frame_navigation";

/** A security observation. Deliberately free of payload data (spec §7). */
export interface SecurityEvent {
  readonly kind: SecurityEventKind;
  /** The method concerned, only when it is a known protocol method. */
  readonly method?: Method;
  /** For `blocked_api`: which API the app tried (closed vocabulary). */
  readonly api?: BlockedApi;
  /** For link events: the target host (never path, query or fragment). */
  readonly host?: string;
}

/** Minimal event target the bridge listens on for the handshake. */
export interface MessageTarget {
  addEventListener(type: "message", listener: (event: MessageEvent) => void): void;
  removeEventListener(type: "message", listener: (event: MessageEvent) => void): void;
}

/** Options for `createBridge`. */
export interface BridgeOptions {
  /**
   * The app iframe. Only messages whose `source` is its `contentWindow` count.
   * When it is an event target (a real `HTMLIFrameElement`), the bridge also
   * watches its `load` events to notice the app navigating its own frame.
   */
  readonly iframe: {
    readonly contentWindow: unknown;
    addEventListener?(type: "load", listener: () => void): void;
    removeEventListener?(type: "load", listener: () => void): void;
  };
  readonly appContext: AppContext;
  readonly transport: BridgeTransport;
  readonly host?: BridgeHost;
  /** Where to listen for the handshake. Defaults to the global `window`. */
  readonly window?: MessageTarget;
  /**
   * Further restricts the methods this app may use, for example to switch off
   * `ui.copy` by policy. It cannot add methods beyond protocol v1.
   */
  readonly allowedMethods?: readonly Method[];
  /** Maximum serialised size of `params` in bytes. Default 1 MiB. */
  readonly maxPayloadBytes?: number;
  /** Maximum concurrent requests per app. Default 32. */
  readonly maxInFlight?: number;
  /**
   * Accepted `event.origin` values for the handshake. Default `["null"]`, the
   * opaque origin of a correctly sandboxed iframe: if someone drops the sandbox,
   * the bridge refuses to talk instead of silently running a less isolated app.
   */
  readonly allowedOrigins?: readonly string[];
  /** Upper bound for one upstream call. Default 130 s (above the LLM timeout). */
  readonly transportTimeoutMs?: number;
  /**
   * Frame nonce the shell put into the iframe's `name` (`ty:<nonce>`). When set,
   * hellos and prelude reports must carry it.
   */
  readonly nonce?: string;
  /**
   * `<tenant>/<digest>` of the bundle the shell framed. When set, only a hello
   * from the platform prelude of exactly that bundle is accepted, so app code
   * that navigates the frame elsewhere cannot get a channel under this app's
   * identity.
   */
  readonly expectedBundle?: string;
  /** Request rate limit per frame: sustained requests per second and burst. Default 20/s, burst 60. */
  readonly rateLimit?: { readonly perSecond: number; readonly burst: number };
  /** How many completed request ids are remembered to refuse replays. Default 4096. */
  readonly replayWindow?: number;
  /** Tenant link policy for `ui.openLink`. Default: every link refused. */
  readonly linkPolicy?: LinkPolicy;
  /** Clock for the rate limiter (milliseconds); tests inject a fake. */
  readonly now?: () => number;
}

/** A running bridge. */
export interface Bridge {
  /** True once a handshake was accepted and until `dispose()`. */
  readonly connected: boolean;
  /** Pushes an event to the app (for example `navigate` after browser history moves). */
  emit(event: ShellEventName, data: unknown): void;
  /** Stops listening, aborts in-flight calls and closes the port. Idempotent. */
  dispose(): void;
}
