// SPDX-License-Identifier: MIT
// Copyright Fidonis GmbH and contributors
//
// Shared by every template. Templates are copied one directory at a time
// (`papaia-studio init --template <name>`), so each template carries its own copy of
// this file. The canonical copy lives in templates/scripts/shared/ and
// `node templates/scripts/sync-shared.mjs --check` fails when a copy drifts.
// @ts-check

/** Languages every template ships. English is the fallback. */
export const SUPPORTED_LANGUAGES = /** @type {const} */ (["en", "de"]);

/**
 * @typedef {Readonly<Record<string, string>>} Dictionary
 * @typedef {{ readonly en: Dictionary, readonly de: Dictionary }} Catalog
 */

/**
 * Messages every template needs: connection state, kill switch and the
 * plain-language texts for SDK error codes. Error texts never name the
 * resource that failed, mirroring the platform rule that users must not learn
 * about resources they cannot see.
 *
 * @type {Catalog}
 */
const COMMON = {
  en: {
    "common.loading": "Loading…",
    "common.saved": "Saved.",
    "common.killed":
      "This app has been switched off by the platform administrators. You can still read what is on screen, but nothing can be changed.",
    "common.not_embedded": "This app only runs inside papaia Studio. Open it from the app catalog.",
    "error.forbidden": "You do not have permission for this action, or the app is not approved for it yet.",
    "error.rate_limited": "Too many requests. Please wait {seconds} seconds and try again.",
    "error.quota": "The usage budget for this function is used up. Please contact the app owner.",
    "error.invalid": "The input was not accepted. Please check your entries.",
    "error.not_found": "The requested item does not exist or is not visible to you.",
    "error.conflict": "Someone else changed this item in the meantime. Please reload.",
    "error.session": "Your session has ended. Please sign in again.",
    "error.timeout": "The request took too long. Please try again.",
    "error.unsupported": "This function is not available in the current environment.",
    "error.generic": "Something went wrong. Please try again later.",
  },
  de: {
    "common.loading": "Wird geladen …",
    "common.saved": "Gespeichert.",
    "common.killed":
      "Diese App wurde von der Plattformadministration abgeschaltet. Angezeigte Inhalte bleiben lesbar, Änderungen sind nicht mehr möglich.",
    "common.not_embedded": "Diese App läuft nur innerhalb von papaia Studio. Bitte über den App-Katalog öffnen.",
    "error.forbidden": "Sie haben keine Berechtigung für diese Aktion, oder die App ist dafür noch nicht freigegeben.",
    "error.rate_limited": "Zu viele Anfragen. Bitte warten Sie {seconds} Sekunden und versuchen Sie es erneut.",
    "error.quota": "Das Nutzungsbudget für diese Funktion ist aufgebraucht. Bitte wenden Sie sich an die verantwortliche Person der App.",
    "error.invalid": "Die Eingabe wurde nicht akzeptiert. Bitte prüfen Sie Ihre Angaben.",
    "error.not_found": "Der angeforderte Eintrag existiert nicht oder ist für Sie nicht sichtbar.",
    "error.conflict": "Der Eintrag wurde zwischenzeitlich geändert. Bitte neu laden.",
    "error.session": "Ihre Sitzung ist abgelaufen. Bitte melden Sie sich erneut an.",
    "error.timeout": "Die Anfrage hat zu lange gedauert. Bitte erneut versuchen.",
    "error.unsupported": "Diese Funktion ist in der aktuellen Umgebung nicht verfügbar.",
    "error.generic": "Etwas ist schiefgelaufen. Bitte später erneut versuchen.",
  },
};

/** SDK error code to message key. Unknown codes fall back to the generic text. */
const ERROR_KEYS = /** @type {Readonly<Record<string, string>>} */ ({
  killed: "common.killed",
  undeclared: "error.forbidden",
  unapproved: "error.forbidden",
  user_forbidden: "error.forbidden",
  author_ceiling: "error.forbidden",
  data_class: "error.forbidden",
  constraint: "error.forbidden",
  method_not_allowed: "error.forbidden",
  rate_limited: "error.rate_limited",
  quota_exceeded: "error.quota",
  invalid_params: "error.invalid",
  payload_too_large: "error.invalid",
  not_found: "error.not_found",
  conflict: "error.conflict",
  session_expired: "error.session",
  timeout: "error.timeout",
  unsupported: "error.unsupported",
  not_embedded: "common.not_embedded",
});

/**
 * Two-letter language for a BCP 47 tag, restricted to the shipped languages.
 *
 * @param {unknown} tag for example "de-DE" from `studio.user.me()`
 * @returns {"en" | "de"}
 */
export function resolveLanguage(tag) {
  const language = String(tag ?? "").toLowerCase().split(/[-_]/u)[0];
  return language === "de" ? "de" : "en";
}

/**
 * Creates the translation helpers for one template.
 *
 * The locale tag is kept in full for number and date formatting (de-AT and
 * de-DE format the same numbers, en-GB and en-US different dates), while texts
 * only distinguish the language.
 *
 * @param {Catalog} catalog the template's own messages
 * @param {unknown} localeTag preferred locale; falls back to English
 */
export function createI18n(catalog, localeTag) {
  const language = resolveLanguage(localeTag);
  const tag = typeof localeTag === "string" && resolveLanguage(localeTag) === language ? localeTag : language;
  /** @type {Dictionary} */
  const dictionary = { ...COMMON.en, ...catalog.en, ...COMMON[language], ...catalog[language] };

  /**
   * Translates a key and fills `{name}` placeholders.
   *
   * @param {string} key
   * @param {Readonly<Record<string, string | number>>} [values]
   * @returns {string}
   */
  function t(key, values = {}) {
    const text = dictionary[key] ?? key;
    return text.replace(/\{(\w+)\}/gu, (match, name) => {
      const value = values[/** @type {string} */ (name)];
      return value === undefined ? match : String(value);
    });
  }

  /**
   * Applies translations to static markup: `data-i18n` sets the text,
   * `data-i18n-placeholder` the placeholder and `data-i18n-label` the
   * accessible name. Also sets the document language for screen readers.
   *
   * @param {ParentNode} [root]
   */
  function apply(root = document) {
    document.documentElement.lang = language;
    for (const element of root.querySelectorAll("[data-i18n]")) {
      if (element instanceof HTMLElement && element.dataset["i18n"] !== undefined) {
        element.textContent = t(element.dataset["i18n"]);
      }
    }
    for (const element of root.querySelectorAll("[data-i18n-placeholder]")) {
      if (element instanceof HTMLElement && element.dataset["i18nPlaceholder"] !== undefined) {
        element.setAttribute("placeholder", t(element.dataset["i18nPlaceholder"]));
      }
    }
    for (const element of root.querySelectorAll("[data-i18n-label]")) {
      if (element instanceof HTMLElement && element.dataset["i18nLabel"] !== undefined) {
        element.setAttribute("aria-label", t(element.dataset["i18nLabel"]));
      }
    }
  }

  /**
   * @param {number} value
   * @param {Intl.NumberFormatOptions} [options]
   */
  function formatNumber(value, options) {
    return new Intl.NumberFormat(tag, options).format(value);
  }

  /**
   * @param {string | number | Date} value ISO string, epoch milliseconds or Date
   * @param {Intl.DateTimeFormatOptions} [options]
   */
  function formatDate(value, options = { dateStyle: "medium" }) {
    const date = value instanceof Date ? value : new Date(value);
    return Number.isNaN(date.getTime()) ? "–" : new Intl.DateTimeFormat(tag, options).format(date);
  }

  /**
   * Plain-language text for any error thrown by an SDK call. Only the stable
   * error code is used; error details never reach the screen.
   *
   * @param {unknown} error
   * @returns {string}
   */
  function errorText(error) {
    const code =
      typeof error === "object" && error !== null && "code" in error ? String(error.code) : "";
    const retryAfter =
      typeof error === "object" && error !== null && "retryAfter" in error && typeof error.retryAfter === "number"
        ? error.retryAfter
        : 1;
    return t(ERROR_KEYS[code] ?? "error.generic", { seconds: retryAfter });
  }

  return { language, locale: tag, t, apply, formatNumber, formatDate, errorText };
}

/** @typedef {ReturnType<typeof createI18n>} I18n */
