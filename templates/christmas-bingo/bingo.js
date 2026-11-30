// SPDX-License-Identifier: MIT
// Copyright Fidonis GmbH and contributors
//
// Game rules of the Christmas bingo, free of DOM and SDK so that the e2e unit
// project can test them in Node (tests/e2e/templates.unit.spec.ts).
//
// - 75-ball bingo: column B holds 1–15, I 16–30, N 31–45, G 46–60, O 61–75.
// - A card is derived from a random seed that is stored with the player row,
//   never from who the person is. Same seed, same card, on every device.
// - The host draws with crypto.getRandomValues and an unbiased reduction, and
//   records every draw in the store; every client shows the same sequence.
// - A claim is valid when a row, a column or a diagonal is complete with drawn
//   numbers (the free centre counts as drawn).
// @ts-check

export const MAX_NUMBER = 75;
export const COLUMN_LETTERS = /** @type {const} */ (["B", "I", "N", "G", "O"]);
/** Index of the free centre in the row-major 5×5 card. */
export const FREE_INDEX = 12;
export const NICKNAME_MAX = 24;

/** Festive emoji a player can pick; anything else from the store is ignored. */
export const EMOJI = /** @type {const} */ (["⭐", "🎄", "🎅", "🦌", "⛄", "🍪", "🎁", "🔔", "🕯️", "🧦", "🍊", "❄️"]);

const ROUND_WORDS = [
  "Lebkuchen",
  "Zimtstern",
  "Spekulatius",
  "Vanillekipferl",
  "Bratapfel",
  "Schneeflocke",
  "Rentier",
  "Tannenzweig",
  "Nussknacker",
  "Lametta",
  "Glühwein",
  "Christstollen",
  "Mistelzweig",
  "Schlittenfahrt",
];

/**
 * @typedef {() => number} Uint32Source a source of uniformly distributed unsigned 32-bit integers
 * @typedef {{ kind: "row" | "column" | "diagonal", index: number }} Line
 * @typedef {{ seq: number, number: number }} Draw
 */

/** The 12 winning lines: 5 rows, 5 columns, 2 diagonals, as card indices. */
export const LINES = /** @type {ReadonlyArray<{ line: Line, cells: readonly number[] }>} */ ([
  ...[0, 1, 2, 3, 4].map((row) => ({ line: /** @type {Line} */ ({ kind: "row", index: row }), cells: [0, 1, 2, 3, 4].map((col) => row * 5 + col) })),
  ...[0, 1, 2, 3, 4].map((col) => ({ line: /** @type {Line} */ ({ kind: "column", index: col }), cells: [0, 1, 2, 3, 4].map((row) => row * 5 + col) })),
  { line: { kind: "diagonal", index: 0 }, cells: [0, 6, 12, 18, 24] },
  { line: { kind: "diagonal", index: 1 }, cells: [4, 8, 12, 16, 20] },
]);

/** Random numbers from the platform's cryptographic generator. */
export function cryptoUint32() {
  return crypto.getRandomValues(new Uint32Array(1))[0] ?? 0;
}

/**
 * An integer in [0, n) without modulo bias: values from the incomplete last
 * bucket of the 32-bit range are rejected and drawn again.
 *
 * @param {number} n 1 ≤ n ≤ 2^32
 * @param {Uint32Source} next
 */
export function randomBelow(n, next) {
  if (!Number.isInteger(n) || n < 1 || n > 2 ** 32) {
    throw new RangeError("n must be an integer between 1 and 2^32");
  }
  const limit = Math.floor(2 ** 32 / n) * n;
  for (;;) {
    const value = next() >>> 0;
    if (value < limit) {
      return value % n;
    }
  }
}

/**
 * The column letter of a number, for example 42 → "N".
 *
 * @param {number} number
 */
export function letterFor(number) {
  return COLUMN_LETTERS[Math.min(4, Math.max(0, Math.floor((number - 1) / 15)))] ?? "B";
}

/**
 * A fresh 128-bit card seed as 32 lowercase hex characters.
 *
 * @param {Uint32Source} [next]
 */
export function createSeed(next = cryptoUint32) {
  return [next(), next(), next(), next()].map((word) => (word >>> 0).toString(16).padStart(8, "0")).join("");
}

/** @param {unknown} seed */
export function isSeed(seed) {
  return typeof seed === "string" && /^[0-9a-f]{32}$/u.test(seed);
}

/**
 * Deterministic generator (xoshiro128**) seeded from a card seed. Only used
 * to lay out cards; draws use the cryptographic generator.
 *
 * @param {string} seed 32 hex characters
 * @returns {Uint32Source}
 */
export function seededSource(seed) {
  if (!isSeed(seed)) {
    throw new TypeError("invalid card seed");
  }
  // splitmix32 spreads the seed bits over the whole state, so even a
  // hand-written low-entropy seed (fixtures) gives a well-mixed card.
  let mix = 0;
  const state = [0, 8, 16, 24].map((at) => {
    mix = (mix + (Number.parseInt(seed.slice(at, at + 8), 16) >>> 0) + 0x9e3779b9) >>> 0;
    let z = mix;
    z = Math.imul(z ^ (z >>> 16), 0x85ebca6b) >>> 0;
    z = Math.imul(z ^ (z >>> 13), 0xc2b2ae35) >>> 0;
    return (z ^ (z >>> 16)) >>> 0;
  });
  if (!state.some((word) => word !== 0)) {
    state[0] = 1;
  }
  let [a, b, c, d] = /** @type {[number, number, number, number]} */ (state);
  const rotl = (/** @type {number} */ x, /** @type {number} */ k) => ((x << k) | (x >>> (32 - k))) >>> 0;
  return () => {
    const result = Math.imul(rotl(Math.imul(b, 5) >>> 0, 7), 9) >>> 0;
    const t = (b << 9) >>> 0;
    c = (c ^ a) >>> 0;
    d = (d ^ b) >>> 0;
    b = (b ^ c) >>> 0;
    a = (a ^ d) >>> 0;
    c = (c ^ t) >>> 0;
    d = rotl(d, 11);
    return result;
  };
}

/**
 * The card for a seed: 25 numbers in row-major order, 0 at the free centre.
 * Each column holds distinct numbers from its range of 15.
 *
 * @param {string} seed
 * @returns {number[]}
 */
export function cardFromSeed(seed) {
  const next = seededSource(seed);
  /** @type {number[]} */
  const card = Array.from({ length: 25 }, () => 0);
  for (let col = 0; col < 5; col += 1) {
    const pool = Array.from({ length: 15 }, (_, i) => col * 15 + i + 1);
    // Partial Fisher–Yates: the first five positions become the column.
    for (let i = 0; i < 5; i += 1) {
      const j = i + randomBelow(15 - i, next);
      [pool[i], pool[j]] = [/** @type {number} */ (pool[j]), /** @type {number} */ (pool[i])];
    }
    for (let row = 0; row < 5; row += 1) {
      card[row * 5 + col] = pool[row] ?? 0;
    }
  }
  card[FREE_INDEX] = 0;
  return card;
}

/**
 * Lines whose five cells are all marked. The free centre always counts.
 *
 * @param {readonly number[]} card
 * @param {(number: number) => boolean} isMarked
 * @returns {Line[]}
 */
export function completedLines(card, isMarked) {
  return LINES.filter(({ cells }) => cells.every((index) => index === FREE_INDEX || isMarked(card[index] ?? -1))).map(({ line }) => line);
}

/**
 * Draw rows from the store, cleaned up: only integers 1–75, ordered by
 * sequence number, each number once (the first record wins). Rows from the
 * store are untrusted, so a duplicate or out-of-range row cannot break a game.
 *
 * @param {ReadonlyArray<Readonly<Record<string, unknown>>>} rows
 * @returns {Draw[]}
 */
export function normaliseDraws(rows) {
  const candidates = rows
    .map((row, position) => ({ seq: row["seq"], number: row["number"], position }))
    .filter(
      (row) =>
        typeof row.seq === "number" &&
        Number.isInteger(row.seq) &&
        row.seq >= 1 &&
        typeof row.number === "number" &&
        Number.isInteger(row.number) &&
        row.number >= 1 &&
        row.number <= MAX_NUMBER,
    )
    .map((row) => ({ seq: /** @type {number} */ (row.seq), number: /** @type {number} */ (row.number), position: row.position }))
    .sort((a, b) => a.seq - b.seq || a.position - b.position);
  const seen = new Set();
  /** @type {Draw[]} */
  const draws = [];
  for (const row of candidates) {
    if (!seen.has(row.number)) {
      seen.add(row.number);
      draws.push({ seq: draws.length + 1, number: row.number });
    }
  }
  return draws;
}

/**
 * The next number for a round: uniformly random among the numbers not drawn
 * yet, or `null` when all 75 are out.
 *
 * @param {Iterable<number>} drawn
 * @param {Uint32Source} [next]
 */
export function drawNext(drawn, next = cryptoUint32) {
  const taken = new Set(drawn);
  const remaining = [];
  for (let n = 1; n <= MAX_NUMBER; n += 1) {
    if (!taken.has(n)) {
      remaining.push(n);
    }
  }
  if (remaining.length === 0) {
    return null;
  }
  return remaining[randomBelow(remaining.length, next)] ?? null;
}

/**
 * Checks a claimed card against the recorded draws.
 *
 * @param {readonly number[]} card
 * @param {readonly Draw[]} draws normalised draws in order
 * @returns {{ valid: boolean, lines: Line[], completedAt: number | null }}
 *   `completedAt` is the 1-based draw after which the first line was complete
 */
export function validateClaim(card, draws) {
  const drawn = new Set();
  let completedAt = null;
  for (const [index, draw] of draws.entries()) {
    drawn.add(draw.number);
    if (completedAt === null && completedLines(card, (n) => drawn.has(n)).length > 0) {
      completedAt = index + 1;
    }
  }
  const lines = completedLines(card, (n) => drawn.has(n));
  return { valid: lines.length > 0, lines, completedAt };
}

/**
 * A nickname as it may be stored: Unicode-normalised, without control or
 * formatting characters, whitespace collapsed, at most 24 characters.
 *
 * @param {unknown} text
 */
export function sanitiseNickname(text) {
  if (typeof text !== "string") {
    return "";
  }
  const cleaned = text
    .normalize("NFC")
    .replace(/[\p{Cc}\p{Cf}\p{Co}\p{Cn}\p{Zl}\p{Zp}]/gu, "")
    .replace(/\s+/gu, " ")
    .trim();
  return Array.from(cleaned).slice(0, NICKNAME_MAX).join("").trim();
}

/** @param {unknown} value */
export function safeEmoji(value) {
  return typeof value === "string" && /** @type {readonly string[]} */ (EMOJI).includes(value) ? value : "⭐";
}

/**
 * A friendly round name such as "Zimtstern 17".
 *
 * @param {Uint32Source} [next]
 */
export function roundName(next = cryptoUint32) {
  return `${ROUND_WORDS[randomBelow(ROUND_WORDS.length, next)] ?? "Lebkuchen"} ${String(2 + randomBelow(98, next))}`;
}

/**
 * A six-digit host code, for example "042117".
 *
 * @param {Uint32Source} [next]
 */
export function hostCode(next = cryptoUint32) {
  return String(randomBelow(1_000_000, next)).padStart(6, "0");
}
