/**
 * A form that hands its entries over to a process, and the list of entries with
 * their state (ADR-0104): every way it can go wrong, what the person reads and
 * what is sent. The rule under test: nothing is lost, nothing starts twice.
 */
import type { EntryState, Row, StoreInsertResult, StoreQueryOptions, StudioClient, SubmitResult } from "@papaia-studio/sdk";
import axe from "axe-core";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { bootBlockApp, innerAddress } from "../src/boot.js";
import { renderApp, type AppHandle } from "../src/render/app.js";
import { sampleClient } from "../src/sample.js";
import { starterScreens } from "../src/starters.js";
import type { ScreensV1 } from "../src/types.js";
import { flush } from "./helpers.js";

const ROW = "22222222-2222-4222-8222-222222222222";
const APP = starterScreens("orders", { locale: "en" });

type Insert = StudioClient["store"]["insert"];
type Submit = StudioClient["flow"]["submit"];

let root: HTMLElement;
let handle: AppHandle | undefined;
/** What was asked of the store by a client with fixed rows. */
let asked: (StoreQueryOptions | undefined)[] = [];

beforeEach(() => {
  root = document.createElement("div");
  document.body.replaceChildren(root);
  asked = [];
});

afterEach(() => {
  handle?.destroy();
  handle = undefined;
  vi.unstubAllGlobals();
});

/** The preview's client; with `rows` they are what the store answers. */
function clientWith(rows: readonly Row[] | undefined, screens: ScreensV1 = APP, locale: "de" | "en" = "en"): StudioClient {
  const base = sampleClient(screens, { locale });
  if (rows === undefined) return base;
  return { ...base, store: { ...base.store, query: ((_table: string, options?: StoreQueryOptions) => {
    asked.push(options);
    return Promise.resolve({ rows, nextPageToken: null });
  }) as StudioClient["store"]["query"] } };
}

const refusal = (code: string, messageKey = `gateway.${code}`, fields?: unknown): Error => Object.assign(new Error(code), { code, messageKey, fields });
const stored = (process?: SubmitResult): StoreInsertResult => ({ ids: [ROW], ...(process === undefined ? {} : { process }) });

function mount(answers: { insert?: Insert; submit?: Submit; entries?: StudioClient["flow"]["entries"]; update?: StudioClient["store"]["update"]; rows?: readonly Row[] } = {}, screenId = "new", locale: "de" | "en" = "en", screens: ScreensV1 = APP) {
  const base = clientWith(answers.rows, screens, locale);
  const insert = vi.fn<Insert>(answers.insert ?? (() => Promise.resolve(stored({ status: "started", runId: "7" }))));
  const submit = vi.fn<Submit>(answers.submit ?? (() => Promise.resolve({ status: "started", runId: "7" })));
  const update = vi.fn<StudioClient["store"]["update"]>(answers.update ?? (() => Promise.resolve({ count: 1 })));
  const entries = vi.fn<StudioClient["flow"]["entries"]>(answers.entries ?? ((...args) => base.flow.entries(...args)));
  const client: StudioClient = { ...base, store: { ...base.store, insert, update }, flow: { ...base.flow, submit, entries } };
  handle = renderApp(root, screens, { client, locale, screenId });
  return { client, insert, submit, update, entries };
}

const control = (label: string): HTMLInputElement => {
  const id = [...root.querySelectorAll("label")].find((l) => l.textContent.startsWith(label))?.htmlFor ?? "";
  const found = root.querySelector<HTMLInputElement>(`#${id}`);
  if (found === null) throw new Error(`no field ${label}`);
  return found;
};
function enter(label: string, value: string): void {
  const input = control(label);
  input.value = value;
  input.dispatchEvent(new Event("input", { bubbles: true }));
}
const press = async (name: string | RegExp): Promise<void> => {
  const button = [...root.querySelectorAll("button")].find((b) => (typeof name === "string" ? b.textContent.trim() === name : name.test(b.getAttribute("aria-label") ?? b.textContent)));
  if (button === undefined) throw new Error(`no button ${String(name)}`);
  button.click();
  await flush();
};
const fill = async (): Promise<void> => {
  await flush();
  enter("Customer", "Example Ltd");
  enter("Pick-up", "Gate 3");
  enter("Delivery", "Site A");
  enter("Date", "2027-01-04");
  enter("Goods", "Paint");
  root.querySelector<HTMLInputElement>('input[type="radio"][value="Yes"]')?.dispatchEvent(new Event("change", { bubbles: true }));
  await flush();
};
const send = async (): Promise<void> => {
  root.querySelector("form")?.dispatchEvent(new Event("submit", { cancelable: true }));
  await flush();
};
const said = (): string => [...root.querySelectorAll('[role="status"], [role="alert"]')].map((e) => e.textContent).join(" ").trim();

describe("one step saves the entry and starts the process", () => {
  it("sends names and columns, never values, with a key and the screen that lists the entries", async () => {
    const { insert } = mount();
    await fill();
    await send();
    const [table, values, options] = insert.mock.calls[0] ?? [];
    expect(table).toBe("orders");
    expect(values).toEqual({ customer: "Example Ltd", pickup: "Gate 3", delivery: "Site A", due_on: "2027-01-04", goods: "Paint", dangerous: "Yes" });
    expect(options?.process).toMatchObject({ target: "driver-orders", fields: { customer: "customer", dangerous_goods: "dangerous" }, link: { field: "order_link", screen: "orders" } });
    expect(options?.process?.key).toMatch(/^[0-9a-f-]{36}$/u);
    expect(said()).toContain("Saved and handed over. You find the state under Recorded orders.");
    expect(control("Customer").value).toBe("");
    // The next order is another one.
    await fill();
    await send();
    expect(insert.mock.calls[1]?.[2]?.process?.key).not.toBe(options?.process?.key);
  });

  it("says that an entry without a connection waits on the device", async () => {
    mount({ insert: () => Promise.resolve({ ids: [], queued: true }) });
    await fill();
    await send();
    expect(said()).toContain("Saved on this device.");
  });
});

describe("saved, but not started", () => {
  it.each([
    ["gateway.flow_target_missing", "unavailable", "The process is not set up yet. The entry stays here and can be handed over later."],
    ["gateway.unavailable", "unavailable", "The entry is saved, but not handed over. There is no connection to the platform right now."],
    ["gateway.flow_delegation_required", "downstream_denied", "The entry is saved, but not handed over. Flow needs your delegation"],
  ])("%s: the entry is safe and can be handed over from here", async (messageKey, code, text) => {
    const { insert, submit } = mount({ insert: () => Promise.resolve(stored({ status: "open", code, messageKey })) });
    await fill();
    await send();
    expect(said()).toContain(text);
    expect(control("Customer").value).toBe("");
    await press("Hand over now");
    expect(submit).toHaveBeenCalledWith("orders", ROW, expect.objectContaining({ target: "driver-orders" }));
    expect(insert).toHaveBeenCalledTimes(1);
    expect(said()).toContain("Saved and handed over.");
  });

  it("corrects the saved entry when the process refuses its content", async () => {
    const answers: SubmitResult[] = [{ status: "started", runId: "8" }];
    const { insert, submit, update } = mount({
      insert: () => Promise.resolve(stored({ status: "open", code: "invalid_params", messageKey: "gateway.flow_input_invalid", fields: [{ field: "goods", rule: "length", max: 3 }] })),
      submit: () => Promise.resolve(answers.shift() ?? { status: "unclear", repeatable: false }),
    });
    await fill();
    await send();
    expect(said()).toContain("The entry is saved, but the process does not accept it like this.");
    expect(root.textContent).toContain("“Goods” may have at most 3 characters.");
    expect(document.activeElement).toBe(control("Goods"));
    enter("Goods", "Ink");
    await flush();
    await send();
    expect(update).toHaveBeenCalledWith("orders", { id: ROW }, expect.objectContaining({ goods: "Ink", customer: "Example Ltd", pallets: null }));
    expect(submit).toHaveBeenCalledTimes(1);
    // Corrected, not entered a second time.
    expect(insert).toHaveBeenCalledTimes(1);
    expect(said()).toContain("Saved and handed over.");
  });

  it("names a field of the process this form does not have", async () => {
    mount({ insert: () => Promise.resolve(stored({ status: "open", code: "invalid_params", messageKey: "gateway.flow_input_invalid", fields: [{ field: "", rule: "required" }] })) });
    await fill();
    await send();
    expect(said()).toContain("no longer fits this form");
  });

  it("offers the button when the saved entry is no longer what was typed", async () => {
    const { submit } = mount({ insert: () => Promise.resolve(stored({ status: "open", code: "confirmation_required", messageKey: "gateway.entry_changed" })) });
    await fill();
    await send();
    expect(said()).toContain("It is no longer what you entered.");
    await press("Hand over now");
    expect(submit).toHaveBeenCalledOnce();
  });

  it("says that nothing happened when the person declined in the shell", async () => {
    mount({ insert: () => Promise.reject(refusal("confirmation_required")) });
    await fill();
    await send();
    expect(said()).toContain("Nothing was saved and nothing was sent.");
    expect(control("Customer").value).toBe("Example Ltd");
  });
});

describe("no answer", () => {
  it.each(["transport_error", "timeout", "internal"])("%s: the same entry is sent again under the same key, and nothing else can be typed", async (code) => {
    const answers = [() => Promise.reject(refusal(code)), () => Promise.resolve(stored({ status: "started", runId: "7" }))];
    const { insert } = mount({ insert: () => (answers.shift() ?? (() => Promise.reject(refusal(code))))() });
    await fill();
    await send();
    expect(said()).toContain("It is not certain whether the entry has arrived.");
    expect(control("Customer").disabled).toBe(true);
    await send();
    expect(insert).toHaveBeenCalledTimes(1);
    await press("Check again");
    expect(insert.mock.calls[1]).toEqual(insert.mock.calls[0]);
    expect(said()).toContain("Saved and handed over.");
    expect(control("Customer").disabled).toBe(false);
  });

  it("lets the person give up and start over", async () => {
    mount({ insert: () => Promise.reject(refusal("timeout")) });
    await fill();
    await send();
    await press("Start over");
    expect(control("Customer").value).toBe("");
    expect(control("Customer").disabled).toBe(false);
  });

  it("asks Flow again when only its answer is missing", async () => {
    const answers: SubmitResult[] = [{ status: "unclear", repeatable: true }, { status: "unclear", repeatable: false }];
    const { submit } = mount({
      insert: () => Promise.resolve(stored({ status: "unclear", repeatable: true })),
      submit: () => Promise.resolve(answers.shift() ?? { status: "started", runId: "1" }),
    });
    await fill();
    await send();
    expect(said()).toContain("“Check again” finds out and never starts a second process.");
    await press("Check again");
    await press("Check again");
    expect(submit).toHaveBeenCalledTimes(2);
    // After a day only Flow itself can tell: no button that might start it twice.
    expect(said()).toContain("did not answer within a day");
    expect([...root.querySelectorAll("button")].some((b) => b.textContent.includes("Check again"))).toBe(false);
  });
});

describe("the list of entries", () => {
  const states = (list: readonly Partial<EntryState>[]): StudioClient["flow"]["entries"] => (_table, ids) =>
    Promise.resolve(ids.slice(0, list.length).map((id, i): EntryState => ({ id, own: true, status: "open", ...list[i] })));
  const items = (): string[] => [...root.querySelectorAll(".pb-entry")].map((e) => e.textContent);

  it("names every state in words and offers a hand-over only where it is safe and one's own", async () => {
    mount({ entries: states([{ status: "waiting", runId: "3" }, { status: "rejected", runId: "2" }, { status: "open" }, { status: "unclear", repeatable: true }, { status: "unclear", repeatable: false }, { own: false, status: "submitted", runId: "1" }, { own: false, status: "open" }]) }, "orders");
    await flush();
    const texts = items();
    const buttons = [...root.querySelectorAll(".pb-entry")].map((e) => [...e.querySelectorAll("button")].map((b) => b.textContent.trim()).filter((x) => x !== "Show photo"));
    expect(texts[0]).toContain("Waiting for a decision");
    expect(texts[1]).toContain("Rejected");
    expect(texts[2]).toContain("Saved, not handed over yet");
    expect(texts[3]).toContain("Hand-over not confirmed yet");
    expect(texts[4]).toContain("Please ask the person in charge of the process");
    expect(texts[5]).toContain("Handed over");
    expect(buttons.slice(0, 7)).toEqual([[], [], ["Hand over now"], ["Check again"], [], [], []]);
    expect((await axe.run(root)).violations).toEqual([]);
  });

  it("hands an entry over and reads the states again", async () => {
    const { submit, entries } = mount({ entries: states([{ status: "open" }]) }, "orders");
    await flush();
    const before = entries.mock.calls.length;
    await press(/^Hand over now: /u);
    expect(submit).toHaveBeenCalledTimes(1);
    expect(entries.mock.calls.length).toBeGreaterThan(before);
    expect(said()).toContain("has been handed over.");
  });

  it("keeps the entries readable when nobody can tell their state", async () => {
    mount({ entries: () => Promise.reject(refusal("unavailable")) }, "orders");
    await flush();
    expect(items().length).toBeGreaterThan(0);
    expect(items()[0]).toContain("State not available right now");
  });

  it("opens a photo on demand and lets go of it", async () => {
    const create = vi.fn(() => "blob:photo");
    const revoke = vi.fn();
    vi.stubGlobal("URL", Object.assign(URL, { createObjectURL: create, revokeObjectURL: revoke }));
    const { client } = mount({ rows: [{ id: ROW, customer: "Example Ltd", photo: "33333333-3333-4333-8333-333333333333" }] }, "orders");
    const read = vi.spyOn(client.media, "read");
    await flush();
    expect(root.querySelector("img")).toBeNull();
    expect(read).not.toHaveBeenCalled();
    await press("Show photo");
    expect(root.querySelector("img")?.getAttribute("src")).toBe("blob:photo");
    expect(root.querySelector("img")?.getAttribute("alt")).toMatch(/^Photo for /u);
    await press("Hide photo");
    expect(revoke).toHaveBeenCalledWith("blob:photo");
  });

  it("speaks German", async () => {
    mount({ entries: states([{ status: "open" }]) }, "orders", "de", starterScreens("orders", { locale: "de" }));
    await flush();
    expect(items()[0]).toContain("Gespeichert, noch nicht übergeben");
    expect(items()[0]).toContain("Jetzt übergeben");
  });
});

describe("a link to one entry", () => {
  it("reads screen and entry of an address, and nothing else", () => {
    expect(innerAddress(`#/orders/${ROW}`)).toEqual({ screenId: "orders", entryId: ROW });
    expect(innerAddress("/orders")).toEqual({ screenId: "orders" });
    expect(innerAddress("/orders/../../admin")).toEqual({ screenId: "orders" });
    expect(innerAddress("#/<img>/1")).toEqual({});
    expect(innerAddress("")).toEqual({});
  });

  it("opens the entry first, or says that it cannot be seen", async () => {
    document.documentElement.lang = "en";
    window.location.hash = `/orders/${ROW}`;
    try {
      handle = await bootBlockApp({ root, client: clientWith([]), screens: APP });
      await flush();
      expect(asked).toContainEqual({ where: { id: ROW }, limit: 1 });
      expect(root.textContent).toContain("This entry does not exist, or you may not see it.");
      handle.destroy();
      handle = await bootBlockApp({ root, client: clientWith([{ id: ROW, customer: "Linked Ltd" }]), screens: APP });
      await flush();
      expect(root.querySelector(".pb-entries-linked")?.textContent).toContain("Linked Ltd");
      expect(root.querySelectorAll(".pb-entry")).toHaveLength(1);
    } finally {
      window.location.hash = "";
      document.documentElement.removeAttribute("lang");
    }
  });
});
