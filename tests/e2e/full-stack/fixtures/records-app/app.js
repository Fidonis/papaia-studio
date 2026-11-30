// SPDX-License-Identifier: MIT
// Copyright Fidonis GmbH and contributors
//
// Probe app of the full-stack suite (tests/e2e/full-stack). It is built from
// the document-search template through the builder files API and exercises
// exactly the calls whose outcome depends on who runs it: an HR-only tool,
// the app store and a reload after a kill switch. Results are written as
// plain text so the test can read them; nothing is rendered as HTML.
// @ts-check

import { studio } from "./vendor/papaia-studio-sdk/index.js";

/**
 * @param {string} id
 * @param {string} text
 */
function show(id, text) {
  const element = document.getElementById(id);
  if (element !== null) {
    element.textContent = text;
  }
}

/** @param {unknown} error */
function codeOf(error) {
  return typeof error === "object" && error !== null && "code" in error ? String(error.code) : "error";
}

/** @param {unknown} error */
function fail(error) {
  show("error", codeOf(error));
}

async function search() {
  try {
    const result = /** @type {{ items?: unknown[] }} */ (await studio.data.call("demo", "search_documents", {}));
    show("search-count", String(Array.isArray(result.items) ? result.items.length : 0));
  } catch (error) {
    fail(error);
  }
}

async function readHrFile() {
  try {
    const result = /** @type {{ title?: unknown }} */ (await studio.data.call("demo", "get_document", { document_id: "DOC-0001" }));
    show("document", `granted: ${typeof result.title === "string" ? result.title : ""}`);
  } catch (error) {
    show("document", `denied: ${codeOf(error)}`);
  }
}

async function loadNotes() {
  try {
    const result = await studio.store.query("notes", { limit: 100 });
    const list = document.getElementById("notes");
    if (list !== null) {
      list.replaceChildren(
        ...result.rows.map((row) => {
          const item = document.createElement("li");
          item.textContent = typeof row["text"] === "string" ? row["text"] : "";
          return item;
        }),
      );
    }
    show("notes-count", String(result.rows.length));
  } catch (error) {
    fail(error);
  }
}

/** @param {SubmitEvent} event */
async function addNote(event) {
  event.preventDefault();
  const input = /** @type {HTMLInputElement} */ (document.getElementById("note-text"));
  try {
    await studio.store.insert("notes", [{ text: input.value }]);
    input.value = "";
    await loadNotes();
  } catch (error) {
    fail(error);
  }
}

document.getElementById("add-note")?.addEventListener("submit", (event) => void addNote(event));
document.getElementById("reload")?.addEventListener("click", () => void loadNotes());

await search();
await readHrFile();
await loadNotes();
document.body.dataset["ready"] = "true";
