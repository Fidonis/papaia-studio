/**
 * Studio's code list: which situation a failure stands for and which kit code
 * (and so which error class of the shared error model, PLT-07) it belongs to.
 *
 * The servers answer with stable identifiers: a module code
 * (`STUDIO-SOURCE-004` ...), a problem `code` or gateway error code
 * (`killed`, `schema_drift`, `platform_halt` ...) and the HTTP status. The ten
 * situations of STU-33-A2 each get a message of their own; every other failure
 * gets the texts of its kit code. A message always has the three parts of
 * pattern 8: what happened (with a consequence sentence of the kit's closed
 * list where the person triggered something), what to do, and the reference
 * the operators find in the logs.
 */
import type { Translator } from "../i18n";
import {
  type Consequence,
  consequenceText,
  GENERIC_CODE,
  type KitCode,
  kitClass,
  kitCodeText,
  kitPattern,
  kitState,
  kitTitle,
} from "../i18n/kit";
import { describeError, specificServerText } from "./errors";
import { ApiError, LOAD_TIMEOUT_CODE } from "./http";

/** The situations of STU-33-A2, plus an unreachable platform and an aborted load. */
export type StateCase =
  | "sourceStopped"
  | "rightMissing"
  | "flowStopped"
  | "dataStopped"
  | "modelUnavailable"
  | "toolChanged"
  | "killSwitch"
  | "sessionExpired"
  | "maintenance"
  | "offline"
  | "network"
  | "timeout";

/** Kit code of each situation. */
export const STATE_CASES: Readonly<Record<StateCase, KitCode>> = {
  sourceStopped: "PK-UPSTREAM-001",
  rightMissing: "PK-ACCESS-001",
  flowStopped: "PK-UPSTREAM-001",
  dataStopped: "PK-UPSTREAM-001",
  modelUnavailable: "PK-UPSTREAM-001",
  toolChanged: "PK-CONTRACT-001",
  killSwitch: "PK-UPSTREAM-001",
  sessionExpired: "PK-AUTH-001",
  maintenance: "PK-UPSTREAM-001",
  offline: "PK-UPSTREAM-001",
  network: "PK-UPSTREAM-001",
  timeout: "PK-UPSTREAM-001",
};

/** Module codes and server codes Studio sends, by situation. */
export const STUDIO_CODES: Readonly<Record<string, StateCase>> = {
  "STUDIO-SOURCE-004": "sourceStopped",
  "STUDIO-HALT-001": "killSwitch",
  "STUDIO-HALT-002": "maintenance",
  "STUDIO-HALT-003": "maintenance",
  "STUDIO-DATA-001": "dataStopped",
  "STUDIO-RIGHT-001": "rightMissing",
  killed: "killSwitch",
  platform_halt: "maintenance",
  platform_update: "maintenance",
  schema_drift: "toolChanged",
  llm_route_unavailable: "modelUnavailable",
  builder_unavailable: "modelUnavailable",
  data_unavailable: "dataStopped",
  role_required: "rightMissing",
  user_forbidden: "rightMissing",
  forbidden: "rightMissing",
  forbidden_or_not_found: "rightMissing",
  session_expired: "sessionExpired",
  unauthenticated: "sessionExpired",
};

/** Kit code by HTTP status for every failure that is not one of the situations. */
function codeForStatus(status: number): KitCode {
  if (status === 400 || status === 413 || status === 422) return "PK-INPUT-001";
  if (status === 401) return "PK-AUTH-001";
  if (status === 403 || status === 404) return "PK-ACCESS-001";
  if (status === 409 || status === 412) return "PK-CONFLICT-001";
  if (status === 429) return "PK-RATE-001";
  if (status === 502 || status === 503 || status === 504) return "PK-UPSTREAM-001";
  return GENERIC_CODE;
}

/** The module whose service a page reads; an unreachable answer then names it. */
export type Target = "flow" | "data";

/** A load that the console gave up after the kit's abort time (pattern 7). */
export class LoadTimeoutError extends Error {
  override readonly name = "LoadTimeoutError";
}

function isOffline(): boolean {
  return typeof navigator !== "undefined" && !navigator.onLine;
}

/** The situation a failure stands for, or `null` for any other failure. */
export function caseOf(error: unknown, target?: Target): StateCase | null {
  if (error instanceof LoadTimeoutError) return "timeout";
  if (!(error instanceof ApiError)) return isOffline() ? "offline" : null;
  if (error.status === 0 && error.problem.code === LOAD_TIMEOUT_CODE) return "timeout";
  if (error.status === 0) return isOffline() ? "offline" : "network";
  for (const code of [error.moduleCode, error.problem.code, ...error.reasonCodes]) {
    const found = code === undefined ? undefined : STUDIO_CODES[code];
    if (found !== undefined) return found;
  }
  if (error.status === 401 && !error.stepUpRequired) return "sessionExpired";
  if (error.status === 403) return "rightMissing";
  if (target !== undefined && (error.status === 503 || error.problem.code === "unavailable")) {
    return target === "flow" ? "flowStopped" : "dataStopped";
  }
  return null;
}

/** Kit code of any failure. */
export function kitCodeOf(error: unknown, target?: Target): KitCode {
  const found = caseOf(error, target);
  if (found !== null) return STATE_CASES[found];
  return error instanceof ApiError ? codeForStatus(error.status) : GENERIC_CODE;
}

/** Everything a pattern 8 message shows. */
export interface StateMessage {
  readonly kitCode: KitCode;
  readonly errorClass: string;
  readonly stateCase: StateCase | null;
  readonly title: string;
  /** Part 1: what happened. */
  readonly what: string;
  /** Part 1, second sentence: the consequence (only where the person triggered something). */
  readonly consequence: string | null;
  /** Part 2: exactly one action. */
  readonly todo: string;
  /** Part 3: the id the operators find in the log (correlation id, else decision id). */
  readonly reference: string;
  /** False for classes where the same request cannot succeed (no retry offered). */
  readonly retryable: boolean;
  readonly stepUpUrl: string | null;
}

export interface DescribeOptions {
  readonly target?: Target;
  /** True when the person entered or triggered something (adds the consequence sentence). */
  readonly triggered?: boolean;
  /** Reference to show when the failure carries none (the console's own correlation id). */
  readonly fallbackReference: string;
}

const MODULE_NAMES: Readonly<Record<Target, string>> = { flow: "Flow", data: "Data" };

/** Classes where trying the same again cannot succeed; their message offers no retry. */
const NOT_RETRYABLE: ReadonlySet<string> = new Set([
  "unauthenticated",
  "forbidden_or_not_found",
  "invalid_input",
  "identity_revoked",
  "class_exceeded",
  "contract_mismatch",
  "budget_exceeded",
]);

/** Situations that last until someone acts; their action is the person to ask, not a retry. */
const WAIT_FOR_SOMEONE: ReadonlySet<StateCase> = new Set(["sourceStopped", "killSwitch"]);

/** Codes of a refusal while the platform is updated: maintenance that ends by itself (ADR-0100). */
const UPDATE_CODES: ReadonlySet<string> = new Set(["STUDIO-HALT-003", "platform_update"]);

function isUpdate(error: unknown): boolean {
  return error instanceof ApiError && [error.moduleCode, error.problem.code].some((code) => code !== undefined && UPDATE_CODES.has(code));
}

function caseWhat(tr: Translator, found: StateCase, fallback: string): string {
  switch (found) {
    case "flowStopped":
      return kitState(tr.locale, "stopped.text", { module: MODULE_NAMES.flow });
    case "dataStopped":
      return kitState(tr.locale, "stopped.text", { module: MODULE_NAMES.data });
    case "timeout":
      return kitPattern(tr.locale, "loading_failed");
    case "sourceStopped":
    case "modelUnavailable":
    case "toolChanged":
    case "killSwitch":
    case "maintenance":
    case "offline":
    case "network":
      return tr.t(`errors.cases.${found}.what`);
    case "rightMissing":
    case "sessionExpired":
      return fallback;
  }
}

function caseTodo(tr: Translator, found: StateCase, fallback: string): string {
  switch (found) {
    case "sourceStopped":
    case "killSwitch":
    case "offline":
      return tr.t(`errors.cases.${found}.todo`);
    default:
      return fallback;
  }
}

/** The pattern 8 message for any failure, in the translator's language. */
export function describeState(tr: Translator, error: unknown, options: DescribeOptions): StateMessage {
  const found = caseOf(error, options.target);
  const kitCode = kitCodeOf(error, options.target);
  const errorClass = kitClass(kitCode);
  const kit = kitCodeText(tr.locale, kitCode);
  const server = describeError(tr, error);
  // A server text for a known code is more specific than the class text.
  const specific = error instanceof ApiError ? specificServerText(tr, error) : null;
  const stepUp = server.stepUpUrl !== null ? tr.t("errors.cases.stepUp.what") : null;
  const known = isUpdate(error) ? tr.t("platformUpdate.text") : found === null ? null : caseWhat(tr, found, specific ?? kit.what);
  const what = known ?? stepUp ?? specific ?? kit.what;
  const consequenceKey: Consequence | null =
    found === "timeout" ? "not_changed" : options.triggered === true ? kit.consequence : null;
  const api = error instanceof ApiError ? error : null;
  return {
    kitCode,
    errorClass,
    stateCase: found,
    title: kitTitle(tr.locale, errorClass),
    what,
    consequence: consequenceKey === null ? null : consequenceText(tr.locale, consequenceKey),
    todo: found !== null ? caseTodo(tr, found, kit.todo) : kit.todo,
    reference: api?.correlationId ?? api?.problem.decision_id ?? options.fallbackReference,
    retryable: !NOT_RETRYABLE.has(errorClass) && (found === null || !WAIT_FOR_SOMEONE.has(found)),
    stepUpUrl: server.stepUpUrl,
  };
}
