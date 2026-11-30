// SPDX-License-Identifier: MIT
// Copyright Fidonis GmbH and contributors
//
// Price calculator UI. The arithmetic lives in calc.js (pure, tested against
// tests/expectations.csv); this file only parses locale-formatted input,
// shows results and offers "copy" through the shell.
// @ts-check

import { studio } from "./vendor/papaia-studio-sdk/index.js";
import { INPUTS, InputError, calculate, canonicalDecimal } from "./calc.js";
import { createI18n } from "./i18n.js";
import { $, isFatal, lockAfterKill, notice } from "./ui.js";

const MESSAGES = {
  en: {
    title: "Price calculator",
    subtitle: "Net, VAT, gross and early-payment amounts for one quote line.",
    "input.heading": "Input",
    "field.net_price": "Net unit price (EUR)",
    "field.quantity": "Quantity",
    "field.discount_percent": "Discount (%)",
    "field.vat_percent": "VAT (%)",
    "field.early_payment_percent": "Early-payment discount (%)",
    "invalid.net_price": "Enter a price between 0 and 1,000,000,000 with at most two decimals.",
    "invalid.quantity": "Enter a quantity between 0 and 1,000,000 with at most three decimals.",
    "invalid.percent": "Enter a percentage between 0 and 100 with at most two decimals.",
    "action.calculate": "Calculate",
    "action.copy": "Copy result",
    "result.heading": "Result",
    "result.net_before_discount": "Net before discount",
    "result.discount_amount": "Discount",
    "result.net_total": "Net total",
    "result.vat_amount": "VAT",
    "result.gross_total": "Gross total",
    "result.early_payment_amount": "Early-payment discount",
    "result.payable": "Payable within the early-payment period",
    "result.rounding": "Every step is rounded half up to whole cents.",
    "result.updated": "Result updated.",
    "result.copied": "Result copied.",
    "result.fix_input": "Please correct the highlighted entries.",
  },
  de: {
    title: "Preisrechner",
    subtitle: "Netto-, Umsatzsteuer-, Brutto- und Skontobeträge für eine Angebotsposition.",
    "input.heading": "Eingabe",
    "field.net_price": "Netto-Einzelpreis (EUR)",
    "field.quantity": "Menge",
    "field.discount_percent": "Rabatt (%)",
    "field.vat_percent": "Umsatzsteuer (%)",
    "field.early_payment_percent": "Skonto (%)",
    "invalid.net_price": "Bitte einen Preis zwischen 0 und 1.000.000.000 mit höchstens zwei Nachkommastellen eingeben.",
    "invalid.quantity": "Bitte eine Menge zwischen 0 und 1.000.000 mit höchstens drei Nachkommastellen eingeben.",
    "invalid.percent": "Bitte einen Prozentsatz zwischen 0 und 100 mit höchstens zwei Nachkommastellen eingeben.",
    "action.calculate": "Berechnen",
    "action.copy": "Ergebnis kopieren",
    "result.heading": "Ergebnis",
    "result.net_before_discount": "Netto vor Rabatt",
    "result.discount_amount": "Rabatt",
    "result.net_total": "Netto gesamt",
    "result.vat_amount": "Umsatzsteuer",
    "result.gross_total": "Brutto gesamt",
    "result.early_payment_amount": "Skonto",
    "result.payable": "Zahlbetrag bei Skontoabzug",
    "result.rounding": "Jeder Schritt wird kaufmännisch auf volle Cent gerundet.",
    "result.updated": "Ergebnis aktualisiert.",
    "result.copied": "Ergebnis kopiert.",
    "result.fix_input": "Bitte korrigieren Sie die markierten Eingaben.",
  },
};

const RESULT_FIELDS = /** @type {const} */ ([
  "net_before_discount",
  "discount_amount",
  "net_total",
  "vat_amount",
  "gross_total",
  "early_payment_amount",
  "payable",
]);

let i18n = createI18n(MESSAGES, navigator.language);
/** @type {import("./calc.js").CalculationResult | null} */
let last = null;

/** @param {string} canonical a canonical decimal string from calc.js */
function money(canonical) {
  return i18n.formatNumber(Number(canonical), { style: "currency", currency: "EUR" });
}

/** @param {import("./calc.js").InputName} field */
function invalidMessage(field) {
  if (field === "net_price" || field === "quantity") {
    return i18n.t(`invalid.${field}`);
  }
  return i18n.t("invalid.percent");
}

/**
 * Validates every field (so that all errors show at once), then calculates.
 *
 * @returns {boolean} whether a result was produced
 */
function run() {
  /** @type {Record<string, string>} */
  const input = {};
  /** @type {HTMLInputElement | null} */
  let firstInvalid = null;
  for (const name of /** @type {import("./calc.js").InputName[]} */ (Object.keys(INPUTS))) {
    const element = $(`#${name}`, HTMLInputElement);
    const value = canonicalDecimal(element.value === "" ? "0" : element.value, i18n.language);
    input[name] = value;
    let valid = true;
    try {
      calculate({ net_price: "0", quantity: "0", discount_percent: "0", vat_percent: "0", early_payment_percent: "0", [name]: value });
    } catch (error) {
      if (!(error instanceof InputError)) {
        throw error;
      }
      valid = false;
    }
    const message = $(`#${name}-error`, HTMLElement);
    message.textContent = valid ? "" : invalidMessage(name);
    message.hidden = valid;
    if (valid) {
      element.removeAttribute("aria-invalid");
    } else {
      element.setAttribute("aria-invalid", "true");
      firstInvalid ??= element;
    }
  }
  if (firstInvalid !== null) {
    firstInvalid.focus();
    notice.status(i18n.t("result.fix_input"));
    return false;
  }
  last = calculate(/** @type {import("./calc.js").CalculationInput} */ (input));
  for (const field of RESULT_FIELDS) {
    $(`#${field}`, HTMLOutputElement).value = money(last[field]);
  }
  return true;
}

async function copyResult() {
  if (last === null && !run()) {
    return;
  }
  const result = last;
  if (result === null) {
    return;
  }
  const text = RESULT_FIELDS.map((field) => `${i18n.t(`result.${field}`)}: ${money(result[field])}`).join("\n");
  try {
    await studio.ui.copy(text);
    notice.status(i18n.t("result.copied"));
  } catch (error) {
    notice.error(i18n.errorText(error));
  }
}

async function main() {
  studio.on("killed", () => {
    lockAfterKill(i18n.t("common.killed"));
  });
  try {
    const me = await studio.user.me();
    i18n = createI18n(MESSAGES, me.locale ?? navigator.language);
  } catch (error) {
    // The calculator works without the shell; only copy needs it.
    if (isFatal(error) && error instanceof Error && "code" in error && error.code === "killed") {
      lockAfterKill(i18n.t("common.killed"));
    }
  }
  i18n.apply();
  // Re-render the default values in the user's number format.
  for (const name of Object.keys(INPUTS)) {
    const element = $(`#${name}`, HTMLInputElement);
    const value = Number(element.value);
    if (Number.isFinite(value)) {
      element.value = i18n.formatNumber(value, { useGrouping: false, maximumFractionDigits: 3 });
    }
  }
  await studio.ui.setTitle(i18n.t("title")).catch(() => undefined);
  $("#calc-form", HTMLFormElement).addEventListener("submit", (event) => {
    event.preventDefault();
    if (run()) {
      notice.status(i18n.t("result.updated"));
    }
  });
  $("#copy", HTMLButtonElement).addEventListener("click", () => void copyResult());
  run();
  document.body.dataset["ready"] = "true";
}

void main();
