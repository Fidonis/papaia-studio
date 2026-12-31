/**
 * What the start page infers from a description, so that nobody has to fill
 * in a form before building: the kind of starter, the app's name and a free
 * slug. Used directly when no assistant is available (keyword match, said so
 * honestly in the workspace) and for name and slug always.
 */
import type { NeutralField } from "@papaia-studio/blocks";

import { slugFrom } from "../../myapps/NewAppPage";
import { numberTypeOf } from "./formats";
import type { ColumnType, Table } from "./model";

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

/*
 * Field types and personal data read from the words of a field name (German
 * and English). Words are matched as whole words or as the end of a German
 * compound ("Rechnungsdatum", "Kostenstelle"), never as any part of a word:
 * "Kostenstelle" holds "kosten" but names a cost centre, not an amount (CT-1).
 * The order matters; the first rule that matches decides.
 */

/** A word on its own: no letter before or after it. */
const whole = (words: string): RegExp => new RegExp(`(?<!\\p{L})(?:${words})(?!\\p{L})`, "iu");
/** A word on its own or the end of a compound ("Geburtsdatum"). */
const ending = (words: string): RegExp => new RegExp(`(?:${words})(?!\\p{L})`, "iu");

/**
 * "Ausgeliehen von", "Genehmigt von": a participle before "von"/"by" names a
 * person, not the start of a period. Such a field is text and personal.
 */
const BY_PERSON = /(?:^|\s)(?:ge\p{L}+|\p{L}*(?:iert|ellt|liehen|eitet|ldet|ndet))\s+von$|\b(?:\p{L}+ed)\s+by$/iu;

/** Numbers that name something (a cost centre, a postcode, an account): text, so nobody sums them or writes 4.712 (CT-1). */
const CODE = ending("nummer|nr\\.?|konto|plz|postleitzahl|kennung|kennzeichen|stelle|kostenart|telefon|telefonnummer|handy|mobil|fax|iban|bic|e-mail|email|mail|code|sku|ean");
const CODE_EN = whole("id|no\\.?|number|zip|postcode|account|phone|cost cent(?:er|re)|cost type");

/** Column types by word; numbers then follow the words of the number formats (`numberTypeOf`). */
const TYPE_WORDS: readonly (readonly [ColumnType, RegExp])[] = [
  // A point in time: "Uhrzeit", "Ankunft", "Abfahrt" (there is no time-only column, SK-10).
  ["datetime", ending("uhrzeit|zeitpunkt|ankunft|ankunftszeit|abfahrt|abfahrtszeit|startzeit|endzeit|beginnzeit")],
  ["datetime", whole("time|arrival|departure")],
  ["datetime", /(?<!\p{L})um$/iu],
  ["date", ending("datum|termin|frist|stichtag|monat|geburtstag")],
  ["date", whole("date|tag|day|deadline|seit|since|month|due")],
  // "Urlaub von", "Urlaub bis", "gültig ab", "Rückgabe am": the last word opens or closes a period.
  ["date", /(?<!\p{L})(?:am|von|bis|ab|on|from|until)$/iu],
  ["boolean", whole("erledigt|genehmigt|abgegeben|vorhanden|bezahlt|erhalten|geprüft|geprueft|bestätigt|bestaetigt|anwesend|zugestimmt|ja/nein|ja oder nein|done|approved|paid|present|confirmed|returned|yes/no|ok\\?")],
  ["photo", /(foto|bild|photo|picture|image)/iu],
  ["file", /(datei|anhang|attachment|(?<!\p{L})file(?!\p{L}))/iu],
  ["longtext", /(notiz|bemerkung|beschreibung|kommentar|hinweis|note|remark|description|comment)/iu],
  // Planned and actual figures of controlling (CT-1).
  // "Plan", "Ist" and "Soll" are also ordinary words ("Was ist passiert"): only a label of two words at most.
  ["decimal", /^\s*(?:\p{L}+[\s/-]+(?:plan|ist|soll)|(?:plan|ist|soll)(?:[\s/-]+\p{L}+)?)\s*$/iu],
  ["decimal", whole("budget|ergebnis|umsatz|marge|wert|forecast|actual|target|result|margin|value")],
];

/** Words that say a field holds data about a person (SK-4); the table then counts as personal. */
const PERSONAL_WORDS: readonly RegExp[] = [
  whole("name|vorname|nachname|familienname|geburtsname|first name|last name|full name|surname"),
  ending("besucher|besucherin|mitarbeiter|mitarbeiterin|mitarbeitende|beschäftigte|kollege|kollegin|person|ansprechpartner|ansprechpartnerin|kontaktperson|vertretung|fahrer|fahrerin|antragsteller|antragstellerin"),
  ending("mitarbeitername|besuchername|personalnummer|telefon|telefonnummer|handy|mobilnummer|e-mail|email|geburtsdatum|geburtstag|adresse|anschrift|wohnort|straße|strasse|unterschrift"),
  whole("visitor|employee|colleague|driver|applicant|phone|address|birthday|date of birth|signature"),
];

/** The type of a field named `label`, and whether it holds personal data. */
export function fieldOf(label: string): NeutralField {
  const byPerson = BY_PERSON.test(label);
  const type: ColumnType = byPerson
    ? "text"
    : (TYPE_WORDS.find(([, pattern]) => pattern.test(label))?.[0] ?? (CODE.test(label) || CODE_EN.test(label) ? "text" : (numberTypeOf(label) ?? "text")));
  // "Anzahl Besucher" counts people but names nobody.
  const personal = byPerson || (type !== "integer" && type !== "decimal" && PERSONAL_WORDS.some((pattern) => pattern.test(label)));
  return personal ? { label, type, personal: true } : { label, type };
}

/**
 * Words that say a column holds data about the organisation's own staff
 * (usability review, ADR-0120): attendance, leave, sickness, working time,
 * staff numbers. Such a table belongs in the class "employee", which brings
 * the works council in where the organisation has one.
 */
const EMPLOYEE_WORDS: readonly RegExp[] = [
  ending("mitarbeiter|mitarbeiterin|mitarbeitende|beschäftigte|beschaeftigte|personalnummer|mitarbeitername|vertretung|urlaub|urlaubstage|resturlaub|krankmeldung|krankheitstage|arbeitszeit|arbeitsstunden|überstunden|ueberstunden|schicht|dienstplan|anwesenheit|abwesenheit|zeiterfassung|stempelzeit|leistungsbeurteilung"),
  whole("employee|staff|staff number|personnel number|leave|sick leave|sickness|absence|attendance|working time|working hours|overtime|shift|timesheet|clock-in|clock-out"),
];

/** Whether the columns of `table` name the organisation's own staff, so that the class "employee" fits. */
export function namesEmployees(table: Table): boolean {
  return table.columns.some((c) => c.type !== "integer" && c.type !== "decimal" && EMPLOYEE_WORDS.some((pattern) => pattern.test(c.label ?? c.name)));
}

/**
 * Columns whose name names people but that are neither marked personal nor
 * declared not personal (N1): the author decides each one before submitting.
 * Number columns ("Anzahl Besucher") count people and name nobody.
 */
export function undeclaredPersonal(tables: readonly Table[]): { readonly table: string; readonly column: string; readonly label: string }[] {
  return tables.flatMap((table) =>
    table.columns
      .filter((c) => c.personal !== true && c.notPersonal === undefined && c.type !== "integer" && c.type !== "decimal" && fieldOf(c.label ?? c.name).personal === true)
      .map((c) => ({ table: table.name, column: c.name, label: c.label ?? c.name })),
  );
}

/** "Gerät, Ausgeliehen von, Rückgabe am" -> fields with types (and personal data) guessed from their words. */
export function fieldsFrom(text: string): NeutralField[] {
  const seen = new Set<string>();
  const fields: NeutralField[] = [];
  for (const part of text.split(/[,;\n]/u)) {
    const label = part.trim().replace(/\s+/gu, " ").slice(0, 120);
    if (label === "" || seen.has(label.toLocaleLowerCase())) continue;
    seen.add(label.toLocaleLowerCase());
    fields.push(fieldOf(label));
    if (fields.length >= 30) break;
  }
  return fields;
}

/** `slugFrom(name)`, made unique against `taken` with `-2`, `-3`, ... */
/**
 * A slug nobody in the tenant is likely to hold: the name and a short random
 * suffix. Used once a slug turned out taken by an app the person cannot see.
 */
export function randomSlug(name: string, random: () => number = Math.random): string {
  const suffix = `-${Array.from({ length: 5 }, () => "abcdefghijkmnpqrstuvwxyz23456789"[Math.floor(random() * 32)]).join("")}`;
  return `${slugFrom(name).slice(0, 40 - suffix.length).replace(/-+$/u, "")}${suffix}`;
}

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
