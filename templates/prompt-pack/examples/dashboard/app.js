// SPDX-License-Identifier: MIT
// Copyright Fidonis GmbH and contributors
//
// Prompt-pack example dashboard. Everything an assistant-generated app needs:
// SDK import from the bundle, one declared view, text-only rendering, German
// and English, and plain error messages. No network, no HTML strings.
// @ts-check

import { studio } from "./vendor/papaia-studio-sdk/index.js";

const TEXT = {
  en: {
    title: "Open orders by region",
    caption: "Key figures",
    figure: "Figure",
    value: "Value",
    loading: "Loading…",
    empty: "No figures available.",
    killed: "This app has been switched off by the administrators.",
    error: "The figures could not be loaded. Please try again later.",
  },
  de: {
    title: "Offene Aufträge nach Region",
    caption: "Kennzahlen",
    figure: "Kennzahl",
    value: "Wert",
    loading: "Wird geladen …",
    empty: "Keine Kennzahlen vorhanden.",
    killed: "Diese App wurde von der Administration abgeschaltet.",
    error: "Die Kennzahlen konnten nicht geladen werden. Bitte später erneut versuchen.",
  },
};

/** @type {"en" | "de"} */
let lang = "en";
let locale = "en";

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

/**
 * @param {string} text
 * @param {string} [className]
 */
function cell(text, className) {
  const td = document.createElement("td");
  td.textContent = text;
  if (className !== undefined) {
    td.className = className;
  }
  return td;
}

/** @param {unknown} result */
function render(result) {
  const body = document.getElementById("rows");
  if (body === null) {
    return;
  }
  const rows =
    typeof result === "object" && result !== null && "rows" in result && Array.isArray(result.rows) ? result.rows : [];
  const lines = rows.flatMap((/** @type {unknown} */ row) => {
    if (typeof row !== "object" || row === null) {
      return [];
    }
    const kpi = "kpi" in row && typeof row.kpi === "string" ? row.kpi : null;
    const current = "current" in row && typeof row.current === "number" ? row.current : null;
    if (kpi === null || current === null) {
      return [];
    }
    const tr = document.createElement("tr");
    // Values from the view are untrusted: they only ever become text.
    tr.append(cell(kpi), cell(current.toLocaleString(locale), "number"));
    return [tr];
  });
  body.replaceChildren(...lines);
  setText("status", lines.length === 0 ? t("empty") : "");
}

/** @param {unknown} error */
function fail(error) {
  const code = typeof error === "object" && error !== null && "code" in error ? error.code : "";
  const alert = document.getElementById("alert");
  if (alert !== null) {
    alert.textContent = code === "killed" ? t("killed") : t("error");
    alert.hidden = false;
  }
  setText("status", "");
}

async function main() {
  try {
    const me = await studio.user.me();
    locale = me.locale;
    lang = me.locale.toLowerCase().startsWith("de") ? "de" : "en";
  } catch {
    // Keep English when the profile cannot be read.
  }
  document.documentElement.lang = lang;
  setText("title", t("title"));
  setText("caption", t("caption"));
  setText("col-figure", t("figure"));
  setText("col-value", t("value"));
  setText("status", t("loading"));
  studio.on("killed", () => {
    fail({ code: "killed" });
  });
  try {
    render(await studio.data.view("invoice-kpis"));
  } catch (error) {
    fail(error);
  }
  document.body.dataset["ready"] = "true";
}

void main();
