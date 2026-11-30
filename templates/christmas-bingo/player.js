// SPDX-License-Identifier: MIT
// Copyright Fidonis GmbH and contributors
//
// Player view for phones: the personal 5×5 card (from the seed stored with
// the player row), tap to mark, drawn numbers highlighted, and a "Bingo!"
// button that only lights up when a line is complete with drawn numbers.
// @ts-check

import { FREE_INDEX, LINES, cardFromSeed, completedLines, createSeed, isSeed, letterFor, normaliseDraws } from "./bingo.js";
import { db, startPolling } from "./data.js";
import { fillBall, fillRecent } from "./host.js";
import { $, h, notice } from "./ui.js";

/** @typedef {import("./data.js").Round} Round */
/** @typedef {import("./data.js").Player} Player */
/** @typedef {import("./data.js").Claim} Claim */
/** @typedef {import("./vendor/papaia-studio-sdk/index.js").Row} Row */
/** @typedef {import("./host.js").Context} Context */

const POLL_MS = 3000;

/** @param {Context} ctx */
export function createPlayer(ctx) {
  /** @type {Player | null} */
  let me = null;
  /** @type {Round | null} */
  let round = null;
  /** @type {number[]} */
  let card = [];
  /** @type {Row[]} */
  let drawRows = [];
  /** @type {Set<number>} */
  let drawn = new Set();
  /** @type {Set<number>} */
  let marked = new Set();
  /** @type {Claim | null} */
  let claim = null;
  let lastRawSeq = 0;
  let lastCount = 0;
  let celebrated = false;
  /** @type {{ stop(): void, now(): void } | null} */
  let poll = null;
  let wired = false;

  const t = (/** @type {string} */ key, /** @type {Record<string, string | number>} */ values = {}) => ctx.i18n.t(key, values);
  const autoMark = () => $("#auto-mark", HTMLInputElement).checked;

  /** Numbers that are both marked and drawn: only these count for a line. */
  const counts = (/** @type {number} */ n) => marked.has(n) && drawn.has(n);

  function buildCard() {
    const star = $("#star-template", HTMLTemplateElement);
    $("#bingo-card", HTMLElement).replaceChildren(
      ...card.map((n, index) => {
        if (index === FREE_INDEX) {
          const free = h("div", { class: "cell free", role: "img", "aria-label": t("player.free") });
          free.append(star.content.cloneNode(true));
          return free;
        }
        const button = h("button", { type: "button", class: `cell col-${letterFor(n)}`, "data-n": String(n), "aria-pressed": "false" }, [String(n)]);
        button.addEventListener("click", () => {
          if (marked.has(n)) {
            marked.delete(n);
          } else {
            marked.add(n);
          }
          renderCard();
        });
        return button;
      }),
    );
  }

  function renderCard() {
    for (const cell of document.querySelectorAll("#bingo-card button.cell")) {
      if (!(cell instanceof HTMLButtonElement)) {
        continue;
      }
      const n = Number(cell.dataset["n"]);
      const isDrawn = drawn.has(n);
      cell.classList.toggle("drawn", isDrawn);
      cell.classList.toggle("marked", marked.has(n));
      cell.setAttribute("aria-pressed", String(marked.has(n)));
      cell.setAttribute("aria-label", t(isDrawn ? "player.cell_drawn" : "player.cell", { letter: letterFor(n), number: n }));
    }
    const lines = completedLines(card, counts);
    // Highlight the cells of complete lines.
    const inLine = new Set(
      LINES.filter(({ line }) => lines.some((done) => done.kind === line.kind && done.index === line.index)).flatMap(({ cells }) => cells),
    );
    for (const [index, cell] of document.querySelectorAll("#bingo-card .cell").entries()) {
      cell.classList.toggle("in-line", inLine.has(index));
    }
    renderBingoButton(lines.length > 0);
  }

  /** @param {boolean} ready */
  function renderBingoButton(ready) {
    const button = $("#bingo", HTMLButtonElement);
    const closed = round?.status === "closed";
    const waiting = claim?.status === "pending";
    const won = claim?.status === "confirmed";
    button.disabled = !ready || closed || waiting || won || document.body.dataset["killed"] === "true";
    button.classList.toggle("ready", !button.disabled);
    // After a confirmed bingo or the end of the round the button has nothing left to do.
    button.hidden = won || closed;
    const hint = $("#bingo-hint", HTMLElement);
    hint.hidden = button.hidden;
    hint.textContent = ready && !button.disabled ? t("player.ready") : t("player.hint");
  }

  function renderDraws() {
    const draws = normaliseDraws(drawRows);
    drawn = new Set(draws.map((draw) => draw.number));
    if (autoMark()) {
      for (const n of card) {
        if (drawn.has(n)) {
          marked.add(n);
        }
      }
    }
    const latest = draws.at(-1)?.number ?? null;
    fillBall($("#player-ball", HTMLElement), latest, t("player.none"));
    fillRecent($("#player-recent", HTMLElement), draws, 4);
    if (draws.length > lastCount && lastCount > 0 && latest !== null) {
      $("#announce", HTMLElement).textContent = t("player.new_number", { letter: letterFor(latest), number: latest });
      const ball = $("#player-ball", HTMLElement);
      ball.classList.remove("pop");
      void ball.offsetWidth;
      ball.classList.add("pop");
    }
    lastCount = draws.length;
    renderCard();
  }

  function renderState() {
    const state = $("#claim-state", HTMLElement);
    const next = $("#next-round", HTMLButtonElement);
    /** @type {string} */
    let text = "";
    let kind = "";
    if (claim?.status === "pending") {
      text = t("player.claim_pending");
      kind = "pending";
    } else if (claim?.status === "confirmed") {
      text = t("player.claim_confirmed");
      kind = "confirmed";
    } else if (claim?.status === "rejected") {
      text = t("player.claim_rejected");
      kind = "rejected";
    }
    if (round?.status === "closed") {
      text = text === "" || kind === "pending" ? t("player.round_closed") : `${text} ${t("player.round_closed")}`;
      kind = kind === "confirmed" ? "confirmed" : "closed";
    }
    // A status region: only write when the text changes, or it is announced on every poll.
    if (state.textContent !== text) {
      state.textContent = text;
    }
    state.hidden = text === "";
    state.dataset["kind"] = kind;
    next.hidden = round?.status !== "closed" || round.nextRoundId === "";
    renderCard();
  }

  async function refresh() {
    if (me === null || round === null) {
      return;
    }
    const roundId = round.id;
    const [freshRound, rows, claims] = await Promise.all([
      db.round(roundId),
      db.drawRows(roundId, lastRawSeq),
      claim?.status === "pending" ? db.claimsOf(me.id) : Promise.resolve(claim === null ? [] : [claim]),
    ]);
    if (freshRound === null) {
      notice.error(t("player.gone"));
      stop();
      return;
    }
    round = freshRound;
    if (rows.length > 0) {
      drawRows = [...drawRows, ...rows];
      lastRawSeq = Math.max(lastRawSeq, ...rows.map((row) => (typeof row["seq"] === "number" ? row["seq"] : 0)));
      renderDraws();
    }
    const fresh = claims[0] ?? null;
    if (fresh !== null && claim !== null && fresh.status !== claim.status) {
      claim = fresh;
      if (fresh.status === "confirmed" && !celebrated && me !== null) {
        celebrated = true;
        ctx.celebrate(t("celebrate.player", { name: me.nickname }));
      }
    }
    renderState();
    if (round.status === "closed" && round.nextRoundId === "" && claim?.status !== "pending") {
      stop();
    }
    if (round.nextRoundId !== "") {
      const nextRound = await db.round(round.nextRoundId);
      $("#next-round", HTMLButtonElement).textContent = t("player.next_round", { round: nextRound?.name ?? "" });
      stop();
    }
  }

  async function callBingo() {
    if (me === null || round === null) {
      return;
    }
    const button = $("#bingo", HTMLButtonElement);
    button.disabled = true;
    try {
      await db.addClaim({ roundId: round.id, playerId: me.id, drawCount: drawn.size });
      const claims = await db.claimsOf(me.id);
      claim = claims[0] ?? { id: "", roundId: round.id, playerId: me.id, status: "pending", line: "", claimedAt: "" };
      renderState();
      poll?.now();
    } catch (error) {
      ctx.report(error);
      renderCard();
    }
  }

  async function joinNext() {
    if (me === null || round === null || round.nextRoundId === "") {
      return;
    }
    try {
      const id = await db.addPlayer({ roundId: round.nextRoundId, nickname: me.nickname, emoji: me.emoji, seed: createSeed() });
      ctx.rememberCard({ roundId: round.nextRoundId, playerId: id, nickname: me.nickname, emoji: me.emoji });
      await ctx.go(`/round/${round.nextRoundId}/card/${id}`);
    } catch (error) {
      ctx.report(error);
    }
  }

  function wire() {
    if (wired) {
      return;
    }
    wired = true;
    $("#bingo", HTMLButtonElement).addEventListener("click", () => void callBingo());
    $("#next-round", HTMLButtonElement).addEventListener("click", () => void joinNext());
    $("#leave-player", HTMLButtonElement).addEventListener("click", () => {
      if (me !== null) {
        $("#nickname", HTMLInputElement).value = me.nickname;
      }
      void ctx.go("/");
    });
    $("#auto-mark", HTMLInputElement).addEventListener("change", renderDraws);
  }

  function stop() {
    poll?.stop();
    poll = null;
  }

  /** @param {string} playerId */
  async function enter(playerId) {
    wire();
    stop();
    try {
      const player = await db.player(playerId);
      const found = player === null ? null : await db.round(player.roundId);
      if (player === null || found === null || !isSeed(player.seed)) {
        ctx.showView("lobby");
        notice.error(t("player.gone"));
        return;
      }
      me = player;
      round = found;
      card = cardFromSeed(player.seed);
      drawRows = await db.drawRows(found.id);
      lastRawSeq = Math.max(0, ...drawRows.map((row) => (typeof row["seq"] === "number" ? row["seq"] : 0)));
      lastCount = 0;
      marked = new Set();
      claim = (await db.claimsOf(player.id))[0] ?? null;
      celebrated = claim?.status === "confirmed";
      ctx.showView("player");
      $("#player-name", HTMLElement).replaceChildren(h("span", { class: "emoji", "aria-hidden": "true" }, [player.emoji]), ` ${player.nickname}`);
      $("#player-round", HTMLElement).textContent = t("player.round", { round: found.name });
      buildCard();
      renderDraws();
      renderState();
      poll = startPolling(refresh, POLL_MS, ctx.report);
    } catch (error) {
      ctx.showView("lobby");
      ctx.report(error);
    }
  }

  return { enter, stop };
}
