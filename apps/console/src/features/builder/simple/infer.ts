/**
 * What the start page infers from a description, so that nobody has to fill
 * in a form before building: the kind of starter, the app's name and a free
 * slug. Used directly when no assistant is available (keyword match, said so
 * honestly in the workspace) and for name and slug always.
 */
import type { NeutralField } from "@papaia-studio/blocks";

import { slugFrom } from "../../myapps/NewAppPage";
import { numberTypeOf } from "./formats";
import type { ColumnType } from "./model";

export const STARTER_KINDS = ["dashboard", "display", "voice", "form", "checklist", "list", "document"] as const;
export type StarterKind = (typeof STARTER_KINDS)[number];
/** Ready-made apps: one per kind, one for drivers with its process (ADR-0104), one for laboratory reports, one for voice notes filed to a customer (ADR-0114), one for the acceptance of mineral waste (ADR-0112) and one for help at a terminal (ADR-0115). */
export const TEMPLATE_KINDS = [...STARTER_KINDS, "orders", "lab", "notes", "acceptance", "help"] as const;
export type TemplateKind = (typeof TEMPLATE_KINDS)[number];

/** Keywords per kind, German and English, matched as word stems. */
const KEYWORDS: Readonly<Record<StarterKind, readonly string[]>> = {
  dashboard: ["dashboard", "auswert", "kennzahl", "kpi", "diagramm", "statisti", "übersicht", "uebersicht", "bericht", "report", "chart", "trend", "analys", "überblick", "summary", "overview", "metric"],
  display: ["anzeigetafel", "bildschirm", "fernseher", "aushang", "wandmonitor", "hallenmonitor", "wallboard", "on a screen", "on the screen", "big screen", "hall screen", "show only", "nur zeigen"],
  voice: ["sprachbefehl", "sprachsteuer", "sprach-app", "per sprache", "mit der stimme", "freihänd", "freihaend", "diktier", "hands-free", "voice command", "voice app", "by voice", "dictat"],
  document: ["lieferschein", "auslesen", "gefahrgut", "scannen", "beleg", "frachtbrief", "laborwert", "laborbericht", "analysebericht", "begleitschein", "dokument lesen", "delivery note", "read a document", "read document", "dangerous goods", "scan ", "waybill", "receipt", "laboratory", "lab report"],
  form: ["formular", "erfass", "melde", "meldung", "antrag", "eingabe", "aufnehm", "foto", "photo", "form", "capture", "record", "submit", "request", "report a", "stillstand", "stillstä", "störung", "stoerung", "schaden", "bestell"],
  checklist: ["checkliste", "checklist", "abhak", "prüfliste", "pruefliste", "kontrolle", "kontrollgang", "schicht", "übergabe", "uebergabe", "rundgang", "todo", "to-do", "aufgabenliste", "inspection", "routine", "audit", "shift"],
  list: ["liste", "tabelle", "verzeichnis", "register", "bestand", "inventar", "kontakte", "adressen", "list", "table", "directory", "inventory", "tracker", "verwalt"],
};

/**
 * Words that name what the app is for, not just a feature of it: they count
 * twice. "Stillstände erfassen, mit Wochenauswertung" is a form that also
 * shows figures, not a dashboard.
 */
const PRIMARY: Readonly<Record<StarterKind, readonly string[]>> = {
  dashboard: ["dashboard"],
  display: ["anzeigetafel", "wallboard", "bildschirm", "fernseher", "on a screen", "on the screen", "big screen", "hall screen"],
  voice: ["sprachbefehl", "sprachsteuer", "sprach-app", "per sprache", "freihänd", "hands-free", "voice command", "voice app", "by voice"],
  document: ["lieferschein", "auslesen", "gefahrgut", "scannen", "laborwert", "laborbericht", "delivery note", "read a document", "dangerous goods", "laboratory"],
  form: ["erfass", "melde", "aufnehm", "capture", "record", "submit"],
  checklist: ["checkliste", "checklist", "abhak"],
  list: [],
};

/**
 * The starter that best matches `description`, and whether anything matched
 * at all (`matched: false` means "we picked the form as a neutral start").
 */
export function chooseStarter(description: string): { kind: StarterKind; matched: boolean } {
  const text = description.toLocaleLowerCase();
  let best: StarterKind = "form";
  let bestScore = 0;
  for (const kind of STARTER_KINDS) {
    let score = 0;
    for (const word of KEYWORDS[kind]) {
      if (text.includes(word)) score += PRIMARY[kind].includes(word) ? 2 : 1;
    }
    if (score > bestScore) {
      best = kind;
      bestScore = score;
    }
  }
  return { kind: best, matched: bestScore > 0 };
}

/** How people start a description ("I would like a ...") rather than naming the app. */
const INTENT = [
  /^(?:ich|wir)\s+(?:möchten?|moechten?|will|wollen|brauchen?|hätten?\s+gerne?|haetten?\s+gerne?|suchen?)\s+(?:gerne?\s+)?/iu,
  /^(?:eine?|einen|der|die|das)\s+(?:app|anwendung)\s+(?:für|fuer|zum|zur|um|die|mit)\s+/iu,
  /^(?:app|anwendung)\s+(?:für|fuer|zum|zur|um)\s+/iu,
  /^(?:i|we)\s+(?:would\s+like|want|need|am\s+looking\s+for)\s+(?:to\s+(?:have|build|create)\s+)?/iu,
  /^(?:an?\s+)?app\s+(?:to|for|that)\s+/iu,
  /^(?:please\s+)?(?:create|build|make)\s+/iu,
  /^(?:bitte\s+)?(?:erstelle|baue|mache)\s+/iu,
];
const ARTICLE = /^(?:eine?|einen|einem|ein|der|die|das|a|an|the)\s+/iu;
/** Words that only say what kind of app it is; a name needs what it is about. */
const GENERIC = new Set(["app", "anwendung", "liste", "tabelle", "formular", "übersicht", "uebersicht", "checkliste", "erfassung", "list", "table", "form", "overview", "checklist", "tool"]);
/** Words that join the generic part with what it is about ("a list where we ..."). */
const JOINER = /^(?:wo|wobei|worin|in\s+der|in\s+die|in\s+dem|mit\s+der|mit\s+dem|für|fuer|um|damit|die|der|das|where|which|that|for|to|of|with)\s+(?:(?:wir|man|ich|sie|we|i|you|people)\s+)?/iu;

function capitalised(text: string): string {
  return text === "" ? "" : text.charAt(0).toLocaleUpperCase() + text.slice(1);
}

/**
 * A short app name from the description: without "I would like ..." and
 * articles, the first clause, at most six words, first letter upper case. A
 * first clause that only names the kind ("a list, where we record tool
 * loans") takes what follows instead ("Record tool loans"). Empty when the
 * description is empty. The start page shows the name to edit.
 */
export function nameFrom(description: string): string {
  let text = description.trim();
  for (const pattern of INTENT) text = text.replace(pattern, "");
  text = text.replace(ARTICLE, "");
  const clauses = text.split(/[.,;:!?\n(]/u).map((c) => c.trim()).filter((c) => c !== "");
  let clause = clauses[0] ?? "";
  if (GENERIC.has(clause.toLocaleLowerCase()) && clauses[1] !== undefined) {
    clause = clauses[1].replace(JOINER, "").trim() || clause;
  }
  const words = clause.split(/\s+/u).filter((w) => w !== "");
  return capitalised(words.slice(0, 6).join(" ").slice(0, 80).trim());
}

/** Column types read from the words of a field name (German and English stems); then the words of the number formats count. */
const TYPE_WORDS: readonly (readonly [ColumnType, RegExp])[] = [
  ["date", /(datum|date|\bam$|\btag\b|termin|frist|deadline|\bon$|\bday\b|seit|bis\b|until|since)/iu],
  ["photo", /(foto|bild|photo|picture|image)/iu],
  ["decimal", /(betrag|preis|kosten|summe|wert|euro|€|amount|price|cost|total|value)/iu],
  ["integer", /(anzahl|menge|stück|stueck|count|quantity|number of|qty)/iu],
  ["boolean", /(erledigt|ja\/nein|ja oder nein|done|yes\/no|ok\?)/iu],
  ["longtext", /(notiz|bemerkung|beschreibung|kommentar|hinweis|note|remark|description|comment)/iu],
];

/** "Gerät, Ausgeliehen von, Rückgabe am" -> fields with types guessed from their words. */
export function fieldsFrom(text: string): NeutralField[] {
  const seen = new Set<string>();
  const fields: NeutralField[] = [];
  for (const part of text.split(/[,;\n]/u)) {
    const label = part.trim().replace(/\s+/gu, " ").slice(0, 120);
    if (label === "" || seen.has(label.toLocaleLowerCase())) continue;
    seen.add(label.toLocaleLowerCase());
    const type = TYPE_WORDS.find(([, pattern]) => pattern.test(label))?.[0] ?? numberTypeOf(label) ?? "text";
    fields.push({ label, type });
    if (fields.length >= 30) break;
  }
  return fields;
}

/** `slugFrom(name)`, made unique against `taken` with `-2`, `-3`, ... */
export function uniqueSlug(name: string, taken: Iterable<string>): string {
  const used = new Set(taken);
  const base = slugFrom(name);
  if (!used.has(base)) return base;
  for (let i = 2; ; i += 1) {
    const suffix = `-${String(i)}`;
    const candidate = `${base.slice(0, 40 - suffix.length).replace(/-+$/u, "")}${suffix}`;
    if (!used.has(candidate)) return candidate;
  }
}
