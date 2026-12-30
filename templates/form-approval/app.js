// SPDX-License-Identifier: MIT
// Copyright Fidonis GmbH and contributors
//
// Approval requests: a form writes to the app store table `requests`, a list
// shows requests by status, and approvers record a decision with an optional
// note. Every platform call goes through the SDK; the app has no network.
// @ts-check

import { studio } from "./vendor/papaia-studio-sdk/index.js";
import { createI18n } from "./i18n.js";
import { $, h, isFatal, lockAfterKill, notice } from "./ui.js";

const TABLE = "requests";
const PAGE_SIZE = 50;
const MAX_AMOUNT = 1_000_000_000;

const MESSAGES = {
  en: {
    title: "Approval requests",
    subtitle: "Submit a request and follow its approval.",
    "new.heading": "New request",
    "new.submit": "Submit request",
    "new.sent": "Request submitted.",
    "field.title": "Title",
    "field.category": "Category",
    "field.amount": "Amount (EUR)",
    "field.amount_hint": "For example 1250.00",
    "field.justification": "Justification",
    "validation.title": "Please enter a title.",
    "validation.amount": "Please enter an amount between 0 and 1,000,000,000 with at most two decimals.",
    "category.hardware": "Hardware",
    "category.software": "Software",
    "category.training": "Training",
    "category.travel": "Travel",
    "category.other": "Other",
    "list.heading": "Requests",
    "list.filter": "Show",
    "list.all": "All",
    "list.export": "Export CSV",
    "list.exported": "Export {filename} created.",
    "list.caption": "Requests and their status",
    "list.empty": "No requests in this view.",
    "list.more": "Load more",
    "list.loaded": "{count} requests shown.",
    "col.title": "Title",
    "col.category": "Category",
    "col.amount": "Amount",
    "col.requester": "Requested by",
    "col.created": "Created",
    "col.status": "Status",
    "col.actions": "Actions",
    "status.open": "Open",
    "status.approved": "Approved",
    "status.rejected": "Rejected",
    "action.approve": "Approve",
    "action.reject": "Reject",
    "action.approve_label": "Approve request: {title}",
    "action.reject_label": "Reject request: {title}",
    "decision.approve": "Approve request",
    "decision.reject": "Reject request",
    "decision.note": "Note (optional)",
    "decision.cancel": "Cancel",
    "decision.saved_approved": "Request approved.",
    "decision.saved_rejected": "Request rejected.",
    unknown: "–",
  },
  de: {
    title: "Genehmigungsanträge",
    subtitle: "Stellen Sie einen Antrag und verfolgen Sie die Genehmigung.",
    "new.heading": "Neuer Antrag",
    "new.submit": "Antrag stellen",
    "new.sent": "Antrag gestellt.",
    "field.title": "Titel",
    "field.category": "Kategorie",
    "field.amount": "Betrag (EUR)",
    "field.amount_hint": "Zum Beispiel 1250,00",
    "field.justification": "Begründung",
    "validation.title": "Bitte geben Sie einen Titel ein.",
    "validation.amount": "Bitte geben Sie einen Betrag zwischen 0 und 1.000.000.000 mit höchstens zwei Nachkommastellen ein.",
    "category.hardware": "Hardware",
    "category.software": "Software",
    "category.training": "Schulung",
    "category.travel": "Reise",
    "category.other": "Sonstiges",
    "list.heading": "Anträge",
    "list.filter": "Anzeigen",
    "list.all": "Alle",
    "list.export": "Als CSV exportieren",
    "list.exported": "Export {filename} erstellt.",
    "list.caption": "Anträge und ihr Status",
    "list.empty": "Keine Anträge in dieser Ansicht.",
    "list.more": "Weitere laden",
    "list.loaded": "{count} Anträge angezeigt.",
    "col.title": "Titel",
    "col.category": "Kategorie",
    "col.amount": "Betrag",
    "col.requester": "Beantragt von",
    "col.created": "Erstellt",
    "col.status": "Status",
    "col.actions": "Aktionen",
    "status.open": "Offen",
    "status.approved": "Genehmigt",
    "status.rejected": "Abgelehnt",
    "action.approve": "Genehmigen",
    "action.reject": "Ablehnen",
    "action.approve_label": "Antrag genehmigen: {title}",
    "action.reject_label": "Antrag ablehnen: {title}",
    "decision.approve": "Antrag genehmigen",
    "decision.reject": "Antrag ablehnen",
    "decision.note": "Notiz (optional)",
    "decision.cancel": "Abbrechen",
    "decision.saved_approved": "Antrag genehmigt.",
    "decision.saved_rejected": "Antrag abgelehnt.",
    unknown: "–",
  },
};

let i18n = createI18n(MESSAGES, navigator.language);

/** @type {string | null} */
let nextPageToken = null;
/** @type {{ id: string, title: string, status: "approved" | "rejected" } | null} */
let pendingDecision = null;

/**
 * Parses an amount typed in either German ("1.234,50") or English
 * ("1,234.50") notation. Returns `null` for anything that is not a plain
 * non-negative amount with at most two decimals.
 *
 * @param {string} raw
 * @param {"en" | "de"} language
 * @returns {number | null}
 */
function parseAmount(raw, language) {
  const compact = raw.replace(/[\s\u00a0\u202f]/gu, "");
  const normalized = language === "de" ? compact.replace(/\./gu, "").replace(",", ".") : compact.replace(/,/gu, "");
  if (!/^\d{1,10}(?:\.\d{1,2})?$/u.test(normalized)) {
    return null;
  }
  const value = Number(normalized);
  return value <= MAX_AMOUNT ? value : null;
}

/**
 * @param {HTMLInputElement} input
 * @param {HTMLElement} message
 * @param {string} text empty when valid
 */
function setFieldError(input, message, text) {
  message.textContent = text;
  message.hidden = text === "";
  if (text === "") {
    input.removeAttribute("aria-invalid");
  } else {
    input.setAttribute("aria-invalid", "true");
  }
}

/** @param {unknown} error */
function report(error) {
  if (typeof error === "object" && error !== null && "code" in error && error.code === "killed") {
    lockAfterKill(i18n.t("common.killed"));
    return;
  }
  notice.error(i18n.errorText(error));
}

/**
 * @param {Readonly<Record<string, unknown>>} row
 * @returns {HTMLTableRowElement}
 */
function renderRow(row) {
  const id = String(row["id"] ?? "");
  const title = String(row["title"] ?? "");
  const status = String(row["status"] ?? "open");
  const amount = typeof row["amount"] === "number" ? row["amount"] : Number(row["amount"]);
  const statusKey = ["open", "approved", "rejected"].includes(status) ? status : "open";

  const actions = h("td");
  if (statusKey === "open") {
    const approve = h("button", { type: "button", "aria-label": i18n.t("action.approve_label", { title }) }, [
      i18n.t("action.approve"),
    ]);
    const reject = h("button", { type: "button", class: "danger", "aria-label": i18n.t("action.reject_label", { title }) }, [
      i18n.t("action.reject"),
    ]);
    approve.addEventListener("click", () => {
      openDecision({ id, title, status: "approved" });
    });
    reject.addEventListener("click", () => {
      openDecision({ id, title, status: "rejected" });
    });
    actions.append(h("div", { class: "row-actions" }, [approve, reject]));
  }

  return h("tr", { "data-id": id }, [
    h("td", {}, [title]),
    h("td", {}, [i18n.t(`category.${String(row["category"] ?? "other")}`)]),
    h("td", { class: "number" }, [
      Number.isFinite(amount) ? i18n.formatNumber(amount, { style: "currency", currency: "EUR" }) : i18n.t("unknown"),
    ]),
    h("td", {}, [typeof row["requester"] === "string" && row["requester"] !== "" ? row["requester"] : i18n.t("unknown")]),
    h("td", {}, [typeof row["created_at"] === "string" ? i18n.formatDate(row["created_at"]) : i18n.t("unknown")]),
    h("td", {}, [h("span", { class: `badge ${statusKey}` }, [i18n.t(`status.${statusKey}`)])]),
    actions,
  ]);
}

/**
 * Loads the first page (or the next page when `append` is set) for the
 * selected status filter.
 *
 * @param {boolean} [append]
 */
async function load(append = false) {
  const filter = $("#filter", HTMLSelectElement).value;
  const tbody = $("#rows", HTMLTableSectionElement);
  notice.status(i18n.t("common.loading"));
  try {
    const result = await studio.store.query(TABLE, {
      ...(filter === "all" ? {} : { where: { status: filter } }),
      orderBy: [{ column: "created_at", direction: "desc" }],
      limit: PAGE_SIZE,
      ...(append && nextPageToken !== null ? { pageToken: nextPageToken } : {}),
    });
    if (!append) {
      tbody.replaceChildren();
    }
    tbody.append(...result.rows.map(renderRow));
    nextPageToken = result.nextPageToken;
    $("#more", HTMLButtonElement).hidden = nextPageToken === null;
    $("#empty", HTMLElement).hidden = tbody.childElementCount > 0;
    notice.status(i18n.t("list.loaded", { count: tbody.childElementCount }));
  } catch (error) {
    notice.status("");
    report(error);
  }
}

/** @param {{ id: string, title: string, status: "approved" | "rejected" }} decision */
function openDecision(decision) {
  pendingDecision = decision;
  const approve = decision.status === "approved";
  $("#decision-heading", HTMLElement).textContent = i18n.t(approve ? "decision.approve" : "decision.reject");
  $("#decision-subject", HTMLElement).textContent = decision.title;
  const confirm = $("#decision-confirm", HTMLButtonElement);
  confirm.textContent = i18n.t(approve ? "action.approve" : "action.reject");
  confirm.className = approve ? "primary" : "danger";
  $("#decision-note", HTMLTextAreaElement).value = "";
  $("#decision", HTMLDialogElement).showModal();
}

/** @param {SubmitEvent} event */
async function submitDecision(event) {
  event.preventDefault();
  const decision = pendingDecision;
  const dialog = $("#decision", HTMLDialogElement);
  if (decision === null) {
    dialog.close();
    return;
  }
  const note = $("#decision-note", HTMLTextAreaElement).value.trim();
  try {
    // The `status: "open"` condition makes the update a compare-and-set: if
    // someone decided in the meantime, nothing matches and the user is told.
    const { count } = await studio.store.update(
      TABLE,
      { id: decision.id, status: "open" },
      { status: decision.status, decision_note: note, decided_at: new Date().toISOString() },
    );
    dialog.close();
    if (count === 0) {
      pendingDecision = null;
      notice.error(i18n.t("error.conflict"));
      await load();
      return;
    }
    pendingDecision = null;
    const key = decision.status === "approved" ? "decision.saved_approved" : "decision.saved_rejected";
    notice.clear();
    await studio.ui.notify({ message: i18n.t(key), level: "success" }).catch(() => undefined);
    await load();
    notice.status(i18n.t(key));
  } catch (error) {
    dialog.close();
    report(error);
  }
}

/** @param {SubmitEvent} event */
async function submitRequest(event) {
  event.preventDefault();
  const form = $("#request-form", HTMLFormElement);
  const titleInput = $("#title", HTMLInputElement);
  const amountInput = $("#amount", HTMLInputElement);
  const title = titleInput.value.trim();
  const amount = parseAmount(amountInput.value, i18n.language);

  setFieldError(titleInput, $("#title-error", HTMLElement), title === "" ? i18n.t("validation.title") : "");
  setFieldError(amountInput, $("#amount-error", HTMLElement), amount === null ? i18n.t("validation.amount") : "");
  if (title === "") {
    titleInput.focus();
    return;
  }
  if (amount === null) {
    amountInput.focus();
    return;
  }

  try {
    // The app never claims an identity itself: it does not write `requester`,
    // which nothing else fills either. The list then shows "–".
    await studio.store.insert(TABLE, {
      title,
      category: $("#category", HTMLSelectElement).value,
      amount,
      justification: $("#justification", HTMLTextAreaElement).value.trim(),
      status: "open",
      created_at: new Date().toISOString(),
    });
    form.reset();
    notice.clear();
    notice.status(i18n.t("new.sent"));
    $("#filter", HTMLSelectElement).value = "open";
    await load();
    notice.status(i18n.t("new.sent"));
  } catch (error) {
    report(error);
  }
}

async function exportCsv() {
  try {
    const result = await studio.export.create({
      format: "csv",
      table: TABLE,
      filename: "approval-requests",
      meta: { title: i18n.t("title") },
    });
    notice.status(i18n.t("list.exported", { filename: result.filename }));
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

  $("#request-form", HTMLFormElement).addEventListener("submit", (event) => void submitRequest(event));
  $("#decision-form", HTMLFormElement).addEventListener("submit", (event) => void submitDecision(event));
  $("#decision-cancel", HTMLButtonElement).addEventListener("click", () => {
    pendingDecision = null;
    $("#decision", HTMLDialogElement).close();
  });
  $("#filter", HTMLSelectElement).addEventListener("change", () => void load());
  $("#more", HTMLButtonElement).addEventListener("click", () => void load(true));
  $("#export", HTMLButtonElement).addEventListener("click", () => void exportCsv());
  await load();
  document.body.dataset["ready"] = "true";
}

void main();
