// SPDX-License-Identifier: MIT
// Copyright Fidonis GmbH and contributors
//
// Inspection form with a photo per check point, a typed signature and a PDF
// record (contract section 5 S6).
//
// Why it is built this way:
// - Photos come from `studio.media.capturePhoto()`. The shell takes the photo
//   in its own dialog (the app frame never gets camera access), strips EXIF
//   data such as the location and stores the image as an attachment of this
//   app. The app only ever holds the attachment id.
// - The signature is the typed name plus the time of signing. A drawn
//   signature would add biometric-like data without adding legal weight.
// - The PDF is rendered by the platform (`export.create` with the form
//   layout), so the label checks on exports apply to it like to any export.
// - On platforms before 0.2 there is no `studio.media`; the form still works
//   without photos and says so.
// @ts-check

import { studio } from "./vendor/papaia-studio-sdk/index.js";
import { createI18n } from "./i18n.js";
import { $, h, isFatal, lockAfterKill, notice } from "./ui.js";

/** Check points of the inspection; keys into the message catalog. */
const POINTS = /** @type {const} */ (["guards", "emergency_stop", "leaks", "labels", "area"]);
const RESULTS = /** @type {const} */ (["ok", "defect", "na"]);

const MESSAGES = {
  en: {
    title: "Inspection with photos",
    intro: "Check each point, add a photo where it helps, sign with your name and keep the PDF.",
    "form.heading": "New inspection",
    "form.object": "Equipment or object",
    "form.location": "Location",
    "form.save": "Sign and save",
    "form.pdf": "Download PDF",
    "form.missing_object": "Please name the equipment or object.",
    "form.missing_result": "Please choose a result for every check point.",
    "form.saved": "Inspection saved. You can now download the PDF.",
    "form.pdf_ready": "PDF created: {name}.",
    "point.guards": "Guards and covers in place",
    "point.emergency_stop": "Emergency stop works",
    "point.leaks": "No leaks or loose parts",
    "point.labels": "Warning labels readable",
    "point.area": "Work area clean and clear",
    "result.ok": "OK",
    "result.defect": "Defect",
    "result.na": "Not applicable",
    "point.note": "Note",
    "photo.add": "Add photo",
    "photo.replace": "Replace photo",
    "photo.alt": "Photo for: {point}",
    "photo.added": "Photo added to “{point}”.",
    "photo.cancelled": "No photo taken.",
    "photo.unavailable": "Photos need papaia Studio 0.2 or later; you can still complete the inspection.",
    "sign.legend": "Signature",
    "sign.name": "Your full name",
    "sign.hint": "Typing your name signs this record. The time of signing is stored with it.",
    "sign.confirm": "I confirm that I carried out this inspection as recorded.",
    "sign.missing_name": "Please type your name to sign.",
    "sign.missing_confirm": "Please confirm the inspection.",
    "recent.heading": "Recent inspections",
    "recent.caption": "Inspections, newest first",
    "recent.object": "Object",
    "recent.signed": "Signed",
    "recent.defects": "Defects",
    "recent.empty": "No inspections yet.",
    "pdf.cover": "Inspection record",
    "pdf.details": "Details",
    "pdf.signed_by": "Signed by",
    "pdf.signed_at": "Signed at",
    "pdf.result": "Result",
  },
  de: {
    title: "Prüfung mit Fotos",
    intro: "Jeden Punkt prüfen, bei Bedarf ein Foto anfügen, mit Namen unterschreiben und das PDF ablegen.",
    "form.heading": "Neue Prüfung",
    "form.object": "Anlage oder Gegenstand",
    "form.location": "Standort",
    "form.save": "Unterschreiben und speichern",
    "form.pdf": "PDF herunterladen",
    "form.missing_object": "Bitte die Anlage oder den Gegenstand angeben.",
    "form.missing_result": "Bitte für jeden Prüfpunkt ein Ergebnis wählen.",
    "form.saved": "Prüfung gespeichert. Das PDF kann jetzt heruntergeladen werden.",
    "form.pdf_ready": "PDF erstellt: {name}.",
    "point.guards": "Schutzabdeckungen vorhanden",
    "point.emergency_stop": "Not-Halt funktioniert",
    "point.leaks": "Keine Leckagen oder losen Teile",
    "point.labels": "Warnhinweise lesbar",
    "point.area": "Arbeitsbereich sauber und frei",
    "result.ok": "In Ordnung",
    "result.defect": "Mangel",
    "result.na": "Entfällt",
    "point.note": "Bemerkung",
    "photo.add": "Foto hinzufügen",
    "photo.replace": "Foto ersetzen",
    "photo.alt": "Foto zu: {point}",
    "photo.added": "Foto zu „{point}“ hinzugefügt.",
    "photo.cancelled": "Kein Foto aufgenommen.",
    "photo.unavailable": "Fotos setzen papaia Studio 0.2 oder neuer voraus; die Prüfung lässt sich trotzdem abschließen.",
    "sign.legend": "Unterschrift",
    "sign.name": "Ihr vollständiger Name",
    "sign.hint": "Mit der Eingabe Ihres Namens unterschreiben Sie diesen Nachweis. Der Zeitpunkt wird mitgespeichert.",
    "sign.confirm": "Ich bestätige, dass ich diese Prüfung wie angegeben durchgeführt habe.",
    "sign.missing_name": "Bitte zum Unterschreiben Ihren Namen eingeben.",
    "sign.missing_confirm": "Bitte die Prüfung bestätigen.",
    "recent.heading": "Letzte Prüfungen",
    "recent.caption": "Prüfungen, neueste zuerst",
    "recent.object": "Gegenstand",
    "recent.signed": "Unterschrieben",
    "recent.defects": "Mängel",
    "recent.empty": "Noch keine Prüfungen.",
    "pdf.cover": "Prüfnachweis",
    "pdf.details": "Angaben",
    "pdf.signed_by": "Unterschrieben von",
    "pdf.signed_at": "Unterschrieben am",
    "pdf.result": "Ergebnis",
  },
};

/**
 * The media API of SDK 0.2 (contract section 5 S6). Typed here so the
 * template also type-checks against older SDK builds, which lack it.
 *
 * @typedef {{
 *   capturePhoto(options?: { maxEdge?: number }): Promise<{ attachmentId: string, width: number, height: number, bytes: number, mime: "image/jpeg" }>,
 *   read(attachmentId: string): Promise<Blob>,
 * }} MediaApi
 */

/** @returns {MediaApi | undefined} */
function mediaApi() {
  const candidate = /** @type {{ media?: MediaApi }} */ (/** @type {unknown} */ (studio));
  return candidate.media;
}

/** @typedef {(typeof POINTS)[number]} Point */
/** @typedef {(typeof RESULTS)[number]} Result */
/** @typedef {{ result: Result | null, note: string, photo: string | null, objectUrl: string | null }} PointState */

let i18n = createI18n(MESSAGES, navigator.language);

/** @type {Map<Point, PointState>} */
const state = new Map(POINTS.map((point) => [point, { result: null, note: "", photo: null, objectUrl: null }]));

/** The last saved inspection, for the PDF button. */
/** @type {{ object: string, location: string, signedBy: string, signedAt: string } | null} */
let saved = null;

/** @param {unknown} error */
function report(error) {
  if (typeof error === "object" && error !== null && "code" in error && error.code === "killed") {
    lockAfterKill(i18n.t("common.killed"));
    return;
  }
  notice.error(i18n.errorText(error));
}

/**
 * @param {Point} point
 * @param {HTMLElement} row
 */
async function addPhoto(point, row) {
  const media = mediaApi();
  const entry = state.get(point);
  if (media === undefined || entry === undefined) {
    return;
  }
  notice.clear();
  try {
    const photo = await media.capturePhoto({ maxEdge: 2048 });
    const blob = await media.read(photo.attachmentId);
    if (entry.objectUrl !== null) {
      URL.revokeObjectURL(entry.objectUrl);
    }
    entry.photo = photo.attachmentId;
    entry.objectUrl = URL.createObjectURL(blob);
    const label = i18n.t(`point.${point}`);
    const image = h("img", { src: entry.objectUrl, alt: i18n.t("photo.alt", { point: label }) });
    row.querySelector("img")?.remove();
    row.append(image);
    const button = row.querySelector("button");
    if (button !== null) {
      button.textContent = i18n.t("photo.replace");
    }
    notice.status(i18n.t("photo.added", { point: label }));
  } catch (error) {
    // The person closed the shell dialog (`MediaCancelledError`); not an error.
    const cancelled =
      (error instanceof Error && error.name === "MediaCancelledError") ||
      (typeof error === "object" && error !== null && "code" in error && (error.code === "cancelled" || error.code === "media_cancelled"));
    if (cancelled) {
      notice.status(i18n.t("photo.cancelled"));
      return;
    }
    report(error);
  }
}

/** @param {Point} point */
function renderPoint(point) {
  const label = i18n.t(`point.${point}`);
  const name = `result-${point}`;
  const choices = RESULTS.map((result) => {
    const id = `${name}-${result}`;
    const radio = h("input", { type: "radio", id, name, value: result, required: true });
    radio.addEventListener("change", () => {
      const entry = state.get(point);
      if (entry !== undefined) {
        entry.result = result;
      }
    });
    return h("div", { class: "choice" }, [radio, h("label", { for: id }, [i18n.t(`result.${result}`)])]);
  });
  const noteId = `note-${point}`;
  const note = h("textarea", { id: noteId, rows: "2", maxlength: "500" });
  note.addEventListener("input", () => {
    const entry = state.get(point);
    if (entry !== undefined) {
      entry.note = note.value;
    }
  });
  const photoRow = h("div", { class: "photo-row" });
  if (mediaApi() !== undefined) {
    const button = h("button", { type: "button" }, [i18n.t("photo.add")]);
    button.setAttribute("aria-label", `${i18n.t("photo.add")}: ${label}`);
    button.addEventListener("click", () => void addPhoto(point, photoRow));
    photoRow.append(button);
  }
  return h("fieldset", { class: "point", "data-point": point }, [
    h("legend", {}, [label]),
    h("div", { class: "choices" }, choices),
    h("div", { class: "field" }, [h("label", { for: noteId }, [i18n.t("point.note")]), note]),
    photoRow,
  ]);
}

/**
 * @param {string} id
 * @param {string} message
 */
function fieldError(id, message) {
  const error = $(`#${id}-error`, HTMLElement);
  error.textContent = message;
  error.hidden = message === "";
  const field = document.getElementById(id);
  if (field !== null) {
    if (message === "") {
      field.removeAttribute("aria-invalid");
    } else {
      field.setAttribute("aria-invalid", "true");
    }
  }
}

/** @returns {boolean} */
function validate() {
  const object = $("#object", HTMLInputElement).value.trim();
  const signer = $("#signer", HTMLInputElement).value.trim();
  const confirmed = $("#confirm", HTMLInputElement).checked;
  fieldError("object", object === "" ? i18n.t("form.missing_object") : "");
  fieldError("signer", signer === "" ? i18n.t("sign.missing_name") : "");
  fieldError("confirm", confirmed ? "" : i18n.t("sign.missing_confirm"));
  const missing = POINTS.find((point) => state.get(point)?.result === null);
  if (missing !== undefined) {
    notice.error(i18n.t("form.missing_result"));
  }
  const first = object === "" ? "#object" : missing !== undefined ? `input[name="result-${missing}"]` : signer === "" ? "#signer" : confirmed ? null : "#confirm";
  if (first !== null) {
    document.querySelector(first)?.closest("fieldset, .field, .check")?.querySelector("input")?.focus();
    return false;
  }
  return true;
}

/** @param {SubmitEvent} event */
async function save(event) {
  event.preventDefault();
  notice.clear();
  if (!validate()) {
    return;
  }
  const object = $("#object", HTMLInputElement).value.trim();
  const location = $("#location", HTMLInputElement).value.trim();
  const signedBy = $("#signer", HTMLInputElement).value.trim();
  const signedAt = new Date().toISOString();
  const defects = POINTS.filter((point) => state.get(point)?.result === "defect").length;
  try {
    const { ids } = await studio.store.insert("inspections", {
      object,
      location,
      signed_by: signedBy,
      signed_at: signedAt,
      defects,
    });
    const inspection = ids[0] ?? "";
    await studio.store.insert(
      "findings",
      POINTS.map((point) => {
        const entry = state.get(point);
        return {
          inspection,
          point,
          result: entry?.result ?? "na",
          note: entry?.note ?? "",
          photo: entry?.photo ?? null,
        };
      }),
    );
    saved = { object, location, signedBy, signedAt };
    $("#pdf", HTMLButtonElement).disabled = false;
    notice.status(i18n.t("form.saved"));
    await loadRecent();
  } catch (error) {
    report(error);
  }
}

/**
 * The form layout of `export.create` (contract section 5 S6): sections of
 * label/value pairs plus the attachment ids; the platform renders an A4 PDF
 * with a cover naming the app, version, time and data class.
 */
async function downloadPdf() {
  if (saved === null) {
    return;
  }
  notice.clear();
  const sections = [
    {
      heading: i18n.t("pdf.details"),
      fields: [
        { label: i18n.t("form.object"), value: saved.object },
        { label: i18n.t("form.location"), value: saved.location },
        { label: i18n.t("pdf.signed_by"), value: saved.signedBy },
        { label: i18n.t("pdf.signed_at"), value: i18n.formatDate(saved.signedAt, { dateStyle: "medium", timeStyle: "short" }) },
      ],
    },
    ...POINTS.map((point) => {
      const entry = state.get(point);
      return {
        heading: i18n.t(`point.${point}`),
        fields: [
          { label: i18n.t("pdf.result"), value: i18n.t(`result.${entry?.result ?? "na"}`) },
          { label: i18n.t("point.note"), value: entry?.note ?? "" },
        ],
      };
    }),
  ];
  const attachments = POINTS.flatMap((point) => {
    const photo = state.get(point)?.photo;
    return photo === null || photo === undefined ? [] : [photo];
  });
  const request = { format: "pdf", layout: "form", title: i18n.t("pdf.cover"), sections, attachments };
  try {
    // The form layout is new in SDK 0.2; the cast keeps older type definitions satisfied.
    const result = await studio.export.create(
      /** @type {import("./vendor/papaia-studio-sdk/index.js").ExportRequest} */ (/** @type {unknown} */ (request)),
    );
    notice.status(i18n.t("form.pdf_ready", { name: result.filename }));
  } catch (error) {
    report(error);
  }
}

async function loadRecent() {
  try {
    /** @type {import("./vendor/papaia-studio-sdk/index.js").StoreQueryResult} */
    const result = await studio.store.query("inspections", {
      orderBy: [{ column: "signed_at", direction: "desc" }],
      limit: 10,
    });
    const rows = result.rows.map((row) => {
      const defects = typeof row["defects"] === "number" ? row["defects"] : 0;
      return h("tr", {}, [
        h("td", {}, [typeof row["object"] === "string" ? row["object"] : ""]),
        h("td", {}, [typeof row["signed_at"] === "string" ? i18n.formatDate(row["signed_at"], { dateStyle: "medium", timeStyle: "short" }) : "–"]),
        h("td", { class: defects > 0 ? "number result-defect" : "number" }, [i18n.formatNumber(defects)]),
      ]);
    });
    $("#recent", HTMLElement).replaceChildren(...rows);
    $("#recent-empty", HTMLElement).hidden = rows.length > 0;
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
  $("#points", HTMLElement).replaceChildren(...POINTS.map(renderPoint));
  $("#media-unavailable", HTMLElement).hidden = mediaApi() !== undefined;
  $("#inspection", HTMLFormElement).addEventListener("submit", (event) => void save(event));
  $("#pdf", HTMLButtonElement).addEventListener("click", () => void downloadPdf());
  await loadRecent();
  document.body.dataset["ready"] = "true";
}

void main();
