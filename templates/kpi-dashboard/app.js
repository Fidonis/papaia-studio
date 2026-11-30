// SPDX-License-Identifier: MIT
// Copyright Fidonis GmbH and contributors
//
// Invoice dashboard: reads the admin-curated aggregating view `invoice-kpis`
// and renders key figures, a bar chart and the same numbers as a table (the
// table is the accessible equivalent of the chart, WCAG 1.1.1).
// @ts-check

import { studio } from "./vendor/papaia-studio-sdk/index.js";
import { createI18n } from "./i18n.js";
import { $, h, isFatal, lockAfterKill, notice } from "./ui.js";

const VIEW = "invoice-kpis";

/**
 * Key figures in display order. `better` says which direction is an
 * improvement, so the delta text can say "better"/"worse" in words instead of
 * relying on colour alone (WCAG 1.4.1).
 *
 * @type {ReadonlyArray<{ key: string, kind: "currency" | "count" | "days", better: "up" | "down" }>}
 */
const KPIS = [
  { key: "revenue", kind: "currency", better: "up" },
  { key: "open_invoices", kind: "count", better: "down" },
  { key: "overdue_amount", kind: "currency", better: "down" },
  { key: "days_to_pay", kind: "days", better: "down" },
];

const MESSAGES = {
  en: {
    title: "Invoice dashboard",
    "action.refresh": "Refresh",
    "action.export": "Export CSV",
    "kpi.heading": "Key figures",
    "kpi.revenue": "Revenue (quarter)",
    "kpi.open_invoices": "Open invoices",
    "kpi.overdue_amount": "Overdue amount",
    "kpi.days_to_pay": "Average days to payment",
    "kpi.days": "{value} days",
    "kpi.delta_better": "{delta} compared with the previous period (better)",
    "kpi.delta_worse": "{delta} compared with the previous period (worse)",
    "kpi.delta_same": "unchanged compared with the previous period",
    "trend.heading": "Revenue per month",
    "trend.caption": "The table below contains the same figures.",
    "trend.table": "Show figures as table",
    "trend.chart_title": "Revenue per month, last {count} months",
    "trend.chart_desc": "Lowest month {min_month} with {min}, highest month {max_month} with {max}.",
    "col.month": "Month",
    "col.revenue": "Revenue",
    "col.invoices": "Invoices",
    "as_of": "As of {date}",
    loaded: "Figures updated.",
    exported: "Export {filename} created.",
  },
  de: {
    title: "Rechnungs-Dashboard",
    "action.refresh": "Aktualisieren",
    "action.export": "Als CSV exportieren",
    "kpi.heading": "Kennzahlen",
    "kpi.revenue": "Umsatz (Quartal)",
    "kpi.open_invoices": "Offene Rechnungen",
    "kpi.overdue_amount": "Überfälliger Betrag",
    "kpi.days_to_pay": "Durchschnittliche Zahlungsdauer",
    "kpi.days": "{value} Tage",
    "kpi.delta_better": "{delta} gegenüber dem Vorzeitraum (besser)",
    "kpi.delta_worse": "{delta} gegenüber dem Vorzeitraum (schlechter)",
    "kpi.delta_same": "unverändert gegenüber dem Vorzeitraum",
    "trend.heading": "Umsatz pro Monat",
    "trend.caption": "Die Tabelle darunter enthält dieselben Werte.",
    "trend.table": "Werte als Tabelle anzeigen",
    "trend.chart_title": "Umsatz pro Monat, letzte {count} Monate",
    "trend.chart_desc": "Niedrigster Monat {min_month} mit {min}, höchster Monat {max_month} mit {max}.",
    "col.month": "Monat",
    "col.revenue": "Umsatz",
    "col.invoices": "Rechnungen",
    "as_of": "Stand {date}",
    loaded: "Kennzahlen aktualisiert.",
    exported: "Export {filename} erstellt.",
  },
};

let i18n = createI18n(MESSAGES, navigator.language);

/**
 * @typedef {{ current: number, previous: number }} Pair
 * @typedef {{ month: string, revenue: number, invoices: number }} Month
 * @typedef {{ currency: string, as_of: string, kpis: Record<string, Pair>, monthly: Month[] }} KpiView
 */

/** @type {KpiView | null} */
let data = null;

/** @param {unknown} v */
const isObject = (v) => typeof v === "object" && v !== null && !Array.isArray(v);

/**
 * The gateway answers `data.view` with a table, `{ columns, rows, truncated }`
 * (spec §9). The view returns one row per key figure (`kpi`, `current`,
 * `previous`) and one row per month (`month`, `revenue`, `invoices`); every
 * row may carry `currency` and `as_of`. This folds such rows into the nested
 * shape below. Rows that fit neither kind are ignored.
 *
 * @param {unknown[]} rows
 * @returns {Record<string, unknown>}
 */
function fromRows(rows) {
  /** @type {Record<string, unknown>} */
  const kpis = {};
  /** @type {unknown[]} */
  const monthly = [];
  /** @type {Record<string, unknown>} */
  const nested = { kpis, monthly };
  for (const row of rows) {
    if (!isObject(row)) {
      continue;
    }
    const r = /** @type {Record<string, unknown>} */ (row);
    for (const key of ["currency", "as_of"]) {
      if (typeof r[key] === "string" && nested[key] === undefined) {
        nested[key] = r[key];
      }
    }
    if (typeof r["kpi"] === "string") {
      kpis[r["kpi"]] = { current: r["current"], previous: r["previous"] };
    } else if (typeof r["month"] === "string") {
      monthly.push({ month: r["month"], revenue: r["revenue"], invoices: r["invoices"] });
    }
  }
  monthly.sort((a, b) => String(/** @type {Month} */ (a).month).localeCompare(String(/** @type {Month} */ (b).month)));
  return nested;
}

/**
 * Narrows the untrusted view result to the shape the dashboard renders.
 * Unexpected shapes are rejected rather than half-rendered.
 *
 * @param {unknown} value
 * @returns {KpiView}
 */
function parseView(value) {
  if (!isObject(value)) {
    throw Object.assign(new Error("unexpected view result"), { code: "invalid_params" });
  }
  const raw = /** @type {Record<string, unknown>} */ (value);
  const record = Array.isArray(raw["rows"]) ? fromRows(raw["rows"]) : raw;
  const kpis = isObject(record["kpis"]) ? /** @type {Record<string, unknown>} */ (record["kpis"]) : {};
  /** @type {Record<string, Pair>} */
  const pairs = {};
  for (const { key } of KPIS) {
    const pair = kpis[key];
    if (isObject(pair)) {
      const p = /** @type {Record<string, unknown>} */ (pair);
      if (typeof p["current"] === "number" && typeof p["previous"] === "number") {
        pairs[key] = { current: p["current"], previous: p["previous"] };
      }
    }
  }
  const monthly = Array.isArray(record["monthly"])
    ? record["monthly"].flatMap((/** @type {unknown} */ m) => {
        if (!isObject(m)) {
          return [];
        }
        const r = /** @type {Record<string, unknown>} */ (m);
        return typeof r["month"] === "string" && typeof r["revenue"] === "number" && typeof r["invoices"] === "number"
          ? [{ month: r["month"], revenue: r["revenue"], invoices: r["invoices"] }]
          : [];
      })
    : [];
  return {
    currency: typeof record["currency"] === "string" ? record["currency"] : "EUR",
    as_of: typeof record["as_of"] === "string" ? record["as_of"] : "",
    kpis: pairs,
    monthly,
  };
}

/**
 * @param {number} value
 * @param {"currency" | "count" | "days"} kind
 * @param {string} currency
 */
function formatValue(value, kind, currency) {
  if (kind === "currency") {
    return i18n.formatNumber(value, { style: "currency", currency, maximumFractionDigits: 0 });
  }
  if (kind === "days") {
    return i18n.t("kpi.days", { value: i18n.formatNumber(value, { maximumFractionDigits: 1 }) });
  }
  return i18n.formatNumber(value);
}

/** @param {string} month "YYYY-MM" */
function monthLabel(month) {
  return i18n.formatDate(`${month}-01T00:00:00Z`, { month: "short", year: "2-digit", timeZone: "UTC" });
}

/** @param {KpiView} view */
function renderKpis(view) {
  const items = KPIS.flatMap(({ key, kind, better }) => {
    const pair = view.kpis[key];
    if (pair === undefined) {
      return [];
    }
    const change = pair.previous === 0 ? 0 : (pair.current - pair.previous) / Math.abs(pair.previous);
    const direction = change === 0 ? "same" : (change > 0) === (better === "up") ? "better" : "worse";
    const delta = i18n.formatNumber(change, { style: "percent", maximumFractionDigits: 1, signDisplay: "exceptZero" });
    const deltaText = direction === "same" ? i18n.t("kpi.delta_same") : i18n.t(`kpi.delta_${direction}`, { delta });
    const arrow = change > 0 ? "▲ " : change < 0 ? "▼ " : "";
    return [
      h("li", { class: "kpi", "data-kpi": key }, [
        h("p", { class: "kpi-label" }, [i18n.t(`kpi.${key}`)]),
        h("p", { class: "kpi-value" }, [formatValue(pair.current, kind, view.currency)]),
        h("p", { class: `kpi-delta ${direction}` }, [h("span", { "aria-hidden": "true" }, [arrow]), deltaText]),
      ]),
    ];
  });
  $("#kpis", HTMLUListElement).replaceChildren(...items);
}

/**
 * Draws the bar chart into the existing `<svg>`, keeping its `<title>` and
 * `<desc>` (the accessible name and description).
 *
 * @param {KpiView} view
 */
function renderChart(view) {
  const svg = $("#chart", SVGSVGElement);
  for (const node of [...svg.children]) {
    if (node.tagName !== "title" && node.tagName !== "desc") {
      node.remove();
    }
  }
  const months = view.monthly;
  const width = 720;
  const height = 280;
  const left = 8;
  const bottom = 32;
  const top = 12;
  const max = Math.max(1, ...months.map((m) => m.revenue));
  const slot = (width - left * 2) / Math.max(1, months.length);
  const bar = slot * 0.7;

  /**
   * @param {string} name
   * @param {Record<string, string | number>} attributes
   * @param {string} [text]
   */
  const node = (name, attributes, text) => {
    // The namespace is taken from the existing <svg> element.
    const element = document.createElementNS(svg.namespaceURI, name);
    for (const [key, value] of Object.entries(attributes)) {
      element.setAttribute(key, String(value));
    }
    if (text !== undefined) {
      element.textContent = text;
    }
    return element;
  };

  const group = node("g", { "aria-hidden": "true" });
  group.append(node("line", { class: "axis", x1: left, x2: width - left, y1: height - bottom, y2: height - bottom }));
  months.forEach((m, index) => {
    const barHeight = ((height - bottom - top) * m.revenue) / max;
    const x = left + index * slot + (slot - bar) / 2;
    group.append(node("rect", { class: "bar", x, y: height - bottom - barHeight, width: bar, height: barHeight, rx: 2 }));
    group.append(node("text", { x: x + bar / 2, y: height - 10, "text-anchor": "middle" }, monthLabel(m.month)));
  });
  svg.append(group);

  const money = (/** @type {number} */ v) => formatValue(v, "currency", view.currency);
  const sorted = [...months].sort((a, b) => a.revenue - b.revenue);
  const low = sorted[0];
  const high = sorted[sorted.length - 1];
  $("#chart-title", SVGTitleElement).textContent = i18n.t("trend.chart_title", { count: months.length });
  $("#chart-desc", SVGDescElement).textContent =
    low === undefined || high === undefined
      ? ""
      : i18n.t("trend.chart_desc", {
          min_month: monthLabel(low.month),
          min: money(low.revenue),
          max_month: monthLabel(high.month),
          max: money(high.revenue),
        });
}

/** @param {KpiView} view */
function renderTable(view) {
  $("#rows", HTMLTableSectionElement).replaceChildren(
    ...view.monthly.map((m) =>
      h("tr", {}, [
        h("th", { scope: "row" }, [monthLabel(m.month)]),
        h("td", { class: "number" }, [formatValue(m.revenue, "currency", view.currency)]),
        h("td", { class: "number" }, [i18n.formatNumber(m.invoices)]),
      ]),
    ),
  );
}

/** @param {unknown} error */
function report(error) {
  if (typeof error === "object" && error !== null && "code" in error && error.code === "killed") {
    lockAfterKill(i18n.t("common.killed"));
    return;
  }
  notice.error(i18n.errorText(error));
}

async function load() {
  notice.status(i18n.t("common.loading"));
  try {
    data = parseView(await studio.data.view(VIEW));
    $("#as-of", HTMLElement).textContent = data.as_of === "" ? "" : i18n.t("as_of", { date: i18n.formatDate(data.as_of) });
    renderKpis(data);
    renderChart(data);
    renderTable(data);
    notice.error("");
    notice.status(i18n.t("loaded"));
  } catch (error) {
    notice.status("");
    report(error);
  }
}

async function exportCsv() {
  if (data === null) {
    return;
  }
  try {
    const result = await studio.export.create({
      format: "csv",
      rows: data.monthly.map((m) => ({ month: m.month, revenue: m.revenue, invoices: m.invoices })),
      columns: ["month", "revenue", "invoices"],
      filename: "invoice-kpis",
      meta: { title: i18n.t("trend.heading") },
    });
    notice.status(i18n.t("exported", { filename: result.filename }));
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
  $("#refresh", HTMLButtonElement).addEventListener("click", () => void load());
  $("#export", HTMLButtonElement).addEventListener("click", () => void exportCsv());
  await load();
  document.body.dataset["ready"] = "true";
}

void main();
