/** The block app of the phone suite: orders of lorry drivers, with enough screens for the "More" entry. */
export function orderScreens(lang: "de" | "en"): Record<string, unknown> {
  const de = lang === "de";
  const text = (german: string, english: string): string => (de ? german : english);
  return {
    version: 1,
    sources: { orders: { kind: "table", table: "orders" } },
    tables: [
      {
        name: "orders",
        label: text("Aufträge", "Orders"),
        class: "internal",
        columns: [
          { name: "customer", type: "text", label: text("Kunde", "Customer"), required: true },
          { name: "pickup", type: "text", label: text("Abholung", "Pick-up") },
          { name: "delivery", type: "text", label: text("Lieferung", "Delivery") },
          { name: "due", type: "date", label: text("Datum", "Date") },
          { name: "pallets", type: "integer", label: text("Paletten", "Pallets") },
          { name: "state", type: "choice", label: text("Zustand", "State"), options: de ? ["Offen", "Unterwegs", "Zugestellt"] : ["Open", "On the way", "Delivered"] },
          { name: "photo", type: "photo", label: text("Foto", "Photo") },
        ],
      },
    ],
    screens: [
      {
        id: "overview",
        title: text("Übersicht", "Overview"),
        blocks: [
          { id: "count", type: "kpi", source: "orders", label: text("Aufträge", "Orders"), aggregate: "count", width: "half" },
          { id: "pallets", type: "kpi", source: "orders", label: text("Paletten", "Pallets"), aggregate: "sum", field: "pallets", width: "half" },
        ],
      },
      { id: "orders", title: text("Aufträge", "Orders"), blocks: [{ id: "list", type: "table", source: "orders", title: text("Meine Aufträge", "My orders"), columns: ["customer", "pickup", "delivery", "due", "pallets", "state"].map((field) => ({ field })), editable: true }] },
      { id: "new", title: text("Neuer Auftrag", "New order"), blocks: [{ id: "entry", type: "form", table: "orders", title: text("Auftrag erfassen", "Record an order"), fields: ["customer", "pickup", "delivery", "due", "pallets", "photo"].map((column) => ({ column })) }] },
      { id: "vehicles", title: text("Fahrzeuge", "Vehicles"), blocks: [{ id: "v", type: "heading", text: text("Fahrzeuge", "Vehicles") }] },
      { id: "contacts", title: text("Ansprechpersonen", "Contacts"), blocks: [{ id: "c", type: "heading", text: text("Ansprechpersonen", "Contacts") }] },
      { id: "help", title: text("Hilfe", "Help"), blocks: [{ id: "h", type: "heading", text: text("Hilfe", "Help") }] },
    ],
  };
}

export function orderRows(lang: "de" | "en"): readonly Record<string, unknown>[] {
  const states = lang === "de" ? ["Offen", "Unterwegs", "Zugestellt"] : ["Open", "On the way", "Delivered"];
  return Array.from({ length: 12 }, (_, i) => ({
    id: `o-${String(i + 1)}`,
    customer: ["Baustoffe Donau GmbH", "Holzbau Waldkirchen", "Getränke Ilztal"][i % 3],
    pickup: ["Passau, Hafen Racklau", "Freyung, Lager 2"][i % 2],
    delivery: ["Landshut, Industriestraße 14", "Deggendorf, Werk Süd", "Straubing, Tor 3"][i % 3],
    due: `2027-01-${String(10 + i)}`,
    pallets: 3 + ((i * 7) % 11),
    state: states[i % 3],
    photo: null,
  }));
}

/** The longest German screen titles of the builder's starters and templates, five in one bar. */
export function labelScreens(): Record<string, unknown> {
  const titles = ["Auftragsübersicht", "Schichtcheckliste", "Neuer Eintrag", "Umsatz und Rechnungen", "Maschinenrundgang"];
  return { version: 1, screens: titles.map((title, i) => ({ id: `s${String(i)}`, title, blocks: [{ id: `h${String(i)}`, type: "heading", text: title }] })) };
}

/** Entries of the starter "driver orders" (`starterScreens("orders")`), some with long words as German has them. */
export function driverRows(lang: "de" | "en"): readonly Record<string, unknown>[] {
  const de = lang === "de";
  return Array.from({ length: 6 }, (_, i) => ({
    id: `5b0c1d2e-0000-4000-8000-${String(i + 1).padStart(12, "0")}`,
    customer: de ? ["Musterbaustoffhandelsgesellschaft mbH", "Beispiel Holzbau", "Getränkevertrieb Muster"][i % 3] : ["Example Building Supplies Ltd", "Sample Timber", "Model Drinks"][i % 3],
    pickup: de ? ["Lager Nord, Tor 4", "Werk 2, Rampe 11"][i % 2] : ["North depot, gate 4", "Plant 2, ramp 11"][i % 2],
    delivery: de ? ["Musterstadt, Industriestraße 14", "Beispielort, Hauptstraße 1"][i % 2] : ["Sampletown, Industrial Road 14", "Exampleville, High Street 1"][i % 2],
    due_on: `2027-01-${String(10 + i)}`,
    goods: de ? ["Dachlatten", "Gipskartonplatten", "Leergut"][i % 3] : ["Roof battens", "Plasterboard", "Empties"][i % 3],
    pallets: 2 + ((i * 5) % 9),
    dangerous: de ? ["Nein", "Ja"][i % 2] : ["No", "Yes"][i % 2],
    photo: null,
    accepted_at: null,
    done_at: null,
    done_photo: null,
  }));
}
