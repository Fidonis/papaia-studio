// SPDX-License-Identifier: MIT
// Copyright Fidonis GmbH and contributors
//
// Christmas bingo for the company party. One app, two roles:
//
// - the host (Spielleitung) starts a round on the laptop at the projector,
//   draws numbers and confirms bingo calls (host.js);
// - players (Mitspielende) join on their phones with a nickname and get a
//   5×5 card derived from a random seed (player.js).
//
// All shared state lives in the app store (data.js); clients poll it. The
// game rules are in bingo.js, without DOM or SDK, and unit tested.
//
// Inner paths (deep links, kept by the shell across reloads):
//   /                          start page
//   /round/<id>                start page with that round preselected (join link)
//   /round/<id>/host           start page, "continue as host" for that round
//   /round/<id>/card/<player>  a player's card
// @ts-check

import { studio } from "./vendor/papaia-studio-sdk/index.js";
import { EMOJI, createSeed, hostCode, roundName, sanitiseNickname } from "./bingo.js";
import { db, errorCode, hashHostCode, startPolling } from "./data.js";
import { createHost } from "./host.js";
import { createI18n } from "./i18n.js";
import { MESSAGES } from "./messages.js";
import { createPlayer } from "./player.js";
import { $, h, isFatal, lockAfterKill, notice } from "./ui.js";

/** @typedef {import("./data.js").Round} Round */
/** @typedef {"lobby" | "host" | "player"} View */

const ID = /^[A-Za-z0-9_-]{1,64}$/u;

let i18n = createI18n(MESSAGES, navigator.language);
let appName = "";
let killed = false;
/** @type {Round[]} */
let openRounds = [];
/** @type {string} */
let preselectedRound = "";
/** @type {{ stop(): void, now(): void } | null} */
let lobbyPoll = null;
/**
 * Cards joined from this page, kept in memory only (apps have no browser
 * storage), so "Leave round" by mistake is not the end of the game.
 *
 * @type {{ roundId: string, playerId: string, nickname: string, emoji: string }[]}
 */
const myCards = [];

/** @param {unknown} error */
function report(error) {
  if (errorCode(error) === "killed") {
    onKilled();
    return;
  }
  notice.error(i18n.errorText(error));
}

function onKilled() {
  if (killed) {
    return;
  }
  killed = true;
  lobbyPoll?.stop();
  host.stop();
  player.stop();
  lockAfterKill(i18n.t("common.killed"));
}

/** @param {View} view */
function showView(view) {
  if (document.body.dataset["view"] !== view) {
    notice.status("");
  }
  document.body.dataset["view"] = view;
  for (const name of /** @type {const} */ (["lobby", "host", "player"])) {
    $(`#${name}`, HTMLElement).hidden = name !== view;
  }
  if (view === "lobby") {
    if (lobbyPoll === null && !killed) {
      lobbyPoll = startPolling(loadRounds, 5000, report);
    }
  } else {
    lobbyPoll?.stop();
    lobbyPoll = null;
  }
}

/** @param {string} path */
async function go(path) {
  await studio.ui.navigate(path).catch(() => undefined);
  await route(path);
}

/**
 * Shows the festive overlay. Focus moves to its button and returns to where
 * it was when the overlay closes.
 *
 * @param {string} text
 */
function celebrate(text) {
  const overlay = $("#celebration", HTMLElement);
  const previous = document.activeElement;
  $("#celebration-text", HTMLElement).textContent = text;
  overlay.hidden = false;
  const close = $("#celebration-close", HTMLButtonElement);
  close.focus();
  const done = () => {
    overlay.hidden = true;
    overlay.removeEventListener("keydown", onKey);
    if (previous instanceof HTMLElement) {
      previous.focus();
    }
  };
  /** @param {KeyboardEvent} event */
  const onKey = (event) => {
    if (event.key === "Escape") {
      done();
    }
  };
  overlay.addEventListener("keydown", onKey);
  close.addEventListener("click", done, { once: true });
}

const ctx = {
  get i18n() {
    return i18n;
  },
  get appName() {
    return appName;
  },
  report,
  go,
  /** @param {{ roundId: string, playerId: string, nickname: string, emoji: string }} card */
  rememberCard(card) {
    myCards.push(card);
  },
  /**
   * Updates the deep link without changing the view.
   *
   * @param {string} path
   */
  setPath(path) {
    void studio.ui.navigate(path).catch(() => undefined);
  },
  celebrate,
  /** @param {View} view */
  showView,
};

const host = createHost(ctx);
const player = createPlayer(ctx);

// ---------------------------------------------------------------------------
// Start page
// ---------------------------------------------------------------------------

function renderRounds() {
  const list = $("#round-list", HTMLElement);
  const selected = list.querySelector("input:checked");
  const keep = selected instanceof HTMLInputElement ? selected.value : preselectedRound;
  const fallback = openRounds[0]?.id ?? "";
  const checkedId = openRounds.some((round) => round.id === keep) ? keep : fallback;
  list.replaceChildren(
    ...openRounds.map((round) => {
      const id = `round-${round.id}`;
      const input = h("input", { type: "radio", name: "round", id, value: round.id, checked: round.id === checkedId });
      const time = round.startedAt === "" ? "" : i18n.t("join.started", { time: i18n.formatDate(round.startedAt, { timeStyle: "short" }) });
      return h("div", { class: "round-option" }, [
        input,
        h("label", { for: id }, [h("span", { class: "round-name" }, [round.name]), h("span", { class: "round-time" }, [time])]),
      ]);
    }),
  );
  $("#no-rounds", HTMLElement).hidden = openRounds.length > 0;

  const mine = myCards.flatMap((card) => {
    const round = openRounds.find((candidate) => candidate.id === card.roundId);
    return round === undefined ? [] : [{ ...card, roundName: round.name }];
  });
  $("#my-cards", HTMLElement).hidden = mine.length === 0;
  $("#my-cards-list", HTMLElement).replaceChildren(
    ...mine.map((card) => {
      const button = h("button", { type: "button", class: "back-to-card" }, [
        i18n.t("join.back_to_card", { emoji: card.emoji, name: card.nickname, round: card.roundName }),
      ]);
      button.addEventListener("click", () => void go(`/round/${card.roundId}/card/${card.playerId}`));
      return h("li", {}, [button]);
    }),
  );

  const resume = $("#resume-round", HTMLSelectElement);
  const resumeValue = resume.value === "" ? preselectedRound : resume.value;
  resume.replaceChildren(...openRounds.map((round) => h("option", { value: round.id, selected: round.id === resumeValue }, [round.name])));
}

async function loadRounds() {
  openRounds = await db.openRounds();
  renderRounds();
  notice.error("");
}

function renderEmoji() {
  $("#emoji-list", HTMLElement).replaceChildren(
    ...EMOJI.map((emoji, index) => {
      const id = `emoji-${String(index)}`;
      return h("span", { class: "emoji-option" }, [
        h("input", { type: "radio", name: "emoji", id, value: emoji, checked: index === 0 }),
        h("label", { for: id }, [emoji]),
      ]);
    }),
  );
}

/**
 * @param {HTMLInputElement} input
 * @param {HTMLElement} error
 * @param {string} message empty when the value is fine
 */
function fieldError(input, error, message) {
  error.textContent = message;
  error.hidden = message === "";
  if (message === "") {
    input.removeAttribute("aria-invalid");
  } else {
    input.setAttribute("aria-invalid", "true");
    input.focus();
  }
}

/** @param {SubmitEvent} event */
async function join(event) {
  event.preventDefault();
  notice.clear();
  const nicknameInput = $("#nickname", HTMLInputElement);
  const nickname = sanitiseNickname(nicknameInput.value);
  const checked = document.querySelector("#round-list input:checked");
  const roundId = checked instanceof HTMLInputElement ? checked.value : "";
  if (roundId === "") {
    notice.error(i18n.t("join.missing_round"));
    return;
  }
  fieldError(nicknameInput, $("#nickname-error", HTMLElement), nickname === "" ? i18n.t("join.missing_nickname") : "");
  if (nickname === "") {
    return;
  }
  const emojiInput = document.querySelector("#emoji-list input:checked");
  const emoji = emojiInput instanceof HTMLInputElement ? emojiInput.value : "⭐";
  const button = $("#join-submit", HTMLButtonElement);
  button.disabled = true;
  try {
    const playerId = await db.addPlayer({ roundId, nickname, emoji, seed: createSeed() });
    myCards.push({ roundId, playerId, nickname, emoji });
    const round = openRounds.find((candidate) => candidate.id === roundId);
    await go(`/round/${roundId}/card/${playerId}`);
    notice.status(i18n.t("join.joined", { round: round?.name ?? "" }));
  } catch (error) {
    report(error);
  } finally {
    button.disabled = killed;
  }
}

async function startRound() {
  notice.clear();
  const button = $("#start-round", HTMLButtonElement);
  button.disabled = true;
  try {
    const code = hostCode();
    const name = roundName();
    const roundId = await db.createRound({ name, hostHash: "" });
    let canResume = true;
    try {
      await db.setHostHash(roundId, await hashHostCode(roundId, code));
    } catch (error) {
      if (errorCode(error) !== "") {
        throw error;
      }
      // No WebCrypto in this context: the round works, it just cannot be resumed elsewhere.
      canResume = false;
    }
    const round = await db.round(roundId);
    if (round === null) {
      throw Object.assign(new Error("round vanished"), { code: "not_found" });
    }
    await studio.ui.navigate(`/round/${roundId}/host`).catch(() => undefined);
    await host.enter(round, canResume ? code : "");
    notice.status(i18n.t("host.started", { round: round.name }));
    if (canResume) {
      showCode(code);
    }
  } catch (error) {
    report(error);
  } finally {
    button.disabled = killed;
  }
}

/**
 * Shows the new host code in a dialog, masked until the host reveals it: the
 * laptop is often already on the projector.
 *
 * @param {string} code
 */
function showCode(code) {
  const value = $("#code-value", HTMLElement);
  const reveal = $("#code-reveal", HTMLButtonElement);
  const masked = "••• •••";
  const show = (/** @type {boolean} */ visible) => {
    value.textContent = visible ? `${code.slice(0, 3)} ${code.slice(3)}` : masked;
    reveal.setAttribute("aria-pressed", String(visible));
    reveal.textContent = i18n.t(visible ? "code.hide" : "code.reveal");
  };
  show(false);
  reveal.onclick = () => show(reveal.getAttribute("aria-pressed") !== "true");
  const dialog = $("#code-dialog", HTMLDialogElement);
  dialog.addEventListener("close", () => show(false), { once: true });
  dialog.showModal();
}

/** @param {SubmitEvent} event */
async function resumeHost(event) {
  event.preventDefault();
  notice.clear();
  const input = $("#resume-code", HTMLInputElement);
  const error = $("#resume-error", HTMLElement);
  const code = input.value.replace(/\s+/gu, "");
  if (!/^\d{6}$/u.test(code)) {
    fieldError(input, error, i18n.t("host.code_missing"));
    return;
  }
  const roundId = $("#resume-round", HTMLSelectElement).value;
  try {
    const round = await db.round(roundId);
    if (round === null) {
      notice.error(i18n.t("host.gone"));
      return;
    }
    let hash = "";
    try {
      hash = await hashHostCode(round.id, code);
    } catch {
      fieldError(input, error, i18n.t("host.no_crypto"));
      return;
    }
    if (round.hostHash === "" || hash !== round.hostHash) {
      fieldError(input, error, i18n.t("host.code_wrong"));
      return;
    }
    fieldError(input, error, "");
    input.value = "";
    $("#resume", HTMLDetailsElement).open = false;
    await studio.ui.navigate(`/round/${round.id}/host`).catch(() => undefined);
    await host.enter(round, code);
  } catch (caught) {
    report(caught);
  }
}

// ---------------------------------------------------------------------------
// Routing
// ---------------------------------------------------------------------------

/** @param {string} path */
async function route(path) {
  notice.error("");
  const parts = path.replace(/^#/u, "").split("/").filter((part) => part !== "");
  host.stop();
  player.stop();
  if (parts[0] === "round" && parts[1] !== undefined && ID.test(parts[1])) {
    const roundId = parts[1];
    if (parts[2] === "card" && parts[3] !== undefined && ID.test(parts[3])) {
      await player.enter(parts[3]);
      return;
    }
    preselectedRound = roundId;
    showView("lobby");
    renderRounds();
    if (parts[2] === "host") {
      $("#resume", HTMLDetailsElement).open = true;
    }
    return;
  }
  preselectedRound = "";
  showView("lobby");
}

async function main() {
  studio.on("killed", onKilled);
  try {
    const me = await studio.user.me();
    i18n = createI18n(MESSAGES, me.locale ?? navigator.language);
  } catch (error) {
    i18n.apply();
    report(error);
    if (isFatal(error)) {
      return;
    }
  }
  i18n.apply();
  try {
    appName = (await studio.app.info()).name;
  } catch {
    appName = i18n.t("title");
  }
  await studio.ui.setTitle(i18n.t("title")).catch(() => undefined);
  renderEmoji();
  $("#join-form", HTMLFormElement).addEventListener("submit", (event) => void join(event));
  $("#resume-form", HTMLFormElement).addEventListener("submit", (event) => void resumeHost(event));
  $("#start-round", HTMLButtonElement).addEventListener("click", () => void startRound());
  studio.on("navigate", (path) => {
    if (typeof path === "string") {
      void route(path);
    }
  });
  await route(location.hash);
  document.body.dataset["ready"] = "true";
}

void main();
