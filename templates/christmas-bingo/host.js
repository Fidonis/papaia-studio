// SPDX-License-Identifier: MIT
// Copyright Fidonis GmbH and contributors
//
// Host view for the projector: draw numbers, show the board of all 75
// numbers, check bingo calls against the recorded draws and confirm them.
// @ts-check

import { COLUMN_LETTERS, MAX_NUMBER, cardFromSeed, drawNext, isSeed, letterFor, roundName, validateClaim } from "./bingo.js";
import { db, hashHostCode, startPolling } from "./data.js";
import { $, h, notice } from "./ui.js";

/** @typedef {import("./data.js").Round} Round */
/** @typedef {import("./data.js").Player} Player */
/** @typedef {import("./data.js").Claim} Claim */
/** @typedef {import("./bingo.js").Draw} Draw */
/** @typedef {import("./bingo.js").Line} Line */
/**
 * @typedef {{
 *   readonly i18n: import("./i18n.js").I18n,
 *   readonly appName: string,
 *   report(error: unknown): void,
 *   go(path: string): Promise<void>,
 *   setPath(path: string): void,
 *   rememberCard(card: { roundId: string, playerId: string, nickname: string, emoji: string }): void,
 *   celebrate(text: string): void,
 *   showView(view: "lobby" | "host" | "player"): void,
 * }} Context
 */

const POLL_MS = 2500;
const RECENT = 5;

/**
 * @param {import("./i18n.js").I18n} i18n
 * @param {Line} line
 */
export function lineLabel(i18n, line) {
  if (line.kind === "row") {
    return i18n.t("line.row", { n: line.index + 1 });
  }
  if (line.kind === "column") {
    return i18n.t("line.column", { letter: COLUMN_LETTERS[line.index] ?? "" });
  }
  return i18n.t("line.diagonal");
}

/**
 * Fills a ball element (`.ball-letter`, `.ball-number`) with a number.
 *
 * @param {HTMLElement} ball
 * @param {number | null} number
 * @param {string} emptyText
 */
export function fillBall(ball, number, emptyText) {
  const letter = ball.querySelector(".ball-letter");
  const digits = ball.querySelector(".ball-number");
  if (letter === null || digits === null) {
    return;
  }
  ball.classList.toggle("empty", number === null);
  const letterText = number === null ? "" : letterFor(number);
  const digitText = number === null ? emptyText : String(number);
  // Only touch the text when it changes: the host's ball is a live region.
  if (letter.textContent !== letterText || digits.textContent !== digitText) {
    letter.textContent = letterText;
    digits.textContent = digitText;
  }
}

/**
 * Small balls for the most recent numbers, newest first.
 *
 * @param {HTMLElement} list
 * @param {readonly Draw[]} draws
 * @param {number} count
 */
export function fillRecent(list, draws, count) {
  list.replaceChildren(
    ...draws
      .slice(Math.max(0, draws.length - 1 - count), Math.max(0, draws.length - 1))
      .reverse()
      .map((draw) =>
        h("li", { class: `ball mini-ball col-${letterFor(draw.number)}` }, [
          h("span", { class: "ball-letter" }, [letterFor(draw.number)]),
          h("span", { class: "ball-number" }, [String(draw.number)]),
        ]),
      ),
  );
}

/** @param {Context} ctx */
export function createHost(ctx) {
  /** @type {Round | null} */
  let round = null;
  let code = "";
  /** @type {Draw[]} */
  let draws = [];
  /** @type {Map<string, Player>} */
  let players = new Map();
  /** @type {Claim[]} */
  let claims = [];
  /** @type {Set<string>} */
  let seenClaims = new Set();
  /** @type {{ stop(): void, now(): void } | null} */
  let poll = null;
  let tick = 0;
  let drawing = false;
  let wired = false;

  const t = (/** @type {string} */ key, /** @type {Record<string, string | number>} */ values = {}) => ctx.i18n.t(key, values);

  function buildBoard() {
    const body = $("#board-body", HTMLElement);
    body.replaceChildren(
      ...COLUMN_LETTERS.map((letter, col) =>
        h("tr", { class: `col-${letter}` }, [
          h("th", { scope: "row" }, [letter]),
          ...Array.from({ length: 15 }, (_, i) => {
            const n = col * 15 + i + 1;
            return h("td", { "data-n": String(n) }, [h("span", { class: "n" }, [String(n)]), h("span", { class: "visually-hidden mark" }, [""])]);
          }),
        ]),
      ),
    );
  }

  function renderDraws() {
    const drawn = new Set(draws.map((draw) => draw.number));
    const latest = draws.at(-1)?.number ?? null;
    for (const cell of document.querySelectorAll("#board-body td")) {
      if (!(cell instanceof HTMLElement)) {
        continue;
      }
      const n = Number(cell.dataset["n"]);
      const isDrawn = drawn.has(n);
      cell.classList.toggle("drawn", isDrawn);
      cell.classList.toggle("latest", n === latest);
      const mark = cell.querySelector(".mark");
      if (mark !== null) {
        mark.textContent = isDrawn ? `, ${t("board.drawn")}` : "";
      }
    }
    const ball = $("#current-ball", HTMLElement);
    fillBall(ball, latest, t("draw.none"));
    fillRecent($("#recent-list", HTMLElement), draws, RECENT);
    $("#host-progress", HTMLElement).textContent = t("host.progress", { count: draws.length });
    const button = $("#draw", HTMLButtonElement);
    const closed = round?.status === "closed";
    const allOut = draws.length >= MAX_NUMBER;
    button.disabled = drawing || closed || allOut || document.body.dataset["killed"] === "true";
    button.textContent = closed ? t("host.round_closed") : allOut ? t("draw.all_done") : t("draw.button");
    $("#end-round", HTMLButtonElement).hidden = closed;
  }

  function renderPlayers() {
    const count = players.size;
    $("#host-players", HTMLElement).textContent = count === 1 ? t("host.players_one") : t("host.players", { count });
  }

  /** @param {Claim} claim */
  function claimItem(claim) {
    const playerRow = players.get(claim.playerId);
    const name = playerRow?.nickname ?? "?";
    const emoji = playerRow?.emoji ?? "⭐";
    const seed = playerRow?.seed ?? "";
    const result = isSeed(seed) ? validateClaim(cardFromSeed(seed), draws) : { valid: false, lines: [], completedAt: null };
    const lineText = result.lines.map((line) => lineLabel(ctx.i18n, line)).join(", ");
    const verdict = result.valid
      ? h("p", { class: "verdict valid" }, [
          h("span", { "aria-hidden": "true" }, ["✓ "]),
          t("claims.valid", { line: lineText }),
          result.completedAt === null ? "" : ` (${t("claims.since", { count: result.completedAt })})`,
        ])
      : h("p", { class: "verdict invalid" }, [h("span", { "aria-hidden": "true" }, ["✗ "]), t("claims.invalid")]);
    const children = [h("p", { class: "claimant" }, [h("span", { class: "emoji", "aria-hidden": "true" }, [emoji]), " ", name]), verdict];
    if (claim.status === "pending" && round?.status !== "closed") {
      const confirm = h("button", { type: "button", class: "primary", "aria-label": t("claims.confirm_label", { name }) }, [t("claims.confirm")]);
      const reject = h("button", { type: "button", "aria-label": t("claims.reject_label", { name }) }, [t("claims.reject")]);
      confirm.disabled = !result.valid;
      confirm.addEventListener("click", () => void decide(claim, "confirmed", lineText, `${emoji} ${name}`));
      reject.addEventListener("click", () => void decide(claim, "rejected", "", name));
      children.push(h("div", { class: "claim-actions" }, [confirm, reject]));
    }
    return h("li", { class: `claim ${claim.status} ${result.valid ? "is-valid" : "is-invalid"}`, "data-claim": claim.id }, children);
  }

  let claimsShown = "";

  function renderClaims() {
    // Rebuild only when something changed, so a focused button survives the polling.
    const signature = JSON.stringify([
      claims.map((claim) => [claim.id, claim.status, claim.line]),
      [...players.keys()].length,
      draws.length,
      round?.status,
    ]);
    if (signature === claimsShown) {
      return;
    }
    claimsShown = signature;
    const pending = claims.filter((claim) => claim.status === "pending");
    const confirmed = claims.filter((claim) => claim.status === "confirmed");
    $("#claims", HTMLElement).replaceChildren(...pending.map(claimItem));
    $("#no-claims", HTMLElement).hidden = pending.length > 0;
    $("#winners-block", HTMLElement).hidden = confirmed.length === 0;
    $("#winners", HTMLElement).replaceChildren(
      ...confirmed.map((claim) => {
        const playerRow = players.get(claim.playerId);
        return h("li", {}, [
          h("span", { class: "emoji", "aria-hidden": "true" }, [playerRow?.emoji ?? "⭐"]),
          ` ${playerRow?.nickname ?? "?"}`,
          claim.line === "" ? "" : h("span", { class: "muted" }, [` – ${claim.line}`]),
        ]);
      }),
    );
  }

  function renderHeader() {
    if (round === null) {
      return;
    }
    $("#host-round", HTMLElement).textContent = t("player.round", { round: round.name });
    $("#host-join", HTMLElement).textContent = round.status === "closed" ? t("host.round_closed") : t("host.join", { app: ctx.appName, round: round.name });
  }

  async function refresh() {
    if (round === null) {
      return;
    }
    const roundId = round.id;
    tick += 1;
    const [freshRound, freshClaims] = await Promise.all([tick % 4 === 1 ? db.round(roundId) : Promise.resolve(round), db.claims(roundId)]);
    if (freshRound === null) {
      notice.error(t("host.gone"));
      await ctx.go("/");
      return;
    }
    if (tick % 2 === 1 || freshClaims.some((claim) => !players.has(claim.playerId))) {
      players = new Map((await db.players(roundId)).map((p) => [p.id, p]));
      renderPlayers();
    }
    round = freshRound;
    claims = freshClaims;
    for (const claim of claims) {
      if (claim.status === "pending" && !seenClaims.has(claim.id)) {
        notice.status(t("claims.new", { name: players.get(claim.playerId)?.nickname ?? "?" }));
      }
      seenClaims.add(claim.id);
    }
    renderHeader();
    renderClaims();
    renderDraws();
  }

  async function draw() {
    if (round === null || drawing) {
      return;
    }
    const number = drawNext(draws.map((d) => d.number));
    if (number === null) {
      renderDraws();
      return;
    }
    drawing = true;
    renderDraws();
    try {
      await db.addDraw(round.id, draws.length + 1, number);
      draws = [...draws, { seq: draws.length + 1, number }];
      const ball = $("#current-ball", HTMLElement);
      ball.classList.remove("pop");
      // Restart the CSS animation (reading offsetWidth forces a reflow).
      void ball.offsetWidth;
      ball.classList.add("pop");
    } catch (error) {
      ctx.report(error);
    } finally {
      drawing = false;
      renderDraws();
      renderClaims();
      $("#draw", HTMLButtonElement).focus();
    }
  }

  /**
   * @param {Claim} claim
   * @param {"confirmed" | "rejected"} status
   * @param {string} line
   * @param {string} name
   */
  async function decide(claim, status, line, name) {
    try {
      await db.decideClaim(claim.id, status, line);
      claims = claims.map((other) => (other.id === claim.id ? { ...other, status, line } : other));
      renderClaims();
      notice.status(t(status === "confirmed" ? "claims.confirmed" : "claims.rejected", { name }));
      if (status === "confirmed") {
        const playerRow = players.get(claim.playerId);
        ctx.celebrate(t("celebrate.host", { emoji: playerRow?.emoji ?? "⭐", name: playerRow?.nickname ?? "?", line }));
      } else {
        $("#claims-heading", HTMLElement).focus();
      }
    } catch (error) {
      ctx.report(error);
    }
  }

  async function newRound() {
    if (round === null || !window.confirm(t("host.confirm_new", { round: round.name }))) {
      return;
    }
    try {
      const name = roundName();
      const id = await db.createRound({ name, hostHash: "" });
      if (code !== "") {
        await db.setHostHash(id, await hashHostCode(id, code));
      }
      await db.closeRound(round.id, id);
      const next = await db.round(id);
      if (next === null) {
        throw Object.assign(new Error("round vanished"), { code: "not_found" });
      }
      await enter(next, code);
      notice.status(t("host.started", { round: next.name }));
      ctx.setPath(`/round/${id}/host`);
    } catch (error) {
      ctx.report(error);
    }
  }

  async function endRound() {
    if (round === null || !window.confirm(t("host.confirm_end", { round: round.name }))) {
      return;
    }
    try {
      await db.closeRound(round.id);
      round = { ...round, status: "closed" };
      renderHeader();
      renderDraws();
      renderClaims();
      notice.status(t("host.ended"));
    } catch (error) {
      ctx.report(error);
    }
  }

  async function deleteRound() {
    if (round === null || !window.confirm(t("host.confirm_delete", { round: round.name }))) {
      return;
    }
    try {
      await db.deleteRound(round.id);
      stop();
      round = null;
      await ctx.go("/");
      notice.status(t("host.deleted"));
    } catch (error) {
      ctx.report(error);
    }
  }

  function wire() {
    if (wired) {
      return;
    }
    wired = true;
    buildBoard();
    $("#draw", HTMLButtonElement).addEventListener("click", () => void draw());
    $("#new-round", HTMLButtonElement).addEventListener("click", () => void newRound());
    $("#end-round", HTMLButtonElement).addEventListener("click", () => void endRound());
    $("#delete-round", HTMLButtonElement).addEventListener("click", () => void deleteRound());
    $("#leave-host", HTMLButtonElement).addEventListener("click", () => void ctx.go("/"));
    $("#claims-heading", HTMLElement).tabIndex = -1;
  }

  function stop() {
    poll?.stop();
    poll = null;
  }

  /**
   * @param {Round} next
   * @param {string} hostCode the code typed or generated on this device ("" if unknown)
   */
  async function enter(next, hostCode) {
    wire();
    stop();
    round = next;
    code = hostCode;
    draws = await db.draws(next.id);
    players = new Map();
    claims = [];
    claimsShown = "";
    seenClaims = new Set();
    tick = 0;
    ctx.showView("host");
    renderHeader();
    renderPlayers();
    renderDraws();
    renderClaims();
    poll = startPolling(refresh, POLL_MS, ctx.report);
    $("#draw", HTMLButtonElement).focus();
  }

  return { enter, stop };
}
