/**
 * Starter apps for the builder's empty state and the `block-app` template.
 * Every starter is valid (`validateScreens`), uses only synthetic content and
 * exists in German and English.
 */
import type { ExportFile, ScreensV1 } from "./types.js";

/**
 * `display` is a show-only app for a screen on the wall (ADR-0089), `voice` an
 * app for the shop floor that takes spoken or typed commands (ADR-0090),
 * `document` reads a delivery note and looks for dangerous goods (ADR-0103);
 * `orders` is one for people on the road, whose entries go on to a process of
 * papaia Flow (ADR-0104).
 */
export type StarterKind = "dashboard" | "form" | "checklist" | "list" | "display" | "voice" | "document" | "orders";

/**
 * Ready-made apps: every kind has one, `lab` reads laboratory reports against
 * the author's own limits (ADR-0103), `notes` files dictated notes to a
 * customer and a site picked from a list (ADR-0114), `acceptance` checks the
 * acceptance routes of mineral waste with example limits (ADR-0112) and `help`
 * answers questions at a terminal or on the phone from the wiki and keeps the
 * ones it cannot answer (ADR-0115).
 */
export type TemplateKind = StarterKind | "lab" | "notes" | "acceptance" | "help";

export const STARTER_KINDS: readonly StarterKind[] = ["dashboard", "form", "checklist", "list", "display", "voice", "document", "orders"];
export const TEMPLATE_KINDS: readonly TemplateKind[] = [...STARTER_KINDS, "lab", "notes", "acceptance", "help"];

export interface StarterOptions {
  /** Title of the first screen. */
  title?: string;
  /** Alias of a model that reads images, for `document`, `lab` and `acceptance`; default `default`. */
  model?: string;
  /** For `document`: also check for hazardous waste. */
  waste?: boolean;
  /** For `document`: hand every checked delivery note over to a papaia Flow process (ADR-0104). */
  handOver?: boolean;
  /** For `document`: a booking proposal of the checked notes as an import file for another system (ADR-0114). */
  booking?: boolean;
  /** Language of the texts; default German. */
  locale?: "de" | "en";
  /** For `help`: the function of a connector that answers a question from the wiki; default `wiki/answer_question`. */
  knowledge?: { readonly connector: string; readonly tool: string };
}

type Texts = Readonly<Record<string, string>>;

const TEXT: Readonly<Record<"de" | "en", Texts>> = {
  de: {
    "dashboard.title": "Auftragsübersicht",
    "dashboard.table": "Aufträge",
    "dashboard.intro": "Kennzahlen und Verlauf Ihrer Aufträge. Der Filter gilt für alle Zahlen und Diagramme auf dieser Seite.",
    "dashboard.count": "Aufträge",
    "dashboard.sum": "Auftragswert gesamt",
    "dashboard.avg": "Durchschnittlicher Auftragswert",
    "dashboard.max": "Größter Auftrag",
    "dashboard.by_region": "Auftragswert nach Region",
    "dashboard.by_status": "Aufträge nach Status",
    "dashboard.list": "Alle Aufträge",
    "dashboard.trend": "Auftragswert je Monat",
    "dashboard.states": "Neueste Aufträge",
    "dashboard.open": "Noch nicht begonnen",
    "dashboard.progress": "Wird bearbeitet",
    "dashboard.done": "Abgeschlossen",
    "col.customer": "Kunde",
    "col.region": "Region",
    "col.amount": "Auftragswert (EUR)",
    "col.status": "Status",
    "col.ordered_on": "Bestellt am",
    "region.n": "Nord",
    "region.s": "Süd",
    "region.e": "Ost",
    "region.w": "West",
    "status.open": "Offen",
    "status.progress": "In Arbeit",
    "status.done": "Erledigt",
    "form.title": "Mängelmeldung",
    "form.table": "Meldungen",
    "form.intro": "Melden Sie Mängel und Schäden direkt hier. Beschreiben Sie Maschinen und Orte, nicht Personen.",
    "form.form": "Neue Meldung",
    "form.list": "Letzte Meldungen",
    "form.submit": "Meldung absenden",
    "form.success": "Danke! Ihre Meldung ist eingegangen.",
    "col.subject": "Betreff",
    "col.area": "Bereich",
    "col.priority": "Dringlichkeit",
    "col.description": "Beschreibung",
    "col.noticed_on": "Festgestellt am",
    "col.photo": "Foto",
    "help.subject": "Zum Beispiel: Tür zu Halle 2 schließt nicht",
    "area.1": "Halle 1",
    "area.2": "Halle 2",
    "area.store": "Lager",
    "area.office": "Büro",
    "prio.low": "Niedrig",
    "prio.mid": "Mittel",
    "prio.high": "Hoch",
    "check.title": "Schichtcheckliste",
    "check.table": "Schichtprüfungen",
    "check.intro": "Haken Sie jeden Punkt ab, sobald er erledigt ist. Zu Beginn jeder Schicht startet die Liste neu.",
    "check.list": "Prüfpunkte dieser Schicht",
    "check.1": "Not-Aus an allen Maschinen geprüft",
    "check.2": "Schutzeinrichtungen vollständig und intakt",
    "check.3": "Arbeitsplatz aufgeräumt und Wege frei",
    "check.4": "Material für die nächste Schicht bereitgestellt",
    "check.5": "Störungen im Schichtbuch eingetragen",
    "col.item": "Prüfpunkt",
    "col.done": "Erledigt",
    "col.period": "Schicht",
    "col.note": "Notiz",
    "list.title": "Inventar",
    "list.table": "Inventar",
    "list.new": "Neuer Eintrag",
    "list.intro": "Suchen, sortieren und bearbeiten Sie den Bestand direkt in der Tabelle.",
    "list.form": "Gegenstand erfassen",
    "list.success": "Der Gegenstand wurde in die Liste aufgenommen.",
    "col.name": "Gegenstand",
    "col.location": "Standort",
    "col.quantity": "Anzahl",
    "col.checked_on": "Zuletzt geprüft",
    "col.remark": "Bemerkung",
    "loc.store": "Lager",
    "loc.workshop": "Werkstatt",
    "loc.office": "Büro",
    "loc.vehicle": "Fahrzeug",
    "display.title": "Versand im Überblick",
    "display.lists": "Stand der Lieferungen",
    "display.table": "Lieferungen",
    "display.count": "Lieferungen",
    "display.pallets": "Paletten",
    "display.avg": "Paletten je Lieferung",
    "display.by_week": "Paletten je Woche",
    "display.by_gate": "Paletten nach Tor",
    "display.by_state": "Lieferungen nach Stand",
    "display.states": "Neueste Lieferungen",
    "col.gate": "Tor",
    "col.pallets": "Paletten",
    "col.state": "Stand",
    "col.ships_on": "Versand am",
    "gate.1": "Tor 1",
    "gate.2": "Tor 2",
    "gate.3": "Tor 3",
    "state.ready": "Bereit",
    "state.loading": "Wird verladen",
    "state.late": "Verspätet",
    "tone.ready": "Kann abgeholt werden",
    "tone.loading": "Verladung läuft",
    "tone.late": "Bitte nachfragen",
    "voice.title": "Maschinenrundgang",
    "voice.table": "Rundgänge",
    "voice.entry": "Neuer Eintrag",
    "voice.intro": "Bedienen Sie diese App mit Sprache oder tippen Sie die Befehle. „Hilfe“ zeigt, was möglich ist. Zum Beispiel: „Maschine Presse“ oder „nur Störungen“.",
    "voice.entry_intro": "Sagen Sie zum Beispiel „Eintrag für Presse“ oder „Bemerkung Kühlwasser nachgefüllt“. Gespeichert wird erst, wenn Sie auf „Eintrag speichern“ tippen.",
    "voice.count": "Einträge",
    "voice.states": "Letzter Stand",
    "voice.list": "Alle Einträge",
    "voice.submit": "Eintrag speichern",
    "voice.success": "Der Eintrag ist gespeichert.",
    "col.machine": "Maschine",
    "col.condition": "Zustand",
    "machine.1": "Presse",
    "machine.2": "Fräse",
    "machine.3": "Säge",
    "machine.4": "Verpackung",
    "condition.ok": "In Ordnung",
    "condition.watch": "Beobachten",
    "condition.fault": "Störung",
    "tone.ok": "Läuft",
    "tone.watch": "Im Auge behalten",
    "tone.fault": "Bitte beheben",
    "orders.title": "Aufträge für Fahrer",
    "orders.table": "Aufträge",
    "orders.count": "Aufträge",
    "orders.pallets": "Paletten",
    "orders.list": "Erfasste Aufträge",
    "orders.new": "Neuer Auftrag",
    "orders.mine": "Meine Aufträge heute",
    "orders.assign": "Aufträge zuweisen",
    "orders.accepted": "Angenommen",
    "orders.done": "Erledigt",
    "col.accepted_at": "Angenommen am",
    "col.done_at": "Erledigt am",
    "col.done_photo": "Foto der Lieferung",
    "orders.intro": "Erfassen Sie den Auftrag direkt vor Ort. Nach dem Speichern geht er zur Freigabe weiter. Ohne Verbindung bleibt er auf dem Gerät und wird später gesendet.",
    "orders.submit": "Auftrag speichern und übergeben",
    "col.pickup": "Abholung",
    "col.delivery": "Lieferung",
    "col.due_on": "Termin",
    "col.goods": "Ware",
    "col.dangerous": "Gefahrgut dabei?",
    "help.customer": "Name der Firma, keine Namen von Personen",
    "help.pickup": "Ort und Tor, zum Beispiel: Lager Nord, Tor 3",
    "help.dangerous": "Im Zweifel „Ja“ wählen und in der Disposition nachfragen.",
    "answer.yes": "Ja",
    "answer.no": "Nein",
    "say.entry.1": "Eintrag anlegen",
    "say.entry.2": "etwas eintragen",
    "say.back.1": "zurück zur Übersicht",
    "say.back.2": "zeige den Rundgang",
    "say.machine.1": "Maschine",
    "say.machine.2": "zeige Maschine",
    "say.faults.1": "nur Störungen",
    "say.faults.2": "was ist kaputt",
    "say.all.1": "alles anzeigen",
    "say.all.2": "alle Maschinen",
    "say.reload.1": "neu laden",
    "say.count.1": "wie viele Einträge",
    "say.states.1": "Stand vorlesen",
    "say.states.2": "wie ist der Stand",
    "say.fill_machine.1": "Eintrag für",
    "say.fill_condition.1": "Zustand",
    "say.remark.1": "Bemerkung",
    "say.remark.2": "notiere",
    "document.title": "Lieferschein prüfen",
    "document.table": "Geprüfte Lieferscheine",
    "document.articles": "Gefahrgut-Artikel",
    "document.articles_page": "Artikelliste",
    "document.intro": "Fotografieren Sie einen Lieferschein oder wählen Sie ein PDF. Vergleichen Sie die Werte mit dem Dokument und speichern Sie erst dann. Ob es sich um Gefahrgut handelt, entscheidet eine dafür ausgebildete Person.",
    "document.articles_intro": "Tragen Sie Artikel ein, die bei Ihnen Gefahrgut sind, mit ihrer UN-Nummer. Steht ein solcher Artikel auf einem Lieferschein, weist die App darauf hin.",
    "document.list_page": "Geprüfte Lieferscheine",
    "document.add_article": "Artikel eintragen",
    "document.article_saved": "Der Artikel steht in der Liste.",
    "document.saved": "Der geprüfte Lieferschein ist gespeichert.",
    "document.states": "Letzte Prüfungen",
    "document.handed_over": "Lieferscheine mit Stand der Freigabe",
    "col.page_n": "Seite {n}",
    "col.note_no": "Lieferschein-Nr.",
    "col.supplier": "Lieferant",
    "col.delivered_on": "Lieferdatum",
    "col.weight": "Gesamtgewicht (kg)",
    "col.dg_result": "Gefahrgut-Prüfung",
    "col.dg_signs": "Hinweise",
    "col.full_text": "Volltext des Lieferscheins",
    "col.page": "Bild der ersten Seite",
    "col.article": "Artikel-Nr.",
    "col.article_name": "Bezeichnung",
    "col.un_number": "UN-Nummer",
    "hint.note_no": "Steht meist oben, zum Beispiel LS-20417",
    "hint.goods": "Die Bezeichnungen der gelieferten Artikel",
    "dg.found": "Hinweise gefunden",
    "dg.possible": "Möglich",
    "dg.none": "Keine Hinweise gefunden",
    "dg.unreadable": "Nicht lesbar",
    "col.waste_result": "Prüfung auf gefährlichen Abfall",
    "col.waste_signs": "Hinweise auf Abfall",
    "notes.title": "Vermerke per Sprache",
    "notes.table": "Vermerke",
    "notes.intro": "Sagen oder schreiben Sie den Vermerk, zum Beispiel: „Kunde Musterbau, Baustelle Lindenweg, Auftrag 4711: Gerüst bleibt bis Freitag.“ Kunde und Baustelle wählen Sie aus den Vorschlägen; was in keiner Liste steht, bleibt sichtbar ohne Zuordnung.",
    "notes.saved": "Der Vermerk ist gespeichert.",
    "notes.list": "Vermerke nach Kunde und Baustelle",
    "notes.lists_page": "Kunden und Baustellen",
    "notes.lists_intro": "Diese Listen sind der Vorrat für die Vorschläge. Ist ein Warenwirtschaftssystem angebunden, liest die App die Kunden und Baustellen besser von dort.",
    "notes.customers": "Kunden",
    "notes.sites": "Baustellen",
    "notes.add_customer": "Kunden eintragen",
    "notes.add_site": "Baustelle eintragen",
    "notes.customer_saved": "Der Kunde steht in der Liste.",
    "notes.site_saved": "Die Baustelle steht in der Liste.",
    "col.customer_no": "Kunden-Nr.",
    "col.site": "Baustelle",
    "col.site_no": "Baustellen-Nr.",
    "col.process_no": "Vorgang oder Auftrag",
    "col.category": "Art",
    "col.note_text": "Vermerk",
    "col.customer_name": "Name",
    "col.site_name": "Bezeichnung",
    "category.defect": "Mangel",
    "category.agreement": "Absprache",
    "category.material": "Material",
    "category.other": "Sonstiges",
    "hint.customer": "Name oder Nummer des Kunden, wie gesagt",
    "hint.site": "Bezeichnung oder Ort der Baustelle, wie gesagt",
    "hint.process_no": "Nur wenn eine Nummer genannt wird",
    "hint.note_text": "Der eigentliche Vermerk, ohne Kunde und Baustelle",
    "document.booking": "Buchungsvorschlag",
    "document.orders": "Bestellungen",
    "document.orders_page": "Bestellungen",
    "document.orders_intro": "Bestellungen, die im Buchungsvorschlag über die Bestell-Nr. nachgeschlagen werden. Ist ein Warenwirtschaftssystem angebunden, liest die App sie besser von dort.",
    "document.add_order": "Bestellung eintragen",
    "document.order_saved": "Die Bestellung steht in der Liste.",
    "col.order_no": "Bestell-Nr.",
    "col.supplier_no": "Lieferanten-Nr.",
    "col.cost_center": "Kostenstelle",
    "hint.order_no": "Bestell- oder Auftragsnummer, wenn sie auf dem Lieferschein steht",
    "file.note_no": "Belegnummer",
    "file.delivered_on": "Belegdatum",
    "file.order_no": "Bestellnummer",
    "file.supplier_no": "Lieferant",
    "file.cost_center": "Kostenstelle",
    "file.weight": "Menge",
    "file.dangerous": "Gefahrgut",
    "file.kind": "Buchungsart",
    "file.kind_value": "WE",
    "file.yes": "ja",
    "file.check": "prüfen",
    "file.no": "nein",
    "file.filename": "buchungsvorschlag",
    "help.title": "Hilfe am Terminal",
    "help.ask": "Frage stellen",
    "help.intro": "Fragen Sie in eigenen Worten, zum Beispiel: „Wie buche ich eine Wägung?“ Die Antwort kommt aus dem Wiki, mit den Seiten, auf denen sie steht. Hilft sie nicht, geben Sie die Frage weiter: Jemand schreibt die Antwort ins Wiki.",
    "help.table": "Weitergegebene Fragen",
    "help.mine": "Fragen an mich",
    "help.mine_intro": "Diese Fragen hat das Wiki nicht beantwortet. Schreiben Sie die Antwort ins Wiki und bestätigen Sie es hier.",
    "help.assign": "Fragen zuweisen",
    "help.answered": "Antwort steht im Wiki",
    "col.question": "Frage",
    "col.answered_at": "Antwort im Wiki seit",
    "lab.title": "Laborwerte prüfen",
    "lab.table": "Geprüfte Laborberichte",
    "lab.intro": "Fotografieren Sie einen Laborbericht oder wählen Sie ein PDF, und vergleichen Sie jeden Wert und jede Einheit mit dem Bericht. Diese Vorlage enthält keine Grenzwerte: Bis Sie im Baukasten eigene eintragen, ist jedes Ergebnis „nicht entscheidbar“.",
    "lab.limits": "Bewertung nach Ihren Grenzwerten",
    "lab.saved": "Der geprüfte Laborbericht ist gespeichert.",
    "lab.states": "Letzte Ergebnisse",
    "col.report_no": "Bericht-Nr.",
    "col.sample": "Probe",
    "col.laboratory": "Labor",
    "col.sampled_on": "Probenahme am",
    "col.lead": "Blei",
    "col.lead_unit": "Einheit Blei",
    "col.pah": "PAK",
    "col.pah_unit": "Einheit PAK",
    "col.hydrocarbons": "Kohlenwasserstoffe",
    "col.hydrocarbons_unit": "Einheit Kohlenwasserstoffe",
    "col.ph": "pH-Wert",
    "col.light": "Ergebnis",
    "col.reasons": "Gründe",
    "col.report_text": "Volltext des Berichts",
    "hint.lab_value": "Die Zahl aus der Spalte Ergebnis. Steht dort „<“ oder „n. n.“, bleibt das Feld leer.",
    "hint.lab_unit": "Genau wie gedruckt, zum Beispiel mg/kg",
    "light.good": "Eingehalten",
    "light.warn": "Achtung",
    "light.bad": "Nicht eingehalten",
    "light.undecided": "Nicht entscheidbar",
    "acc.title": "Annahme mineralischer Abfälle prüfen",
    "acc.table": "Geprüfte Annahmen",
    "acc.intro": "Fotografieren Sie den Laborbericht oder wählen Sie ein PDF, und vergleichen Sie jeden Wert und jede Einheit mit dem Bericht. Die App nennt den ersten passenden Annahmeweg. Über die Annahme entscheidet eine fachkundige Person.",
    "acc.example": "Achtung: Alle Grenzwerte und der Preis dieser Vorlage sind erfundene Beispiele, keine gesetzlichen Werte. Ersetzen Sie sie im Baukasten durch Ihre eigenen, bevor sich jemand darauf verlässt.",
    "acc.routes": "Annahmeweg (Beispielwerte)",
    "acc.saved": "Die Prüfung ist gespeichert. Die Entscheidung über die Annahme bleibt bei Ihnen.",
    "acc.submit": "Prüfung speichern",
    "acc.states": "Letzte Prüfungen",
    "acc.route.recycling": "Verwertung im eigenen Werk",
    "acc.route.backfill": "Verfüllung der eigenen Grube",
    "acc.route.own_landfill": "Eigene Deponie",
    "acc.route.other_landfill": "Fremde Deponie",
    "acc.price": "Beispiel: 48 EUR/t",
    "col.material": "Material",
    "col.arsenic": "Arsen",
    "col.arsenic_unit": "Einheit Arsen",
    "col.cadmium": "Cadmium",
    "col.cadmium_unit": "Einheit Cadmium",
    "col.chromium": "Chrom gesamt",
    "col.chromium_unit": "Einheit Chrom",
    "col.copper": "Kupfer",
    "col.copper_unit": "Einheit Kupfer",
    "col.nickel": "Nickel",
    "col.nickel_unit": "Einheit Nickel",
    "col.mercury": "Quecksilber",
    "col.mercury_unit": "Einheit Quecksilber",
    "col.zinc": "Zink",
    "col.zinc_unit": "Einheit Zink",
    "col.eox": "EOX",
    "col.eox_unit": "Einheit EOX",
    "col.hydrocarbons_c10": "Kohlenwasserstoffe C10–C40",
    "col.conductivity": "Elektrische Leitfähigkeit",
    "col.conductivity_unit": "Einheit Leitfähigkeit",
    "col.route_result": "Ergebnis",
    "col.route": "Annahmeweg",
    "hint.acc_value": "Die Zahl aus der Spalte Ergebnis. Steht dort „< 0,1“, tragen Sie 0,1 ein und bestätigen den Wert. Steht dort „n. n.“ ohne Zahl, bleibt das Feld leer.",
    "light.route_good": "Eigener Weg",
    "light.route_warn": "Fremder Weg",
    "light.route_bad": "Kein Weg passt",
  },
  en: {
    "dashboard.title": "Order overview",
    "dashboard.table": "Orders",
    "dashboard.intro": "Key figures and trends of your orders. The filter applies to all figures and charts on this page.",
    "dashboard.count": "Orders",
    "dashboard.sum": "Total order value",
    "dashboard.avg": "Average order value",
    "dashboard.max": "Largest order",
    "dashboard.by_region": "Order value by region",
    "dashboard.by_status": "Orders by status",
    "dashboard.list": "All orders",
    "dashboard.trend": "Order value by month",
    "dashboard.states": "Latest orders",
    "dashboard.open": "Not started yet",
    "dashboard.progress": "Being worked on",
    "dashboard.done": "Completed",
    "col.customer": "Customer",
    "col.region": "Region",
    "col.amount": "Order value (EUR)",
    "col.status": "Status",
    "col.ordered_on": "Ordered on",
    "region.n": "North",
    "region.s": "South",
    "region.e": "East",
    "region.w": "West",
    "status.open": "Open",
    "status.progress": "In progress",
    "status.done": "Done",
    "form.title": "Defect report",
    "form.table": "Reports",
    "form.intro": "Report defects and damage right here. Describe machines and places, not people.",
    "form.form": "New report",
    "form.list": "Latest reports",
    "form.submit": "Send report",
    "form.success": "Thank you! Your report has been received.",
    "col.subject": "Subject",
    "col.area": "Area",
    "col.priority": "Urgency",
    "col.description": "Description",
    "col.noticed_on": "Noticed on",
    "col.photo": "Photo",
    "help.subject": "For example: the door to hall 2 does not close",
    "area.1": "Hall 1",
    "area.2": "Hall 2",
    "area.store": "Warehouse",
    "area.office": "Office",
    "prio.low": "Low",
    "prio.mid": "Medium",
    "prio.high": "High",
    "check.title": "Shift checklist",
    "check.table": "Shift checks",
    "check.intro": "Tick each point as soon as it is done. The list starts again at the beginning of every shift.",
    "check.list": "Checks of this shift",
    "check.1": "Emergency stop tested on every machine",
    "check.2": "Safety guards complete and intact",
    "check.3": "Workplace tidy and walkways clear",
    "check.4": "Material ready for the next shift",
    "check.5": "Faults entered in the shift log",
    "col.item": "Check",
    "col.done": "Done",
    "col.period": "Shift",
    "col.note": "Note",
    "list.title": "Inventory",
    "list.table": "Inventory",
    "list.new": "New entry",
    "list.intro": "Search, sort and edit the stock right in the table.",
    "list.form": "Add an item",
    "list.success": "The item has been added to the list.",
    "col.name": "Item",
    "col.location": "Location",
    "col.quantity": "Quantity",
    "col.checked_on": "Last checked",
    "col.remark": "Remark",
    "loc.store": "Warehouse",
    "loc.workshop": "Workshop",
    "loc.office": "Office",
    "loc.vehicle": "Vehicle",
    "display.title": "Shipping at a glance",
    "display.lists": "State of the deliveries",
    "display.table": "Deliveries",
    "display.count": "Deliveries",
    "display.pallets": "Pallets",
    "display.avg": "Pallets per delivery",
    "display.by_week": "Pallets by week",
    "display.by_gate": "Pallets by gate",
    "display.by_state": "Deliveries by state",
    "display.states": "Latest deliveries",
    "col.gate": "Gate",
    "col.pallets": "Pallets",
    "col.state": "State",
    "col.ships_on": "Ships on",
    "gate.1": "Gate 1",
    "gate.2": "Gate 2",
    "gate.3": "Gate 3",
    "state.ready": "Ready",
    "state.loading": "Loading",
    "state.late": "Late",
    "tone.ready": "Can be collected",
    "tone.loading": "Being loaded",
    "tone.late": "Please follow up",
    "voice.title": "Machine round",
    "voice.table": "Rounds",
    "voice.entry": "New entry",
    "voice.intro": "Use this app by voice or type the commands. \"Help\" shows what is possible. For example: \"machine press\" or \"only faults\".",
    "voice.entry_intro": "Say for example \"entry for press\" or \"remark cooling water topped up\". Nothing is saved until you tap \"Save entry\".",
    "voice.count": "Entries",
    "voice.states": "Latest state",
    "voice.list": "All entries",
    "voice.submit": "Save entry",
    "voice.success": "The entry has been saved.",
    "col.machine": "Machine",
    "col.condition": "Condition",
    "machine.1": "Press",
    "machine.2": "Milling machine",
    "machine.3": "Saw",
    "machine.4": "Packaging",
    "condition.ok": "All right",
    "condition.watch": "Watch",
    "condition.fault": "Fault",
    "tone.ok": "Running",
    "tone.watch": "Keep an eye on it",
    "tone.fault": "Please repair",
    "orders.title": "Driver orders",
    "orders.table": "Orders",
    "orders.count": "Orders",
    "orders.pallets": "Pallets",
    "orders.list": "Recorded orders",
    "orders.new": "New order",
    "orders.mine": "My orders today",
    "orders.assign": "Assign orders",
    "orders.accepted": "Accepted",
    "orders.done": "Done",
    "col.accepted_at": "Accepted on",
    "col.done_at": "Done on",
    "col.done_photo": "Photo of the delivery",
    "orders.intro": "Record the order right on site. Once saved, it goes on for approval. Without a connection it stays on the device and is sent later.",
    "orders.submit": "Save and hand over",
    "col.pickup": "Pick-up",
    "col.delivery": "Delivery",
    "col.due_on": "Date",
    "col.goods": "Goods",
    "col.dangerous": "Any dangerous goods?",
    "help.customer": "Name of the company, no names of people",
    "help.pickup": "Place and gate, for example: warehouse north, gate 3",
    "help.dangerous": "When in doubt, choose \"Yes\" and ask the dispatcher.",
    "answer.yes": "Yes",
    "answer.no": "No",
    "say.entry.1": "add an entry",
    "say.entry.2": "record something",
    "say.back.1": "back to the overview",
    "say.back.2": "show the round",
    "say.machine.1": "machine",
    "say.machine.2": "show machine",
    "say.faults.1": "only faults",
    "say.faults.2": "what is broken",
    "say.all.1": "show everything",
    "say.all.2": "all machines",
    "say.reload.1": "load again",
    "say.count.1": "how many entries",
    "say.states.1": "read the state",
    "say.states.2": "what is the state",
    "say.fill_machine.1": "entry for",
    "say.fill_condition.1": "condition",
    "say.remark.1": "remark",
    "say.remark.2": "write down",
    "document.title": "Check a delivery note",
    "document.table": "Checked delivery notes",
    "document.articles": "Dangerous goods articles",
    "document.articles_page": "Article list",
    "document.intro": "Photograph a delivery note or choose a PDF. Compare the values with the document and only then save. A qualified person decides whether these are dangerous goods.",
    "document.articles_intro": "Enter articles that are dangerous goods in your company, with their UN number. When such an article is on a delivery note, the app points it out.",
    "document.list_page": "Checked delivery notes",
    "document.add_article": "Add an article",
    "document.article_saved": "The article is on the list.",
    "document.saved": "The checked delivery note is saved.",
    "document.states": "Latest checks",
    "document.handed_over": "Delivery notes and their approval",
    "col.page_n": "Page {n}",
    "col.note_no": "Delivery note no.",
    "col.supplier": "Supplier",
    "col.delivered_on": "Delivery date",
    "col.weight": "Total weight (kg)",
    "col.dg_result": "Dangerous goods check",
    "col.dg_signs": "Signs",
    "col.full_text": "Full text of the note",
    "col.page": "Picture of the first page",
    "col.article": "Article no.",
    "col.article_name": "Description",
    "col.un_number": "UN number",
    "hint.note_no": "Usually at the top, for example LS-20417",
    "hint.goods": "The descriptions of the delivered articles",
    "dg.found": "Signs found",
    "dg.possible": "Possible",
    "dg.none": "No indication found",
    "dg.unreadable": "Not readable",
    "col.waste_result": "Hazardous waste check",
    "col.waste_signs": "Signs of hazardous waste",
    "notes.title": "Voice notes",
    "notes.table": "Notes",
    "notes.intro": "Say or write the note, for example: “Customer Musterbau, site Lindenweg, order 4711: the scaffold stays until Friday.” Choose customer and site from the suggestions; what is on no list stays visibly without a match.",
    "notes.saved": "The note is saved.",
    "notes.list": "Notes by customer and site",
    "notes.lists_page": "Customers and sites",
    "notes.lists_intro": "These lists feed the suggestions. When a business system is connected, the app should read customers and sites from there instead.",
    "notes.customers": "Customers",
    "notes.sites": "Sites",
    "notes.add_customer": "Add a customer",
    "notes.add_site": "Add a site",
    "notes.customer_saved": "The customer is on the list.",
    "notes.site_saved": "The site is on the list.",
    "col.customer_no": "Customer no.",
    "col.site": "Site",
    "col.site_no": "Site no.",
    "col.process_no": "Process or order",
    "col.category": "Kind",
    "col.note_text": "Note",
    "col.customer_name": "Name",
    "col.site_name": "Description",
    "category.defect": "Defect",
    "category.agreement": "Agreement",
    "category.material": "Material",
    "category.other": "Other",
    "hint.customer": "Name or number of the customer, as said",
    "hint.site": "Description or place of the site, as said",
    "hint.process_no": "Only when a number is said",
    "hint.note_text": "The note itself, without customer and site",
    "document.booking": "Booking proposal",
    "document.orders": "Orders",
    "document.orders_page": "Orders",
    "document.orders_intro": "Orders that the booking proposal looks up by their order number. When a business system is connected, the app should read them from there instead.",
    "document.add_order": "Add an order",
    "document.order_saved": "The order is on the list.",
    "col.order_no": "Order no.",
    "col.supplier_no": "Supplier no.",
    "col.cost_center": "Cost centre",
    "hint.order_no": "Order number, when it stands on the delivery note",
    "file.note_no": "Document number",
    "file.delivered_on": "Document date",
    "file.order_no": "Order number",
    "file.supplier_no": "Supplier",
    "file.cost_center": "Cost centre",
    "file.weight": "Quantity",
    "file.dangerous": "Dangerous goods",
    "file.kind": "Booking kind",
    "file.kind_value": "GR",
    "file.yes": "yes",
    "file.check": "check",
    "file.no": "no",
    "file.filename": "booking-proposal",
    "help.title": "Help at the terminal",
    "help.ask": "Ask a question",
    "help.intro": "Ask in your own words, for example: “How do I book a weighing?” The answer comes from the wiki, with the pages it is taken from. If it does not help, pass the question on: somebody writes the answer into the wiki.",
    "help.table": "Questions passed on",
    "help.mine": "Questions for me",
    "help.mine_intro": "The wiki did not answer these questions. Write the answer into the wiki and confirm it here.",
    "help.assign": "Assign questions",
    "help.answered": "Answer is in the wiki",
    "col.question": "Question",
    "col.answered_at": "Answer in the wiki since",
    "lab.title": "Check laboratory values",
    "lab.table": "Checked laboratory reports",
    "lab.intro": "Photograph a laboratory report or choose a PDF, and compare every value and every unit with the report. This template holds no limits: until you enter your own in the builder, every result is \"not decidable\".",
    "lab.limits": "Assessment by your limits",
    "lab.saved": "The checked laboratory report is saved.",
    "lab.states": "Latest results",
    "col.report_no": "Report no.",
    "col.sample": "Sample",
    "col.laboratory": "Laboratory",
    "col.sampled_on": "Sampled on",
    "col.lead": "Lead",
    "col.lead_unit": "Unit of lead",
    "col.pah": "PAH",
    "col.pah_unit": "Unit of PAH",
    "col.hydrocarbons": "Hydrocarbons",
    "col.hydrocarbons_unit": "Unit of hydrocarbons",
    "col.ph": "pH value",
    "col.light": "Result",
    "col.reasons": "Reasons",
    "col.report_text": "Full text of the report",
    "hint.lab_value": "The number in the result column. If it says \"<\" or \"n.d.\", the field stays empty.",
    "hint.lab_unit": "Exactly as printed, for example mg/kg",
    "light.good": "Within the limits",
    "light.warn": "Attention",
    "light.bad": "Not within the limits",
    "light.undecided": "Not decidable",
    "acc.title": "Check acceptance of mineral waste",
    "acc.table": "Checked acceptances",
    "acc.intro": "Photograph the laboratory report or choose a PDF, and compare every value and every unit with the report. The app names the first acceptance route that fits. A qualified person decides on acceptance.",
    "acc.example": "Note: every limit and the price in this template are made-up examples, not legal values. Replace them with your own in the builder before anybody relies on them.",
    "acc.routes": "Acceptance route (example values)",
    "acc.saved": "The check is saved. The decision on acceptance stays with you.",
    "acc.submit": "Save check",
    "acc.states": "Latest checks",
    "acc.route.recycling": "Recycling in the own plant",
    "acc.route.backfill": "Backfilling of the own pit",
    "acc.route.own_landfill": "Own landfill",
    "acc.route.other_landfill": "External landfill",
    "acc.price": "Example: 48 EUR/t",
    "col.material": "Material",
    "col.arsenic": "Arsenic",
    "col.arsenic_unit": "Unit of arsenic",
    "col.cadmium": "Cadmium",
    "col.cadmium_unit": "Unit of cadmium",
    "col.chromium": "Chromium, total",
    "col.chromium_unit": "Unit of chromium",
    "col.copper": "Copper",
    "col.copper_unit": "Unit of copper",
    "col.nickel": "Nickel",
    "col.nickel_unit": "Unit of nickel",
    "col.mercury": "Mercury",
    "col.mercury_unit": "Unit of mercury",
    "col.zinc": "Zinc",
    "col.zinc_unit": "Unit of zinc",
    "col.eox": "EOX",
    "col.eox_unit": "Unit of EOX",
    "col.hydrocarbons_c10": "Hydrocarbons C10–C40",
    "col.conductivity": "Electrical conductivity",
    "col.conductivity_unit": "Unit of conductivity",
    "col.route_result": "Result",
    "col.route": "Acceptance route",
    "hint.acc_value": "The number in the result column. If it says \"< 0.1\", enter 0.1 and confirm the value. If it says \"n.d.\" without a number, the field stays empty.",
    "light.route_good": "Own route",
    "light.route_warn": "External route",
    "light.route_bad": "No route fits",
  },
};

function dashboard(x: (key: string) => string, title: string): ScreensV1 {
  return {
    version: 1,
    sources: { orders: { kind: "table", table: "orders" } },
    tables: [
      {
        name: "orders",
        label: x("dashboard.table"),
        class: "internal",
        columns: [
          { name: "customer", label: x("col.customer"), type: "text", required: true },
          { name: "region", label: x("col.region"), type: "choice", options: [x("region.n"), x("region.s"), x("region.e"), x("region.w")], required: true },
          { name: "amount", label: x("col.amount"), type: "decimal", required: true },
          { name: "status", label: x("col.status"), type: "choice", options: [x("status.open"), x("status.progress"), x("status.done")] },
          { name: "ordered_on", label: x("col.ordered_on"), type: "date" },
        ],
      },
    ],
    screens: [
      {
        id: "overview",
        title,
        blocks: [
          { id: "intro", type: "text", text: x("dashboard.intro") },
          {
            id: "filter",
            type: "filter",
            width: "full",
            fields: [
              { field: "ordered_on", control: "daterange" },
              { field: "region", control: "multi" },
              { field: "status", control: "select" },
            ],
          },
          { id: "kpi-count", type: "kpi", width: "quarter", source: "orders", label: x("dashboard.count"), aggregate: "count", compare: { field: "ordered_on", period: "month" }, spark: { field: "ordered_on", period: "week" } },
          { id: "kpi-sum", type: "kpi", width: "quarter", source: "orders", label: x("dashboard.sum"), aggregate: "sum", field: "amount", format: "currency", unit: "EUR", compare: { field: "ordered_on", period: "month" }, spark: { field: "ordered_on", period: "week" } },
          { id: "kpi-avg", type: "kpi", width: "quarter", source: "orders", label: x("dashboard.avg"), aggregate: "avg", field: "amount", format: "currency", unit: "EUR", target: 2500 },
          { id: "kpi-max", type: "kpi", width: "quarter", source: "orders", label: x("dashboard.max"), aggregate: "max", field: "amount", format: "currency", unit: "EUR" },
          { id: "chart-trend", type: "chart", width: "half", source: "orders", title: x("dashboard.trend"), chart: "stacked_bar", x: "ordered_on", y: "amount", aggregate: "sum", dateGroup: "month", series: "region" },
          { id: "chart-region", type: "chart", width: "half", source: "orders", title: x("dashboard.by_region"), chart: "horizontal_bar", x: "region", y: "amount", aggregate: "sum", drill: true },
          { id: "chart-status", type: "chart", width: "half", source: "orders", title: x("dashboard.by_status"), chart: "donut", x: "status", aggregate: "count", drill: true },
          {
            id: "order-states",
            type: "status",
            width: "half",
            source: "orders",
            title: x("dashboard.states"),
            labelField: "customer",
            valueField: "status",
            rules: [
              { op: "eq", value: x("status.open"), tone: "warn", text: x("dashboard.open") },
              { op: "eq", value: x("status.progress"), tone: "neutral", text: x("dashboard.progress") },
              { op: "eq", value: x("status.done"), tone: "good", text: x("dashboard.done") },
            ],
            limit: 6,
          },
          { id: "orders-table", type: "table", source: "orders", title: x("dashboard.list"), search: true, export: true, pageSize: 10 },
        ],
      },
    ],
  };
}

function form(x: (key: string) => string, title: string): ScreensV1 {
  return {
    version: 1,
    sources: { reports: { kind: "table", table: "reports" } },
    tables: [
      {
        name: "reports",
        label: x("form.table"),
        class: "internal",
        columns: [
          { name: "subject", label: x("col.subject"), type: "text", required: true },
          { name: "area", label: x("col.area"), type: "choice", options: [x("area.1"), x("area.2"), x("area.store"), x("area.office")], required: true },
          { name: "priority", label: x("col.priority"), type: "choice", options: [x("prio.low"), x("prio.mid"), x("prio.high")] },
          { name: "description", label: x("col.description"), type: "longtext" },
          { name: "noticed_on", label: x("col.noticed_on"), type: "date" },
          { name: "photo", label: x("col.photo"), type: "photo" },
        ],
      },
    ],
    screens: [
      {
        id: "report",
        title,
        blocks: [
          { id: "intro", type: "text", text: x("form.intro") },
          {
            id: "report-form",
            type: "form",
            width: "half",
            table: "reports",
            title: x("form.form"),
            fields: [
              { column: "subject", help: x("help.subject") },
              { column: "area" },
              { column: "priority", default: x("prio.mid") },
              { column: "description" },
              { column: "noticed_on" },
              { column: "photo" },
            ],
            submitLabel: x("form.submit"),
            successMessage: x("form.success"),
            clearAfterSubmit: true,
          },
          {
            id: "report-list",
            type: "table",
            width: "half",
            source: "reports",
            title: x("form.list"),
            columns: [{ field: "subject" }, { field: "area" }, { field: "priority" }, { field: "noticed_on" }],
            search: true,
            // A typo can be corrected and a wrong entry removed; who may do it follows the table's rights (SK-5).
            editable: true,
            pageSize: 10,
          },
        ],
      },
    ],
  };
}

function checklist(x: (key: string) => string, title: string): ScreensV1 {
  return {
    version: 1,
    tables: [
      {
        name: "shift_checks",
        label: x("check.table"),
        class: "internal",
        columns: [
          { name: "item", label: x("col.item"), type: "text", required: true },
          { name: "done", label: x("col.done"), type: "boolean" },
          { name: "period", label: x("col.period"), type: "text" },
          { name: "note", label: x("col.note"), type: "longtext" },
        ],
      },
    ],
    screens: [
      {
        id: "shift",
        title,
        mode: "floor",
        blocks: [
          { id: "intro", type: "text", text: x("check.intro") },
          {
            id: "shift-checklist",
            type: "checklist",
            table: "shift_checks",
            title: x("check.list"),
            items: [x("check.1"), x("check.2"), x("check.3"), x("check.4"), x("check.5")],
            period: "shift",
            notes: true,
          },
        ],
      },
    ],
  };
}

function list(x: (key: string) => string, title: string): ScreensV1 {
  return {
    version: 1,
    sources: { inventory: { kind: "table", table: "inventory" } },
    tables: [
      {
        name: "inventory",
        label: x("list.table"),
        class: "internal",
        columns: [
          { name: "name", label: x("col.name"), type: "text", required: true },
          { name: "location", label: x("col.location"), type: "choice", options: [x("loc.store"), x("loc.workshop"), x("loc.office"), x("loc.vehicle")] },
          { name: "quantity", label: x("col.quantity"), type: "integer" },
          { name: "checked_on", label: x("col.checked_on"), type: "date" },
          { name: "remark", label: x("col.remark"), type: "longtext" },
        ],
      },
    ],
    screens: [
      {
        id: "list",
        title,
        blocks: [
          { id: "intro", type: "text", text: x("list.intro") },
          { id: "inventory-table", type: "table", source: "inventory", title: x("list.table"), search: true, editable: true, export: true, pageSize: 25 },
        ],
      },
      {
        id: "new",
        title: x("list.new"),
        blocks: [
          {
            id: "inventory-form",
            type: "form",
            width: "half",
            table: "inventory",
            title: x("list.form"),
            fields: [{ column: "name" }, { column: "location" }, { column: "quantity", default: 1 }, { column: "checked_on" }, { column: "remark" }],
            successMessage: x("list.success"),
          },
        ],
      },
    ],
  };
}

/**
 * Shows only: nothing can fill the table (`unfilledTables`), so an author has to
 * connect the blocks to company data. The preview shows sample rows, and the
 * builder says that a source is missing.
 */
function display(x: (key: string) => string, title: string): ScreensV1 {
  return {
    version: 1,
    sources: { deliveries: { kind: "table", table: "deliveries" } },
    tables: [
      {
        name: "deliveries",
        label: x("display.table"),
        class: "internal",
        columns: [
          { name: "customer", label: x("col.customer"), type: "text", required: true },
          { name: "gate", label: x("col.gate"), type: "choice", options: [x("gate.1"), x("gate.2"), x("gate.3")] },
          { name: "pallets", label: x("col.pallets"), type: "integer" },
          { name: "state", label: x("col.state"), type: "choice", options: [x("state.ready"), x("state.loading"), x("state.late")] },
          { name: "ships_on", label: x("col.ships_on"), type: "date" },
        ],
      },
    ],
    screens: [
      {
        id: "overview",
        title,
        blocks: [
          { id: "kpi-count", type: "kpi", width: "third", source: "deliveries", label: x("display.count"), aggregate: "count", compare: { field: "ships_on", period: "week" }, spark: { field: "ships_on", period: "week" } },
          { id: "kpi-pallets", type: "kpi", width: "third", source: "deliveries", label: x("display.pallets"), aggregate: "sum", field: "pallets", compare: { field: "ships_on", period: "week" }, spark: { field: "ships_on", period: "week" } },
          { id: "kpi-average", type: "kpi", width: "third", source: "deliveries", label: x("display.avg"), aggregate: "avg", field: "pallets", target: 20 },
          { id: "chart-week", type: "chart", width: "half", source: "deliveries", title: x("display.by_week"), chart: "area", x: "ships_on", y: "pallets", aggregate: "sum", dateGroup: "week", limit: 20 },
          { id: "chart-gate", type: "chart", width: "half", source: "deliveries", title: x("display.by_gate"), chart: "horizontal_bar", x: "gate", y: "pallets", aggregate: "sum" },
        ],
      },
      {
        id: "states",
        title: x("display.lists"),
        blocks: [
          {
            id: "delivery-states",
            type: "status",
            width: "half",
            source: "deliveries",
            title: x("display.states"),
            labelField: "customer",
            valueField: "state",
            rules: [
              { op: "eq", value: x("state.late"), tone: "bad", text: x("tone.late") },
              { op: "eq", value: x("state.loading"), tone: "neutral", text: x("tone.loading") },
              { op: "eq", value: x("state.ready"), tone: "good", text: x("tone.ready") },
            ],
            limit: 8,
          },
          { id: "chart-state", type: "chart", width: "half", source: "deliveries", title: x("display.by_state"), chart: "donut", x: "state", aggregate: "count" },
        ],
      },
    ],
    display: { refreshSeconds: 300, rotateSeconds: 30, clock: true, theme: "auto" },
  };
}

function voice(x: (key: string) => string, title: string, language: "de" | "en"): ScreensV1 {
  return {
    version: 1,
    sources: { rounds: { kind: "table", table: "rounds" } },
    tables: [
      {
        name: "rounds",
        label: x("voice.table"),
        class: "internal",
        columns: [
          { name: "machine", label: x("col.machine"), type: "choice", options: [x("machine.1"), x("machine.2"), x("machine.3"), x("machine.4")], required: true },
          { name: "condition", label: x("col.condition"), type: "choice", options: [x("condition.ok"), x("condition.watch"), x("condition.fault")], required: true },
          { name: "remark", label: x("col.remark"), type: "longtext" },
          { name: "checked_on", label: x("col.checked_on"), type: "date" },
        ],
      },
    ],
    screens: [
      {
        id: "overview",
        title,
        mode: "floor",
        blocks: [
          { id: "intro", type: "text", text: x("voice.intro") },
          {
            id: "filter",
            type: "filter",
            width: "full",
            fields: [
              { field: "machine", control: "select" },
              { field: "condition", control: "select" },
            ],
          },
          { id: "kpi-count", type: "kpi", width: "half", source: "rounds", label: x("voice.count"), aggregate: "count" },
          {
            id: "machine-states",
            type: "status",
            width: "half",
            source: "rounds",
            title: x("voice.states"),
            labelField: "machine",
            valueField: "condition",
            rules: [
              { op: "eq", value: x("condition.fault"), tone: "bad", text: x("tone.fault") },
              { op: "eq", value: x("condition.watch"), tone: "warn", text: x("tone.watch") },
              { op: "eq", value: x("condition.ok"), tone: "good", text: x("tone.ok") },
            ],
            limit: 5,
          },
          { id: "rounds-table", type: "table", source: "rounds", title: x("voice.list"), columns: [{ field: "machine" }, { field: "condition" }, { field: "remark" }, { field: "checked_on" }], pageSize: 10 },
        ],
      },
      {
        id: "entry",
        title: x("voice.entry"),
        mode: "floor",
        blocks: [
          { id: "entry-intro", type: "text", text: x("voice.entry_intro") },
          {
            id: "round-form",
            type: "form",
            table: "rounds",
            fields: [{ column: "machine" }, { column: "condition", default: x("condition.ok") }, { column: "remark" }, { column: "checked_on" }],
            submitLabel: x("voice.submit"),
            successMessage: x("voice.success"),
            clearAfterSubmit: true,
          },
        ],
      },
    ],
    voice: {
      class: "internal",
      language,
      dictation: true,
      commands: [
        { id: "entry", phrases: [x("say.entry.1"), x("say.entry.2")], action: { kind: "screen", screen: "entry" } },
        { id: "back", phrases: [x("say.back.1"), x("say.back.2")], action: { kind: "screen", screen: "overview" } },
        { id: "machine", phrases: [x("say.machine.1"), x("say.machine.2")], action: { kind: "filter", filter: "filter", field: "machine" } },
        { id: "faults", phrases: [x("say.faults.1"), x("say.faults.2")], action: { kind: "filter", filter: "filter", field: "condition", value: x("condition.fault") } },
        { id: "all", phrases: [x("say.all.1"), x("say.all.2")], action: { kind: "reset" } },
        { id: "reload", phrases: [x("say.reload.1")], action: { kind: "refresh" } },
        { id: "count", phrases: [x("say.count.1")], action: { kind: "read", block: "kpi-count" } },
        { id: "states", phrases: [x("say.states.1"), x("say.states.2")], action: { kind: "read", block: "machine-states" } },
        { id: "fill-machine", phrases: [x("say.fill_machine.1")], action: { kind: "fill", block: "round-form", column: "machine" } },
        { id: "fill-condition", phrases: [x("say.fill_condition.1")], action: { kind: "fill", block: "round-form", column: "condition" } },
        { id: "fill-remark", phrases: [x("say.remark.1"), x("say.remark.2")], action: { kind: "fill", block: "round-form", column: "remark" } },
      ],
    },
  };
}

/** Columns for the pages after the first one; the template reads up to four. */
const MORE_PAGES = ["page_2", "page_3", "page_4"] as const;

/** Reads delivery notes, checks them for signs of dangerous goods and keeps what a person confirmed (ADR-0103). */
function document(x: (key: string) => string, title: string, _locale: "de" | "en", model: string, waste: boolean, handOver: boolean, booking = false): ScreensV1 {
  const states = { found: x("dg.found"), possible: x("dg.possible"), none: x("dg.none"), unreadable: x("dg.unreadable") };
  return {
    version: 1,
    sources: { notes: { kind: "table", table: "delivery_notes" }, articles: { kind: "table", table: "dg_articles" }, ...(booking ? { orders: { kind: "table" as const, table: "orders" } } : {}) },
    tables: [
      {
        name: "delivery_notes",
        label: x("document.table"),
        class: "internal",
        columns: [
          { name: "note_no", label: x("col.note_no"), type: "text", required: true },
          { name: "supplier", label: x("col.supplier"), type: "text" },
          ...(booking ? [{ name: "order_no", label: x("col.order_no"), type: "text" as const }] : []),
          { name: "delivered_on", label: x("col.delivered_on"), type: "date" },
          { name: "goods", label: x("col.goods"), type: "longtext" },
          { name: "weight", label: x("col.weight"), type: "decimal" },
          { name: "dg_result", label: x("col.dg_result"), type: "choice", options: ["found", "possible", "none", "unreadable"] },
          { name: "dg_signs", label: x("col.dg_signs"), type: "longtext" },
          ...(waste
            ? [
                { name: "waste_result", label: x("col.waste_result"), type: "choice" as const, options: ["found", "possible", "none", "unreadable"] },
                { name: "waste_signs", label: x("col.waste_signs"), type: "longtext" as const },
              ]
            : []),
          { name: "full_text", label: x("col.full_text"), type: "longtext" },
          { name: "page", label: x("col.page"), type: "photo" },
          ...MORE_PAGES.map((name, n) => ({ name, label: x("col.page_n").replace("{n}", String(n + 2)), type: "photo" as const })),
        ],
      },
      {
        name: "dg_articles",
        label: x("document.articles"),
        class: "internal",
        columns: [
          { name: "article", label: x("col.article"), type: "text", required: true },
          { name: "name", label: x("col.article_name"), type: "text" },
          { name: "un_number", label: x("col.un_number"), type: "text", required: true },
        ],
      },
      ...(booking
        ? [
            {
              name: "orders",
              label: x("document.orders"),
              class: "internal" as const,
              columns: [
                { name: "order_no", label: x("col.order_no"), type: "text" as const, required: true },
                { name: "supplier_no", label: x("col.supplier_no"), type: "text" as const },
                { name: "cost_center", label: x("col.cost_center"), type: "text" as const },
              ],
            },
          ]
        : []),
    ],
    screens: [
      {
        id: "check",
        title,
        blocks: [
          { id: "intro", type: "text", text: x("document.intro") },
          {
            id: "read-note",
            type: "document",
            title,
            model,
            table: "delivery_notes",
            fields: [{ column: "note_no", hint: x("hint.note_no") }, { column: "supplier" }, ...(booking ? [{ column: "order_no", hint: x("hint.order_no") }] : []), { column: "delivered_on" }, { column: "goods", hint: x("hint.goods") }, { column: "weight" }],
            maxPages: 4,
            pageColumn: "page",
            morePageColumns: [...MORE_PAGES],
            textColumn: "full_text",
            checks: [{ kind: "dangerous_goods", resultColumn: "dg_result", signsColumn: "dg_signs", articles: { table: "dg_articles", articleColumn: "article", unColumn: "un_number" } }, ...(waste ? [{ kind: "hazardous_waste" as const, resultColumn: "waste_result", signsColumn: "waste_signs" }] : [])],
            ...(handOver
              ? {
                  process: {
                    target: "delivery-note",
                    fields: [
                      { name: "note_no", column: "note_no" },
                      { name: "supplier", column: "supplier" },
                      { name: "delivered_on", column: "delivered_on" },
                      { name: "goods", column: "goods" },
                      { name: "dangerous_goods", column: "dg_result" },
                      { name: "signs", column: "dg_signs" },
                    ],
                    link: "note_link",
                  },
                }
              : { successMessage: x("document.saved") }),
          },
        ],
      },
      {
        id: "notes",
        title: x("document.list_page"),
        blocks: [
          ...(handOver
            ? [{ id: "note-list", type: "requests" as const, target: "delivery-note", title: x("document.handed_over"), table: "delivery_notes", labelColumn: "note_no", columns: ["supplier", "delivered_on", "goods", "dg_result", "dg_signs", "page", ...MORE_PAGES] }]
            : []),
          {
            id: "note-states",
            type: "status",
            source: "notes",
            title: x("document.states"),
            labelField: "note_no",
            valueField: "dg_result",
            rules: [
              { op: "eq", value: "found", tone: "bad", text: x("dg.found") },
              { op: "eq", value: "possible", tone: "warn", text: x("dg.possible") },
              { op: "eq", value: "unreadable", tone: "warn", text: x("dg.unreadable") },
              { op: "eq", value: "none", tone: "neutral", text: x("dg.none") },
            ],
            limit: 10,
          },
          {
            id: "notes-table",
            type: "table",
            source: "notes",
            title: x("document.table"),
            columns: [{ field: "note_no" }, { field: "supplier" }, { field: "delivered_on" }, { field: "weight" }, { field: "dg_result" }, { field: "dg_signs" }, ...(waste ? [{ field: "waste_result" }, { field: "waste_signs" }] : [])],
            search: true,
            pageSize: 25,
            ...(booking ? { export: true, file: bookingFile(x) } : {}),
          },
        ],
      },
      ...(booking
        ? [
            {
              id: "orders",
              title: x("document.orders_page"),
              blocks: [
                { id: "orders-intro", type: "text" as const, text: x("document.orders_intro") },
                { id: "orders-form", type: "form" as const, width: "half" as const, table: "orders", title: x("document.add_order"), fields: [{ column: "order_no" }, { column: "supplier_no" }, { column: "cost_center" }], successMessage: x("document.order_saved") },
                { id: "orders-table", type: "table" as const, width: "half" as const, source: "orders", title: x("document.orders"), search: true, pageSize: 25 },
              ],
            },
          ]
        : []),
      {
        id: "articles",
        title: x("document.articles_page"),
        blocks: [
          { id: "articles-intro", type: "text", text: x("document.articles_intro") },
          { id: "articles-form", type: "form", width: "half", table: "dg_articles", title: x("document.add_article"), fields: [{ column: "article" }, { column: "name" }, { column: "un_number" }], successMessage: x("document.article_saved") },
          { id: "articles-table", type: "table", width: "half", source: "articles", title: x("document.articles"), search: true, pageSize: 25 },
        ],
      },
    ],
    labels: { dg_result: states, ...(waste ? { waste_result: states } : {}) },
  };
}

/**
 * A booking proposal for the business system (ADR-0114): every saved note was
 * compared and confirmed by a person; the file flags dangerous goods and takes
 * supplier and cost centre from the order with the same number.
 */
function bookingFile(x: (key: string) => string): ExportFile {
  return {
    label: x("document.booking"),
    filename: x("file.filename"),
    columns: [
      { header: x("file.note_no"), field: "note_no" },
      { header: x("file.delivered_on"), field: "delivered_on" },
      { header: x("file.order_no"), field: "order_no" },
      { header: x("file.supplier_no"), lookup: "supplier_no" },
      { header: x("file.cost_center"), lookup: "cost_center" },
      { header: x("file.weight"), field: "weight" },
      { header: x("file.dangerous"), field: "dg_result", map: { found: x("file.yes"), possible: x("file.check"), unreadable: x("file.check"), none: x("file.no") } },
      { header: x("file.kind"), value: x("file.kind_value") },
    ],
    delimiter: ";",
    decimal: ",",
    dateFormat: "dd.mm.yyyy",
    encoding: "cp1252",
    lookup: { source: "orders", field: "order_no", column: "order_no" },
  };
}

/**
 * Notes dictated on site and filed to a customer and a site (ADR-0114). Customer
 * and site are matched against lists; the person picks a suggestion, and what is
 * on no list stays visibly without a match. A note may name people: the table
 * and the spoken words are personal data.
 */
function notes(x: (key: string) => string, title: string, _locale: "de" | "en", model: string): ScreensV1 {
  const categories = [x("category.defect"), x("category.agreement"), x("category.material"), x("category.other")];
  return {
    version: 1,
    sources: { notes: { kind: "table", table: "site_notes" }, customers: { kind: "table", table: "customers" }, sites: { kind: "table", table: "sites" } },
    tables: [
      {
        name: "site_notes",
        label: x("notes.table"),
        class: "personal",
        columns: [
          { name: "customer", label: x("col.customer"), type: "text", required: true },
          { name: "customer_no", label: x("col.customer_no"), type: "text" },
          { name: "site", label: x("col.site"), type: "text" },
          { name: "site_no", label: x("col.site_no"), type: "text" },
          { name: "process_no", label: x("col.process_no"), type: "text" },
          { name: "category", label: x("col.category"), type: "choice", options: categories },
          { name: "note", label: x("col.note_text"), type: "longtext", required: true, personal: true },
        ],
      },
      {
        name: "customers",
        label: x("notes.customers"),
        class: "internal",
        columns: [
          { name: "customer_no", label: x("col.customer_no"), type: "text", required: true },
          { name: "name", label: x("col.customer_name"), type: "text", required: true },
        ],
      },
      {
        name: "sites",
        label: x("notes.sites"),
        class: "internal",
        columns: [
          { name: "site_no", label: x("col.site_no"), type: "text", required: true },
          { name: "customer_no", label: x("col.customer_no"), type: "text", required: true },
          { name: "name", label: x("col.site_name"), type: "text", required: true },
        ],
      },
    ],
    screens: [
      {
        id: "dictate",
        title,
        blocks: [
          { id: "intro", type: "text", text: x("notes.intro") },
          {
            id: "note",
            type: "document",
            title,
            model,
            table: "site_notes",
            input: "text",
            fields: [
              { column: "customer", hint: x("hint.customer"), lookup: { source: "customers", labelField: "name", keyField: "customer_no", keyColumn: "customer_no" } },
              { column: "site", hint: x("hint.site"), lookup: { source: "sites", labelField: "name", keyField: "site_no", keyColumn: "site_no", within: { field: "customer_no", column: "customer_no" } } },
              { column: "process_no", hint: x("hint.process_no") },
              { column: "category" },
              { column: "note", hint: x("hint.note_text") },
            ],
            successMessage: x("notes.saved"),
          },
        ],
      },
      {
        id: "notes",
        title: x("notes.list"),
        blocks: [
          {
            id: "filter",
            type: "filter",
            fields: [
              { field: "customer", control: "select" },
              { field: "site", control: "select" },
              { field: "category", control: "multi" },
            ],
          },
          { id: "notes-table", type: "table", source: "notes", title: x("notes.table"), columns: [{ field: "customer" }, { field: "site" }, { field: "process_no" }, { field: "category" }, { field: "note" }], search: true, pageSize: 25 },
        ],
      },
      {
        id: "lists",
        title: x("notes.lists_page"),
        blocks: [
          { id: "lists-intro", type: "text", text: x("notes.lists_intro") },
          { id: "customer-form", type: "form", width: "half", table: "customers", title: x("notes.add_customer"), fields: [{ column: "customer_no" }, { column: "name" }], successMessage: x("notes.customer_saved") },
          { id: "site-form", type: "form", width: "half", table: "sites", title: x("notes.add_site"), fields: [{ column: "site_no" }, { column: "customer_no" }, { column: "name" }], successMessage: x("notes.site_saved") },
          { id: "customers-table", type: "table", width: "half", source: "customers", title: x("notes.customers"), search: true, pageSize: 25 },
          { id: "sites-table", type: "table", width: "half", source: "sites", title: x("notes.sites"), search: true, pageSize: 25 },
        ],
      },
    ],
    voice: { class: "personal", dictation: true },
  };
}

/** Values of a laboratory report and the field each unit is read into. */
const MEASURED = ["lead", "pah", "hydrocarbons"] as const;

/**
 * Reads laboratory reports and shows a traffic light from the author's limits
 * (ADR-0103). It comes without any limit, so that nobody takes an example for a
 * real one: until the author enters some, every result is undecided.
 */
function lab(x: (key: string) => string, title: string, _locale: "de" | "en", model: string): ScreensV1 {
  const light = { good: x("light.good"), warn: x("light.warn"), bad: x("light.bad"), undecided: x("light.undecided") };
  return {
    version: 1,
    sources: { reports: { kind: "table", table: "lab_reports" } },
    tables: [
      {
        name: "lab_reports",
        label: x("lab.table"),
        class: "internal",
        columns: [
          { name: "report_no", label: x("col.report_no"), type: "text", required: true },
          { name: "sample", label: x("col.sample"), type: "text" },
          { name: "laboratory", label: x("col.laboratory"), type: "text" },
          { name: "sampled_on", label: x("col.sampled_on"), type: "date" },
          ...MEASURED.flatMap((name) => [
            { name, label: x(`col.${name}`), type: "decimal" as const },
            { name: `${name}_unit`, label: x(`col.${name}_unit`), type: "text" as const },
          ]),
          { name: "ph", label: x("col.ph"), type: "decimal" },
          { name: "light", label: x("col.light"), type: "choice", options: ["good", "warn", "bad", "undecided"] },
          { name: "reasons", label: x("col.reasons"), type: "longtext" },
          { name: "full_text", label: x("col.report_text"), type: "longtext" },
          { name: "page", label: x("col.page"), type: "photo" },
        ],
      },
    ],
    screens: [
      {
        id: "check",
        title,
        blocks: [
          { id: "intro", type: "text", text: x("lab.intro") },
          {
            id: "read-report",
            type: "document",
            title,
            model,
            table: "lab_reports",
            fields: [
              { column: "report_no" },
              { column: "sample" },
              { column: "laboratory" },
              { column: "sampled_on" },
              ...MEASURED.flatMap((name) => [{ column: name, hint: x("hint.lab_value"), unitColumn: `${name}_unit` }, { column: `${name}_unit`, hint: x("hint.lab_unit") }]),
              { column: "ph" },
            ],
            maxPages: 4,
            pageColumn: "page",
            textColumn: "full_text",
            limits: { title: x("lab.limits"), rules: [], resultColumn: "light", reasonColumn: "reasons" },
            successMessage: x("lab.saved"),
          },
        ],
      },
      {
        id: "reports",
        title: x("lab.table"),
        blocks: [
          {
            id: "report-states",
            type: "status",
            source: "reports",
            title: x("lab.states"),
            labelField: "report_no",
            valueField: "light",
            rules: [
              { op: "eq", value: "bad", tone: "bad", text: light.bad },
              { op: "eq", value: "warn", tone: "warn", text: light.warn },
              { op: "eq", value: "undecided", tone: "neutral", text: light.undecided },
              { op: "eq", value: "good", tone: "good", text: light.good },
            ],
            limit: 10,
          },
          { id: "reports-table", type: "table", source: "reports", title: x("lab.table"), columns: [{ field: "report_no" }, { field: "sample" }, { field: "sampled_on" }, { field: "light" }, { field: "reasons" }], search: true, pageSize: 25 },
        ],
      },
    ],
    labels: { light },
  };
}

/** Parameters of the acceptance template, the unit of their example limits, and the limits of the four routes, best first. */
const ACCEPTANCE: readonly { readonly name: string; readonly label?: string; readonly unit?: string; readonly limits: readonly (readonly [number | undefined, number])[] }[] = [
  { name: "arsenic", unit: "mg/kg", limits: [[undefined, 20], [undefined, 45], [undefined, 120], [undefined, 450]] },
  { name: "lead", unit: "mg/kg", limits: [[undefined, 90], [undefined, 180], [undefined, 900], [undefined, 3500]] },
  { name: "cadmium", unit: "mg/kg", limits: [[undefined, 1.5], [undefined, 3], [undefined, 12], [undefined, 40]] },
  { name: "chromium", unit: "mg/kg", limits: [[undefined, 80], [undefined, 160], [undefined, 700], [undefined, 2500]] },
  { name: "copper", unit: "mg/kg", limits: [[undefined, 50], [undefined, 110], [undefined, 450], [undefined, 1800]] },
  { name: "nickel", unit: "mg/kg", limits: [[undefined, 60], [undefined, 130], [undefined, 550], [undefined, 1800]] },
  { name: "mercury", unit: "mg/kg", limits: [[undefined, 0.6], [undefined, 1.5], [undefined, 6], [undefined, 25]] },
  { name: "zinc", unit: "mg/kg", limits: [[undefined, 200], [undefined, 400], [undefined, 1800], [undefined, 7000]] },
  { name: "pah", unit: "mg/kg", limits: [[undefined, 4], [undefined, 12], [undefined, 35], [undefined, 150]] },
  { name: "eox", unit: "mg/kg", limits: [[undefined, 1.5], [undefined, 4], [undefined, 12], [undefined, 40]] },
  { name: "hydrocarbons", label: "col.hydrocarbons_c10", unit: "mg/kg", limits: [[undefined, 250], [undefined, 700], [undefined, 2500], [undefined, 9000]] },
  { name: "ph", limits: [[6.5, 11.5], [6.5, 11.5], [6, 12], [5.5, 12.5]] },
  { name: "conductivity", unit: "µS/cm", limits: [[undefined, 600], [undefined, 1200], [undefined, 2500], [undefined, 5000]] },
];
const ACCEPTANCE_ROUTES = [
  { key: "recycling", tone: "good" },
  { key: "backfill", tone: "good" },
  { key: "own_landfill", tone: "good" },
  { key: "other_landfill", tone: "warn" },
] as const;

/**
 * Checks the acceptance of mineral waste by routes in order (ADR-0112). Unlike
 * `lab` it comes with limits, because a list of routes without any says
 * nothing; every one of them is a made-up example, and the screen, the title
 * of the result and the price say so. Every parameter has a field of its own
 * for its unit, so that no value is compared in the unit of another one.
 */
function acceptance(x: (key: string) => string, title: string, _locale: "de" | "en", model: string): ScreensV1 {
  const light = { good: x("light.route_good"), warn: x("light.route_warn"), bad: x("light.route_bad"), undecided: x("light.undecided") };
  return {
    version: 1,
    sources: { checks: { kind: "table", table: "acceptance_checks" } },
    tables: [
      {
        name: "acceptance_checks",
        label: x("acc.table"),
        class: "internal",
        columns: [
          { name: "report_no", label: x("col.report_no"), type: "text", required: true },
          { name: "sample", label: x("col.sample"), type: "text" },
          { name: "material", label: x("col.material"), type: "text" },
          { name: "laboratory", label: x("col.laboratory"), type: "text" },
          { name: "sampled_on", label: x("col.sampled_on"), type: "date" },
          ...ACCEPTANCE.flatMap(({ name, label, unit }) => [
            { name, label: x(label ?? `col.${name}`), type: "decimal" as const },
            ...(unit === undefined ? [] : [{ name: `${name}_unit`, label: x(`col.${name}_unit`), type: "text" as const }]),
          ]),
          { name: "result", label: x("col.route_result"), type: "choice", options: ["good", "warn", "bad", "undecided"] },
          { name: "route", label: x("col.route"), type: "text" },
          { name: "reasons", label: x("col.reasons"), type: "longtext" },
          { name: "full_text", label: x("col.report_text"), type: "longtext" },
          { name: "page", label: x("col.page"), type: "photo" },
        ],
      },
    ],
    screens: [
      {
        id: "check",
        title,
        blocks: [
          { id: "intro", type: "text", text: x("acc.intro") },
          { id: "example", type: "text", text: x("acc.example") },
          {
            id: "read-report",
            type: "document",
            title,
            model,
            table: "acceptance_checks",
            fields: [
              { column: "report_no" },
              { column: "sample" },
              { column: "material" },
              { column: "laboratory" },
              { column: "sampled_on" },
              ...ACCEPTANCE.flatMap(({ name, unit }) =>
                unit === undefined ? [{ column: name }] : [{ column: name, hint: x("hint.acc_value"), unitColumn: `${name}_unit` }, { column: `${name}_unit`, hint: x("hint.lab_unit") }],
              ),
            ],
            maxPages: 4,
            pageColumn: "page",
            textColumn: "full_text",
            routes: {
              title: x("acc.routes"),
              routes: ACCEPTANCE_ROUTES.map(({ key, tone }, r) => ({
                name: x(`acc.route.${key}`),
                tone,
                ...(tone === "warn" ? { price: x("acc.price") } : {}),
                limits: ACCEPTANCE.flatMap(({ name, unit, limits }) => {
                  const bounds = limits[r];
                  if (bounds === undefined) return [];
                  const [min, max] = bounds;
                  return [{ field: name, ...(min === undefined ? {} : { min }), max, ...(unit === undefined ? {} : { unit }) }];
                }),
              })),
              resultColumn: "result",
              routeColumn: "route",
              reasonColumn: "reasons",
            },
            submitLabel: x("acc.submit"),
            successMessage: x("acc.saved"),
          },
        ],
      },
      {
        id: "checks",
        title: x("acc.table"),
        blocks: [
          {
            id: "check-states",
            type: "status",
            source: "checks",
            title: x("acc.states"),
            labelField: "report_no",
            valueField: "result",
            rules: [
              { op: "eq", value: "bad", tone: "bad", text: light.bad },
              { op: "eq", value: "warn", tone: "warn", text: light.warn },
              { op: "eq", value: "undecided", tone: "neutral", text: light.undecided },
              { op: "eq", value: "good", tone: "good", text: light.good },
            ],
            limit: 10,
          },
          { id: "checks-table", type: "table", source: "checks", title: x("acc.table"), columns: [{ field: "report_no" }, { field: "sample" }, { field: "material" }, { field: "sampled_on" }, { field: "result" }, { field: "route" }, { field: "reasons" }], search: true, pageSize: 25 },
        ],
      },
    ],
    labels: { result: light },
  };
}

/**
 * Usable at once: until the administration enables the process, an entry is
 * saved and waits in the list; from then on it can be handed over there.
 */
function orders(x: (key: string) => string, title: string): ScreensV1 {
  return {
    version: 1,
    sources: { orders: { kind: "table", table: "orders" } },
    tables: [
      {
        name: "orders",
        label: x("orders.table"),
        class: "internal",
        columns: [
          { name: "customer", label: x("col.customer"), type: "text", required: true },
          { name: "pickup", label: x("col.pickup"), type: "text", required: true },
          { name: "delivery", label: x("col.delivery"), type: "text", required: true },
          { name: "due_on", label: x("col.due_on"), type: "date", required: true },
          { name: "goods", label: x("col.goods"), type: "text", required: true },
          { name: "pallets", label: x("col.pallets"), type: "integer" },
          { name: "dangerous", label: x("col.dangerous"), type: "choice", options: [x("answer.yes"), x("answer.no")], required: true },
          { name: "photo", label: x("col.photo"), type: "photo" },
          { name: "accepted_at", label: x("col.accepted_at"), type: "datetime" },
          { name: "done_at", label: x("col.done_at"), type: "datetime" },
          { name: "done_photo", label: x("col.done_photo"), type: "photo" },
        ],
        assignment: {
          steps: [
            { label: x("orders.accepted"), column: "accepted_at" },
            {
              label: x("orders.done"),
              column: "done_at",
              photo: "done_photo",
              // The confirmation goes on to dispatch as the driver, once (ADR-0113).
              process: { target: "driver-order-done", fields: [{ name: "customer", column: "customer" }, { name: "delivery", column: "delivery" }, { name: "due_on", column: "due_on" }, { name: "done_at", column: "done_at" }], link: "order_link" },
            },
          ],
        },
      },
    ],
    screens: [
      {
        id: "orders",
        title,
        blocks: [
          { id: "kpi-count", type: "kpi", width: "half", source: "orders", label: x("orders.count"), aggregate: "count", compare: { field: "due_on", period: "week" } },
          { id: "kpi-pallets", type: "kpi", width: "half", source: "orders", label: x("orders.pallets"), aggregate: "sum", field: "pallets", compare: { field: "due_on", period: "week" } },
          { id: "order-list", type: "requests", target: "driver-orders", title: x("orders.list"), table: "orders", labelColumn: "customer" },
        ],
      },
      {
        id: "mine",
        title: x("orders.mine"),
        blocks: [{ id: "my-orders", type: "assignments", table: "orders", view: "mine", title: x("orders.mine"), labelColumn: "customer", columns: ["pickup", "delivery", "due_on", "goods", "pallets", "dangerous", "photo"], dateColumn: "due_on" }],
      },
      {
        id: "new",
        title: x("orders.new"),
        blocks: [
          { id: "intro", type: "text", text: x("orders.intro") },
          {
            id: "order-form",
            type: "form",
            table: "orders",
            title: x("orders.new"),
            fields: [
              { column: "customer", help: x("help.customer") },
              { column: "pickup", help: x("help.pickup") },
              { column: "delivery" },
              { column: "due_on" },
              { column: "goods" },
              { column: "pallets" },
              { column: "dangerous", help: x("help.dangerous") },
              { column: "photo" },
            ],
            submitLabel: x("orders.submit"),
            clearAfterSubmit: true,
            offline: true,
            process: {
              target: "driver-orders",
              fields: [
                { name: "customer", column: "customer" },
                { name: "pickup", column: "pickup" },
                { name: "delivery", column: "delivery" },
                { name: "due_on", column: "due_on" },
                { name: "goods", column: "goods" },
                { name: "pallets", column: "pallets" },
                { name: "dangerous_goods", column: "dangerous" },
              ],
              link: "order_link",
            },
          },
        ],
      },
      {
        id: "assign",
        title: x("orders.assign"),
        onlyFor: { table: "orders", right: "assign" },
        blocks: [{ id: "assign-orders", type: "assignments", table: "orders", view: "all", title: x("orders.assign"), labelColumn: "customer", columns: ["pickup", "delivery", "due_on", "goods", "dangerous"], dateColumn: "due_on" }],
      },
    ],
  };
}

/**
 * Help at a terminal or on the phone (ADR-0115): the question goes to a function
 * of the wiki that answers with its sources; a question the answer did not help
 * with is kept, assigned to somebody who writes the answer into the wiki and
 * confirms it. Nothing here goes to a process, so it works on a shared terminal,
 * where Flow is closed (S9).
 */
function help(x: (key: string) => string, title: string, knowledge: { readonly connector: string; readonly tool: string }): ScreensV1 {
  return {
    version: 1,
    sources: { wiki: { kind: "tool", connector: knowledge.connector, tool: knowledge.tool } },
    tables: [
      {
        name: "questions",
        label: x("help.table"),
        class: "internal",
        columns: [
          { name: "question", label: x("col.question"), type: "longtext", required: true },
          { name: "answered_at", label: x("col.answered_at"), type: "datetime" },
        ],
        assignment: { steps: [{ label: x("help.answered"), column: "answered_at" }] },
      },
    ],
    screens: [
      {
        id: "ask",
        title,
        blocks: [
          { id: "intro", type: "text", text: x("help.intro") },
          { id: "help", type: "ask", source: "wiki", label: x("help.ask"), questionArg: "question", answerField: "answer", citationsField: "sources", unanswered: { table: "questions", column: "question" } },
        ],
      },
      {
        id: "mine",
        title: x("help.mine"),
        // Those who answer read the questions. A shared terminal leaves this screen out whatever its
        // group may read: it refuses every assignment (`assignments: false` in app.info, ADR-0115).
        onlyFor: { table: "questions", right: "read" },
        blocks: [
          { id: "mine-intro", type: "text", text: x("help.mine_intro") },
          { id: "my-questions", type: "assignments", table: "questions", view: "mine", title: x("help.mine"), labelColumn: "question" },
        ],
      },
      {
        id: "assign",
        title: x("help.assign"),
        onlyFor: { table: "questions", right: "assign" },
        blocks: [{ id: "assign-questions", type: "assignments", table: "questions", view: "all", title: x("help.assign"), labelColumn: "question" }],
      },
    ],
  };
}

const KNOWLEDGE = { connector: "wiki", tool: "answer_question" } as const;

const BUILDERS: Readonly<Record<Exclude<TemplateKind, "help">, (x: (key: string) => string, title: string, locale: "de" | "en", model: string, waste: boolean, handOver: boolean, booking: boolean) => ScreensV1>> = { dashboard, form, checklist, list, display, voice, document, orders, lab, notes, acceptance };
const TITLES: Readonly<Record<TemplateKind, string>> = { dashboard: "dashboard.title", form: "form.title", checklist: "check.title", list: "list.title", display: "display.title", voice: "voice.title", document: "document.title", orders: "orders.title", lab: "lab.title", notes: "notes.title", acceptance: "acc.title", help: "help.title" };

/** A complete, valid starter app of the given kind. */
export function starterScreens(kind: TemplateKind, opts: StarterOptions = {}): ScreensV1 {
  const texts = TEXT[opts.locale ?? "de"];
  const x = (key: string): string => texts[key] ?? key;
  const title = opts.title !== undefined && opts.title.trim() !== "" ? opts.title.trim().slice(0, 120) : x(TITLES[kind]);
  if (kind === "help") return help(x, title, opts.knowledge ?? KNOWLEDGE);
  return BUILDERS[kind](x, title, opts.locale ?? "de", opts.model ?? "default", opts.waste === true, opts.handOver === true, opts.booking === true);
}
