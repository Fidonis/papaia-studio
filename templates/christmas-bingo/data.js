// SPDX-License-Identifier: MIT
// Copyright Fidonis GmbH and contributors
//
// Access to the four app store tables. Every row read from the store is
// untrusted: it is parsed into a typed record here, and the UI only ever puts
// those values into textContent.
//
//   rounds   name, status (open | closed), host_hash, next_round_id, timestamps
//   players  round_id, nickname, emoji, seed (the card), joined_at
//   draws    round_id, seq, number, drawn_at
//   claims   round_id, player_id, status (pending | confirmed | rejected), …
//
// No column holds a real name, an e-mail address or a user id: the platform
// keeps the creator's pseudonym in a system column for retention and erasure,
// the app never sees or stores it.
// @ts-check

import { studio } from "./vendor/papaia-studio-sdk/index.js";
import { normaliseDraws, safeEmoji, sanitiseNickname } from "./bingo.js";

/** @typedef {import("./vendor/papaia-studio-sdk/index.js").Row} Row */
/** @typedef {import("./bingo.js").Draw} Draw */
/** @typedef {{ id: string, name: string, status: "open" | "closed", hostHash: string, nextRoundId: string, startedAt: string }} Round */
/** @typedef {{ id: string, roundId: string, nickname: string, emoji: string, seed: string }} Player */
/** @typedef {{ id: string, roundId: string, playerId: string, status: "pending" | "confirmed" | "rejected", line: string, claimedAt: string }} Claim */

const MAX_PAGES = 5;

/** @param {Readonly<Record<string, unknown>>} row @param {string} key */
function text(row, key) {
  const value = row[key];
  return typeof value === "string" ? value : "";
}

/** @param {Readonly<Record<string, unknown>>} row @returns {Round} */
export function toRound(row) {
  return {
    id: String(row["id"] ?? ""),
    name: text(row, "name").slice(0, 60),
    status: row["status"] === "closed" ? "closed" : "open",
    hostHash: text(row, "host_hash"),
    nextRoundId: text(row, "next_round_id"),
    startedAt: text(row, "started_at"),
  };
}

/** @param {Readonly<Record<string, unknown>>} row @returns {Player} */
export function toPlayer(row) {
  return {
    id: String(row["id"] ?? ""),
    roundId: text(row, "round_id"),
    nickname: sanitiseNickname(row["nickname"]) || "?",
    emoji: safeEmoji(row["emoji"]),
    seed: text(row, "seed"),
  };
}

/** @param {Readonly<Record<string, unknown>>} row @returns {Claim} */
export function toClaim(row) {
  const status = row["status"];
  return {
    id: String(row["id"] ?? ""),
    roundId: text(row, "round_id"),
    playerId: text(row, "player_id"),
    status: status === "confirmed" || status === "rejected" ? status : "pending",
    line: text(row, "line").slice(0, 40),
    claimedAt: text(row, "claimed_at"),
  };
}

/**
 * All rows of a query, bounded: a bingo round with more than 5,000 players or
 * claims is a bug, not a party.
 *
 * @param {string} table
 * @param {import("./vendor/papaia-studio-sdk/index.js").StoreQueryOptions} options
 * @returns {Promise<Row[]>}
 */
async function queryAll(table, options) {
  /** @type {Row[]} */
  const rows = [];
  /** @type {string | null} */
  let pageToken = null;
  for (let page = 0; page < MAX_PAGES; page += 1) {
    /** @type {import("./vendor/papaia-studio-sdk/index.js").StoreQueryResult} */
    const result = await studio.store.query(table, { ...options, limit: 1000, ...(pageToken === null ? {} : { pageToken }) });
    rows.push(...result.rows);
    pageToken = result.nextPageToken;
    if (pageToken === null) {
      break;
    }
  }
  return rows;
}

const now = () => new Date().toISOString();

export const db = {
  /** Open rounds, newest first. */
  async openRounds() {
    const { rows } = await studio.store.query("rounds", {
      where: { status: "open" },
      orderBy: [{ column: "started_at", direction: "desc" }],
      limit: 20,
    });
    return rows.map(toRound);
  },

  /** @param {string} id */
  async round(id) {
    const { rows } = await studio.store.query("rounds", { where: { id }, limit: 1 });
    return rows[0] === undefined ? null : toRound(rows[0]);
  },

  /** @param {{ name: string, hostHash: string }} round */
  async createRound({ name, hostHash }) {
    const { ids } = await studio.store.insert("rounds", { name, status: "open", host_hash: hostHash, next_round_id: "", started_at: now() });
    const id = ids[0];
    if (id === undefined) {
      throw Object.assign(new Error("insert returned no id"), { code: "unsupported" });
    }
    return id;
  },

  /** @param {string} id @param {string} hostHash */
  async setHostHash(id, hostHash) {
    await studio.store.update("rounds", { id }, { host_hash: hostHash });
  },

  /** @param {string} id @param {string} [nextRoundId] */
  async closeRound(id, nextRoundId = "") {
    await studio.store.update("rounds", { id }, { status: "closed", next_round_id: nextRoundId, closed_at: now() });
  },

  /**
   * Deletes a round and everything that belongs to it, children first.
   *
   * @param {string} roundId
   */
  async deleteRound(roundId) {
    for (const table of ["claims", "draws", "players"]) {
      await studio.store.delete(table, { round_id: roundId });
    }
    await studio.store.delete("rounds", { id: roundId });
  },

  /** @param {string} roundId @param {number} [afterSeq] @returns {Promise<Row[]>} */
  async drawRows(roundId, afterSeq = 0) {
    return queryAll("draws", {
      where: afterSeq > 0 ? { round_id: roundId, seq: { gt: afterSeq } } : { round_id: roundId },
      orderBy: [{ column: "seq", direction: "asc" }],
    });
  },

  /** @param {string} roundId @returns {Promise<Draw[]>} */
  async draws(roundId) {
    return normaliseDraws(await db.drawRows(roundId));
  },

  /** @param {string} roundId @param {number} seq @param {number} number */
  async addDraw(roundId, seq, number) {
    await studio.store.insert("draws", { round_id: roundId, seq, number, drawn_at: now() });
  },

  /** @param {string} roundId */
  async players(roundId) {
    return (await queryAll("players", { where: { round_id: roundId }, orderBy: [{ column: "joined_at", direction: "asc" }] })).map(toPlayer);
  },

  /** @param {string} id */
  async player(id) {
    const { rows } = await studio.store.query("players", { where: { id }, limit: 1 });
    return rows[0] === undefined ? null : toPlayer(rows[0]);
  },

  /** @param {{ roundId: string, nickname: string, emoji: string, seed: string }} player */
  async addPlayer({ roundId, nickname, emoji, seed }) {
    const { ids } = await studio.store.insert("players", { round_id: roundId, nickname, emoji, seed, joined_at: now() });
    const id = ids[0];
    if (id === undefined) {
      throw Object.assign(new Error("insert returned no id"), { code: "unsupported" });
    }
    return id;
  },

  /** @param {string} roundId */
  async claims(roundId) {
    return (await queryAll("claims", { where: { round_id: roundId }, orderBy: [{ column: "claimed_at", direction: "asc" }] })).map(toClaim);
  },

  /** @param {string} playerId */
  async claimsOf(playerId) {
    const { rows } = await studio.store.query("claims", {
      where: { player_id: playerId },
      orderBy: [{ column: "claimed_at", direction: "desc" }],
      limit: 1,
    });
    return rows.map(toClaim);
  },

  /** @param {{ roundId: string, playerId: string, drawCount: number }} claim */
  async addClaim({ roundId, playerId, drawCount }) {
    await studio.store.insert("claims", {
      round_id: roundId,
      player_id: playerId,
      status: "pending",
      draw_count: drawCount,
      line: "",
      claimed_at: now(),
    });
  },

  /** @param {string} id @param {"confirmed" | "rejected"} status @param {string} line */
  async decideClaim(id, status, line) {
    await studio.store.update("claims", { id }, { status, line, decided_at: now() });
  },
};

/**
 * SHA-256 of the round id and the host code, hex encoded. The store only
 * keeps this hash; the code itself never leaves the host's screen.
 *
 * @param {string} roundId
 * @param {string} code
 * @returns {Promise<string>}
 */
export async function hashHostCode(roundId, code) {
  const bytes = new TextEncoder().encode(`christmas-bingo:${roundId}:${code}`);
  const digest = new Uint8Array(await crypto.subtle.digest("SHA-256", bytes));
  return Array.from(digest, (byte) => byte.toString(16).padStart(2, "0")).join("");
}

/** @param {unknown} error */
export function errorCode(error) {
  return typeof error === "object" && error !== null && "code" in error ? String(error.code) : "";
}

/**
 * Repeats `task` every `intervalMs` (with a little jitter so a hundred
 * phones do not ask at the same moment). Pauses while the page is hidden,
 * waits for `retryAfter` when rate limited and stops for good after a kill
 * switch or an ended session.
 *
 * @param {() => Promise<void>} task
 * @param {number} intervalMs
 * @param {(error: unknown) => void} onError
 */
export function startPolling(task, intervalMs, onError) {
  let stopped = false;
  /** @type {ReturnType<typeof setTimeout> | undefined} */
  let timer;
  let failures = 0;

  const schedule = (/** @type {number} */ delay) => {
    if (!stopped) {
      timer = setTimeout(() => void tick(), delay);
    }
  };

  async function tick() {
    if (stopped) {
      return;
    }
    if (document.hidden) {
      schedule(intervalMs);
      return;
    }
    try {
      await task();
      failures = 0;
      schedule(intervalMs * (0.85 + Math.random() * 0.3));
    } catch (error) {
      const code = errorCode(error);
      if (code === "killed" || code === "session_expired" || code === "not_embedded") {
        stopped = true;
        onError(error);
        return;
      }
      failures += 1;
      onError(error);
      const retryAfter =
        typeof error === "object" && error !== null && "retryAfter" in error && typeof error.retryAfter === "number" ? error.retryAfter * 1000 : 0;
      schedule(Math.max(retryAfter, Math.min(30_000, intervalMs * 2 ** Math.min(failures, 4))));
    }
  }

  const onVisible = () => {
    if (!document.hidden && !stopped) {
      clearTimeout(timer);
      schedule(0);
    }
  };
  document.addEventListener("visibilitychange", onVisible);
  schedule(0);

  return {
    stop() {
      stopped = true;
      clearTimeout(timer);
      document.removeEventListener("visibilitychange", onVisible);
    },
    /** Runs the task now instead of waiting for the next tick. */
    now() {
      if (!stopped) {
        clearTimeout(timer);
        schedule(0);
      }
    },
  };
}
