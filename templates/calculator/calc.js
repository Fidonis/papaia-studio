// SPDX-License-Identifier: MIT
// Copyright Fidonis GmbH and contributors
//
// Price calculation: quantity x net unit price, line discount, VAT and
// early-payment discount. Pure and free of DOM access so that the
// expectation table (tests/expectations.csv) can be run against exactly this
// code, in the browser and in Node.
//
// Money is computed in integer cents with BigInt: binary floating point
// cannot represent 0.1 exactly, and a calculator whose results feed
// invoices must not be off by a cent. Every intermediate amount is rounded
// half up ("kaufmännisch") to whole cents, in the order documented below,
// because that order is what the expectation table pins down.
// @ts-check

/** Input names, their decimal places and inclusive upper bounds. */
export const INPUTS = /** @type {const} */ ({
  net_price: { scale: 2, max: "1000000000" },
  quantity: { scale: 3, max: "1000000" },
  discount_percent: { scale: 2, max: "100" },
  vat_percent: { scale: 2, max: "100" },
  early_payment_percent: { scale: 2, max: "100" },
});

/** @typedef {keyof typeof INPUTS} InputName */
/** @typedef {Readonly<Record<InputName, string>>} CalculationInput */
/**
 * @typedef {{
 *   net_before_discount: string,
 *   discount_amount: string,
 *   net_total: string,
 *   vat_amount: string,
 *   gross_total: string,
 *   early_payment_amount: string,
 *   payable: string,
 * }} CalculationResult
 */

/** Raised for inputs outside the documented format or range. */
export class InputError extends RangeError {
  /** @param {InputName} field */
  constructor(field) {
    super(`invalid value for ${field}`);
    this.name = "InputError";
    /** The offending input, for field-level error messages. */
    this.field = field;
  }
}

/**
 * Parses a canonical decimal string ("1234.5", no grouping, "." as
 * separator) into an integer scaled by 10^scale.
 *
 * @param {string} text
 * @param {number} scale maximum number of decimals
 * @returns {bigint | null} `null` if the text is not a non-negative decimal with at most `scale` decimals
 */
export function toScaled(text, scale) {
  const match = /^(\d{1,15})(?:\.(\d+))?$/u.exec(text.trim());
  if (match === null) {
    return null;
  }
  const whole = match[1] ?? "0";
  const fraction = match[2] ?? "";
  if (fraction.length > scale) {
    return null;
  }
  return BigInt(whole + fraction.padEnd(scale, "0"));
}

/**
 * Converts locale-formatted user input ("1.234,5" in German, "1,234.5" in
 * English) to the canonical form accepted by {@link calculate}.
 *
 * @param {string} text
 * @param {"en" | "de"} language
 * @returns {string}
 */
export function canonicalDecimal(text, language) {
  const compact = text.replace(/[\s\u00a0\u202f]/gu, "");
  return language === "de" ? compact.replace(/\./gu, "").replace(",", ".") : compact.replace(/,/gu, "");
}

/**
 * Divides and rounds half up. Both operands are non-negative here.
 *
 * @param {bigint} numerator
 * @param {bigint} denominator
 */
function divideHalfUp(numerator, denominator) {
  return (2n * numerator + denominator) / (2n * denominator);
}

/** @param {bigint} cents */
function formatCents(cents) {
  const text = cents.toString().padStart(3, "0");
  return `${text.slice(0, -2)}.${text.slice(-2)}`;
}

/**
 * Runs the calculation.
 *
 * Order (each step rounded half up to cents):
 * 1. net before discount = net price x quantity
 * 2. discount            = (1) x discount %
 * 3. net total           = (1) - (2)
 * 4. VAT                 = (3) x VAT %
 * 5. gross total         = (3) + (4)
 * 6. early payment       = (5) x early-payment %
 * 7. payable             = (5) - (6)
 *
 * @param {CalculationInput} input canonical decimal strings
 * @returns {CalculationResult} canonical decimal strings with two decimals
 * @throws {InputError} for malformed or out-of-range input
 */
export function calculate(input) {
  /** @type {Record<string, bigint>} */
  const scaled = {};
  for (const [name, { scale, max }] of Object.entries(INPUTS)) {
    const field = /** @type {InputName} */ (name);
    const value = toScaled(String(input[field]), scale);
    const limit = toScaled(max, scale);
    if (value === null || limit === null || value > limit) {
      throw new InputError(field);
    }
    scaled[field] = value;
  }
  const get = (/** @type {InputName} */ name) => scaled[name] ?? 0n;

  const netBefore = divideHalfUp(get("net_price") * get("quantity"), 1000n);
  const discount = divideHalfUp(netBefore * get("discount_percent"), 10000n);
  const net = netBefore - discount;
  const vat = divideHalfUp(net * get("vat_percent"), 10000n);
  const gross = net + vat;
  const early = divideHalfUp(gross * get("early_payment_percent"), 10000n);

  return {
    net_before_discount: formatCents(netBefore),
    discount_amount: formatCents(discount),
    net_total: formatCents(net),
    vat_amount: formatCents(vat),
    gross_total: formatCents(gross),
    early_payment_amount: formatCents(early),
    payable: formatCents(gross - early),
  };
}
