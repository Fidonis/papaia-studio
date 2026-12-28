/**
 * `@papaia-studio/sdk`: the in-app client for papaia Studio apps.
 *
 * Apps run in a sandboxed iframe without network access. Every platform service is
 * reached through the shell bridge over a `MessageChannel` (see `PROTOCOL.md`).
 *
 * ```ts
 * import { studio } from "@papaia-studio/sdk";
 *
 * const me = await studio.user.me();
 * const { rows } = await studio.store.query("requests", { where: { status: "open" } });
 * ```
 *
 * The shell side lives in `@papaia-studio/sdk/bridge`, the local-development gateway
 * stand-in in `@papaia-studio/sdk/mock`.
 */
import { createClient, type StudioClient } from "./client.js";

export { createClient, toChatResult } from "./client.js";
export type { ClientOptions, RetryOptions, StudioClient } from "./client.js";
export type { ActivityTarget, ChannelLike, ConnectionOptions, EventHandler, ParentLike } from "./connection.js";
export {
  BridgeError,
  KilledError,
  MediaCancelledError,
  QuotaError,
  RateLimitedError,
  ScopeMissingError,
  PapaiaStudioError,
  ValidationError,
  errorFromPayload,
} from "./errors.js";
export { ACTIVITY_EVENTS, ACTIVITY_INTERVAL_MS, ERROR_CODES, NO_IMAGE_MODEL_KEY, PROTOCOL_VERSION, SPEECH_NOT_SET_UP_KEY, SUPPORTED_PROTOCOLS } from "./protocol.js";
export type { ErrorCode, FieldError, Method, RpcErrorPayload, ShellEventName } from "./protocol.js";
export { ChatStream } from "./stream.js";
export type * from "./types.js";
export { VERSION } from "./version.js";

/**
 * Default client for app code. It connects lazily on the first call, so importing
 * the SDK has no side effects.
 */
export const studio: StudioClient = createClient();
