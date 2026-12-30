/** Document block (ADR-0103): read, compare, correct, save. The model is a stand-in; the rules are not. */
import type { CapturedDocument, DocumentReading, DocumentReadRequest, Row, StudioClient } from "@papaia-studio/sdk";
import axe from "axe-core";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { renderApp, type AppHandle } from "../src/render/app.js";
import { sampleClient } from "../src/sample.js";
import { starterScreens } from "../src/starters.js";
import type { DocumentBlock, LimitRule, ScreensV1 } from "../src/types.js";
import { validateScreens } from "../src/validate.js";
import { flush } from "./helpers.js";

const IDS = ["00000000-0000-4000-8000-0000000000a1", "00000000-0000-4000-8000-0000000000a2"];
const TEXT = "Delivery note 4711\n1 | Paint | 5\nUN 1263 PAINT, 3, II, (D/E)";

const BLOCK: DocumentBlock = {
  id: "read",
  type: "document",
  title: "Check a note",
  model: "vision",
  table: "notes",
  fields: [{ column: "number", hint: "Top right" }, { column: "arrived" }, { column: "weight" }, { column: "sealed" }],
  maxPages: 3,
  pageColumn: "page",
  textColumn: "full_text",
  checks: [{ kind: "dangerous_goods", resultColumn: "result", signsColumn: "signs", articles: { table: "articles", articleColumn: "article", unColumn: "un" } }],
};

function app(block: Partial<DocumentBlock> = {}): ScreensV1 {
  return {
    version: 1,
    tables: [
      {
        name: "notes",
        columns: [
          { name: "number", label: "Number", type: "text", required: true },
          { name: "arrived", label: "Arrived", type: "date" },
          { name: "weight", label: "Weight", type: "decimal" },
          { name: "sealed", label: "Sealed", type: "boolean" },
          { name: "page", type: "photo" },
          { name: "full_text", type: "longtext" },
          { name: "result", type: "choice", options: ["found", "possible", "none", "unreadable"] },
          { name: "signs", type: "longtext" },
        ],
      },
      { name: "articles", columns: [{ name: "article", type: "text" }, { name: "un", type: "text" }] },
    ],
    screens: [{ id: "main", title: "Notes", blocks: [{ ...BLOCK, ...block }] }],
  };
}

const READING: DocumentReading = {
  pages: [TEXT, "Page two"],
  complete: true,
  fields: {
    number: { status: "read", value: "4711", inText: true },
    arrived: { status: "read", value: "2026-12-03", inText: false },
    weight: { status: "unusable", value: null, inText: null },
    sealed: { status: "not_read", value: null, inText: null },
  },
  opinions: { dangerous_goods: "no" },
  model: "vision",
};

interface Fakes {
  readonly reading?: DocumentReading | Error;
  readonly imageModels?: readonly string[];
  readonly articles?: readonly Row[] | Error;
  readonly insert?: Error;
  readonly pages?: number;
}

function failure(code: string, messageKey = `gateway.${code}`): Error {
  return Object.assign(new Error(code), { code, messageKey });
}

function fakeClient(fakes: Fakes = {}) {
  const base = sampleClient(app());
  const read = vi.fn<(request: DocumentReadRequest, options?: { signal?: AbortSignal }) => Promise<DocumentReading>>(() => {
    const result = fakes.reading ?? READING;
    return result instanceof Error ? Promise.reject(result) : Promise.resolve(result);
  });
  const insert = vi.fn<(table: string, row: Row | readonly Row[]) => Promise<{ ids: string[] }>>(() => (fakes.insert === undefined ? Promise.resolve({ ids: ["1"] }) : Promise.reject(fakes.insert)));
  const captureDocument = vi.fn<(options?: { maxPages?: number }) => Promise<CapturedDocument>>(() => Promise.resolve({ pages: IDS.slice(0, fakes.pages ?? 2).map((attachmentId) => ({ attachmentId, width: 10, height: 10, bytes: 3, mime: "image/jpeg" as const })) }));
  const client = {
    ...base,
    app: { info: () => Promise.resolve({ slug: "a", name: "A", version: "1", status: "draft" as const, ...(fakes.imageModels === undefined ? {} : { imageModels: fakes.imageModels }) }) },
    media: { ...base.media, captureDocument, read: () => Promise.resolve(new Blob(["x"], { type: "image/jpeg" })) },
    documents: { read },
    store: {
      ...base.store,
      insert,
      query: (table: string) => {
        const rows = table === "articles" ? (fakes.articles ?? []) : [];
        return rows instanceof Error ? Promise.reject(rows) : Promise.resolve({ rows, nextPageToken: null });
      },
    },
  } as unknown as StudioClient;
  return { client, read, insert, captureDocument };
}

let root: HTMLElement;
let handle: AppHandle | undefined;
const urls = { made: 0, revoked: 0 };

beforeEach(() => {
  root = document.createElement("div");
  document.body.replaceChildren(root);
  urls.made = urls.revoked = 0;
  vi.stubGlobal("URL", Object.assign(URL, { createObjectURL: () => `blob:${String((urls.made += 1))}`, revokeObjectURL: () => { urls.revoked += 1; } }));
});

afterEach(() => {
  handle?.destroy();
  handle = undefined;
  vi.unstubAllGlobals();
});

function open(fakes: ReturnType<typeof fakeClient>, block: Partial<DocumentBlock> = {}, locale: "de" | "en" = "en"): void {
  expect(validateScreens(app(block))).toMatchObject({ ok: true });
  handle = renderApp(root, app(block), { client: fakes.client, locale });
}

const button = (name: string): HTMLButtonElement => {
  const found = [...root.querySelectorAll("button")].find((b) => b.textContent.trim() === name);
  if (found === undefined) throw new Error(`no button ${name} in ${root.textContent}`);
  return found;
};
const input = (label: string): HTMLInputElement => {
  const id = [...root.querySelectorAll("label")].find((l) => l.textContent.startsWith(label))?.htmlFor ?? "";
  const found = root.querySelector<HTMLInputElement>(`#${id}`);
  if (found === null) throw new Error(`no field ${label}`);
  return found;
};
async function type(label: string, value: string): Promise<void> {
  const element = input(label);
  element.value = value;
  element.dispatchEvent(new Event(element.tagName === "SELECT" ? "change" : "input", { bubbles: true }));
  await flush();
}
const click = async (name: string): Promise<void> => {
  button(name).click();
  await flush();
};
const submit = async (): Promise<void> => {
  root.querySelector("form")?.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true }));
  await flush();
};

describe("document block", () => {
  it("asks for the declared fields only and shows page and values side by side", async () => {
    const fakes = fakeClient();
    open(fakes);
    await flush();
    expect(root.textContent).toContain("up to 3 pages");
    await click("Read document");
    expect(fakes.captureDocument).toHaveBeenCalledWith({ maxPages: 3 });
    expect(fakes.read.mock.calls[0]?.[0]).toEqual({
      model: "vision",
      pages: IDS,
      fields: [
        { name: "number", label: "Number", type: "text", hint: "Top right" },
        { name: "arrived", label: "Arrived", type: "date" },
        { name: "weight", label: "Weight", type: "decimal" },
        { name: "sealed", label: "Sealed", type: "boolean" },
      ],
      checks: ["dangerous_goods"],
    });
    expect(root.querySelector("img")?.getAttribute("alt")).toBe("Page 1 of the document");
    expect(input("Number").value).toBe("4711");
    expect(input("Arrived").value).toBe("2026-12-03");
    // Nothing is saved, and the person starts at the sentence that says so.
    expect(fakes.insert).not.toHaveBeenCalled();
    expect(document.activeElement?.textContent).toContain("Nothing is saved yet");
    expect((await axe.run(root)).violations).toEqual([]);
  });

  it("never fills in what was not read, and marks what the text does not hold", async () => {
    open(fakeClient());
    await click("Read document");
    expect(input("Weight").value).toBe("");
    // A yes/no nobody read is no "no".
    expect(input("Sealed").value).toBe("");
    const notes = [...root.querySelectorAll(".pb-field-note")].map((n) => n.textContent);
    expect(notes).toEqual(["The text that was read does not clearly show this value. Please compare it closely.", "What was read does not fit this field. Please fill it in.", "Not read. Please fill in if the document says it."]);
    await type("Arrived", "2026-12-04");
    expect(root.querySelectorAll(".pb-field-note")).toHaveLength(2);
  });

  it("saves the corrected values as a new row, with page, text, result and signs", async () => {
    const fakes = fakeClient();
    open(fakes);
    await click("Read document");
    await type("Number", "4712");
    await type("Weight", "12.5");
    await type("Sealed", "No");
    await submit();
    expect(fakes.insert).toHaveBeenCalledOnce();
    const [table, row] = fakes.insert.mock.calls[0] ?? [];
    expect(table).toBe("notes");
    expect(row).toMatchObject({ number: "4712", arrived: "2026-12-03", weight: 12.5, sealed: false, page: IDS[0], full_text: `${TEXT}\n\nPage two`, result: "found" });
    expect((row as Row)["signs"]).toContain("UN number: “UN 1263 PAINT, 3, II, (D/E)” (page 1)");
    expect(root.textContent).toContain("Thank you, the entry has been saved.");
    expect(button("Read document")).toBeDefined();
    expect(urls.revoked).toBe(urls.made);
  });

  it("keeps everything when saving fails", async () => {
    open(fakeClient({ insert: failure("unavailable") }));
    await click("Read document");
    await submit();
    expect(root.querySelector(".pb-document [role=alert]")?.textContent).toContain("no connection");
    expect(input("Number").value).toBe("4711");
  });

  it("says plainly that nothing was saved when the entry would be above the person's clearance", async () => {
    open(fakeClient({ insert: failure("data_class", "gateway.ifc_store_above_clearance") }), {}, "de");
    await click("Dokument auslesen");
    await submit();
    const alert = root.querySelector(".pb-document [role=alert]")?.textContent ?? "";
    expect(alert).toContain("Ihre Freigabe reicht für diese Daten nicht.");
    expect(alert).toContain("nicht gespeichert");
    // No "saved" anywhere: the success line stays empty and the values stay for another try.
    expect(root.querySelector(".pb-document .pb-status")?.textContent).toBe("");
    expect(input("Number").value).toBe("4711");
  });

  it("asks for a required field before it saves", async () => {
    const fakes = fakeClient();
    open(fakes);
    await click("Read document");
    await type("Number", "");
    await submit();
    expect(fakes.insert).not.toHaveBeenCalled();
    expect(input("Number").getAttribute("aria-invalid")).toBe("true");
  });

  it("does not store an empty answer to a required yes/no", async () => {
    const fakes = fakeClient();
    open(fakes);
    await click("Read document");
    await submit();
    expect(fakes.insert.mock.calls[0]?.[1]).not.toHaveProperty("sealed");
  });
});

describe("the check in the block", () => {
  const result = (): string => root.querySelector(".pb-finding-title")?.textContent ?? "";
  const plain = (text: string, more: Partial<DocumentReading> = {}): DocumentReading => ({ ...READING, pages: [text], ...more });

  it("says 'no indication' and never that there is no danger", async () => {
    open(fakeClient({ reading: plain("Delivery note 4711\nTables") }));
    await click("Read document");
    expect(result()).toBe("Dangerous goods: no indication found");
    const panel = root.querySelector(".pb-finding")?.textContent ?? "";
    expect(panel).toContain("does not mean that no dangerous goods are included");
    expect(panel).toContain("A qualified person decides");
    // No green mark: `none` is no all-clear.
    expect(root.querySelector(".pb-finding .pb-tone-good")).toBeNull();
  });

  it("follows a correction at once", async () => {
    open(fakeClient({ reading: plain("Tables") }), { fields: [{ column: "number", label: "Goods" }] });
    await click("Read document");
    expect(result()).toContain("no indication");
    await type("Goods", "Battery acid");
    expect(result()).toContain("possible");
    await type("Goods", "UN 2796");
    expect(result()).toContain("signs found");
  });

  it("uses the customer's list, and admits when it could not read it", async () => {
    open(fakeClient({ reading: plain("1 | LK-4711/2 | 5"), articles: [{ article: "lk 4711 2", un: "1263" }] }));
    await click("Read document");
    expect(root.querySelector(".pb-finding-signs")?.textContent).toContain("Article on your list (UN 1263)");
    handle?.destroy();
    open(fakeClient({ reading: plain("Tables"), articles: failure("unavailable") }));
    await click("Read document");
    expect(result()).toContain("not readable");
    expect(root.querySelector(".pb-finding")?.textContent).toContain("The list of articles could not be read in full.");
  });

  it("does not turn a half-read document into 'no indication'", async () => {
    open(fakeClient({ reading: plain("Tables [?]", { complete: false }) }));
    await click("Read document");
    expect(result()).toContain("not readable");
    expect(root.textContent).toContain("Not everything in the document could be read.");
  });

  it("is only there when the app asks for it", async () => {
    const rest = Object.fromEntries(Object.entries(BLOCK).filter(([key]) => key !== "checks")) as unknown as DocumentBlock;
    const fakes = fakeClient();
    const screens: ScreensV1 = { ...app(), screens: [{ id: "main", title: "N", blocks: [rest] }] };
    handle = renderApp(root, screens, { client: fakes.client, locale: "en" });
    await click("Read document");
    expect(root.querySelector(".pb-finding")).toBeNull();
    expect(fakes.read.mock.calls[0]?.[0].checks).toBeUndefined();
  });
});

describe("the results above the fields and at the button", () => {
  const lines = (): string[] => [...root.querySelectorAll(".pb-finding-line")].map((e) => e.querySelector("span")?.textContent ?? "");
  const heed = (): string[] => [...root.querySelectorAll(".pb-finding-heed li")].map((e) => e.textContent);
  const save = (): HTMLButtonElement => button("Checked, save");
  /** Everything the one live region of the app says from now on. */
  const listen = (): string[] => {
    const said: string[] = [];
    const region = root.querySelector(".pb-visually-hidden[role=status]");
    if (region === null) throw new Error("no live region");
    new MutationObserver(() => {
      if (region.textContent !== "") said.push(region.textContent);
    }).observe(region, { childList: true, characterData: true, subtree: true });
    return said;
  };
  const pause = (ms: number): Promise<void> => new Promise((resolve) => { setTimeout(resolve, ms); });
  const goods = { fields: [{ column: "number", label: "Goods" }] };

  it("stand before the first field, lead to the box and describe the save button", async () => {
    const scrolled = vi.fn();
    Element.prototype.scrollIntoView = scrolled;
    open(fakeClient());
    await click("Read document");
    expect(lines()).toEqual(["Dangerous goods: signs found"]);
    const line = root.querySelector<HTMLElement>(".pb-finding-line");
    expect(line?.compareDocumentPosition(input("Number"))).toBe(Node.DOCUMENT_POSITION_FOLLOWING);
    line?.click();
    expect(document.activeElement).toBe(root.querySelector(".pb-finding-title"));
    expect(scrolled).toHaveBeenCalledOnce();
    expect(heed()).toEqual(["Dangerous goods: signs found"]);
    expect(root.querySelector(`#${save().getAttribute("aria-describedby") ?? "none"}`)?.textContent).toContain("Please note before you save:Dangerous goods: signs found");
    // One place speaks: neither lines nor boxes nor the note are live regions.
    expect(root.querySelector(".pb-finding [aria-live], .pb-finding [role=status], .pb-finding-lines [role=status], .pb-finding-heed[role]")).toBeNull();
    expect((await axe.run(root)).violations).toEqual([]);
  });

  it("follow a correction, and every change is said once", async () => {
    open(fakeClient({ reading: { ...READING, pages: ["Tables"] } }), goods);
    await flush();
    const said = listen();
    await click("Read document");
    await pause(150);
    expect(said.filter((s) => s.includes("Dangerous goods"))).toEqual(["Dangerous goods: no indication found."]);
    // Nothing to heed: the button stands alone.
    expect(heed()).toEqual([]);
    expect(save().hasAttribute("aria-describedby")).toBe(false);
    said.length = 0;
    for (const text of ["B", "Battery ac", "Battery acid", "Battery acid 1"]) await type("Goods", text);
    expect(lines()).toEqual(["Dangerous goods: possible"]);
    expect(heed()).toEqual(["Dangerous goods: possible"]);
    expect(said).toEqual([]);
    await pause(1_000);
    expect(said).toEqual(["Dangerous goods: possible."]);
    // The same result again is no news.
    await type("Goods", "Battery acid 12");
    await pause(1_000);
    expect(said).toHaveLength(1);
  });

  it.each([
    ["not readable", { ...READING, pages: ["Tables [?]"], complete: false }],
    ["signs found", READING],
  ])("name '%s' at the button", async (state, reading) => {
    open(fakeClient({ reading }));
    await click("Read document");
    expect(heed()).toEqual([`Dangerous goods: ${state}`]);
  });

  it("say nothing after the document was discarded", async () => {
    open(fakeClient({ reading: { ...READING, pages: ["Tables"] } }), goods);
    await flush();
    await click("Read document");
    await pause(150);
    const said = listen();
    await type("Goods", "Battery acid");
    await click("Discard");
    await pause(1_000);
    expect(said).toEqual([]);
  });
});

describe("when nothing can be read", () => {
  it("says beforehand that the model reads no images and offers the fields", async () => {
    const fakes = fakeClient({ imageModels: ["other"] });
    open(fakes, {}, "de");
    await flush();
    expect(root.textContent).toContain("im Modellkatalog kennzeichnen");
    await click("Ohne Auslesen ausfüllen");
    await type("Number", "4711");
    await submit();
    expect(fakes.captureDocument).not.toHaveBeenCalled();
    // Nobody read a document: the check has no result.
    expect(fakes.insert.mock.calls[0]?.[1]).toMatchObject({ number: "4711", result: "unreadable" });
  });

  it.each([
    ["gateway.document_no_image_model", "method_not_allowed", "cannot read images"],
    ["gateway.document_failed", "unavailable", "could not be read"],
    ["gateway.document_too_long", "payload_too_large", "more text than can be read"],
    ["policy.class_policy", "data_class", "may not read data of this kind"],
  ])("keeps the pages and the fields after %s and says why where the fields begin", async (key, code, text) => {
    const fakes = fakeClient({ reading: failure(code, key) });
    open(fakes);
    await click("Read document");
    // The reason stands in place of "fill in the fields yourself", where the focus goes, and only there.
    expect(root.querySelector(".pb-document-lead")?.textContent).toContain(text);
    expect(document.activeElement?.className).toContain("pb-document-lead");
    expect(root.querySelector(".pb-document [role=alert]")?.textContent ?? "").not.toContain(text);
    expect(root.querySelector("img")).not.toBeNull();
    await click("Read again");
    expect(fakes.captureDocument).toHaveBeenCalledOnce();
    expect(fakes.read).toHaveBeenCalledTimes(2);
  });

  it("goes back quietly when the person closes the dialog", async () => {
    const fakes = fakeClient();
    fakes.captureDocument.mockRejectedValueOnce(failure("media_cancelled"));
    open(fakes);
    await click("Read document");
    expect(root.querySelector(".pb-document [role=alert]")?.textContent).toBe("");
    expect(button("Read document")).toBeDefined();
  });

  it("can be stopped", async () => {
    const fakes = fakeClient();
    fakes.read.mockImplementation((_, options) => new Promise((_resolve, reject) => {
      options?.signal?.addEventListener("abort", () => { reject(failure("cancelled")); });
    }));
    open(fakes);
    await click("Read document");
    await click("Stop reading");
    expect(root.textContent).toContain("Please fill in the fields yourself");
    expect(root.querySelector(".pb-document [role=alert]")?.textContent).toBe("");
  });
});

describe("starter and preview", () => {
  it.each(["de", "en"] as const)("check a delivery note (%s) works in the preview", async (locale) => {
    const screens = starterScreens("document", { locale, model: "vision" });
    expect(validateScreens(screens)).toMatchObject({ ok: true });
    handle = renderApp(root, screens, { client: sampleClient(screens, { locale }), locale, editor: { onSelect: () => undefined } });
    await flush();
    root.querySelector<HTMLButtonElement>(".pb-document-start .pb-button-primary")?.click();
    await flush();
    expect(root.querySelector(".pb-finding-found")).not.toBeNull();
    expect(root.querySelector(".pb-badge")?.textContent).toBe(locale === "de" ? "Beispiel" : "Sample");
    expect(root.querySelector("img")).toBeNull();
  });
});

describe("the template for laboratory values", () => {
  it.each(["de", "en"] as const)("has no limits and says so (%s)", async (locale) => {
    const screens = starterScreens("lab", { locale, model: "vision" });
    expect(validateScreens(screens)).toMatchObject({ ok: true });
    handle = renderApp(root, screens, { client: sampleClient(screens, { locale }), locale, editor: { onSelect: () => undefined } });
    await flush();
    root.querySelector<HTMLButtonElement>(".pb-document-start .pb-button-primary")?.click();
    await flush();
    const panel = root.querySelector(".pb-finding");
    expect(panel?.querySelector("h1, h2, h3, h4")?.textContent).toContain(locale === "de" ? "nicht entscheidbar" : "not decidable");
    expect(panel?.textContent).toContain(locale === "de" ? "noch keine Grenzwerte" : "No limits are entered");
    expect(panel?.querySelector(".pb-tone-good")).toBeNull();
    expect((await axe.run(root)).violations).toEqual([]);
  });

  it.each(["de", "en"] as const)("the acceptance template marks its limits as examples and works in the preview (%s)", async (locale) => {
    const screens = starterScreens("acceptance", { locale, model: "vision" });
    expect(validateScreens(screens)).toMatchObject({ ok: true });
    const block = screens.screens[0]?.blocks.find((b) => b.type === "document");
    if (block?.type !== "document") throw new Error("no document block");
    expect(block.routes?.routes.map((r) => [r.tone, r.limits.length])).toEqual([["good", 13], ["good", 13], ["good", 13], ["warn", 13]]);
    expect(block.routes?.title).toContain(locale === "de" ? "Beispielwerte" : "example values");
    expect(block.routes?.routes[3]?.price).toContain(locale === "de" ? "Beispiel" : "Example");
    handle = renderApp(root, screens, { client: sampleClient(screens, { locale }), locale, editor: { onSelect: () => undefined } });
    await flush();
    expect(root.textContent).toContain(locale === "de" ? "erfundene Beispiele, keine gesetzlichen Werte" : "made-up examples, not legal values");
    root.querySelector<HTMLButtonElement>(".pb-document-start .pb-button-primary")?.click();
    await flush();
    const title = [...root.querySelectorAll(".pb-finding-title")].map((e) => e.textContent).join();
    expect(title).toContain(locale === "de" ? "Annahmeweg (Beispielwerte)" : "Acceptance route (example values)");
    expect((await axe.run(root)).violations).toEqual([]);
  });

  it("the acceptance template names the first route for a confirmed report", async () => {
    const screens = starterScreens("acceptance", { locale: "en", model: "vision" });
    const block = screens.screens[0]?.blocks.find((b) => b.type === "document");
    if (block?.type !== "document") throw new Error("no document block");
    const numbers: Record<string, number> = { arsenic: 8, lead: 120, cadmium: 0.4, chromium: 30, copper: 20, nickel: 25, mercury: 0.1, zinc: 90, pah: 1.2, eox: 0.5, hydrocarbons: 100, ph: 8.1, conductivity: 300 };
    const fields: DocumentReading["fields"] = Object.fromEntries(
      block.fields.map(({ column }) => [column, column in numbers ? { status: "read" as const, value: numbers[column] ?? null, inText: true } : { status: "read" as const, value: column.endsWith("_unit") ? (column === "conductivity_unit" ? "µS/cm" : "mg/kg") : column === "sampled_on" ? "2026-12-01" : "X-1", inText: true }]),
    );
    const fakes = fakeClient({ reading: { ...READING, pages: ["synthetic report"], fields, opinions: {} } });
    handle = renderApp(root, screens, { client: fakes.client, locale: "en" });
    await click("Read document");
    const panel = root.querySelector(".pb-finding")?.textContent ?? "";
    // Lead 120 is above the example limit of the first route and within the second.
    expect(root.querySelector(".pb-finding-title")?.textContent).toBe("Acceptance route (example values): Backfilling of the own pit");
    expect(panel).toContain("Recycling in the own plant not possible: Lead 120 mg/kg above 90 mg/kg");
    expect(panel).toContain("A qualified employee compares the values with the report and decides on acceptance.");
    await submit();
    expect(fakes.insert.mock.calls[0]?.[1]).toMatchObject({ result: "good", route: "Backfilling of the own pit" });
  });

  it("the delivery-note template takes the waste check when it is asked for", () => {
    const checksOf = (screens: ScreensV1) => screens.screens.flatMap((s) => s.blocks).flatMap((b) => (b.type === "document" ? (b.checks ?? []).map((c) => c.kind) : []));
    expect(checksOf(starterScreens("document"))).toEqual(["dangerous_goods"]);
    for (const locale of ["de", "en"] as const) {
      const both = starterScreens("document", { waste: true, locale });
      expect(validateScreens(both)).toMatchObject({ ok: true });
      expect(checksOf(both)).toEqual(["dangerous_goods", "hazardous_waste"]);
    }
  });
});

describe("a dictated or typed text", () => {
  const TEXT_BLOCK: Partial<DocumentBlock> = { input: "text", pageColumn: undefined as never };
  const words = "Number 4711, arrived on 3 December";
  const reading: DocumentReading = { ...READING, pages: [words] };
  const say = async (text: string): Promise<void> => {
    const box = root.querySelector("textarea");
    if (box === null) throw new Error("no text field");
    box.value = text;
    box.dispatchEvent(new Event("input", { bubbles: true }));
    await flush();
  };
  const start = (fakes: ReturnType<typeof fakeClient>, block: Partial<DocumentBlock>, screens: Partial<ScreensV1> = {}): void => {
    const made = JSON.parse(JSON.stringify({ ...app(block), ...screens })) as ScreensV1;
    expect(validateScreens(made)).toMatchObject({ ok: true });
    handle = renderApp(root, made, { client: fakes.client, locale: "en" });
  };

  it("becomes a draft the person checks, without a page and without a model for images", async () => {
    const fakes = fakeClient({ reading, imageModels: [] });
    start(fakes, TEXT_BLOCK);
    await flush();
    expect(root.textContent).not.toContain("cannot read images");
    expect((await axe.run(root)).violations).toEqual([]);
    await say(words);
    await submit();
    expect(fakes.read.mock.calls[0]?.[0]).toMatchObject({ model: "vision", text: words });
    expect(fakes.read.mock.calls[0]?.[0]).not.toHaveProperty("pages");
    expect(root.textContent).toContain("compare every field with your text");
    expect(root.querySelector("details")?.open).toBe(true);
    expect(fakes.insert).not.toHaveBeenCalled();
    await submit();
    const row = fakes.insert.mock.calls[0]?.[1] as Row;
    expect(row).toMatchObject({ number: "4711", full_text: words });
    expect(row).not.toHaveProperty("page");
    // The next text starts empty.
    expect(root.querySelector("textarea")?.value).toBe("");
  });

  it("does not leave \"being filled in\" in the live region once the fields are filled", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      let answer: (value: DocumentReading) => void = () => undefined;
      const fakes = fakeClient({ reading });
      fakes.read.mockImplementation(() => new Promise<DocumentReading>((resolve) => (answer = resolve)));
      start(fakes, TEXT_BLOCK);
      await flush();
      const region = (): string => root.querySelector(".pb-visually-hidden[role=status]")?.textContent ?? "missing";
      await say(words);
      await submit();
      await vi.advanceTimersByTimeAsync(100);
      expect(region()).toBe("The fields are being filled in …");
      answer(reading);
      await flush();
      await vi.advanceTimersByTimeAsync(100);
      expect(root.textContent).toContain("compare every field with your text");
      // The findings take its place, and they are said once, then gone; the live region stays.
      expect(region()).toBe("Dangerous goods: no indication found.");
      await vi.advanceTimersByTimeAsync(10_000);
      expect(region()).toBe("");
      expect(root.querySelector(".pb-visually-hidden[role=status]")?.getAttribute("aria-live")).toBe("polite");
    } finally {
      vi.useRealTimers();
    }
  });

  it("takes dictated words into the text and reads nothing by itself", async () => {
    const fakes = fakeClient({ reading });
    const listen = vi.fn(() => Promise.resolve({ text: "arrived today" }));
    (fakes.client.media as unknown as { listen: unknown }).listen = listen;
    start(fakes, TEXT_BLOCK, { voice: { dictation: true } });
    await flush();
    await say("Number 4711");
    await click("Dictate");
    expect(root.querySelector("textarea")?.value).toBe("Number 4711 arrived today");
    expect(fakes.read).not.toHaveBeenCalled();
  });

  it("asks for a text first and keeps it when reading fails", async () => {
    const fakes = fakeClient({ reading: failure("unavailable", "gateway.document_failed") });
    start(fakes, TEXT_BLOCK);
    await submit();
    expect(fakes.read).not.toHaveBeenCalled();
    expect(root.querySelector(".pb-document [role=alert]")?.textContent).toContain("say or write something");
    await say(words);
    await submit();
    expect(root.querySelector("details")?.textContent).toContain(words);
    expect(root.querySelector(".pb-document-lead")?.textContent).toContain("could not be read");
    await click("Read again");
    expect(fakes.read.mock.calls[1]?.[0]).toMatchObject({ text: words });
  });

  it("says plainly that the model may not read the dictated text, instead of falling back quietly", async () => {
    const fakes = fakeClient({ reading: failure("data_class", "gateway.ifc_llm_label") });
    start(fakes, TEXT_BLOCK);
    await say(words);
    await submit();
    const lead = root.querySelector(".pb-document-lead")?.textContent ?? "";
    expect(lead).toBe("The model of this app may not read data of this kind. Please fill in the fields yourself.");
    expect(root.querySelector("details")?.textContent).toContain(words);
  });

  it("stands next to the pages when the app allows both", async () => {
    const fakes = fakeClient({ reading });
    start(fakes, { input: "both" });
    await flush();
    expect(button("Read document")).toBeDefined();
    await say(words);
    await click("Read document");
    expect(fakes.read.mock.calls[0]?.[0]).toMatchObject({ pages: IDS });
  });
});

describe("two checks and the customer's limits", () => {
  const BOTH: Partial<DocumentBlock> = {
    fields: [{ column: "number" }, { column: "weight", unitColumn: "unit" }, { column: "unit" }],
    checks: [{ kind: "dangerous_goods" }, { kind: "hazardous_waste", resultColumn: "result", signsColumn: "signs" }],
    limits: {
      title: "Acceptance",
      rules: [
        { field: "weight", op: "gt", value: 10.125, unit: "mg/kg", tone: "bad", text: "Too much" },
        { field: "weight", op: "lte", value: 10.125, unit: "mg/kg", tone: "good", text: "Fine" },
      ],
      resultColumn: "light",
      reasonColumn: "reasons",
    },
  };
  const screens = (): ScreensV1 => {
    const made = app(BOTH);
    made.tables?.[0]?.columns.push({ name: "unit", label: "Unit", type: "text" }, { name: "light", type: "choice", options: ["good", "warn", "bad", "undecided"] }, { name: "reasons", type: "longtext" });
    return made;
  };
  const titles = (): string[] => [...root.querySelectorAll(".pb-finding-title")].map((e) => e.textContent);

  it("answers each question on its own, follows corrections and stores the results", async () => {
    const text = "AVV 17 06 05 building material\nLead 12.5 mg/kg";
    const fakes = fakeClient({ reading: { ...READING, pages: [text], opinions: { dangerous_goods: "no", hazardous_waste: "no" } } });
    expect(validateScreens(screens())).toMatchObject({ ok: true });
    handle = renderApp(root, screens(), { client: fakes.client, locale: "en" });
    await click("Read document");
    expect(fakes.read.mock.calls[0]?.[0].checks).toEqual(["dangerous_goods", "hazardous_waste"]);
    expect(titles()).toEqual(["Dangerous goods: no indication found", "Hazardous waste: signs found", "Acceptance: not decidable"]);
    expect(root.textContent).toContain("always has an asterisk; it is missing here (17 06 05)");
    expect(root.textContent).toContain("Value missing: Weight greater than 10.125 mg/kg");
    await type("Weight", "9");
    expect(titles()[2]).toBe("Acceptance: not decidable");
    await type("Unit", "g/kg");
    expect(root.textContent).toContain("Other unit than in the rule");
    expect(root.querySelector(".pb-finding .pb-tone-good")).toBeNull();
    const heed = (): string => root.querySelector(".pb-finding-heed ul")?.textContent ?? "";
    expect(heed()).toBe("Hazardous waste: signs foundAcceptance: not decidable");
    expect(root.querySelectorAll(".pb-finding-line")).toHaveLength(3);
    await type("Unit", "mg/kg");
    expect(titles()[2]).toBe("Acceptance: within the limits");
    expect(heed()).toBe("Hazardous waste: signs found");
    await type("Weight", "12.5");
    expect(titles()[2]).toBe("Acceptance: not within the limits");
    expect((await axe.run(root)).violations).toEqual([]);
    await submit();
    expect(fakes.insert.mock.calls[0]?.[1]).toMatchObject({ result: "found", light: "bad", reasons: "Too much (Weight greater than 10.125 mg/kg)" });
  });

  it("waits for a person when the text does not confirm a value", async () => {
    const fields = { weight: { status: "read" as const, value: 2.35, inText: false }, unit: { status: "read" as const, value: "mg/kg", inText: true } };
    const fakes = fakeClient({ reading: { ...READING, pages: ["Lead 2.350 mg/kg, pH 8,0"], fields } });
    handle = renderApp(root, screens(), { client: fakes.client, locale: "en" });
    await click("Read document");
    expect(titles()[2]).toBe("Acceptance: not decidable");
    expect(root.textContent).toContain("Value not confirmed yet: Weight greater than 10.125 mg/kg");
    expect((await axe.run(root)).violations).toEqual([]);
    await click("Value is right");
    expect(titles()[2]).toBe("Acceptance: within the limits");
    expect(document.activeElement?.id).toBe([...root.querySelectorAll("label")].find((l) => l.textContent.startsWith("Weight"))?.htmlFor);
    expect(root.textContent).not.toContain("Value is right");
  });

  /** A yes/no and a choice the copied text says nothing about, and a rule for each. */
  function unproven(rules: readonly LimitRule[]): ReturnType<typeof renderApp> {
    const base = screens();
    const table = base.tables?.[0];
    const block = base.screens[0]?.blocks[0];
    if (table === undefined || block?.type !== "document") throw new Error("the app has changed");
    const columns = [...table.columns, { name: "clean", label: "Clean", type: "boolean" as const }, { name: "kind", label: "Kind", type: "choice" as const, options: ["soil", "rubble"] }];
    const doc = { ...base, tables: [{ ...table, columns }], screens: [{ ...base.screens[0], blocks: [{ ...block, fields: [...block.fields, { column: "clean" }, { column: "kind" }], limits: { title: "Acceptance", rules } }] }] } as ScreensV1;
    expect(validateScreens(doc)).toMatchObject({ ok: true });
    const fields = { clean: { status: "read" as const, value: true, inText: null }, kind: { status: "read" as const, value: "soil", inText: null } };
    return renderApp(root, doc, { client: fakeClient({ reading: { ...READING, fields } }).client, locale: "en" });
  }

  it.each([
    [{ field: "clean", op: "eq", value: true, tone: "good", text: "Clean" }, "Clean"],
    [{ field: "kind", op: "eq", value: "soil", tone: "good", text: "Soil" }, "Kind"],
  ] as const)("gives no green light for a yes/no or a choice nobody has confirmed (%#)", async (rule, label) => {
    handle = unproven([rule]);
    await click("Read document");
    expect(titles().at(-1)).toBe("Acceptance: not decidable");
    expect(root.textContent).toContain("Value not confirmed yet");
    expect(root.textContent).toContain("The app cannot tell from the text whether this value is right.");
    // One button: the other field has no limit, so nobody is asked about it.
    const buttons = [...root.querySelectorAll("button")].filter((b) => b.textContent.trim() === "Value is right");
    expect(buttons.map((b) => b.getAttribute("aria-label"))).toEqual([`Value is right: ${label}`]);
    expect((await axe.run(root)).violations).toEqual([]);
    await click("Value is right");
    expect(titles().at(-1)).toBe("Acceptance: within the limits");
  });

  it("takes a changed yes/no as confirmed and asks nothing without a rule for it", async () => {
    handle = unproven([{ field: "clean", op: "eq", value: false, tone: "bad", text: "Not clean" }]);
    await click("Read document");
    expect(titles().at(-1)).toBe("Acceptance: not decidable");
    handle.destroy();
    handle = unproven([]);
    await click("Read document");
    expect(root.textContent).not.toContain("Value is right");
  });
});

describe("acceptance routes (ADR-0112)", () => {
  const ROUTED: ScreensV1 = {
    version: 1,
    tables: [
      {
        name: "lots",
        columns: [
          { name: "sample", label: "Sample", type: "text" },
          { name: "lead", label: "Lead", type: "decimal" },
          { name: "lead_unit", label: "Unit of lead", type: "text" },
          { name: "zinc", label: "Zinc", type: "decimal" },
          { name: "zinc_unit", label: "Unit of zinc", type: "text" },
          { name: "ph", label: "pH", type: "decimal" },
          { name: "result", type: "choice", options: ["good", "warn", "bad", "undecided"] },
          { name: "route", type: "text" },
          { name: "reasons", type: "longtext" },
        ],
      },
    ],
    screens: [
      {
        id: "main",
        title: "Lots",
        blocks: [
          {
            id: "lot",
            type: "document",
            model: "vision",
            table: "lots",
            fields: [{ column: "sample" }, { column: "lead", unitColumn: "lead_unit" }, { column: "lead_unit" }, { column: "zinc", unitColumn: "zinc_unit" }, { column: "zinc_unit" }, { column: "ph" }],
            routes: {
              routes: [
                { name: "Recycling", tone: "good", limits: [{ field: "lead", max: 100, unit: "mg/kg" }, { field: "zinc", max: 300, unit: "mg/kg" }, { field: "ph", min: 6, max: 12 }] },
                { name: "Backfilling", tone: "good", limits: [{ field: "lead", max: 200, unit: "mg/kg" }, { field: "zinc", max: 600, unit: "mg/kg" }, { field: "ph", min: 5.5, max: 12 }] },
                { name: "Other landfill", tone: "warn", price: "45 EUR/t", limits: [{ field: "lead", max: 1000, unit: "mg/kg" }, { field: "zinc", max: 3000, unit: "mg/kg" }] },
              ],
              resultColumn: "result",
              routeColumn: "route",
              reasonColumn: "reasons",
            },
          },
        ],
      },
    ],
  };
  const LAB: DocumentReading = {
    pages: ["Sample S-1\nLead 150 mg/kg\nZinc 2.350 mg/kg\npH 8"],
    complete: true,
    fields: {
      sample: { status: "read", value: "S-1", inText: true },
      lead: { status: "read", value: 150, inText: true },
      lead_unit: { status: "read", value: "mg/kg", inText: true },
      zinc: { status: "read", value: 2.35, inText: false },
      zinc_unit: { status: "read", value: "mg/kg", inText: true },
      ph: { status: "read", value: 8, inText: true },
    },
    opinions: {},
    model: "vision",
  };
  const title = (): string => root.querySelector(".pb-finding-title")?.textContent ?? "";
  const panel = (): string => root.querySelector(".pb-finding")?.textContent ?? "";

  it("names the first route that fits, waits for confirmed values and stores the result", async () => {
    expect(validateScreens(ROUTED)).toMatchObject({ ok: true });
    const fakes = fakeClient({ reading: LAB });
    handle = renderApp(root, ROUTED, { client: fakes.client, locale: "en" });
    await click("Read document");
    // Lead rules recycling out; zinc is not confirmed, so backfilling stays open and nothing later is named.
    expect(title()).toBe("Acceptance routes: not decidable");
    expect(panel()).toContain("Recycling not possible: Lead 150 mg/kg above 100 mg/kg");
    expect(panel()).toContain("Backfilling cannot be decided yet.");
    expect(panel()).toContain("Value not confirmed yet: Zinc at most 600 mg/kg");
    expect(panel()).toContain("Missing or not confirmed: Zinc");
    expect(panel()).not.toContain("Other landfill");
    expect(panel()).toContain("Nothing is accepted automatically.");
    expect(root.querySelector(".pb-finding .pb-tone-good")).toBeNull();
    expect((await axe.run(root)).violations).toEqual([]);
    await click("Value is right");
    expect(title()).toBe("Acceptance routes: Backfilling");
    expect(panel()).toContain("Backfilling: every limit holds.");
    expect(panel()).toContain("Values that decide: Lead 150 mg/kg, limit at most 200 mg/kg");
    // Even an own route is only a proposal: it stays in the note next to the button.
    expect(root.querySelector(".pb-finding-heed")?.textContent).toContain("Acceptance routes: Backfilling");
    await type("Lead", "500");
    expect(title()).toBe("Acceptance routes: Other landfill");
    expect(panel()).toContain("Price: 45 EUR/t");
    expect(root.querySelector(".pb-finding .pb-tone-warn")).not.toBeNull();
    await type("Lead", "5000");
    expect(title()).toBe("Acceptance routes: no route fits");
    await type("pH", "5");
    expect(panel()).toContain("Recycling not possible: Lead 5,000 mg/kg above 100 mg/kg; pH 5 below 6");
    await type("pH", "8");
    await type("Lead", "150");
    await type("Unit of lead", "µg/kg");
    expect(title()).toBe("Acceptance routes: not decidable");
    expect(panel()).toContain("Other unit than in the rule: Lead at most 100 mg/kg");
    await type("Unit of lead", "mg/kg");
    expect((await axe.run(root)).violations).toEqual([]);
    await submit();
    const saved = fakes.insert.mock.calls[0]?.[1] as Row;
    expect(saved).toMatchObject({ lead: 150, zinc: 2.35, result: "good", route: "Backfilling" });
    expect(typeof saved["reasons"] === "string" ? saved["reasons"].split("\n") : saved["reasons"]).toEqual(["Recycling not possible: Lead 150 mg/kg above 100 mg/kg", "Backfilling: every limit holds.", "Values that decide: Lead 150 mg/kg, limit at most 200 mg/kg"]);
  });

  it("reads a report of forty parameters with shared unit fields", async () => {
    const numbers = Array.from({ length: 40 }, (_, i) => `p${String(i + 1)}`);
    const unitOf = (i: number): string | undefined => (i < 30 ? "unit_solid" : i < 38 ? "unit_eluate" : i === 38 ? "unit_cond" : undefined);
    const units: Record<string, string> = { unit_solid: "mg/kg", unit_eluate: "µg/l", unit_cond: "µS/cm" };
    const header = ["report_no", "sample", "material", "laboratory", "sampled_on"];
    const limitsOf = (max: number) => numbers.map((field, i) => {
      const holder = unitOf(i);
      return holder === undefined ? { field, min: 5, max: 13 } : { field, max, unit: units[holder] ?? "" };
    });
    const long: ScreensV1 = {
      version: 1,
      tables: [
        {
          name: "reports",
          columns: [
            ...header.map((name) => ({ name, type: name === "sampled_on" ? ("date" as const) : ("text" as const) })),
            ...numbers.map((name, i) => ({ name, label: `Parameter ${String(i + 1)}`, type: "decimal" as const })),
            ...Object.keys(units).map((name) => ({ name, label: name, type: "text" as const })),
            { name: "result", type: "choice", options: ["good", "warn", "bad", "undecided"] },
            { name: "route", type: "text" },
            { name: "reasons", type: "longtext" },
            { name: "full_text", type: "longtext" },
            { name: "page", type: "photo" },
          ],
        },
      ],
      screens: [
        {
          id: "main",
          title: "Reports",
          blocks: [
            {
              id: "report",
              type: "document",
              model: "vision",
              table: "reports",
              fields: [...header.map((column) => ({ column })), ...numbers.map((column, i) => ({ column, ...(unitOf(i) === undefined ? {} : { unitColumn: unitOf(i) }) })), ...Object.keys(units).map((column) => ({ column }))],
              pageColumn: "page",
              textColumn: "full_text",
              routes: { routes: [{ name: "First", tone: "good", limits: limitsOf(10) }, { name: "Second", tone: "warn", limits: limitsOf(100) }], resultColumn: "result", routeColumn: "route", reasonColumn: "reasons" },
            },
          ],
        },
      ],
    };
    expect(validateScreens(long)).toMatchObject({ ok: true });
    const fields: DocumentReading["fields"] = {
      ...Object.fromEntries(header.map((name) => [name, { status: "read" as const, value: name === "sampled_on" ? "2026-12-01" : "X", inText: true }])),
      ...Object.fromEntries(numbers.map((name, i) => [name, { status: "read" as const, value: i === 6 ? 50 : i === 39 ? 8 : 5, inText: true }])),
      ...Object.fromEntries(Object.entries(units).map(([name, unit]) => [name, { status: "read" as const, value: unit, inText: name !== "unit_solid" }])),
    };
    const fakes = fakeClient({ reading: { ...LAB, pages: ["synthetic report of forty values"], fields } });
    handle = renderApp(root, long, { client: fakes.client, locale: "en" });
    await click("Read document");
    expect(fakes.read.mock.calls[0]?.[0].fields).toHaveLength(48);
    // The shared unit of thirty values is not confirmed: no route, not even the one parameter 7 would rule out.
    expect(title()).toBe("Acceptance routes: not decidable");
    expect(panel()).toContain("First cannot be decided yet.");
    expect(panel()).toContain("Value not confirmed yet: Parameter 7 at most 10 mg/kg");
    await click("Value is right");
    expect(title()).toBe("Acceptance routes: Second");
    expect(panel()).toContain("First not possible: Parameter 7 50 mg/kg above 10 mg/kg");
    await submit();
    expect(fakes.insert.mock.calls[0]?.[1]).toMatchObject({ result: "warn", route: "Second", p7: 50, unit_solid: "mg/kg" });
  });

  it("stores no route and an open result while a value is missing", async () => {
    const fakes = fakeClient({ reading: { ...LAB, fields: { ...LAB.fields, ph: { status: "not_read", value: null, inText: null } } } });
    handle = renderApp(root, ROUTED, { client: fakes.client, locale: "de" });
    await click("Dokument auslesen");
    expect(title()).toBe("Annahmewege: nicht entscheidbar");
    expect(panel()).toContain("Fehlt oder nicht bestätigt: Zinc, pH");
    expect(panel()).toContain("Eine fachkundige Person vergleicht die Werte mit dem Bericht und entscheidet über die Annahme.");
    await submit();
    const saved = fakes.insert.mock.calls[0]?.[1] as Row;
    expect(saved["result"]).toBe("undecided");
    expect(saved["route"]).toBeUndefined();
  });
});

describe("handing a checked document over (ADR-0104)", () => {
  const PROCESS: Partial<DocumentBlock> = {
    morePageColumns: ["page_2"],
    process: { target: "delivery-note", fields: [{ name: "note_no", column: "number" }, { name: "dangerous", column: "result" }], link: "note" },
  };
  const ROW = "22222222-2222-4222-8222-222222222222";
  type Insert = StudioClient["store"]["insert"];
  type Submit = StudioClient["flow"]["submit"];

  let root: HTMLElement;
  let handle: AppHandle | undefined;
  beforeEach(() => {
    root = document.createElement("div");
    document.body.replaceChildren(root);
  });
  afterEach(() => {
    handle?.destroy();
  });

  async function reviewing(insert: Insert, submit: Submit = () => Promise.resolve({ status: "started", runId: "7" })) {
    const screens = app(PROCESS);
    const [notes] = screens.tables ?? [];
    notes?.columns.push({ name: "page_2", type: "photo" });
    const base = sampleClient(screens, { locale: "en" });
    const fakes = { insert: vi.fn(insert), submit: vi.fn(submit), update: vi.fn<StudioClient["store"]["update"]>(() => Promise.resolve({ count: 1 })) };
    const client: StudioClient = {
      ...base,
      app: { info: () => Promise.resolve({ slug: "a", name: "A", version: "1", status: "team", imageModels: ["vision"] }) },
      documents: { read: () => Promise.resolve(READING) },
      media: { ...base.media, captureDocument: () => Promise.resolve({ pages: IDS.map((attachmentId) => ({ attachmentId, width: 1, height: 1, bytes: 1, mime: "image/jpeg" as const })) }) },
      store: { ...base.store, insert: fakes.insert, update: fakes.update },
      flow: { ...base.flow, submit: fakes.submit },
    };
    handle = renderApp(root, screens, { client, locale: "en" });
    await flush();
    await press("Read document");
    return fakes;
  }
  const press = async (name: string): Promise<void> => {
    const button = [...root.querySelectorAll("button")].find((b) => b.textContent.trim() === name);
    if (button === undefined) throw new Error(`no button ${name}`);
    button.click();
    await flush();
    await flush();
  };
  const HAND_OVER = "Checked, save and hand over";

  it("saves the entry with every page and starts the process in one step", async () => {
    const { insert } = await reviewing(() => Promise.resolve({ ids: [ROW], process: { status: "started", runId: "7" } }));
    await press(HAND_OVER);
    const [table, row, options] = insert.mock.calls[0] ?? [];
    expect(table).toBe("notes");
    expect(row).toMatchObject({ number: "4711", result: "found", page: IDS[0], page_2: IDS[1] });
    expect(options?.process).toMatchObject({ target: "delivery-note", fields: { note_no: "number", dangerous: "result" }, link: { field: "note", screen: "main" } });
    expect(root.textContent).toContain("Saved and handed over. Run number: 7.");
  });

  it("has saved and sent nothing when the person declines", async () => {
    await reviewing(() => Promise.reject(failure("confirmation_required")));
    await press(HAND_OVER);
    expect(root.querySelector('[role="alert"]')?.textContent).toContain("Nothing was saved and nothing was sent");
    expect(root.querySelector("form")).not.toBeNull();
  });

  it("sends the same entry again after a lost answer, never a second one", async () => {
    let lost = true;
    const { insert } = await reviewing(() => {
      if (!lost) return Promise.resolve({ ids: [ROW], process: { status: "started", runId: "7" } });
      lost = false;
      return Promise.reject(failure("transport_error"));
    });
    const confirm = (): HTMLButtonElement | undefined => [...root.querySelectorAll("button")].find((b) => b.textContent === "Value is right");
    expect(confirm()?.disabled).toBe(false);
    await press(HAND_OVER);
    // The entry is on its way as it was: nothing on the page may read differently now.
    expect(confirm()?.disabled).toBe(true);
    await press("Check again");
    expect(insert).toHaveBeenCalledTimes(2);
    expect(insert.mock.calls[1]).toEqual(insert.mock.calls[0]);
  });

  it("corrects the saved entry when the process refuses a field", async () => {
    const { insert, update, submit } = await reviewing(() => Promise.resolve({ ids: [ROW], process: { status: "open", code: "invalid_params", messageKey: "gateway.flow_input_invalid", fields: [{ field: "note_no", rule: "required" }] } }));
    await press(HAND_OVER);
    expect(root.querySelector(".pb-field-error")).not.toBeNull();
    await press(HAND_OVER);
    expect(insert).toHaveBeenCalledTimes(1);
    expect(update.mock.calls[0]?.slice(0, 2)).toEqual(["notes", { id: ROW }]);
    expect(submit).toHaveBeenCalledTimes(1);
    expect(root.textContent).toContain("Saved and handed over");
  });

  it("keeps a saved entry that could not be handed over within reach", async () => {
    const { submit } = await reviewing(() => Promise.resolve({ ids: [ROW], process: { status: "open", code: "unavailable", messageKey: "gateway.flow_target_missing" } }));
    await press(HAND_OVER);
    expect(root.textContent).toContain("The process is not set up yet");
    await press("Hand over now");
    expect(submit.mock.calls[0]?.slice(0, 2)).toEqual(["notes", ROW]);
  });

  it("the template offers it, with a list of the notes and their state", () => {
    const screens = starterScreens("document", { locale: "en", handOver: true });
    expect(validateScreens(screens)).toMatchObject({ ok: true });
    expect(screens.screens.flatMap((s) => s.blocks).find((b) => b.type === "requests")).toMatchObject({ table: "delivery_notes", target: "delivery-note" });
    expect(starterScreens("document", { locale: "en" }).screens.flatMap((s) => s.blocks).some((b) => b.type === "requests")).toBe(false);
  });
});
