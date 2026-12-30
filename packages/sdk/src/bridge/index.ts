/**
 * `@papaia-studio/sdk/bridge`: the shell side of the app bridge.
 *
 * Used by the console's app runner and by the local development runner. App code
 * never imports this module.
 */
export { createBridge } from "./bridge.js";
export {
  CSRF_HEADER,
  DEFAULT_RPC_ENDPOINT,
  buildRpcBody,
  createFetchTransport,
  parseRetryAfter,
} from "./fetch-transport.js";
export type { FetchTransportOptions } from "./fetch-transport.js";
export { DENY_ALL_LINKS, evaluateLink, isHostPattern } from "./link.js";
export type { LinkDecision, LinkPolicy } from "./link.js";
export type {
  AppContext,
  Bridge,
  BridgeHost,
  BridgeOptions,
  BridgeTransport,
  CaptureOutcome,
  CaptureRequest,
  PickedFile,
  PickFileOutcome,
  PickFileRequest,
  CapturedAttachment,
  DocumentOutcome,
  DocumentRequest,
  ExportDownload,
  GatewayCall,
  LinkRequest,
  ListenOutcome,
  ListenRequest,
  MessageTarget,
  SecurityEvent,
  SecurityEventKind,
  SpeakRequest,
} from "./types.js";
export { SPEAK_WINDOW_MS } from "./types.js";
export { parseConfirmation, parseReceipt } from "./write.js";
export type {
  TransportResponse,
  WriteClass,
  WriteConfirmRequest,
  WriteDetail,
  WriteConfirmation,
  WriteDone,
  WriteReceipt,
  WriteUndo,
} from "./write.js";
export { LIMITS, isAttachmentId, isInnerPath, isJsonData, validateParams } from "./validate.js";
export { ALL_METHODS, BLOCKED_APIS, GATEWAY_METHODS, SHELL_METHODS, SPEECH_NOT_SET_UP_KEY, isNonce } from "../protocol.js";
export type { BlockedApi, GatewayMethod, Method, RpcResponse, ShellMethod } from "../protocol.js";
