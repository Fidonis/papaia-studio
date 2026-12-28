/** Voice bar and dictation: speaking and typing do the same, and nothing is saved by itself (ADR-0090). */
import type { SpokenText, StudioClient } from "@papaia-studio/sdk";
import axe from "axe-core";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { renderApp, sampleClient, type AppHandle, type RenderOptions, type ScreensV1 } from "../src/index.js";
import type { Env, VoiceTarget } from "../src/render/env.js";
import { flush } from "./helpers.js";

let envs: Env[] = [];
let status: VoiceTarget = {};
// Stands for a block that can be read aloud; the real one belongs to its own tests.
vi.mock("../src/render/status.js", async () => {
  const { Component } = await import("preact");
  return {
    Status: class extends Component<{ block: { id: string }; env: Env }> {
      private off: (() => void) | undefined;
      override componentDidMount(): void {
        this.off = this.props.env.voice.register(this.props.block.id, status);
      }
      override componentWillUnmount(): void {
        this.off?.();
      }
      override render(): null {
        envs.push(this.props.env);
        return null;
      }
    },
  };
});

const APP: ScreensV1 = {
  version: 1,
  sources: { orders: { kind: "table", table: "orders" } },
  tables: [
    {
      name: "orders",
      columns: [
        { name: "customer", label: "Customer", type: "text", required: true },
        { name: "region", label: "Region", type: "choice", options: ["North", "South", "South west"] },
        { name: "amount", label: "Amount", type: "decimal" },
        { name: "due", label: "Due", type: "date" },
        { name: "notes", label: "Notes", type: "longtext" },
      ],
    },
  ],
  screens: [
    {
      id: "orders",
      title: "Orders",
      blocks: [
        { id: "pick", type: "filter", fields: [{ field: "region", control: "select" }, { field: "due", control: "daterange" }, { field: "customer", control: "search" }] },
        { id: "state", type: "status", source: "orders", labelField: "customer", valueField: "region", rules: [{ op: "eq", value: "North", tone: "good", text: "Fine" }] },
      ],
    },
    { id: "new", title: "New order", blocks: [{ id: "form", type: "form", table: "orders", fields: [{ column: "customer" }, { column: "amount" }, { column: "notes" }] }] },
  ],
  voice: {
    language: "en",
    dictation: true,
    commands: [
      { id: "region", phrases: ["region"], action: { kind: "filter", filter: "pick", field: "region" } },
      { id: "south", phrases: ["only south"], action: { kind: "filter", filter: "pick", field: "region", value: "South" } },
      { id: "due", phrases: ["due"], action: { kind: "filter", filter: "pick", field: "due" } },
      { id: "find", phrases: ["find"], action: { kind: "filter", filter: "pick", field: "customer" } },
      { id: "say", phrases: ["how is it"], action: { kind: "read", block: "state" } },
      { id: "who", phrases: ["customer is"], action: { kind: "fill", block: "form", column: "customer" } },
      { id: "amount", phrases: ["amount is"], action: { kind: "fill", block: "form", column: "amount" } },
      { id: "note", phrases: ["note"], action: { kind: "fill", block: "form", column: "notes" } },
    ],
  },
};

let root: HTMLElement;
let handle: AppHandle | undefined;
let client: StudioClient;

beforeEach(() => {
  envs = [];
  status = { read: () => "3 orders are fine" };
  root = document.createElement("div");
  document.body.replaceChildren(root);
});
afterEach(() => {
  handle?.destroy();
  handle = undefined;
  vi.useRealTimers();
});

type Listen = () => Promise<SpokenText>;
async function mount(listen?: Listen, options: Partial<RenderOptions> = {}, app: ScreensV1 = APP): Promise<void> {
  client = sampleClient(app);
  if (listen !== undefined) vi.spyOn(client.media, "listen").mockImplementation(listen);
  handle = renderApp(root, app, { client, locale: "en", ...options });
  await flush();
}
const says = (...texts: string[]): Listen => {
  let next = 0;
  return () => Promise.resolve({ text: texts[next++] ?? "", language: "en" });
};
const fails = (code: string): Listen => () => Promise.reject(Object.assign(new Error(code), { code }));

function button(text: string, scope: ParentNode = root): HTMLButtonElement {
  const found = [...scope.querySelectorAll("button")].find((b) => (b.getAttribute("aria-label") ?? b.textContent).trim() === text);
  if (found === undefined) throw new Error(`no button "${text}"`);
  return found;
}
const bar = (): HTMLElement => root.querySelector<HTMLElement>(".pb-voice") ?? root;
const input = (): HTMLInputElement => {
  const found = bar().querySelector("input");
  if (found === null) throw new Error("no command field");
  return found;
};
const answer = (): string => [...bar().querySelectorAll('[role="status"] p')].map((p) => p.textContent).join(" | ");
const choices = (): string[] => [...bar().querySelectorAll(".pb-voice-choices button")].map((b) => b.textContent);
const title = (): string | undefined => root.querySelector(".pb-title")?.textContent;
const filters = (): Env["filters"]["values"] => envs.at(-1)?.filters.values ?? {};
async function command(text: string): Promise<void> {
  input().value = text;
  input().dispatchEvent(new Event("input", { bubbles: true }));
  await flush(1);
  button("Run").click();
  await flush();
}
const field = (name: string): string => root.querySelector<HTMLInputElement>(`.pb-form [name="${name}"]`)?.value ?? "missing";

describe("voice bar", () => {
  it("opens screens and answers unknown words with examples that work", async () => {
    await mount();
    await command("new order");
    expect([title(), answer(), input().value]).toEqual(["New order", "Text: “new order” | “New order” is open.", ""]);
    await command("sell everything");
    expect(answer()).toContain("There is no command for this.");
    expect(input().value).toBe("sell everything");
    expect(choices()).toEqual(["region …", "only south", "due …", "find …", "how is it"]);
    button("region …").click();
    await flush();
    expect([input().value, document.activeElement === input()]).toEqual(["region ", true]);
    await command("nothing");
    button("only south").click();
    await flush();
    expect([title(), filters()]).toEqual(["Orders", { region: { kind: "one", value: "South" } }]);
  });

  it("sets a filter with the words after the phrase, or offers its values", async () => {
    await mount();
    await command("region: north!");
    expect(filters()).toEqual({ region: { kind: "one", value: "North" } });
    expect(answer()).toContain("Filter set: Region: North.");
    await command("region mars");
    expect(answer()).toContain("“Region” has no value “mars”.");
    expect(filters()).toEqual({ region: { kind: "one", value: "North" } });
    expect(choices()).toEqual(expect.arrayContaining(["North", "South", "South west"]));
    await command("region");
    expect(answer()).toContain("Which value for “Region”?");
    button("South west").click();
    await flush();
    expect(filters()["region"]).toEqual({ kind: "one", value: "South west" });
    await command("due this month");
    expect(filters()["due"]).toEqual({ kind: "named", range: "this_month" });
    await command("find Ada Ltd");
    expect(filters()["customer"]).toEqual({ kind: "search", text: "Ada Ltd" });
    await command("reset");
    expect(filters()).toEqual({});
  });

  it("gives no figure and resets nothing when a condition of the sentence is left over", async () => {
    await mount();
    await command("only south");
    await command("how is it in Atlantis");
    expect(answer()).toBe("Text: “how is it in Atlantis” | “in Atlantis” was not understood, so nothing was run. Please choose a command, or set the filter first and then ask.");
    expect(choices()).toEqual(["how is it"]);
    await command("reset filters for north");
    expect(answer()).toContain("“for north” was not understood");
    expect(filters()).toEqual({ region: { kind: "one", value: "South" } });
    await command("how is it now, please");
    expect(answer()).toContain("3 orders are fine");
    // A command that says what it did runs and names what it left out.
    await command("only south since May");
    expect(answer()).toContain("Filter set: Region: South. Not taken into account: “since May”.");
  });

  it("names a fixed value as the filter block shows it", async () => {
    await mount(undefined, {}, { ...APP, labels: { region: { South: "Southern branch" } } });
    await command("only south");
    expect(answer()).toContain("Filter set: Region: Southern branch.");
  });

  it("offers numbers as the filter block shows them and understands both forms", async () => {
    const app: ScreensV1 = {
      ...APP,
      screens: [{ id: "main", title: "Main", blocks: [{ id: "pick", type: "filter", fields: [{ field: "amount", control: "select" }] }, { id: "state", type: "status", source: "orders", labelField: "customer", valueField: "amount", rules: [{ op: "gt", value: 0, tone: "good", text: "Fine" }] }] }],
      voice: { commands: [{ id: "amount", phrases: ["amount"], action: { kind: "filter", filter: "pick", field: "amount" } }] },
    };
    client = sampleClient(app);
    vi.spyOn(client.store, "query").mockResolvedValue({ rows: [{ id: "1", amount: 1250 }, { id: "2", amount: 80 }], nextPageToken: null });
    handle = renderApp(root, app, { client, locale: "en" });
    await flush();
    await command("amount");
    expect(choices()).toEqual(["1,250", "80"]);
    await command("amount 1250");
    expect(filters()).toEqual({ amount: { kind: "one", value: 1250 } });
    expect(answer()).toContain("1,250");
    await command("amount 80");
    expect(filters()).toEqual({ amount: { kind: "one", value: 80 } });
    await command("amount 1,250");
    expect(filters()).toEqual({ amount: { kind: "one", value: 1250 } });
  });

  it("can be tried out by typing in the builder's preview, without a microphone", async () => {
    const listen = vi.fn(says("only south"));
    await mount(listen, { editor: { interactive: true } });
    expect([...bar().querySelectorAll("button")].map((b) => b.textContent)).toEqual(["Run", "What can I say?"]);
    await command("only south");
    expect(filters()).toEqual({ region: { kind: "one", value: "South" } });
    expect(listen).not.toHaveBeenCalled();
  });

  it("puts words into a form on another screen and saves nothing", async () => {
    await mount();
    const insert = vi.spyOn(client.store, "insert");
    await command("customer is Refresh Orders Ltd.");
    await vi.waitFor(() => {
      expect(field("customer")).toBe("Refresh Orders Ltd.");
    });
    expect(title()).toBe("New order");
    expect(answer()).toContain("“Customer” is filled in. Please check it and save it yourself.");
    await command("amount is lots");
    expect(answer()).toContain("“lots” does not fit the field “Amount”.");
    expect(field("amount")).toBe("");
    await command("amount is 1,200.5");
    expect(field("amount")).toBe("1200.5");
    await command("note first");
    await command("note second");
    expect(field("notes")).toBe("first second");
    await command("note");
    expect(answer()).toContain("Say or type the text for “Notes” right after the command.");
    expect(insert).not.toHaveBeenCalled();
  });

  it("reads aloud only after speaking, and waits for the figures", async () => {
    const figures: { text?: string } = {};
    status = { read: () => figures.text };
    await mount(says("How is it?"));
    const speak = vi.spyOn(client.ui, "speak");
    await command("how is it");
    expect(answer()).toContain("Loading");
    figures.text = "3 orders are fine";
    await vi.waitFor(() => {
      expect(answer()).toContain("3 orders are fine");
    });
    expect(speak).not.toHaveBeenCalled();
    button("Speak").click();
    await flush();
    expect(answer()).toBe("Text: “How is it?” | 3 orders are fine");
    expect(speak).toHaveBeenCalledWith("3 orders are fine", { language: "en" });
  });

  it("refreshes, and a newer command replaces a waiting one", async () => {
    status = { read: () => undefined };
    await mount();
    const query = vi.spyOn(client.store, "query");
    await command("how is it");
    await command("refresh");
    await new Promise((resolve) => setTimeout(resolve, 150));
    expect(answer()).toBe("Text: “refresh” | The figures are being read again.");
    expect(query).toHaveBeenCalledTimes(1);
  });

  it("lists all commands", async () => {
    await mount();
    button("What can I say?").click();
    await flush();
    expect(choices()).toEqual(["region …", "only south", "due …", "find …", "how is it", "customer is …", "amount is …", "note …", "Orders", "New order", "Refresh", "Reset filters", "Help"]);
  });

  it("asks which of two screens with the same title is meant", async () => {
    const [first, second] = APP.screens;
    if (first === undefined || second === undefined) throw new Error("no screens");
    await mount(undefined, {}, { ...APP, screens: [{ ...first, title: "List" }, { ...second, title: "List" }] });
    await command("list");
    expect(answer()).toContain("This fits several commands.");
    expect(choices()).toEqual(["List (1)", "List (2)"]);
    button("List (2)").click();
    await flush();
    expect(root.querySelector(".pb-form")).not.toBeNull();
  });

  it("hides the microphone where speech is not set up and keeps the text field", async () => {
    await mount(fails("unsupported"));
    button("Speak").click();
    await flush();
    expect(answer()).toContain("Speech recognition is not set up here.");
    expect(() => button("Speak")).toThrow();
    expect(document.activeElement).toBe(input());
    await command("new order");
    expect(title()).toBe("New order");
    expect(root.querySelector(".pb-dictate")).toBeNull();
  });

  it("says from the start that speech is not set up, and does not speak of speaking", async () => {
    client = sampleClient(APP);
    vi.spyOn(client.app, "info").mockResolvedValue({ speech: false } as Awaited<ReturnType<StudioClient["app"]["info"]>>);
    handle = renderApp(root, APP, { client, locale: "en" });
    await flush();
    expect(() => button("Speak")).toThrow();
    expect(bar().querySelector(".pb-voice-typed")?.textContent).toBe("Speech recognition is not set up here. You can type instead.");
    button("What can I say?").click();
    await flush();
    expect(answer()).toBe("Type a command. No command saves or deletes anything.");
  });

  it.each([
    ["media_cancelled", "Nothing was recorded."],
    ["rate_limited", "Too many requests"],
    ["something", "could not be turned into text"],
  ])("%s keeps the microphone", async (code, text) => {
    await mount(fails(code));
    button("Speak").click();
    await flush();
    expect(answer()).toContain(text);
    expect(button("Speak").disabled).toBe(false);
  });

  it("the kill switch stops commands", async () => {
    await mount(fails("killed"));
    button("Speak").click();
    await flush();
    expect(root.querySelector(".pb-banner")).not.toBeNull();
    expect([input().disabled, button("Run").disabled, button("Speak").disabled]).toEqual([true, true, true]);
  });

  it("works in German and has no accessibility violations", async () => {
    await mount(undefined, { locale: "de" });
    input().value = "unbekannt";
    input().dispatchEvent(new Event("input", { bubbles: true }));
    await flush(1);
    button("Ausführen").click();
    await flush();
    expect(answer()).toContain("Dafür gibt es keinen Befehl.");
    const { violations } = await axe.run(root, { rules: { "color-contrast": { enabled: false } } });
    expect(violations.map((v) => v.id)).toEqual([]);
  });
});

describe("keyboard and screen reader", () => {
  it("the microphone keeps the focus whatever comes out of the recording", async () => {
    const outcomes: Listen[] = [fails("media_cancelled"), fails("timeout"), says("help")];
    for (const listen of outcomes) {
      handle?.destroy();
      await mount(listen);
      const speak = button("Speak", bar());
      speak.focus();
      speak.click();
      await flush(1);
      expect(speak.disabled).toBe(false);
      await flush();
      expect(document.activeElement).toBe(speak);
    }
  });

  it("dictation that brings nothing leaves the focus on its button", async () => {
    for (const listen of [fails("media_cancelled"), fails("timeout")]) {
      handle?.destroy();
      await mount(listen, { screenId: "new" });
      const dictate = button("Dictate: Customer");
      dictate.focus();
      dictate.click();
      await flush();
      expect(document.activeElement).toBe(dictate);
    }
    handle?.destroy();
    await mount(fails("unsupported"), { screenId: "new" });
    button("Dictate: Customer").focus();
    button("Dictate: Customer").click();
    await flush();
    expect(document.activeElement?.getAttribute("name")).toBe("customer");
  });

  it("a choice moves the focus to the text field before the list goes", async () => {
    await mount();
    await command("help");
    button("only south", bar()).focus();
    button("only south", bar()).click();
    await flush();
    expect(answer()).toContain("Filter set");
    expect(document.activeElement).toBe(input());
    await command("region");
    button("North", bar()).click();
    await flush();
    expect(document.activeElement).toBe(input());
  });

  it("the same answer is announced again", async () => {
    await mount();
    await command("quatsch");
    const seen: MutationRecord[] = [];
    const observer = new MutationObserver((records) => seen.push(...records));
    const region = bar().querySelector('[role="status"]');
    if (region === null) throw new Error("no live region");
    observer.observe(region, { childList: true, characterData: true, subtree: true });
    await command("quatsch");
    await flush();
    observer.disconnect();
    expect(seen.some((r) => [...r.addedNodes].some((n) => n.textContent === "There is no command for this."))).toBe(true);
  });
});

describe("a command that does not fit", () => {
  const FIELDS: ScreensV1 = {
    ...APP,
    screens: APP.screens.map((s) => (s.id === "new" ? { ...s, blocks: s.blocks.map((b) => (b.type === "form" ? { ...b, fields: [...b.fields, { column: "due" }] } : b)) } : s)),
    voice: { language: "en", commands: [{ id: "fill-due", phrases: ["Due"], action: { kind: "fill", block: "form", column: "due" } }, { id: "amount", phrases: ["amount is"], action: { kind: "fill", block: "form", column: "amount" } }] },
  };

  it("opens no page", async () => {
    await mount(undefined, {}, FIELDS);
    await command("amount is plenty");
    expect([title(), answer()]).toEqual(["Orders", "Text: “amount is plenty” | “plenty” does not fit the field “Amount”. The field was not changed."]);
  });

  it("the filter of the page is meant before a form on another one", async () => {
    await mount(undefined, {}, FIELDS);
    await command("due last 7 days");
    expect([title(), filters()["due"]]).toEqual(["Orders", { kind: "named", range: "last_7_days" }]);
    await command("due 2 March 2026");
    await vi.waitFor(() => {
      expect([title(), field("due")]).toEqual(["New order", "2026-03-02"]);
    });
  });
});

describe("where speech is not set up", () => {
  it("no microphone is offered from the start", async () => {
    client = sampleClient(APP);
    vi.spyOn(client.app, "info").mockResolvedValue({ slug: "a", name: "A", version: "1", status: "team", speech: false });
    handle = renderApp(root, APP, { client, locale: "en" });
    await flush();
    expect(bar().querySelector(".pb-voice-mic")).toBeNull();
    expect(input()).toBeTruthy();
  });
});

describe("dictation", () => {
  const open = { screenId: "new" };

  it("adds the words to text fields only, for the person to save", async () => {
    await mount(says("Ada Ltd.", "First.", "Second."), open);
    const insert = vi.spyOn(client.store, "insert");
    expect([...root.querySelectorAll(".pb-dictate")].map((b) => b.getAttribute("aria-label"))).toEqual(["Dictate: Customer", "Dictate: Notes"]);
    button("Dictate: Customer").click();
    await flush();
    expect(field("customer")).toBe("Ada Ltd");
    button("Dictate: Notes").click();
    await flush();
    button("Dictate: Notes").click();
    await flush();
    expect(field("notes")).toBe("First. Second.");
    expect((document.activeElement as HTMLTextAreaElement).name).toBe("notes");
    expect(insert).not.toHaveBeenCalled();
  });

  it("says when the text is too long, was not understood or speech is missing", async () => {
    await mount(says("x".repeat(4001)), open);
    button("Dictate: Notes").click();
    await flush();
    expect(root.querySelector(".pb-form-error")?.textContent).toContain("The text is too long for “Notes”.");
    expect(field("notes")).toBe("");
    vi.spyOn(client.media, "listen").mockImplementation(fails("unsupported"));
    button("Dictate: Notes").click();
    await flush();
    expect(root.querySelector(".pb-form-error")?.textContent).toContain("not set up");
    expect(root.querySelector(".pb-dictate")).toBeNull();
  });

  it("is off by default, and the preview never records", async () => {
    await mount(undefined, open, { ...APP, voice: {} });
    expect(root.querySelector(".pb-dictate")).toBeNull();
    handle?.destroy();
    const listen = vi.fn(says("no"));
    await mount(listen, { ...open, editor: { interactive: true } });
    button("Dictate: Customer").click();
    await flush();
    expect(listen).not.toHaveBeenCalled();
    expect(root.querySelector(".pb-form-error")?.textContent).toContain("The preview does not record.");
  });
});
