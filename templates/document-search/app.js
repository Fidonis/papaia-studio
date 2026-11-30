// SPDX-License-Identifier: MIT
// Copyright Fidonis GmbH and contributors
//
// Document search over the `paperless` connector (read-only tools
// `search_documents` and `get_document`). The current search is mirrored in
// the deep link (`/a/document-search/search?q=...`) through `ui.navigate`, so
// a search can be bookmarked or shared; the shell sends it back through the
// `navigate` event when the user moves through history.
// @ts-check

import { studio } from "./vendor/papaia-studio-sdk/index.js";
import { createI18n } from "./i18n.js";
import { $, h, isFatal, lockAfterKill, notice } from "./ui.js";

const CONNECTOR = "paperless";
const PAGE_SIZE = 25;
const MAX_QUERY = 200;

const MESSAGES = {
  en: {
    title: "Document search",
    subtitle: "Search the archive by title, content or correspondent.",
    "search.label": "Search term",
    "search.submit": "Search",
    "search.too_short": "Please enter at least two characters.",
    "results.heading": "Results",
    "results.empty": "No documents found.",
    "results.count": "{count} documents found.",
    "results.open": "Show details",
    "detail.correspondent": "Correspondent",
    "detail.created": "Date",
    "detail.tags": "Tags",
    "detail.content": "Content",
    "detail.loaded": "Details for {title} shown.",
  },
  de: {
    title: "Dokumentensuche",
    subtitle: "Durchsuchen Sie das Archiv nach Titel, Inhalt oder Korrespondent.",
    "search.label": "Suchbegriff",
    "search.submit": "Suchen",
    "search.too_short": "Bitte mindestens zwei Zeichen eingeben.",
    "results.heading": "Treffer",
    "results.empty": "Keine Dokumente gefunden.",
    "results.count": "{count} Dokumente gefunden.",
    "results.open": "Details anzeigen",
    "detail.correspondent": "Korrespondent",
    "detail.created": "Datum",
    "detail.tags": "Schlagworte",
    "detail.content": "Inhalt",
    "detail.loaded": "Details zu {title} angezeigt.",
  },
};

let i18n = createI18n(MESSAGES, navigator.language);

/**
 * @typedef {{ id: number | string, title: string, correspondent: string, created: string, tags: string[] }} DocumentMeta
 * @typedef {DocumentMeta & { snippet: string }} SearchHit
 * @typedef {DocumentMeta & { content: string }} DocumentDetail
 */

/** @param {unknown} value */
function asRecord(value) {
  return typeof value === "object" && value !== null && !Array.isArray(value)
    ? /** @type {Record<string, unknown>} */ (value)
    : {};
}

/**
 * Connector results are untrusted: take only the fields the UI shows and
 * coerce them to strings. Adapt this function if your connector returns a
 * different shape; the rest of the app does not change.
 *
 * @param {unknown} value
 * @returns {DocumentMeta}
 */
function toMeta(value) {
  const r = asRecord(value);
  const id = typeof r["id"] === "number" || typeof r["id"] === "string" ? r["id"] : "";
  return {
    id,
    title: typeof r["title"] === "string" ? r["title"] : String(id),
    correspondent: typeof r["correspondent"] === "string" ? r["correspondent"] : "",
    created: typeof r["created"] === "string" ? r["created"] : "",
    tags: Array.isArray(r["tags"]) ? r["tags"].filter((t) => typeof t === "string") : [],
  };
}

/** @param {unknown} error */
function report(error) {
  if (typeof error === "object" && error !== null && "code" in error && error.code === "killed") {
    lockAfterKill(i18n.t("common.killed"));
    return;
  }
  notice.error(i18n.errorText(error));
}

/** @param {DocumentMeta} doc */
function metaLine(doc) {
  return [doc.correspondent, doc.created === "" ? "" : i18n.formatDate(doc.created)].filter((s) => s !== "").join(" · ");
}

/** @param {SearchHit} hit */
function renderHit(hit) {
  const open = h("button", { type: "button", "aria-describedby": `hit-${String(hit.id)}-meta` }, [hit.title]);
  open.addEventListener("click", () => void showDocument(hit.id));
  return h("li", { "data-id": String(hit.id) }, [
    h("h3", {}, [open]),
    h("p", { class: "meta-line", id: `hit-${String(hit.id)}-meta` }, [metaLine(hit)]),
    h("p", {}, [hit.snippet]),
  ]);
}

/**
 * Runs a search.
 *
 * @param {string} query
 * @param {{ updateLink?: boolean }} [options] `false` when the search comes
 *   from a history move, which must not create a new history entry
 */
async function search(query, { updateLink = true } = {}) {
  const term = query.trim().slice(0, MAX_QUERY);
  $("#query", HTMLInputElement).value = term;
  if (term.length < 2) {
    notice.status(i18n.t("search.too_short"));
    return;
  }
  notice.status(i18n.t("common.loading"));
  try {
    const raw = asRecord(await studio.data.call(CONNECTOR, "search_documents", { query: term, page_size: PAGE_SIZE }));
    const hits = (Array.isArray(raw["results"]) ? raw["results"] : []).map((item) => ({
      ...toMeta(item),
      snippet: typeof asRecord(item)["snippet"] === "string" ? String(asRecord(item)["snippet"]) : "",
    }));
    $("#results", HTMLOListElement).replaceChildren(...hits.map(renderHit));
    $("#empty", HTMLElement).hidden = hits.length > 0;
    $("#detail", HTMLElement).hidden = true;
    notice.error("");
    notice.status(i18n.t("results.count", { count: typeof raw["total"] === "number" ? raw["total"] : hits.length }));
    if (updateLink) {
      await studio.ui.navigate(`/search?q=${encodeURIComponent(term)}`).catch(() => undefined);
    }
  } catch (error) {
    notice.status("");
    report(error);
  }
}

/** @param {number | string} id */
async function showDocument(id) {
  notice.status(i18n.t("common.loading"));
  try {
    const raw = await studio.data.call(CONNECTOR, "get_document", { id });
    const doc = toMeta(raw);
    const content = asRecord(raw)["content"];
    $("#detail-heading", HTMLElement).textContent = doc.title;
    $("#detail-correspondent", HTMLElement).textContent = doc.correspondent || "–";
    $("#detail-created", HTMLElement).textContent = doc.created === "" ? "–" : i18n.formatDate(doc.created);
    $("#detail-tags", HTMLElement).textContent = doc.tags.length > 0 ? doc.tags.join(", ") : "–";
    $("#detail-content", HTMLElement).textContent = typeof content === "string" ? content : "";
    const detail = $("#detail", HTMLElement);
    detail.hidden = false;
    detail.focus();
    notice.status(i18n.t("detail.loaded", { title: doc.title }));
  } catch (error) {
    notice.status("");
    report(error);
  }
}

/**
 * Extracts the search term from an inner path such as `/search?q=invoice`.
 *
 * @param {unknown} path
 * @returns {string | null}
 */
function queryFromPath(path) {
  if (typeof path !== "string" || !path.startsWith("/search")) {
    return null;
  }
  const index = path.indexOf("?");
  return index === -1 ? null : new URLSearchParams(path.slice(index + 1)).get("q");
}

async function main() {
  studio.on("killed", () => {
    lockAfterKill(i18n.t("common.killed"));
  });
  studio.on("navigate", (path) => {
    const query = queryFromPath(path);
    if (query !== null) {
      void search(query, { updateLink: false });
    }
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
  $("#search-form", HTMLFormElement).addEventListener("submit", (event) => {
    event.preventDefault();
    void search($("#query", HTMLInputElement).value);
  });
  document.body.dataset["ready"] = "true";
}

void main();
