/**
 * Entries given to a person (ADR-0104): what a driver sees and confirms, what
 * whoever assigns sees and does, and what is said when the platform refuses.
 */
import type { AssignmentState, Row, StoreQueryOptions, StudioClient } from "@papaia-studio/sdk";
import axe from "axe-core";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { renderApp, type AppHandle } from "../src/render/app.js";
import { localDate } from "../src/render/format.js";
import { sampleClient } from "../src/sample.js";
import { starterScreens } from "../src/starters.js";
import { flush } from "./helpers.js";

const APP = starterScreens("orders", { locale: "en" });
const ROW = "22222222-2222-4222-8222-222222222222";
const ANNA = { ref: "33333333-3333-4333-8333-333333333333", name: "Anna" };
const BEN = { ref: "44444444-4444-4444-8444-444444444444", name: "Ben" };
const AT = "2027-01-04T07:00:00Z";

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

const refusal = (code: string, messageKey = `gateway.${code}`): Error => Object.assign(new Error(code), { code, messageKey });
const order = (extra: Row = {}): Row => ({ id: ROW, customer: "Example Ltd", pickup: "Gate 3", due_on: localDate(new Date()), accepted_at: null, done_at: null, done_photo: null, ...extra });

function mount(screenId: "mine" | "assign", rows: readonly Row[], state: Partial<AssignmentState> = {}, store: Partial<StudioClient["store"]> = {}) {
  const base = sampleClient(APP, { locale: "en" });
  const asked: (StoreQueryOptions | undefined)[] = [];
  const update = vi.fn<StudioClient["store"]["update"]>(() => Promise.resolve({ count: 1 }));
  const assign = vi.fn<StudioClient["store"]["assign"]>(() => Promise.resolve({ count: 1 }));
  const query = ((_table: string, options?: StoreQueryOptions) => {
    asked.push(options);
    // What is left over from before is a question of its own.
    const older = typeof options?.where?.["due_on"] === "object";
    return Promise.resolve({ rows: older ? [] : rows, nextPageToken: null });
  }) as StudioClient["store"]["query"];
  const client: StudioClient = {
    ...base,
    store: {
      ...base.store,
      query,
      update,
      assign,
      assignees: () => Promise.resolve({ people: [ANNA, BEN], more: false }),
      assignments: (_table, ids) => Promise.resolve(ids.map((id) => ({ id, steps: [], ...state }))),
      ...store,
    },
  };
  handle = renderApp(root, APP, { client, locale: "en", screenId });
  return { asked, update, assign };
}

const button = (name: string): HTMLButtonElement | undefined => [...root.querySelectorAll("button")].find((b) => (b.getAttribute("aria-label") ?? b.textContent.trim()) === name);
const press = async (name: string): Promise<void> => {
  const found = button(name);
  if (found === undefined) throw new Error(`no button ${name}`);
  found.click();
  await flush();
};
const choose = async (ref: string): Promise<void> => {
  const select = root.querySelector<HTMLSelectElement>(".pb-entry select");
  if (select === null) throw new Error("no choice of people");
  select.value = ref;
  select.dispatchEvent(new Event("change", { bubbles: true }));
  await flush();
};

describe("my entries", () => {
  it("asks for today and for what is still open from before, only the person's own", async () => {
    const { asked } = mount("mine", [order()]);
    await flush();
    const today = localDate(new Date());
    expect(asked.map((o) => o?.where)).toEqual([
      { _assigned: "me", due_on: { lt: today }, done_at: { is_null: true } },
      { _assigned: "me", due_on: today },
    ]);
    await press("All");
    expect(asked.at(-1)?.where).toEqual({ _assigned: "me" });
  });

  it("offers one step at a time and writes its time only while it is open", async () => {
    const { update } = mount("mine", [order()]);
    await flush();
    expect(button("Done: Example Ltd")).toBeUndefined();
    await press("Accepted: Example Ltd");
    const [table, where, set] = update.mock.calls[0] ?? [];
    expect([table, where]).toEqual(["orders", { id: ROW, _assigned: "me", accepted_at: { is_null: true } }]);
    expect(Object.keys(set ?? {})).toEqual(["accepted_at"]);
    expect(root.textContent).toContain("“Example Ltd”: Accepted.");
  });

  it("takes a photo along with the last step", async () => {
    const { update } = mount("mine", [order({ accepted_at: AT })]);
    await flush();
    await press("Add photo: Example Ltd");
    await press("Done: Example Ltd");
    expect(update.mock.calls[0]?.[2]).toMatchObject({ done_photo: "00000000-0000-4000-8000-000000000001" });
  });

  it("says when the entry was taken away in the meantime", async () => {
    mount("mine", [order()], {}, { update: () => Promise.resolve({ count: 0 }) });
    await flush();
    await press("Accepted: Example Ltd");
    expect(root.querySelector('[role="alert"]')?.textContent).toContain("has changed in the meantime");
  });

  it("names nobody else", async () => {
    const step = { kind: "assigned", at: AT, by: { me: false }, to: { me: true } } as const;
    mount("mine", [order()], { assignee: { me: true }, steps: [step] });
    await flush();
    expect(root.querySelector("details")?.textContent).toContain("assigned to you by somebody else");
    expect(root.querySelector<HTMLSelectElement>(".pb-entry select")).toBeNull();
  });
});

describe("assigning", () => {
  it("starts with what nobody has and assigns the chosen person", async () => {
    const { asked, assign } = mount("assign", [order()]);
    await flush();
    expect(asked[0]?.where).toEqual({ _assigned: "nobody" });
    await press("Assign: Example Ltd");
    expect(assign).not.toHaveBeenCalled(); // nobody chosen
    await choose(BEN.ref);
    await press("Assign: Example Ltd");
    expect(assign).toHaveBeenCalledWith("orders", ROW, BEN.ref);
    expect(root.textContent).toContain("“Example Ltd” is assigned to Ben.");
  });

  it("a filter chosen while the list is still being read counts", async () => {
    const waiting: ((rows: readonly Row[]) => void)[] = [];
    const query = ((_table: string, options?: StoreQueryOptions) =>
      new Promise<{ rows: readonly Row[]; nextPageToken: null }>((resolve) => {
        waiting.push((rows) => {
          resolve({ rows: options?.where?.["_assigned"] === "nobody" ? [] : rows, nextPageToken: null });
        });
      })) as unknown as StudioClient["store"]["query"];
    mount("assign", [], { assignee: { me: false, ...ANNA } }, { query });
    await flush();
    await press("Assigned");
    for (const answer of waiting.reverse()) answer([order()]);
    await flush();
    expect(root.textContent).toContain("Assigned to Anna");
  });

  it("asks before a given confirmation is lost", async () => {
    const { assign } = mount("assign", [order({ accepted_at: AT })], { assignee: { me: false, ...ANNA } });
    await flush();
    expect(root.textContent).toContain("Assigned to Anna");
    await choose(BEN.ref);
    await press("Assign: Example Ltd");
    expect(assign).not.toHaveBeenCalled();
    expect(root.textContent).toContain("removes the confirmation");
    await press("Assign: Example Ltd");
    expect(assign).toHaveBeenCalledTimes(1);
  });

  it("takes an entry back", async () => {
    const { assign } = mount("assign", [order()], { assignee: { me: false, ...ANNA } });
    await flush();
    await press("Take back: Example Ltd");
    expect(assign).toHaveBeenCalledWith("orders", ROW, null);
  });

  it("shows the list without a choice to a person who may not assign", async () => {
    mount("assign", [order()], {}, { assignees: () => Promise.reject(refusal("forbidden_or_not_found")) });
    await flush();
    expect(root.textContent).toContain("You do not have the right to assign them");
    expect(root.querySelector<HTMLSelectElement>(".pb-entry select")).toBeNull();
    expect(root.textContent).toContain("Example Ltd");
  });

  it("explains why a person cannot take an entry", async () => {
    mount("assign", [order()], {}, { assign: () => Promise.reject(refusal("invalid_params", "gateway.assignee_unknown")) });
    await flush();
    await choose(ANNA.ref);
    await press("Assign: Example Ltd");
    expect(root.querySelector('[role="alert"]')?.textContent).toContain("cannot take the entry");
  });

  it("explains that an entry has been assigned too often", async () => {
    mount("assign", [order()], {}, { assign: () => Promise.reject(refusal("conflict", "gateway.assignment_limit")) });
    await flush();
    await choose(ANNA.ref);
    await press("Assign: Example Ltd");
    expect(root.querySelector('[role="alert"]')?.textContent).toContain("assigned so often");
  });
});

it.each(["mine", "assign"] as const)("the screen %s has no accessibility findings and shows sample entries", async (screenId) => {
  handle = renderApp(root, APP, { client: sampleClient(APP, { locale: "de" }), locale: "de", screenId, editor: {} });
  await flush();
  expect(root.querySelectorAll(".pb-entry").length).toBeGreaterThan(0);
  const result = await axe.run(root, { rules: { "color-contrast": { enabled: false }, region: { enabled: false } } });
  expect(result.violations.map((v) => v.id)).toEqual([]);
});

describe("confirmations handed over to a process (ADR-0113)", () => {
  it("says that “Done” went on, and what is missing when it did not", async () => {
    const started = { id: ROW, step: "done_at", status: "started", runId: "4" } as const;
    const update = vi.fn(() => Promise.resolve({ count: 1, handovers: [started] }));
    mount("mine", [order({ accepted_at: AT })], {}, { update });
    await flush();
    await press("Done: Example Ltd");
    expect(update).toHaveBeenCalledTimes(1);
    expect(root.textContent).toContain("“Example Ltd”: Done, handed over.");
    handle?.destroy();
    const open = { id: ROW, step: "done_at", status: "open", code: "unavailable", messageKey: "gateway.flow_target_missing" } as const;
    mount("mine", [order({ accepted_at: AT })], {}, { update: () => Promise.resolve({ count: 1, handovers: [open] }) });
    await flush();
    await press("Done: Example Ltd");
    const alert = root.querySelector('[role="alert"]')?.textContent ?? "";
    expect(alert).toContain("“Example Ltd”: Done.");
    expect(alert).not.toContain("handed over.");
  });

  it("offers the person who confirmed to hand it over again, and nobody else", async () => {
    const submitStep = vi.fn<StudioClient["flow"]["submitStep"]>(() => Promise.resolve({ status: "started", runId: "4" }));
    const base = sampleClient(APP, { locale: "en" });
    const handovers = [{ step: "done_at", mine: true, status: "open" }] as const;
    const client: StudioClient = {
      ...base,
      flow: { ...base.flow, submitStep },
      store: {
        ...base.store,
        query: (() => Promise.resolve({ rows: [order({ accepted_at: AT, done_at: AT })], nextPageToken: null })) as StudioClient["store"]["query"],
        assignments: (_table, ids) => Promise.resolve(ids.map((id) => ({ id, steps: [], handovers }))),
      },
    };
    handle = renderApp(root, APP, { client, locale: "en", screenId: "mine" });
    await flush();
    await press("All");
    expect(root.textContent).toContain("Done: confirmed, not handed over yet");
    await press("Hand over now: Example Ltd, Done");
    expect(submitStep).toHaveBeenCalledWith("orders", ROW, "done_at");
    expect(root.textContent).toContain("“Example Ltd”: Done, handed over.");
    handle.destroy();
    const theirs = [{ step: "done_at", mine: false, status: "open" }] as const;
    mount("assign", [order({ accepted_at: AT, done_at: AT })], { handovers: theirs });
    await flush();
    await press("All");
    expect(root.textContent).toContain("Done: confirmed, not handed over yet");
    expect(button("Hand over now: Example Ltd, Done")).toBeUndefined();
  });

  it("shows the driver what became of their run, with its notes, and offers nothing to repeat", async () => {
    const handovers = [{ step: "done_at", mine: true, status: "approved", runId: "4", decision: "approve", notes: { dispatch: "Invoice goes out tomorrow." } }] as const;
    mount("mine", [order({ accepted_at: AT, done_at: AT })], { handovers });
    await flush();
    await press("All");
    const line = root.querySelector(".pb-entry-handovers li")?.textContent ?? "";
    expect(line).toContain("Done, handed over:");
    expect(line).toContain("Approved");
    expect(line).toContain("Invoice goes out tomorrow.");
    expect(root.querySelector(".pb-entry-handovers .pb-run-state")).not.toBeNull();
    expect(button("Hand over now: Example Ltd, Done")).toBeUndefined();
    expect(button("Check again: Example Ltd, Done")).toBeUndefined();
  });
});
