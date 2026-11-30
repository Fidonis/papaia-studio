/** Tool sources and the documents, page and ask blocks (ADR-0070). */
import type { JsonObject, StudioClient } from "@papaia-studio/sdk";
import axe from "axe-core";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { deriveManifestSpec } from "../src/derive.js";
import { renderApp, type AppHandle } from "../src/render/app.js";
import { toolRows } from "../src/render/hub.js";
import { citations, fieldText, paragraphs, safeLink } from "../src/render/knowledge.js";
import { sampleClient } from "../src/sample.js";
import type { ScreensV1 } from "../src/types.js";
import { validateScreens } from "../src/validate.js";
import { flush, referenceValidators } from "./helpers.js";

const SCREENS: ScreensV1 = {
  version: 1,
  sources: {
    search: { kind: "tool", connector: "dms", tool: "search_documents", args: { limit: 20 }, rows: "results" },
    handbook: { kind: "tool", connector: "wiki", tool: "get_page", args: { title: "Handbook" } },
    answer: { kind: "tool", connector: "dms", tool: "ask_documents" },
    unused: { kind: "tool", connector: "crm", tool: "list_contacts" },
  },
  screens: [
    {
      id: "main",
      title: "Knowledge",
      blocks: [
        { id: "docs", type: "documents", source: "search", titleField: "title", textField: "snippet", dateField: "created", linkField: "url", searchArg: "query" },
        { id: "handbook", type: "page", source: "handbook", titleField: "title", field: "text", width: "half" },
        { id: "ask", type: "ask", source: "answer", questionArg: "question", answerField: "answer", citationsField: "sources", width: "half" },
      ],
    },
  ],
};

type Call = [string, string, JsonObject | undefined];

function client(): { client: StudioClient; calls: Call[]; openLink: ReturnType<typeof vi.fn> } {
  const calls: Call[] = [];
  const base = sampleClient(SCREENS);
  const openLink = vi.fn(() => Promise.resolve(true));
  const call = (connector: string, tool: string, args?: JsonObject): Promise<unknown> => {
    calls.push([connector, tool, args]);
    if (tool === "search_documents") {
      const query = args?.["query"];
      return Promise.resolve({
        results:
          query === "nothing"
            ? []
            : [
                { title: query === undefined ? "Invoice 4711" : `Hit for ${typeof query === "string" ? query : ""}`, snippet: "<b>Total</b> 120 EUR", created: "2026-11-02", url: "https://dms.example/d/1" },
                { title: "Unsafe", url: "javascript:alert(1)" },
              ],
      });
    }
    if (tool === "get_page") return Promise.resolve({ title: "Handbook", text: "First paragraph.\n\nSecond <i>one</i>." });
    if (tool === "ask_documents") return Promise.resolve({ answer: "The total is 120 EUR.", sources: [{ title: "Invoice 4711" }, "Order 12", { id: 3 }] });
    return Promise.reject(new Error("unexpected tool"));
  };
  return { client: { ...base, data: { ...base.data, call: call as StudioClient["data"]["call"] }, ui: { ...base.ui, openLink } }, calls, openLink };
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

function block(id: string): HTMLElement {
  const element = root.querySelector<HTMLElement>(`[data-block-id="${id}"]`);
  if (element === null) throw new Error(`block ${id} not rendered`);
  return element;
}

describe("tool sources", () => {
  it("validate against the contract and derive one read permission per connector", () => {
    expect(validateScreens(SCREENS)).toMatchObject({ ok: true });
    expect(referenceValidators().screens(SCREENS)).toBe(true);
    const derived = deriveManifestSpec(SCREENS);
    expect(derived.permissions).toEqual([
      { kind: "tool", connector: "dms", tools: ["ask_documents", "search_documents"] },
      { kind: "tool", connector: "wiki", tools: ["get_page"] },
    ]);
    expect(referenceValidators().spec({ permissions: derived.permissions })).toEqual([]);
  });

  it("refuse input to views and tables, and arguments that are not fixed values", () => {
    const onView: ScreensV1 = {
      version: 1,
      sources: { stock: { kind: "view", view: "stock" } },
      screens: [{ id: "a", title: "A", blocks: [{ id: "ask", type: "ask", source: "stock", questionArg: "q", answerField: "a" }, { id: "d", type: "documents", source: "stock", titleField: "name", searchArg: "q" }] }],
    };
    const result = validateScreens(onView);
    expect(result.ok).toBe(false);
    expect(result.ok ? [] : result.errors.map((e) => e.path)).toEqual(["/screens/0/blocks/0/source", "/screens/0/blocks/1/searchArg"]);
    const claimArg = { ...SCREENS, sources: { ...SCREENS.sources, search: { kind: "tool", connector: "dms", tool: "search_documents", args: { user: { from_claim: "sub" } } } } };
    expect(validateScreens(claimArg).ok).toBe(false);
    expect(referenceValidators().screens(claimArg)).toBe(false);
  });

  it("read rows from a path, a rows list or a single object", () => {
    expect(toolRows({ results: [{ a: 1 }, "junk"] }, "results")).toEqual([{ a: 1 }]);
    expect(toolRows({ data: { items: [{ a: 2 }] } }, "data.items")).toEqual([{ a: 2 }]);
    expect(toolRows({ rows: [{ a: 3 }] })).toEqual([{ a: 3 }]);
    expect(toolRows({ title: "x" })).toEqual([{ title: "x" }]);
    expect(toolRows("text")).toEqual([]);
    expect(toolRows({ results: 4 }, "results")).toEqual([]);
    expect(toolRows({}, "__proto__.x")).toEqual([]);
  });

  it("helpers show text only and offer https links only", () => {
    expect(fieldText({ a: 1, b: { x: 1 } }, "a")).toBe("1");
    expect(fieldText({ b: { x: 1 } }, "b")).toBe("");
    expect(paragraphs("a\n\n\n b ")).toEqual(["a", "b"]);
    expect(safeLink("https://x.example/a")).toBe("https://x.example/a");
    expect(safeLink("http://x.example")).toBeUndefined();
    expect(safeLink("javascript:alert(1)")).toBeUndefined();
    expect(citations({ s: ["a", { title: "b" }, { name: "c" }, 3] }, "s")).toEqual(["a", "b", "c"]);
  });
});

describe("documents, page and ask blocks", () => {
  it("call tools through the SDK with fixed arguments and render plain text", async () => {
    const fake = client();
    handle = renderApp(root, SCREENS, { client: fake.client, locale: "en" });
    await flush();
    expect(fake.calls).toContainEqual(["dms", "search_documents", { limit: 20 }]);
    expect(fake.calls).toContainEqual(["wiki", "get_page", { title: "Handbook" }]);
    expect(fake.calls.some(([, tool]) => tool === "list_contacts" || tool === "ask_documents")).toBe(false);

    const docs = block("docs");
    expect(docs.textContent).toContain("Invoice 4711");
    expect(docs.textContent).toContain("<b>Total</b> 120 EUR");
    expect(docs.querySelector("b")).toBeNull();
    const links = [...docs.querySelectorAll("button.pb-link")];
    expect(links.map((b) => b.textContent)).toEqual(["Invoice 4711"]);
    (links[0] as HTMLButtonElement).click();
    expect(fake.openLink).toHaveBeenCalledWith("https://dms.example/d/1");

    const page = block("handbook");
    expect(page.querySelector("h2")?.textContent).toBe("Handbook");
    expect([...page.querySelectorAll("p")].map((p) => p.textContent)).toEqual(["First paragraph.", "Second <i>one</i>."]);
    expect(page.querySelector("i")).toBeNull();
  });

  it("search passes the text as the declared argument; fixed arguments win", async () => {
    const fake = client();
    handle = renderApp(root, SCREENS, { client: fake.client, locale: "en" });
    await flush();
    const input = block("docs").querySelector<HTMLInputElement>("input[type=search]");
    if (input === null) throw new Error("no search field");
    input.value = "tax";
    input.dispatchEvent(new Event("input", { bubbles: true }));
    await flush();
    block("docs").querySelector("form")?.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true }));
    await flush();
    expect(fake.calls).toContainEqual(["dms", "search_documents", { query: "tax", limit: 20 }]);
    expect(block("docs").textContent).toContain("Hit for tax");
    input.value = "nothing";
    input.dispatchEvent(new Event("input", { bubbles: true }));
    await flush();
    block("docs").querySelector("form")?.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true }));
    await flush();
    expect(block("docs").textContent).toContain("No entries match your search.");
  });

  it("ask sends the question only on submit and shows the answer with its sources", async () => {
    const fake = client();
    handle = renderApp(root, SCREENS, { client: fake.client, locale: "de" });
    await flush();
    const ask = block("ask");
    const area = ask.querySelector("textarea");
    if (area === null) throw new Error("no question field");
    ask.querySelector("form")?.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true }));
    await flush();
    expect(fake.calls.some(([, tool]) => tool === "ask_documents")).toBe(false);
    area.value = "Wie hoch ist die Summe?";
    area.dispatchEvent(new Event("input", { bubbles: true }));
    await flush();
    ask.querySelector("form")?.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true }));
    await flush();
    expect(fake.calls).toContainEqual(["dms", "ask_documents", { question: "Wie hoch ist die Summe?" }]);
    expect(ask.textContent).toContain("The total is 120 EUR.");
    expect([...ask.querySelectorAll(".pb-citations li")].map((li) => li.textContent)).toEqual(["Invoice 4711", "Order 12"]);
    expect(ask.textContent).toContain("Quellen");
  });

  it("a refused call shows a plain message", async () => {
    const fake = client();
    const refused = Object.assign(new Error("no"), { code: "source_missing" });
    fake.client.data.call = (() => Promise.reject(refused));
    handle = renderApp(root, SCREENS, { client: fake.client, locale: "en" });
    await flush();
    expect(block("handbook").querySelector("[role=alert]")?.textContent).toContain("could not be loaded");
  });

  it("has no axe violations", async () => {
    handle = renderApp(root, SCREENS, { client: client().client, locale: "en" });
    await flush();
    const result = await axe.run(root, { rules: { "color-contrast": { enabled: false } } });
    expect(result.violations.map((v) => v.id)).toEqual([]);
  });
});
