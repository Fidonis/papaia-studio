// SPDX-License-Identifier: MIT
// Copyright Fidonis GmbH and contributors
//
// Shift handover checklist for shared terminals and phones (contract
// section 5 S9 and section 6 C2).
//
// Why it is built this way:
// - One record per handover, no names: the record describes machines and
//   open tasks, so it cannot become a performance log of individuals.
// - The form resets completely after every handover and keeps nothing in
//   memory beyond the list of recent handovers, so on a shared terminal the
//   next person starts clean (the platform's kiosk mode ends the session; the
//   app must not undo that by keeping state on screen).
// - Inserts may be queued by the shell while a phone is offline
//   (`spec.offline`); the app then says "saved on this device" instead of
//   claiming the handover arrived.
// @ts-check

import { studio } from "./vendor/papaia-studio-sdk/index.js";
import { createI18n } from "./i18n.js";
import { $, h, isFatal, lockAfterKill, notice } from "./ui.js";

const TABLE = "handovers";
const AREAS = /** @type {const} */ (["line-1", "line-2", "warehouse"]);
const CHECKS = /** @type {const} */ (["guards", "waste", "material", "tools", "faults"]);
const SHIFTS = /** @type {const} */ (["early", "late", "night"]);

const MESSAGES = {
  en: {
    title: "Shift handover",
    "form.heading": "New handover",
    "form.area": "Area or line",
    "form.choose": "Please choose",
    "form.shift": "Shift",
    "form.checks": "Checks",
    "form.open": "Open points for the next shift",
    "form.open_hint": "Describe machines and tasks, not people.",
    "form.submit": "Hand over shift",
    "form.missing_area": "Please choose the area or line.",
    "form.missing_shift": "Please choose the shift.",
    "form.saved": "Handover saved.",
    "form.queued": "No connection: the handover is saved on this device and will be sent automatically.",
    "area.line-1": "Line 1",
    "area.line-2": "Line 2",
    "area.warehouse": "Warehouse",
    "shift.early": "Early",
    "shift.late": "Late",
    "shift.night": "Night",
    "check.guards": "Safety guards closed and working",
    "check.waste": "Waste and scrap removed",
    "check.material": "Material for the next shift ready",
    "check.tools": "Tools back in place",
    "check.faults": "Faults reported to maintenance",
    "last.heading": "Last handovers",
    "last.empty": "No handovers yet.",
    "last.summary": "{area}, {shift} shift, {date}: {done} of {total} checks done",
    "last.no_open": "No open points.",
  },
  de: {
    title: "Schichtübergabe",
    "form.heading": "Neue Übergabe",
    "form.area": "Bereich oder Linie",
    "form.choose": "Bitte wählen",
    "form.shift": "Schicht",
    "form.checks": "Prüfungen",
    "form.open": "Offene Punkte für die nächste Schicht",
    "form.open_hint": "Maschinen und Aufgaben beschreiben, keine Personen.",
    "form.submit": "Schicht übergeben",
    "form.missing_area": "Bitte Bereich oder Linie wählen.",
    "form.missing_shift": "Bitte die Schicht wählen.",
    "form.saved": "Übergabe gespeichert.",
    "form.queued": "Keine Verbindung: Die Übergabe ist auf diesem Gerät gespeichert und wird automatisch gesendet.",
    "area.line-1": "Linie 1",
    "area.line-2": "Linie 2",
    "area.warehouse": "Lager",
    "shift.early": "Früh",
    "shift.late": "Spät",
    "shift.night": "Nacht",
    "check.guards": "Schutzeinrichtungen geschlossen und funktionsfähig",
    "check.waste": "Abfall und Ausschuss entsorgt",
    "check.material": "Material für die nächste Schicht bereit",
    "check.tools": "Werkzeuge zurückgelegt",
    "check.faults": "Störungen an die Instandhaltung gemeldet",
    "last.heading": "Letzte Übergaben",
    "last.empty": "Noch keine Übergaben.",
    "last.summary": "{area}, Schicht {shift}, {date}: {done} von {total} Prüfungen erledigt",
    "last.no_open": "Keine offenen Punkte.",
  },
};

let i18n = createI18n(MESSAGES, navigator.language);

/** @param {unknown} error */
function report(error) {
  if (typeof error === "object" && error !== null && "code" in error && error.code === "killed") {
    lockAfterKill(i18n.t("common.killed"));
    return;
  }
  notice.error(i18n.errorText(error));
}

/**
 * @param {string} id
 * @param {string} message
 */
function fieldError(id, message) {
  const error = $(`#${id}-error`, HTMLElement);
  error.textContent = message;
  error.hidden = message === "";
}

function renderStatic() {
  const area = $("#area", HTMLSelectElement);
  area.replaceChildren(h("option", { value: "" }, [i18n.t("form.choose")]), ...AREAS.map((value) => h("option", { value }, [i18n.t(`area.${value}`)])));
  $("#checks", HTMLElement).replaceChildren(
    ...CHECKS.map((check) => {
      const id = `check-${check}`;
      return h("div", { class: "check" }, [h("input", { type: "checkbox", id, value: check }), h("label", { for: id }, [i18n.t(`check.${check}`)])]);
    }),
  );
}

/** @param {unknown} value */
function asText(value) {
  return typeof value === "string" ? value : "";
}

/** @param {Readonly<Record<string, unknown>>} row */
function renderHandover(row) {
  const area = asText(row["area"]);
  const shift = asText(row["shift"]);
  const open = asText(row["open_points"]);
  const recorded = asText(row["recorded_at"]);
  return h("li", {}, [
    h("p", { class: "meta" }, [
      i18n.t("last.summary", {
        area: AREAS.some((a) => a === area) ? i18n.t(`area.${area}`) : area,
        shift: SHIFTS.some((s) => s === shift) ? i18n.t(`shift.${shift}`) : shift,
        date: recorded === "" ? "–" : i18n.formatDate(recorded, { dateStyle: "short", timeStyle: "short" }),
        done: typeof row["checks_done"] === "number" ? row["checks_done"] : 0,
        total: typeof row["checks_total"] === "number" ? row["checks_total"] : CHECKS.length,
      }),
    ]),
    h("p", { class: "open" }, [open === "" ? i18n.t("last.no_open") : open]),
  ]);
}

async function loadLast() {
  try {
    /** @type {import("./vendor/papaia-studio-sdk/index.js").StoreQueryResult} */
    const result = await studio.store.query(TABLE, { orderBy: [{ column: "recorded_at", direction: "desc" }], limit: 5 });
    $("#last", HTMLElement).replaceChildren(...result.rows.map(renderHandover));
    $("#last-empty", HTMLElement).hidden = result.rows.length > 0;
  } catch (error) {
    report(error);
  }
}

/** @param {SubmitEvent} event */
async function submit(event) {
  event.preventDefault();
  notice.clear();
  const area = $("#area", HTMLSelectElement).value;
  const shift = document.querySelector('input[name="shift"]:checked');
  const shiftValue = shift instanceof HTMLInputElement ? shift.value : "";
  fieldError("area", area === "" ? i18n.t("form.missing_area") : "");
  fieldError("shift", shiftValue === "" ? i18n.t("form.missing_shift") : "");
  if (area === "") {
    $("#area", HTMLSelectElement).focus();
    return;
  }
  if (shiftValue === "") {
    $("#shift-early", HTMLInputElement).focus();
    return;
  }
  const done = CHECKS.filter((check) => $(`#check-${check}`, HTMLInputElement).checked).length;
  try {
    const result = await studio.store.insert(TABLE, {
      area,
      shift: shiftValue,
      checks_done: done,
      checks_total: CHECKS.length,
      open_points: $("#open", HTMLTextAreaElement).value.trim(),
      recorded_at: new Date().toISOString(),
    });
    // The shell's offline queue (platform 0.2) answers with `queued: true`
    // instead of row ids; the entry is sent once the connection is back.
    const queued = "queued" in result && /** @type {{ queued?: unknown }} */ (result).queued === true;
    $("#handover", HTMLFormElement).reset();
    notice.status(i18n.t(queued ? "form.queued" : "form.saved"));
    $("#form-heading", HTMLElement).focus();
    if (!queued) {
      await loadLast();
    }
  } catch (error) {
    report(error);
  }
}

async function main() {
  studio.on("killed", () => {
    lockAfterKill(i18n.t("common.killed"));
  });
  try {
    const me = await studio.user.me();
    i18n = createI18n(MESSAGES, me.locale);
  } catch (error) {
    i18n.apply();
    report(error);
    if (isFatal(error)) {
      return;
    }
  }
  i18n.apply();
  renderStatic();
  $("#form-heading", HTMLElement).tabIndex = -1;
  await studio.ui.setTitle(i18n.t("title")).catch(() => undefined);
  $("#handover", HTMLFormElement).addEventListener("submit", (event) => void submit(event));
  await loadLast();
  document.body.dataset["ready"] = "true";
}

void main();
