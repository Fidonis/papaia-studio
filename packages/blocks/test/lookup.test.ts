/** Fields matched against the rows of a source (ADR-0114): suggestions, a pick, never a guess. */
import type { DocumentReading, DocumentReadRequest, Row, StudioClient } from "@papaia-studio/sdk";
import axe from "axe-core";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { deriveManifestSpec } from "../src/derive.js";
import { renderApp, type AppHandle } from "../src/render/app.js";
import { candidates, score, suggest, words } from "../src/render/lookup.js";
import { sampleClient } from "../src/sample.js";
import { starterScreens } from "../src/starters.js";
import type { DocumentBlock, ScreensV1 } from "../src/types.js";
import { validateScreens } from "../src/validate.js";
import { flush } from "./helpers.js";

const CUSTOMERS: Row[] = [
  { id: "1", customer_no: "K-1001", name: "Musterbau GmbH" },
  { id: "2", customer_no: "K-1002", name: "Beispiel Haustechnik KG" },
  { id: "3", customer_no: "K-1003", name: "Müller Demo Bau" },
  { id: "4", customer_no: "K-1004", name: "Fiktiv Gartenbau" },
];
const SITES: Row[] = [
  { id: "1", site_no: "B-1", customer_no: "K-1001", name: "Neubau Lindenweg" },
  { id: "2", site_no: "B-2", customer_no: "K-1001", name: "Halle Nord" },
  { id: "3", site_no: "B-3", customer_no: "K-1003", name: "Lindenweg Altbau" },
];

describe("suggestions", () => {
  const list = candidates(CUSTOMERS, "name", "customer_no");

  it("leaves out case, umlauts, punctuation and legal forms", () => {
    expect(words("Müller-Demo Bau GmbH & Co. KG")).toEqual(["mueller", "demo", "bau"]);
    expect(suggest("mueller demo bau", list)[0]).toMatchObject({ key: "K-1003", score: 1 });
  });

  it("finds a row from part of its name, or from a word heard a little differently", () => {
    expect(suggest("Musterbau", list)[0]?.key).toBe("K-1001");
    expect(suggest("Beispiel Haustechnick", list)[0]?.key).toBe("K-1002");
    expect(suggest("Gartenbau", list).map((s) => s.key)).toContain("K-1004");
  });

  it("knows a row by its number", () => {
    expect(score("Kunde K-1004", { key: "K-1004", label: "Fiktiv Gartenbau" })).toBe(1);
  });

  it("offers nothing for words that fit no row, and nothing for no words", () => {
    expect(suggest("Zeppelin Raumfahrt", list)).toEqual([]);
    expect(suggest("  ", list)).toEqual([]);
  });

  it("orders equal rows by their label and offers each key once", () => {
    const twice = candidates([...CUSTOMERS, { customer_no: "K-1001", name: "Musterbau GmbH" }, { customer_no: "", name: "Without number" }], "name", "customer_no");
    expect(twice).toHaveLength(4);
    expect(suggest("bau", twice).length).toBeLessThanOrEqual(5);
  });

  it("narrows the rows to those of another pick", () => {
    expect(candidates(SITES, "name", "site_no", { field: "customer_no", value: "K-1001" }).map((c) => c.key)).toEqual(["B-1", "B-2"]);
  });
});

const BLOCK: DocumentBlock = {
  id: "note",
  type: "document",
  title: "Dictate a note",
  model: "text",
  table: "notes",
  input: "text",
  fields: [
    { column: "customer", lookup: { source: "customers", labelField: "name", keyField: "customer_no", keyColumn: "customer_no" } },
    { column: "site", lookup: { source: "sites", labelField: "name", keyField: "site_no", keyColumn: "site_no", within: { field: "customer_no", column: "customer_no" } } },
    { column: "text" },
  ],
};

function app(block: Partial<DocumentBlock> = {}): ScreensV1 {
  return {
    version: 1,
    sources: { customers: { kind: "table", table: "customers" }, sites: { kind: "table", table: "sites" } },
    tables: [
      {
        name: "notes",
        class: "personal",
        columns: [
          { name: "customer", label: "Customer", type: "text" },
          { name: "customer_no", label: "Customer number", type: "text" },
          { name: "site", label: "Site", type: "text" },
          { name: "site_no", label: "Site number", type: "text" },
          { name: "text", label: "Note", type: "longtext", personal: true },
        ],
      },
      { name: "customers", columns: [{ name: "customer_no", type: "text" }, { name: "name", type: "text" }] },
      { name: "sites", columns: [{ name: "site_no", type: "text" }, { name: "customer_no", type: "text" }, { name: "name", type: "text" }] },
    ],
    screens: [{ id: "main", title: "Notes", blocks: [{ ...BLOCK, ...block }] }],
  };
}

function reading(customer: string, site: string): DocumentReading {
  return {
    pages: [],
    complete: true,
    fields: {
      customer: { status: "read", value: customer, inText: true },
      site: { status: "read", value: site, inText: true },
      text: { status: "read", value: "Scaffold stays until Friday.", inText: true },
    },
    opinions: {},
    model: "text",
  };
}

function fakeClient(result: DocumentReading, lists: { customers?: Row[] | Error } = {}) {
  const base = sampleClient(app());
  const read = vi.fn<(request: DocumentReadRequest) => Promise<DocumentReading>>(() => Promise.resolve(result));
  const insert = vi.fn<(table: string, row: Row) => Promise<{ ids: string[] }>>(() => Promise.resolve({ ids: ["1"] }));
  const client = {
    ...base,
    app: { info: () => Promise.resolve({ slug: "a", name: "A", version: "1", status: "draft" as const }) },
    documents: { read },
    store: {
      ...base.store,
      insert,
      query: (table: string) => {
        const rows = table === "customers" ? (lists.customers ?? CUSTOMERS) : table === "sites" ? SITES : [];
        return rows instanceof Error ? Promise.reject(rows) : Promise.resolve({ rows, nextPageToken: null });
      },
    },
  } as unknown as StudioClient;
  return { client, read, insert };
}

let root: HTMLElement;
let handle: AppHandle | undefined;

beforeEach(() => {
  root = document.createElement("div");
  document.body.replaceChildren(root);
});

afterEach(() => {
  handle?.destroy();
  handle = undefined;
});

const button = (name: string): HTMLButtonElement => {
  const found = [...root.querySelectorAll("button")].find((b) => b.textContent.trim() === name);
  if (found === undefined) throw new Error(`no button ${name} in ${root.textContent}`);
  return found;
};
const radio = (name: string): HTMLInputElement => {
  const found = [...root.querySelectorAll("label")].find((l) => l.textContent.trim() === name)?.querySelector("input");
  if (found === null || found === undefined) throw new Error(`no choice ${name} in ${root.textContent}`);
  return found;
};

async function dictate(fakes: ReturnType<typeof fakeClient>): Promise<void> {
  handle = renderApp(root, app(), { client: fakes.client, locale: "en" });
  await flush();
  const words = root.querySelector<HTMLTextAreaElement>("textarea");
  if (words === null) throw new Error("no text field");
  words.value = "Note for Musterbau, Lindenweg: scaffold stays until Friday.";
  words.dispatchEvent(new Event("input", { bubbles: true }));
  await flush();
  button("Fill in the fields").click();
  await flush(12);
}

describe("a document field that is looked up", () => {
  it("is valid, and its sources are read like those of any block", () => {
    expect(validateScreens(app())).toMatchObject({ ok: true });
    const views: ScreensV1 = { ...app(), sources: { customers: { kind: "view", view: "erp-customers" }, sites: { kind: "tool", connector: "erp", tool: "list_sites", rows: "items" } } };
    expect(validateScreens(views)).toMatchObject({ ok: true });
    const permissions = deriveManifestSpec(views).permissions;
    expect(permissions).toContainEqual({ kind: "view", view: "erp-customers" });
    expect(permissions).toContainEqual({ kind: "tool", connector: "erp", tools: ["list_sites"] });
  });

  it("never sends the list to the model and never picks a row by itself", async () => {
    const fakes = fakeClient(reading("Musterbau", "Lindenweg"));
    await dictate(fakes);
    expect(JSON.stringify(fakes.read.mock.calls)).not.toContain("K-1001");
    expect(root.textContent).toContain("Suggestions for “Customer”");
    expect(radio("Musterbau GmbH (K-1001)").checked).toBe(false);
    expect(radio("None of these: keep without a match").checked).toBe(true);
    expect(root.textContent).toContain("Not matched to an entry yet.");
    expect(root.querySelector(".pb-finding-heed")?.textContent).toContain("“Customer” is not matched to an entry.");
  });

  it("stores the picked row's label and key, and narrows the sites to the picked customer", async () => {
    const fakes = fakeClient(reading("Musterbau", "Lindenweg"));
    await dictate(fakes);
    // Before a customer is picked, both sites at a Lindenweg are offered.
    expect(radio("Neubau Lindenweg (B-1)")).toBeDefined();
    expect(radio("Lindenweg Altbau (B-3)")).toBeDefined();
    radio("Musterbau GmbH (K-1001)").click();
    await flush();
    expect(root.textContent).toContain("Matched: Musterbau GmbH (K-1001)");
    expect(root.textContent).not.toContain("Lindenweg Altbau");
    radio("Neubau Lindenweg (B-1)").click();
    await flush();
    expect(root.querySelector(".pb-finding-heed")).toBeNull();
    button("Checked, save").click();
    await flush();
    expect(fakes.insert).toHaveBeenCalledWith("notes", { customer: "Musterbau GmbH", customer_no: "K-1001", site: "Neubau Lindenweg", site_no: "B-1", text: "Scaffold stays until Friday." });
  });

  it("keeps an unknown value visibly without a match and saves it without a key", async () => {
    const fakes = fakeClient(reading("Zeppelin Raumfahrt", ""));
    await dictate(fakes);
    expect(root.textContent).toContain("No matching entry found.");
    button("Checked, save").click();
    await flush();
    expect(fakes.insert).toHaveBeenCalledWith("notes", { customer: "Zeppelin Raumfahrt", text: "Scaffold stays until Friday." });
  });

  it("gives up the pick when the person types other words", async () => {
    const fakes = fakeClient(reading("Musterbau", ""));
    await dictate(fakes);
    radio("Musterbau GmbH (K-1001)").click();
    await flush();
    const field = root.querySelector<HTMLInputElement>("input[name=customer]");
    if (field === null) throw new Error("no customer field");
    field.value = "Fiktiv";
    field.dispatchEvent(new Event("input", { bubbles: true }));
    await flush();
    expect(root.textContent).not.toContain("Matched:");
    button("Checked, save").click();
    await flush();
    expect(fakes.insert).toHaveBeenCalledWith("notes", { customer: "Fiktiv", text: "Scaffold stays until Friday." });
  });

  it("says so when the list cannot be read, and saves without a match", async () => {
    const fakes = fakeClient(reading("Musterbau", ""), { customers: Object.assign(new Error("down"), { code: "unavailable" }) });
    await dictate(fakes);
    expect(root.textContent).toContain("The list could not be read.");
    button("Checked, save").click();
    await flush();
    expect(fakes.insert).toHaveBeenCalledWith("notes", { customer: "Musterbau", text: "Scaffold stays until Friday." });
  });

  it("has no accessibility violations with suggestions open", async () => {
    await dictate(fakeClient(reading("Musterbau", "Lindenweg")));
    const result = await axe.run(root, { rules: { region: { enabled: false } } });
    expect(result.violations.map((v) => v.id)).toEqual([]);
  });
});

describe("rules of a lookup", () => {
  const issues = (screens: ScreensV1): string[] => {
    const result = validateScreens(screens);
    return result.ok ? [] : result.errors.map((e) => e.path);
  };

  it("refuses a lookup that does not fit", () => {
    const broken = app({
      fields: [
        { column: "customer", lookup: { source: "nowhere", labelField: "name", keyColumn: "customer_no" } },
        { column: "site", lookup: { source: "sites", labelField: "title", keyField: "site_no", keyColumn: "customer", within: { field: "customer_no", column: "site_no" } } },
        { column: "text" },
      ],
    });
    expect(issues(broken)).toEqual(
      expect.arrayContaining([
        "/screens/0/blocks/0/fields/0/lookup/source",
        "/screens/0/blocks/0/fields/0/lookup/keyColumn",
        "/screens/0/blocks/0/fields/1/lookup/labelField",
        "/screens/0/blocks/0/fields/1/lookup/keyColumn",
        "/screens/0/blocks/0/fields/1/lookup/within/column",
      ]),
    );
  });

  it("keeps the words in a text column", () => {
    const numbers: ScreensV1 = app();
    const notes = numbers.tables?.[0];
    if (notes === undefined) throw new Error("no table");
    notes.columns[0] = { name: "customer", type: "integer" };
    expect(issues(numbers)).toContain("/screens/0/blocks/0/fields/0/column");
  });
});

describe("the templates", () => {
  it("voice notes: valid in both languages, personal, dictated, matched against both lists", () => {
    for (const locale of ["de", "en"] as const) {
      const screens = starterScreens("notes", { locale });
      expect(validateScreens(screens)).toMatchObject({ ok: true });
      expect(screens.voice).toEqual({ class: "personal", dictation: true });
      expect(screens.tables?.find((t) => t.name === "site_notes")?.class).toBe("personal");
      const block = screens.screens.flatMap((s) => s.blocks).find((b) => b.type === "document");
      expect(block?.type === "document" ? block.fields.flatMap((f) => (f.lookup === undefined ? [] : [f.lookup.source])) : []).toEqual(["customers", "sites"]);
      expect(deriveManifestSpec(screens).permissions).toContainEqual({ kind: "media", capture: ["speech"], class: "personal" });
    }
    expect(starterScreens("notes").screens[0]?.title).toBe("Vermerke per Sprache");
    expect(starterScreens("notes", { locale: "en" }).screens[0]?.title).toBe("Voice notes");
  });

  it("delivery notes: the booking proposal only when it is asked for", () => {
    const fileOf = (screens: ScreensV1) => screens.screens.flatMap((s) => s.blocks).flatMap((b) => (b.type === "table" && b.file !== undefined ? [b.file] : []));
    expect(fileOf(starterScreens("document"))).toEqual([]);
    for (const locale of ["de", "en"] as const) {
      const screens = starterScreens("document", { booking: true, waste: true, locale });
      expect(validateScreens(screens)).toMatchObject({ ok: true });
      const [file] = fileOf(screens);
      expect(file).toMatchObject({ encoding: "cp1252", delimiter: ";", decimal: ",", lookup: { source: "orders", column: "order_no" } });
      expect(deriveManifestSpec(screens).permissions).toContainEqual({ kind: "export", formats: ["csv"] });
    }
  });
});
