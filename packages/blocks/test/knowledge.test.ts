/** Tool sources and the documents, page and ask blocks (ADR-0070). */
import type { JsonObject, StudioClient } from "@papaia-studio/sdk";
import axe from "axe-core";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { deriveManifestSpec } from "../src/derive.js";
import { renderApp, type AppHandle } from "../src/render/app.js";
import { toolRows } from "../src/render/hub.js";
import { citations, fieldText, paragraphs, safeLink } from "../src/render/knowledge.js";
import { sampleClient } from "../src/sample.js";
import { starterScreens } from "../src/starters.js";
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

describe("a question nobody could answer (ADR-0115)", () => {
  const HELP: ScreensV1 = {
    version: 1,
    sources: { help: { kind: "tool", connector: "wiki", tool: "answer_question" } },
    tables: [
      {
        name: "questions",
        class: "internal",
        columns: [
          { name: "question", type: "longtext", required: true },
          { name: "answered_at", type: "datetime" },
        ],
        assignment: { steps: [{ label: "Answer written down", column: "answered_at" }] },
      },
    ],
    screens: [{ id: "ask", title: "Ask", blocks: [{ id: "help", type: "ask", source: "help", questionArg: "question", answerField: "answer", citationsField: "sources", unanswered: { table: "questions", column: "question" } }] }],
  };

  function helpClient(answer: string): { client: StudioClient; inserts: unknown[][] } {
    const base = sampleClient(HELP);
    const inserts: unknown[][] = [];
    const insert = ((table: string, rows: unknown) => {
      inserts.push([table, rows]);
      return Promise.resolve({ ids: ["q-1"] });
    }) as StudioClient["store"]["insert"];
    const call = (() => Promise.resolve({ answer, sources: answer === "" ? [] : ["Wiki: Weighing"] })) as StudioClient["data"]["call"];
    return { client: { ...base, data: { ...base.data, call }, store: { ...base.store, insert } }, inserts };
  }

  async function ask(question: string, id = "help"): Promise<HTMLElement> {
    await flush();
    const box = block(id);
    const area = box.querySelector("textarea");
    if (area === null) throw new Error("no question field");
    area.value = question;
    area.dispatchEvent(new Event("input", { bubbles: true }));
    await flush();
    box.querySelector("form")?.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true }));
    await flush();
    return box;
  }

  it("validates, and puts the table into the store permission", () => {
    expect(validateScreens(HELP)).toMatchObject({ ok: true });
    expect(referenceValidators().screens(HELP)).toBe(true);
    expect(deriveManifestSpec(HELP).permissions).toContainEqual({ kind: "store", tables: ["questions"] });
    const wrong = structuredClone(HELP);
    const first = wrong.screens[0]?.blocks[0];
    if (first?.type !== "ask") throw new Error("no ask block");
    first.unanswered = { table: "questions", column: "answered_at" };
    const result = validateScreens(wrong);
    expect(result.ok ? [] : result.errors.map((e) => e.path)).toEqual(["/screens/0/blocks/0/unanswered/column"]);
  });

  it("stores only the question, on the person's press, and empties the box", async () => {
    const fake = helpClient("");
    handle = renderApp(root, HELP, { client: fake.client, locale: "de" });
    const box = await ask("Wie buche ich eine Wägung?");
    expect(box.textContent).toContain("Auf diese Frage gibt es keine Antwort.");
    expect(fake.inserts).toEqual([]);
    const pass = [...box.querySelectorAll("button")].find((b) => b.textContent.trim() === "Frage weitergeben");
    if (pass === undefined) throw new Error("no button to pass the question on");
    pass.click();
    await flush();
    expect(fake.inserts).toEqual([["questions", { question: "Wie buche ich eine Wägung?" }]]);
    expect(box.textContent).toContain("Ihre Frage ist weitergegeben");
    // Nothing of the question stays for the next person at the terminal.
    expect(box.querySelector("textarea")?.value).toBe("");
    expect(box.textContent).not.toContain("Wägung");
  });

  it("offers it quietly below an answer, with the question that was answered", async () => {
    const fake = helpClient("Open the weighing screen and press Book.");
    handle = renderApp(root, HELP, { client: fake.client, locale: "en" });
    const box = await ask("How do I book a weighing?");
    const area = box.querySelector("textarea");
    if (area === null) throw new Error("no question field");
    // A changed text in the box is not what was answered.
    area.value = "something else";
    area.dispatchEvent(new Event("input", { bubbles: true }));
    await flush();
    const pass = [...box.querySelectorAll("button")].find((b) => b.textContent.includes("pass the question on"));
    expect(pass?.className).toContain("pb-button-quiet");
    pass?.click();
    await flush();
    expect(fake.inserts).toEqual([["questions", { question: "How do I book a weighing?" }]]);
    const result = await axe.run(root, { rules: { "color-contrast": { enabled: false } } });
    expect(result.violations.map((v) => v.id)).toEqual([]);
  });

  it("is not offered without a table for it", async () => {
    handle = renderApp(root, SCREENS, { client: client().client, locale: "en" });
    const box = await ask("Where is the total?", "ask");
    expect(box.textContent).not.toContain("pass the question on");
  });
});

describe("the template help at the terminal (ADR-0115)", () => {
  it.each(["de", "en"] as const)("asks the wiki, keeps what it cannot answer, and shows a sample answer in the preview (%s)", async (locale) => {
    const screens = starterScreens("help", { locale });
    expect(validateScreens(screens)).toMatchObject({ ok: true });
    expect(deriveManifestSpec(screens).permissions).toEqual([
      { kind: "tool", connector: "wiki", tools: ["answer_question"] },
      { kind: "store", tables: ["questions"] },
    ]);
    // Answerers read, assigners assign; a terminal sees the question box alone (test below).
    expect(screens.screens.map((s) => s.onlyFor)).toEqual([undefined, { table: "questions", right: "read" }, { table: "questions", right: "assign" }]);
    // Nothing goes to a process: a shared terminal cannot reach Flow (S9).
    expect(JSON.stringify(screens)).not.toContain("process");
    handle = renderApp(root, screens, { client: sampleClient(screens, { locale }), locale });
    await flush();
    const box = block("help");
    const area = box.querySelector("textarea");
    if (area === null) throw new Error("no question field");
    area.value = locale === "de" ? "Wie buche ich eine Wägung?" : "How do I book a weighing?";
    area.dispatchEvent(new Event("input", { bubbles: true }));
    await flush();
    box.querySelector("form")?.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true }));
    await flush();
    expect(box.querySelector(".pb-answer p")?.textContent).not.toBe("");
    expect(box.querySelectorAll(".pb-citations li").length).toBe(2);
    const result = await axe.run(root, { rules: { "color-contrast": { enabled: false } } });
    expect(result.violations.map((v) => v.id)).toEqual([]);
  });

  it.each([
    ["a terminal whose group may read and add questions", { questions: ["read", "insert", "update", "delete"] }, false, ["Help at the terminal"]],
    ["the owner at a terminal", { questions: ["read", "insert", "update", "delete"] }, false, ["Help at the terminal"]],
    ["somebody questions are assigned to, on her own device", { questions: ["read", "insert", "update"] }, true, ["Help at the terminal", "Questions for me"]],
    ["somebody who assigns, on her own device", { questions: ["read", "insert", "update", "assign"] }, true, ["Help at the terminal", "Questions for me", "Assign questions"]],
  ])("shows %s only the screens of use there", async (_who, tables, assignments, expected) => {
    const screens = starterScreens("help", { locale: "en" });
    const base = sampleClient(screens, { locale: "en" });
    // A shared terminal refuses every assignment and says so in app.info (S9, ADR-0115).
    const info = () => base.app.info().then((i) => ({ ...i, tables, assignments }));
    handle = renderApp(root, screens, { client: { ...base, app: { info } }, locale: "en" });
    await flush();
    await new Promise((resolve) => setTimeout(resolve, 60));
    const tabs = [...root.querySelectorAll(".pb-nav button")].map((b) => b.textContent.trim());
    expect(tabs.length === 0 ? [root.querySelector(".pb-title")?.textContent] : tabs).toEqual(expected);
  });

  it("asks the function the author names", () => {
    const screens = starterScreens("help", { knowledge: { connector: "kb", tool: "ask" } });
    expect(screens.sources?.["wiki"]).toEqual({ kind: "tool", connector: "kb", tool: "ask" });
  });
});
