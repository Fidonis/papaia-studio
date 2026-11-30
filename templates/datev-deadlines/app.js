// SPDX-License-Identifier: MIT
// Copyright Fidonis GmbH and contributors
//
// Upcoming filing deadlines from a DATEV export (contract section 6 C3).
//
// The data comes from the file-backed view `datev-deadlines`; the app never
// sees the file. The view binds `staff` to the signed-in person, so the list
// holds only that person's clients. Two design rules:
// - Freshness is always visible ("data as of …"), and a stale file is a
//   warning in words, because a list that silently stopped updating would let
//   deadlines slip.
// - Client numbers, not names: the view should not even select names, which
//   keeps the professional-secrecy footprint of the app small.
// @ts-check

import { studio } from "./vendor/papaia-studio-sdk/index.js";
import { createI18n } from "./i18n.js";
import { $, h, isFatal, lockAfterKill, notice } from "./ui.js";

const VIEW = "datev-deadlines";
/** Used when the view does not define `stale_after_hours`: one nightly export plus slack. */
const DEFAULT_STALE_HOURS = 26;
const DAY_MS = 86_400_000;

const MESSAGES = {
  en: {
    title: "Deadlines from DATEV",
    "freshness.as_of": "Data as of {date}",
    "freshness.unknown": "The time of the export is unknown.",
    "freshness.stale": "The export is older than {hours} hours. Deadlines may be missing or already done. Please tell the data owner.",
    "filter.heading": "Show",
    "filter.horizon": "Due within",
    "filter.days7": "7 days",
    "filter.days14": "14 days",
    "filter.days30": "30 days",
    "filter.days90": "90 days",
    "filter.kind": "Type",
    "filter.all": "All types",
    "list.heading": "Upcoming deadlines",
    "list.caption": "Deadlines, earliest first",
    "list.due": "Due",
    "list.client": "Client no.",
    "list.kind": "Type",
    "list.period": "Period",
    "list.left": "Days left",
    "list.empty": "No deadlines in this period.",
    "list.overdue": "overdue",
    "list.today": "today",
    "list.truncated": "Only the first rows are shown. Narrow the period.",
    "summary.total": "{count} deadlines",
    "summary.overdue": "{count} overdue",
    "summary.week": "{count} within 7 days",
  },
  de: {
    title: "Fristen aus DATEV",
    "freshness.as_of": "Datenstand {date}",
    "freshness.unknown": "Der Zeitpunkt des Exports ist unbekannt.",
    "freshness.stale": "Der Export ist älter als {hours} Stunden. Fristen können fehlen oder bereits erledigt sein. Bitte die verantwortliche Person für die Daten informieren.",
    "filter.heading": "Anzeigen",
    "filter.horizon": "Fällig innerhalb von",
    "filter.days7": "7 Tagen",
    "filter.days14": "14 Tagen",
    "filter.days30": "30 Tagen",
    "filter.days90": "90 Tagen",
    "filter.kind": "Art",
    "filter.all": "Alle Arten",
    "list.heading": "Anstehende Fristen",
    "list.caption": "Fristen, früheste zuerst",
    "list.due": "Fällig",
    "list.client": "Mandanten-Nr.",
    "list.kind": "Art",
    "list.period": "Zeitraum",
    "list.left": "Tage übrig",
    "list.empty": "Keine Fristen in diesem Zeitraum.",
    "list.overdue": "überfällig",
    "list.today": "heute",
    "list.truncated": "Es werden nur die ersten Zeilen angezeigt. Bitte den Zeitraum eingrenzen.",
    "summary.total": "{count} Fristen",
    "summary.overdue": "{count} überfällig",
    "summary.week": "{count} innerhalb von 7 Tagen",
  },
};

let i18n = createI18n(MESSAGES, navigator.language);

/** @typedef {{ client: string, kind: string, period: string, due: Date }} Deadline */

/** @type {Deadline[]} */
let deadlines = [];
let truncated = false;

/** @param {unknown} error */
function report(error) {
  if (typeof error === "object" && error !== null && "code" in error && error.code === "killed") {
    lockAfterKill(i18n.t("common.killed"));
    return;
  }
  notice.error(i18n.errorText(error));
}

/** @param {unknown} value */
function text(value) {
  return typeof value === "string" ? value : typeof value === "number" ? String(value) : "";
}

/**
 * Narrows the untrusted view result. The gateway answers `data.view` with
 * `{ columns, rows, truncated, meta: { as_of } }`; `meta.as_of` is the file's
 * modification time (UTC), `meta.stale_after_hours` is set by the view.
 *
 * @param {unknown} result
 * @returns {{ rows: Deadline[], truncated: boolean, asOf: Date | null, staleAfterHours: number }}
 */
function parseView(result) {
  if (typeof result !== "object" || result === null || !("rows" in result) || !Array.isArray(result.rows)) {
    throw Object.assign(new Error("unexpected view result"), { code: "invalid_params" });
  }
  /** @type {Deadline[]} */
  const rows = [];
  for (const row of /** @type {unknown[]} */ (result.rows)) {
    if (typeof row !== "object" || row === null) {
      continue;
    }
    const record = /** @type {Record<string, unknown>} */ (row);
    const due = new Date(`${text(record["due"])}T00:00:00`);
    if (Number.isNaN(due.getTime())) {
      continue;
    }
    rows.push({ client: text(record["client_no"]), kind: text(record["kind"]), period: text(record["period"]), due });
  }
  const meta = "meta" in result && typeof result.meta === "object" && result.meta !== null ? /** @type {Record<string, unknown>} */ (result.meta) : {};
  const asOfRaw = meta["as_of"];
  const asOf = typeof asOfRaw === "string" && !Number.isNaN(new Date(asOfRaw).getTime()) ? new Date(asOfRaw) : null;
  const stale = meta["stale_after_hours"];
  return {
    rows: rows.sort((a, b) => a.due.getTime() - b.due.getTime()),
    truncated: "truncated" in result && result.truncated === true,
    asOf,
    staleAfterHours: typeof stale === "number" && stale > 0 ? stale : DEFAULT_STALE_HOURS,
  };
}

/** Whole days from today (local midnight) to the date; negative when overdue. */
/** @param {Date} date */
function daysLeft(date) {
  const today = new Date();
  today.setHours(0, 0, 0, 0);
  return Math.round((date.getTime() - today.getTime()) / DAY_MS);
}

/**
 * @param {Date | null} asOf
 * @param {number} staleAfterHours
 */
function renderFreshness(asOf, staleAfterHours) {
  const line = $("#freshness", HTMLElement);
  const stale = $("#stale", HTMLElement);
  if (asOf === null) {
    line.textContent = i18n.t("freshness.unknown");
    stale.hidden = true;
    return;
  }
  line.textContent = i18n.t("freshness.as_of", { date: i18n.formatDate(asOf, { dateStyle: "medium", timeStyle: "short" }) });
  const ageHours = (Date.now() - asOf.getTime()) / 3_600_000;
  stale.textContent = i18n.t("freshness.stale", { hours: staleAfterHours });
  stale.hidden = ageHours <= staleAfterHours;
}

function renderKinds() {
  const select = $("#kind", HTMLSelectElement);
  const current = select.value;
  const kinds = [...new Set(deadlines.map((d) => d.kind).filter((k) => k !== ""))].sort((a, b) => a.localeCompare(b, i18n.locale));
  select.replaceChildren(h("option", { value: "" }, [i18n.t("filter.all")]), ...kinds.map((kind) => h("option", { value: kind }, [kind])));
  select.value = kinds.includes(current) ? current : "";
}

function render() {
  const horizon = Number($("#horizon", HTMLSelectElement).value);
  const kind = $("#kind", HTMLSelectElement).value;
  // Overdue deadlines always stay in the list: hiding them would be the worst failure.
  const visible = deadlines.filter((d) => daysLeft(d.due) <= horizon && (kind === "" || d.kind === kind));
  const rows = visible.map((d) => {
    const left = daysLeft(d.due);
    const leftCell = h("td", { class: "number" }, [left === 0 ? i18n.t("list.today") : i18n.formatNumber(left)]);
    if (left < 0) {
      leftCell.append(h("span", { class: "tag" }, [i18n.t("list.overdue")]));
    }
    return h("tr", { class: left < 0 ? "overdue" : "" }, [
      h("td", {}, [i18n.formatDate(d.due)]),
      h("td", {}, [d.client]),
      h("td", {}, [d.kind]),
      h("td", {}, [d.period]),
      leftCell,
    ]);
  });
  $("#rows", HTMLElement).replaceChildren(...rows);
  $("#empty", HTMLElement).hidden = rows.length > 0;
  const overdue = visible.filter((d) => daysLeft(d.due) < 0).length;
  const week = visible.filter((d) => {
    const left = daysLeft(d.due);
    return left >= 0 && left <= 7;
  }).length;
  $("#summary", HTMLElement).replaceChildren(
    h("p", {}, [i18n.t("summary.total", { count: i18n.formatNumber(visible.length) })]),
    h("p", {}, [i18n.t("summary.overdue", { count: i18n.formatNumber(overdue) })]),
    h("p", {}, [i18n.t("summary.week", { count: i18n.formatNumber(week) })]),
  );
  notice.status(truncated ? i18n.t("list.truncated") : "");
}

async function load() {
  notice.status(i18n.t("common.loading"));
  try {
    // `staff` is bound to the caller's user name by the manifest; the app passes nothing.
    const view = parseView(await studio.data.view(VIEW));
    deadlines = view.rows;
    truncated = view.truncated;
    renderFreshness(view.asOf, view.staleAfterHours);
    renderKinds();
    render();
  } catch (error) {
    notice.status("");
    report(error);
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
    i18n.apply();
    report(error);
    if (isFatal(error)) {
      return;
    }
  }
  i18n.apply();
  await studio.ui.setTitle(i18n.t("title")).catch(() => undefined);
  $("#horizon", HTMLSelectElement).addEventListener("change", render);
  $("#kind", HTMLSelectElement).addEventListener("change", render);
  await load();
  document.body.dataset["ready"] = "true";
}

void main();
