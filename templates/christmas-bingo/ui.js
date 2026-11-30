// SPDX-License-Identifier: MIT
// Copyright Fidonis GmbH and contributors
//
// Shared by every template (see i18n.js for why each template has a copy).
// @ts-check

/**
 * Creates an element with text content and attributes.
 *
 * Templates build every piece of dynamic markup through this helper and
 * `textContent`, never through `innerHTML`: data from connectors, views and
 * the app store is untrusted, and a reviewer should not have to reason about
 * HTML injection at all.
 *
 * @template {keyof HTMLElementTagNameMap} K
 * @param {K} tag
 * @param {Readonly<Record<string, string | boolean | undefined>>} [attributes]
 *   `true` sets a boolean attribute, `false`/`undefined` omits it
 * @param {ReadonlyArray<Node | string>} [children]
 * @returns {HTMLElementTagNameMap[K]}
 */
export function h(tag, attributes = {}, children = []) {
  const element = document.createElement(tag);
  for (const [name, value] of Object.entries(attributes)) {
    if (value === true) {
      element.setAttribute(name, "");
    } else if (typeof value === "string") {
      element.setAttribute(name, value);
    }
  }
  element.append(...children);
  return element;
}

/**
 * Looks up an element that the template's markup guarantees to exist.
 * Failing loudly here beats a silent `null` dereference later.
 *
 * @template {Element} T
 * @param {string} selector
 * @param {new (...args: never[]) => T} type
 * @returns {T}
 */
export function $(selector, type) {
  const element = document.querySelector(selector);
  if (!(element instanceof type)) {
    throw new TypeError(`Template markup is missing ${selector}`);
  }
  return element;
}

/**
 * Status and alert regions. `#status` is a polite live region for progress and
 * confirmations, `#alert` an assertive one for errors. Both exist in every
 * template's markup.
 */
export const notice = {
  /** @param {string} text */
  status(text) {
    $("#status", HTMLElement).textContent = text;
  },
  /** @param {string} text */
  error(text) {
    const alert = $("#alert", HTMLElement);
    alert.textContent = text;
    alert.hidden = text === "";
  },
  clear() {
    notice.status("");
    notice.error("");
  },
};

/**
 * Puts the page into the read-only state required after a kill switch:
 * every control is disabled and a banner explains why. What is already on
 * screen stays readable.
 *
 * @param {string} message plain-language explanation
 */
export function lockAfterKill(message) {
  document.body.dataset["killed"] = "true";
  for (const control of document.querySelectorAll("button, input, select, textarea")) {
    if (
      control instanceof HTMLButtonElement ||
      control instanceof HTMLInputElement ||
      control instanceof HTMLSelectElement ||
      control instanceof HTMLTextAreaElement
    ) {
      control.disabled = true;
    }
  }
  const banner = $("#killed", HTMLElement);
  banner.textContent = message;
  banner.hidden = false;
}

/**
 * True when the error means the app can no longer work at all, in which case
 * the caller should not offer a retry.
 *
 * @param {unknown} error
 */
export function isFatal(error) {
  const code = typeof error === "object" && error !== null && "code" in error ? error.code : undefined;
  return code === "killed" || code === "not_embedded" || code === "session_expired";
}
