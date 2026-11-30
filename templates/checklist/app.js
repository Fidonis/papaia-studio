// SPDX-License-Identifier: MIT
// Copyright Fidonis GmbH and contributors
//
// Checklist kept in the app store table `items`. Ticking a step updates the
// row immediately (optimistic UI, rolled back if the store refuses), so the
// list feels local while staying the shared state of the team.
// @ts-check

import { studio } from "./vendor/papaia-studio-sdk/index.js";
import { createI18n } from "./i18n.js";
import { $, h, isFatal, lockAfterKill, notice } from "./ui.js";

const TABLE = "items";
const MAX_PAGES = 10;

const MESSAGES = {
  en: {
    title: "Checklist",
    "progress.label": "{done} of {total} steps done",
    "add.heading": "Add step",
    "add.title": "Step",
    "add.section": "Section",
    "add.section_hint": "Pick an existing section or type a new one.",
    "add.submit": "Add",
    "add.added": "Step added.",
    "add.missing": "Please describe the step.",
    "list.heading": "Steps",
    "list.hide_done": "Hide completed steps",
    "list.empty": "No steps yet.",
    "list.general": "General",
    "item.delete": "Delete",
    "item.delete_label": "Delete step: {title}",
    "item.confirm_delete": "Delete the step “{title}”?",
    "item.deleted": "Step deleted.",
    "item.done": "Step “{title}” marked as done.",
    "item.open": "Step “{title}” marked as open.",
  },
  de: {
    title: "Checkliste",
    "progress.label": "{done} von {total} Schritten erledigt",
    "add.heading": "Schritt hinzufügen",
    "add.title": "Schritt",
    "add.section": "Abschnitt",
    "add.section_hint": "Vorhandenen Abschnitt wählen oder neuen eingeben.",
    "add.submit": "Hinzufügen",
    "add.added": "Schritt hinzugefügt.",
    "add.missing": "Bitte beschreiben Sie den Schritt.",
    "list.heading": "Schritte",
    "list.hide_done": "Erledigte Schritte ausblenden",
    "list.empty": "Noch keine Schritte.",
    "list.general": "Allgemein",
    "item.delete": "Löschen",
    "item.delete_label": "Schritt löschen: {title}",
    "item.confirm_delete": "Den Schritt „{title}“ löschen?",
    "item.deleted": "Schritt gelöscht.",
    "item.done": "Schritt „{title}“ als erledigt markiert.",
    "item.open": "Schritt „{title}“ als offen markiert.",
  },
};

let i18n = createI18n(MESSAGES, navigator.language);

/** @typedef {{ id: string, title: string, section: string, done: boolean, position: number }} Item */

/** @type {Item[]} */
let items = [];

/**
 * @param {Readonly<Record<string, unknown>>} row
 * @returns {Item}
 */
function toItem(row) {
  return {
    id: String(row["id"] ?? ""),
    title: typeof row["title"] === "string" ? row["title"] : "",
    section: typeof row["section"] === "string" ? row["section"] : "",
    done: row["done"] === true,
    position: typeof row["position"] === "number" ? row["position"] : 0,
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

function renderProgress() {
  const done = items.filter((item) => item.done).length;
  const progress = $("#progress", HTMLProgressElement);
  progress.max = Math.max(1, items.length);
  progress.value = done;
  $("#progress-label", HTMLElement).textContent = i18n.t("progress.label", { done, total: items.length });
}

/** @param {Item} item */
function renderItem(item) {
  const checkboxId = `item-${item.id}`;
  const checkbox = h("input", { type: "checkbox", id: checkboxId, checked: item.done });
  checkbox.addEventListener("change", () => void toggle(item, checkbox));
  const remove = h("button", { type: "button", class: "danger", "aria-label": i18n.t("item.delete_label", { title: item.title }) }, [
    i18n.t("item.delete"),
  ]);
  remove.addEventListener("click", () => void removeItem(item));
  return h("li", { class: item.done ? "item done" : "item", "data-id": item.id }, [
    h("div", { class: "item-check" }, [checkbox, h("label", { for: checkboxId }, [item.title])]),
    remove,
  ]);
}

function render() {
  const hideDone = $("#hide-done", HTMLInputElement).checked;
  /** @type {Map<string, Item[]>} */
  const sections = new Map();
  for (const item of [...items].sort((a, b) => a.position - b.position)) {
    const name = item.section === "" ? i18n.t("list.general") : item.section;
    sections.set(name, [...(sections.get(name) ?? []), item]);
  }
  const blocks = [...sections].flatMap(([name, sectionItems], index) => {
    const visible = hideDone ? sectionItems.filter((item) => !item.done) : sectionItems;
    if (visible.length === 0) {
      return [];
    }
    const headingId = `section-${String(index)}`;
    return [
      h("section", { class: "section", "aria-labelledby": headingId }, [
        h("h3", { id: headingId }, [name]),
        h("ul", { class: "items" }, visible.map(renderItem)),
      ]),
    ];
  });
  $("#sections-list", HTMLElement).replaceChildren(...blocks);
  $("#empty", HTMLElement).hidden = items.length > 0;
  $("#sections", HTMLDataListElement).replaceChildren(
    ...[...new Set(items.map((item) => item.section).filter((s) => s !== ""))].map((s) => h("option", { value: s })),
  );
  renderProgress();
}

async function load() {
  notice.status(i18n.t("common.loading"));
  try {
    /** @type {Item[]} */
    const loaded = [];
    /** @type {string | null} */
    let pageToken = null;
    // Bounded paging: a checklist with more than 10,000 steps is a bug, not a use case.
    for (let page = 0; page < MAX_PAGES; page += 1) {
      /** @type {import("./vendor/papaia-studio-sdk/index.js").StoreQueryResult} */
      const result = await studio.store.query(TABLE, {
        orderBy: [{ column: "position", direction: "asc" }],
        limit: 1000,
        ...(pageToken === null ? {} : { pageToken }),
      });
      loaded.push(...result.rows.map(toItem));
      pageToken = result.nextPageToken;
      if (pageToken === null) {
        break;
      }
    }
    items = loaded;
    render();
    notice.status("");
  } catch (error) {
    notice.status("");
    report(error);
  }
}

/**
 * @param {Item} item
 * @param {HTMLInputElement} checkbox
 */
async function toggle(item, checkbox) {
  const done = checkbox.checked;
  item.done = done;
  checkbox.closest("li")?.classList.toggle("done", done);
  renderProgress();
  try {
    await studio.store.update(TABLE, { id: item.id }, { done });
    notice.status(i18n.t(done ? "item.done" : "item.open", { title: item.title }));
    if ($("#hide-done", HTMLInputElement).checked) {
      render();
    }
  } catch (error) {
    item.done = !done;
    checkbox.checked = !done;
    checkbox.closest("li")?.classList.toggle("done", !done);
    renderProgress();
    report(error);
  }
}

/** @param {Item} item */
async function removeItem(item) {
  // `confirm` is allowed in the sandbox (allow-modals) and is accessible.
  if (!window.confirm(i18n.t("item.confirm_delete", { title: item.title }))) {
    return;
  }
  try {
    await studio.store.delete(TABLE, { id: item.id });
    items = items.filter((other) => other.id !== item.id);
    render();
    notice.status(i18n.t("item.deleted"));
    $("#list-heading", HTMLElement).focus();
  } catch (error) {
    report(error);
  }
}

/** @param {SubmitEvent} event */
async function add(event) {
  event.preventDefault();
  const titleInput = $("#item-title", HTMLInputElement);
  const title = titleInput.value.trim();
  const error = $("#item-title-error", HTMLElement);
  error.textContent = title === "" ? i18n.t("add.missing") : "";
  error.hidden = title !== "";
  if (title === "") {
    titleInput.setAttribute("aria-invalid", "true");
    titleInput.focus();
    return;
  }
  titleInput.removeAttribute("aria-invalid");
  const section = $("#item-section", HTMLInputElement).value.trim();
  const position = items.reduce((max, item) => Math.max(max, item.position), 0) + 1;
  try {
    const { ids } = await studio.store.insert(TABLE, {
      title,
      section,
      done: false,
      position,
      created_at: new Date().toISOString(),
    });
    items.push({ id: ids[0] ?? `local-${String(position)}`, title, section, done: false, position });
    render();
    titleInput.value = "";
    titleInput.focus();
    notice.status(i18n.t("add.added"));
  } catch (caught) {
    report(caught);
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
  $("#list-heading", HTMLElement).tabIndex = -1;
  await studio.ui.setTitle(i18n.t("title")).catch(() => undefined);
  $("#add-form", HTMLFormElement).addEventListener("submit", (event) => void add(event));
  $("#hide-done", HTMLInputElement).addEventListener("change", render);
  await load();
  document.body.dataset["ready"] = "true";
}

void main();
