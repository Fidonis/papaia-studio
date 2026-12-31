/**
 * Maps API failures to plain-language messages.
 *
 * The servers answer with stable codes, never with text meant for users:
 * a `message_key` from `papaia_studio_core` (`policy.*`, `check.*`, `gateway.*`),
 * a control-plane `code` (`four_eyes_required`, `draft_moved`, ...) and, for
 * gateway denials, a list of `reason_codes` with a `decision_id`. This module
 * picks the most specific text that exists in both languages, in this order:
 *
 * 1. a step-up request (the action needs a fresh sign-in);
 * 2. the server's `message_key`, when the core catalogue knows it;
 * 3. a console text for the `code` (`errors.codes.*`);
 * 4. a core text for one of the reason codes (`policy.<code>` / `gateway.<code>`);
 * 5. a text for the HTTP status.
 *
 * Server `detail` strings are never shown: they are English, may name
 * internals, and the UI must not become a channel for unchecked text.
 */
import coreMessages from "../i18n/core-messages.json";
import type { MessageKey, Translator } from "../i18n";
import { PROBLEMS, problemKey } from "../features/appcatalog/trust";
import { de } from "../i18n/de";
import { ApiError } from "./http";

const CORE: Readonly<Record<string, Readonly<Record<string, string>>>> = coreMessages;
type CodeKey = keyof typeof de.errors.codes;
const CODE_KEYS: ReadonlySet<string> = new Set(Object.keys(de.errors.codes));

/** Everything the UI may show about a failure. */
export interface ErrorDescription {
  /** The message in the translator's language. */
  readonly text: string;
  /** Stable code for tests and analytics (never shown alone). */
  readonly code: string;
  /** Reason codes, most specific first. */
  readonly reasonCodes: readonly string[];
  /** Support code to quote to the helpdesk. */
  readonly supportCode: string | null;
  /** Gateway decision-log id to quote in a problem report. */
  readonly decisionId: string | null;
  /** Same-origin sign-in path when the action needs a fresh sign-in. */
  readonly stepUpUrl: string | null;
  /** True when a retry may succeed without a change (network, server, rate limit). */
  readonly retryable: boolean;
}

function coreText(tr: Translator, key: string): string | null {
  return CORE[tr.locale]?.[key] ?? null;
}

/** A server-side message (`policy.*`, `gateway.*`) in the translator's language, if known. */
export function serverMessage(tr: Translator, key: string): string | null {
  return coreText(tr, key);
}

function statusKey(error: ApiError): MessageKey {
  switch (error.status) {
    case 0:
      return "errors.network";
    case 401:
      return "errors.sessionExpired";
    case 403:
      return "errors.forbidden";
    case 404:
      return "errors.notFound";
    case 409:
      return "errors.conflict";
    case 413:
      return "errors.payloadTooLarge";
    case 422:
    case 400:
      return "errors.invalid";
    case 429:
      return "errors.rateLimited";
    default:
      return error.status >= 500 ? "errors.serverError" : "errors.generic";
  }
}

function messageFor(tr: Translator, error: ApiError): string {
  if (error.stepUpRequired) {
    return tr.t("errors.stepUp");
  }
  return specificServerText(tr, error) ?? tr.t(statusKey(error));
}

/**
 * The text for the server's `message_key`, `code` or one of its reason codes
 * (steps 2 to 4 above), or `null` when the console knows none of them.
 */
export function specificServerText(tr: Translator, error: ApiError): string | null {
  const key = error.messageKey;
  if (key !== undefined) {
    const text = coreText(tr, key);
    if (text !== null) {
      return text;
    }
  }
  const code = error.problem.code;
  if (code !== undefined && CODE_KEYS.has(code)) {
    return tr.t(`errors.codes.${code as CodeKey}`);
  }
  // App catalog problems (ADR-0120) carry their own plain-language texts.
  if (code !== undefined && (PROBLEMS as readonly string[]).includes(code)) {
    return tr.t(problemKey(code));
  }
  for (const reason of error.reasonCodes) {
    const text = coreText(tr, `policy.${reason}`) ?? coreText(tr, `gateway.${reason}`);
    if (text !== null) {
      return text;
    }
  }
  return null;
}

/** Describes any thrown value; non-API errors become the generic message. */
export function describeError(tr: Translator, error: unknown): ErrorDescription {
  if (!(error instanceof ApiError)) {
    return {
      text: tr.t("errors.generic"),
      code: "client",
      reasonCodes: [],
      supportCode: null,
      decisionId: null,
      stepUpUrl: null,
      retryable: false,
    };
  }
  return {
    text: messageFor(tr, error),
    code: error.code,
    reasonCodes: error.reasonCodes,
    supportCode: error.problem.support_code ?? null,
    decisionId: error.problem.decision_id ?? null,
    stepUpUrl: error.stepUpRequired ? (error.problem.step_up_url ?? "/gw/v1/auth/login?step_up=1") : null,
    retryable: error.status === 0 || error.status === 429 || error.status >= 500,
  };
}

/** The message alone. */
export function errorText(tr: Translator, error: unknown): string {
  return describeError(tr, error).text;
}
