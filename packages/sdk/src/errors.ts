/**
 * Typed errors raised by the in-app client.
 *
 * Apps should branch on the error class (or on `code`), never on `message`: messages
 * are developer-facing English, while users see the text the shell renders from
 * `messageKey`. Policy errors intentionally carry no resource names (spec §5.3).
 */
import { ERROR_CODES, type FieldError, type RpcErrorPayload } from "./protocol.js";

/** Base class of every error raised by the SDK. */
export class PapaiaStudioError extends Error {
  /** Machine-readable protocol error code (see `PROTOCOL.md`). */
  readonly code: string;
  /** i18n key for a plain-language message, suitable for display. */
  readonly messageKey: string;
  /** Seconds after which retrying may succeed, when the platform said so. */
  readonly retryAfter: number | undefined;
  /**
   * Entries that broke a rule of the process, when the platform named them
   * (`studio.flow.start`, `studio.task.complete`). Never a value.
   */
  readonly fields?: readonly FieldError[];

  constructor(payload: RpcErrorPayload, options?: ErrorOptions) {
    super(`papaia Studio request failed: ${payload.code}`, options);
    this.name = "PapaiaStudioError";
    this.code = payload.code;
    this.messageKey = payload.message_key;
    this.retryAfter = payload.retry_after;
    if (payload.fields !== undefined) {
      this.fields = payload.fields;
    }
  }
}

/**
 * The app or the user is not permitted to do this: the scope is undeclared, not
 * approved for this release, beyond the user's own rights, beyond the author's
 * ceiling, blocked by data-class policy, or the arguments violate a constraint.
 */
export class ScopeMissingError extends PapaiaStudioError {
  constructor(payload: RpcErrorPayload, options?: ErrorOptions) {
    super(payload, options);
    this.name = "ScopeMissingError";
  }
}

/** A kill switch covers this app, release, owner, connector, view or scope. */
export class KilledError extends PapaiaStudioError {
  constructor(payload: RpcErrorPayload, options?: ErrorOptions) {
    super(payload, options);
    this.name = "KilledError";
  }
}

/** A budget (for example LLM tokens per team) is exhausted. */
export class QuotaError extends PapaiaStudioError {
  constructor(payload: RpcErrorPayload, options?: ErrorOptions) {
    super(payload, options);
    this.name = "QuotaError";
  }
}

/** Too many requests; `retryAfter` says when to try again. */
export class RateLimitedError extends PapaiaStudioError {
  constructor(payload: RpcErrorPayload, options?: ErrorOptions) {
    super(payload, options);
    this.name = "RateLimitedError";
  }
}

/** The request parameters were rejected by the SDK, the bridge or the gateway. */
export class ValidationError extends PapaiaStudioError {
  constructor(payload: RpcErrorPayload, options?: ErrorOptions) {
    super(payload, options);
    this.name = "ValidationError";
  }
}

/**
 * The bridge itself failed: not embedded in a shell, handshake refused, timeout,
 * cancellation, transport failure, payload too large or a method the bridge does
 * not allow.
 */
export class BridgeError extends PapaiaStudioError {
  constructor(payload: RpcErrorPayload, options?: ErrorOptions) {
    super(payload, options);
    this.name = "BridgeError";
  }
}

/**
 * The person closed the shell's dialog without taking or choosing a photo
 * (`studio.media.capturePhoto`) or without a spoken text (`studio.media.listen`).
 * Not a failure: apps usually just say that nothing was added.
 */
export class MediaCancelledError extends PapaiaStudioError {
  constructor(payload: RpcErrorPayload, options?: ErrorOptions) {
    super(payload, options);
    this.name = "MediaCancelledError";
  }
}

type ErrorClass = new (payload: RpcErrorPayload, options?: ErrorOptions) => PapaiaStudioError;

const CLASS_BY_CODE: Readonly<Record<string, ErrorClass>> = {
  [ERROR_CODES.killed]: KilledError,
  [ERROR_CODES.undeclared]: ScopeMissingError,
  [ERROR_CODES.unapproved]: ScopeMissingError,
  [ERROR_CODES.userForbidden]: ScopeMissingError,
  [ERROR_CODES.authorCeiling]: ScopeMissingError,
  [ERROR_CODES.dataClass]: ScopeMissingError,
  [ERROR_CODES.constraint]: ScopeMissingError,
  [ERROR_CODES.forbiddenOrNotFound]: ScopeMissingError,
  [ERROR_CODES.rateLimited]: RateLimitedError,
  [ERROR_CODES.quotaExceeded]: QuotaError,
  [ERROR_CODES.invalidParams]: ValidationError,
  [ERROR_CODES.methodNotAllowed]: BridgeError,
  [ERROR_CODES.payloadTooLarge]: BridgeError,
  [ERROR_CODES.unsupported]: BridgeError,
  [ERROR_CODES.timeout]: BridgeError,
  [ERROR_CODES.cancelled]: BridgeError,
  [ERROR_CODES.mediaCancelled]: MediaCancelledError,
  [ERROR_CODES.notEmbedded]: BridgeError,
  [ERROR_CODES.protocolError]: BridgeError,
  [ERROR_CODES.transportError]: BridgeError,
};

/**
 * Maps a wire error payload to the matching error class.
 *
 * Unknown codes (for example from a newer gateway) become a plain `PapaiaStudioError`
 * so that apps keep working when the protocol grows.
 */
export function errorFromPayload(payload: RpcErrorPayload, options?: ErrorOptions): PapaiaStudioError {
  const Ctor = Object.hasOwn(CLASS_BY_CODE, payload.code) ? CLASS_BY_CODE[payload.code] : undefined;
  return new (Ctor ?? PapaiaStudioError)(payload, options);
}

/** Builds an error payload whose message key follows the `error.<code>` convention. */
export function errorPayload(code: string, retryAfter?: number): RpcErrorPayload {
  return retryAfter === undefined
    ? { code, message_key: `error.${code}` }
    : { code, message_key: `error.${code}`, retry_after: retryAfter };
}
