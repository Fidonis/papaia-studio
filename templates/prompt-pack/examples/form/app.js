// SPDX-License-Identifier: MIT
// Copyright Fidonis GmbH and contributors
//
// Prompt-pack example form. Validation happens in the browser for comfort and
// again on the server (store column types), labels are real <label>
// elements, and status and errors go to live regions.
// @ts-check

import { studio } from "./vendor/papaia-studio-sdk/index.js";

const TEXT = {
  en: {
    title: "Room booking requests",
    room: "Room",
    day: "Day",
    seats: "Seats",
    submit: "Send request",
    sent: "Request sent.",
    invalid: "Please fill in room, day and a number of seats between 1 and 200.",
    killed: "This app has been switched off by the administrators.",
    error: "The request could not be saved. Please try again later.",
  },
  de: {
    title: "Raumanfragen",
    room: "Raum",
    day: "Tag",
    seats: "Plätze",
    submit: "Anfrage senden",
    sent: "Anfrage gesendet.",
    invalid: "Bitte Raum, Tag und eine Platzzahl zwischen 1 und 200 angeben.",
    killed: "Diese App wurde von der Administration abgeschaltet.",
    error: "Die Anfrage konnte nicht gespeichert werden. Bitte später erneut versuchen.",
  },
};

/** @type {"en" | "de"} */
let lang = "en";

/** @param {keyof typeof TEXT.en} key */
function t(key) {
  return TEXT[lang][key];
}

/**
 * @param {string} id
 * @param {string} text
 */
function setText(id, text) {
  const element = document.getElementById(id);
  if (element !== null) {
    element.textContent = text;
  }
}

/** @param {string} id */
function input(id) {
  const element = document.getElementById(id);
  if (!(element instanceof HTMLInputElement)) {
    throw new TypeError(`missing input ${id}`);
  }
  return element;
}

/** @param {string} text */
function showError(text) {
  const alert = document.getElementById("alert");
  if (alert !== null) {
    alert.textContent = text;
    alert.hidden = text === "";
  }
}

function lock() {
  for (const control of document.querySelectorAll("input, button")) {
    if (control instanceof HTMLInputElement || control instanceof HTMLButtonElement) {
      control.disabled = true;
    }
  }
}

/** @param {SubmitEvent} event */
async function submit(event) {
  event.preventDefault();
  showError("");
  const room = input("room").value.trim();
  const day = input("day").value;
  const seats = Number(input("seats").value);
  if (room === "" || day === "" || !Number.isInteger(seats) || seats < 1 || seats > 200) {
    showError(t("invalid"));
    input(room === "" ? "room" : day === "" ? "day" : "seats").focus();
    return;
  }
  try {
    await studio.store.insert("requests", { room, day, seats, created_at: new Date().toISOString() });
    const form = document.getElementById("form");
    if (form instanceof HTMLFormElement) {
      form.reset();
    }
    setText("status", t("sent"));
  } catch (error) {
    const code = typeof error === "object" && error !== null && "code" in error ? error.code : "";
    if (code === "killed") {
      lock();
      showError(t("killed"));
      return;
    }
    showError(t("error"));
  }
}

async function main() {
  try {
    const me = await studio.user.me();
    lang = me.locale.toLowerCase().startsWith("de") ? "de" : "en";
  } catch {
    // Keep English when the profile cannot be read.
  }
  document.documentElement.lang = lang;
  for (const key of /** @type {const} */ (["title", "room", "day", "seats", "submit"])) {
    setText(key === "title" || key === "submit" ? key : `${key}-label`, t(key));
  }
  studio.on("killed", () => {
    lock();
    showError(t("killed"));
  });
  const form = document.getElementById("form");
  if (form instanceof HTMLFormElement) {
    form.addEventListener("submit", (event) => void submit(event));
  }
  document.body.dataset["ready"] = "true";
}

void main();
