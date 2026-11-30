/**
 * Starter apps for the builder's empty state and the `block-app` template.
 * Every starter is valid (`validateScreens`), uses only synthetic content and
 * exists in German and English.
 */
import type { ScreensV1 } from "./types.js";

export type StarterKind = "dashboard" | "form" | "checklist" | "list";

export interface StarterOptions {
  /** Title of the first screen. */
  title?: string;
  /** Language of the texts; default German. */
  locale?: "de" | "en";
}

type Texts = Readonly<Record<string, string>>;

const TEXT: Readonly<Record<"de" | "en", Texts>> = {
  de: {
    "dashboard.title": "Auftragsübersicht",
    "dashboard.table": "Aufträge",
    "dashboard.intro": "Kennzahlen und Verlauf Ihrer Aufträge. Die Zahlen aktualisieren sich, sobald neue Aufträge erfasst werden.",
    "dashboard.count": "Aufträge",
    "dashboard.sum": "Auftragswert gesamt",
    "dashboard.avg": "Durchschnittlicher Auftragswert",
    "dashboard.max": "Größter Auftrag",
    "dashboard.by_region": "Auftragswert nach Region",
    "dashboard.by_status": "Aufträge nach Status",
    "dashboard.list": "Alle Aufträge",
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
  },
  en: {
    "dashboard.title": "Order overview",
    "dashboard.table": "Orders",
    "dashboard.intro": "Key figures and trends of your orders. The figures update as soon as new orders are recorded.",
    "dashboard.count": "Orders",
    "dashboard.sum": "Total order value",
    "dashboard.avg": "Average order value",
    "dashboard.max": "Largest order",
    "dashboard.by_region": "Order value by region",
    "dashboard.by_status": "Orders by status",
    "dashboard.list": "All orders",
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
          { id: "kpi-count", type: "kpi", width: "quarter", source: "orders", label: x("dashboard.count"), aggregate: "count" },
          { id: "kpi-sum", type: "kpi", width: "quarter", source: "orders", label: x("dashboard.sum"), aggregate: "sum", field: "amount", format: "currency", unit: "EUR" },
          { id: "kpi-avg", type: "kpi", width: "quarter", source: "orders", label: x("dashboard.avg"), aggregate: "avg", field: "amount", format: "currency", unit: "EUR" },
          { id: "kpi-max", type: "kpi", width: "quarter", source: "orders", label: x("dashboard.max"), aggregate: "max", field: "amount", format: "currency", unit: "EUR" },
          { id: "chart-region", type: "chart", width: "half", source: "orders", title: x("dashboard.by_region"), chart: "bar", x: "region", y: "amount", aggregate: "sum" },
          { id: "chart-status", type: "chart", width: "half", source: "orders", title: x("dashboard.by_status"), chart: "pie", x: "status", aggregate: "count" },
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

const BUILDERS: Readonly<Record<StarterKind, (x: (key: string) => string, title: string) => ScreensV1>> = { dashboard, form, checklist, list };
const TITLES: Readonly<Record<StarterKind, string>> = { dashboard: "dashboard.title", form: "form.title", checklist: "check.title", list: "list.title" };

/** A complete, valid starter app of the given kind. */
export function starterScreens(kind: StarterKind, opts: StarterOptions = {}): ScreensV1 {
  const texts = TEXT[opts.locale ?? "de"];
  const x = (key: string): string => texts[key] ?? key;
  const title = opts.title !== undefined && opts.title.trim() !== "" ? opts.title.trim().slice(0, 120) : x(TITLES[kind]);
  return BUILDERS[kind](x, title);
}
