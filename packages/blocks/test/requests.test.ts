/** Start a process and "My requests" together (ADR-0095): fields, errors, live state and the person's list. */
import type { FlowRunItem, FlowRunState, StudioClient } from "@papaia-studio/sdk";
import axe from "axe-core";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { deriveManifestSpec } from "../src/derive.js";
import { renderApp, type AppHandle } from "../src/render/app.js";
import { problemText, workflowInput, POLL_FOR_MS } from "../src/render/workflow.js";
import { translator } from "../src/render/i18n.js";
import { sampleClient } from "../src/sample.js";
import type { ScreensV1, WorkflowBlock, WorkflowField } from "../src/types.js";
import { validateScreens } from "../src/validate.js";
import { flush } from "./helpers.js";

const FIELDS: WorkflowField[] = [
  { name: "kind", label: "Kind", type: "choice", required: true, options: ["Holiday", "Unpaid"] },
  { name: "half", label: "Half a day", type: "boolean", required: true },
  { name: "days", label: "Days", type: "number", required: true },
  { name: "note", label: "Note", type: "longtext" },
];
const START: WorkflowBlock = { id: "start", type: "workflow", target: "leave", title: "Request leave", fields: FIELDS };
const app = (start: WorkflowBlock = START, mine = true): ScreensV1 => ({ version: 1, screens: [{ id: "main", title: "Leave", blocks: [start, ...(mine ? [{ id: "mine", type: "requests" as const, target: "leave" }] : [])] }] });

let root: HTMLElement;
let handle: AppHandle | undefined;
let hidden = false;

beforeEach(() => {
  root = document.createElement("div");
  document.body.replaceChildren(root);
  hidden = false;
  vi.spyOn(document, "hidden", "get").mockImplementation(() => hidden);
});

afterEach(() => {
  handle?.destroy();
  handle = undefined;
  vi.useRealTimers();
});

interface Fake {
  readonly client: StudioClient;
  readonly start: ReturnType<typeof vi.fn<StudioClient["flow"]["start"]>>;
  readonly run: ReturnType<typeof vi.fn<StudioClient["flow"]["run"]>>;
  readonly runs: ReturnType<typeof vi.fn<StudioClient["flow"]["runs"]>>;
}

function mount(screens: ScreensV1 = app(), locale: "de" | "en" = "en"): Fake {
  const base = sampleClient(screens);
  const start = vi.fn<StudioClient["flow"]["start"]>(() => Promise.resolve({ delivered: true, runId: "42", state: "running" }));
  const run = vi.fn<StudioClient["flow"]["run"]>(() => Promise.resolve({ runId: "42", state: "running", status: "running" }));
  const runs = vi.fn<StudioClient["flow"]["runs"]>(() => Promise.resolve([]));
  const client: StudioClient = { ...base, flow: { ...base.flow, start, run, runs } };
  handle = renderApp(root, screens, { client, locale });
  return { client, start, run, runs };
}

const state = (status: FlowRunState["status"], decision?: string): FlowRunState => ({ runId: "42", state: "x", status, ...(decision === undefined ? {} : { decision }) });
const control = (label: string): HTMLInputElement => {
  const id = [...root.querySelectorAll("label")].find((l) => l.textContent.startsWith(label))?.htmlFor ?? "";
  const found = root.querySelector<HTMLInputElement>(`#${id}`);
  if (found === null) throw new Error(`no field ${label}`);
  return found;
};
function enter(label: string, value: string): void {
  const input = control(label);
  input.value = value;
  input.dispatchEvent(new Event(input.tagName === "SELECT" ? "change" : "input", { bubbles: true }));
}
const send = async (): Promise<void> => {
  root.querySelector("form")?.dispatchEvent(new Event("submit", { cancelable: true }));
  await flush();
};
const fill = async (): Promise<void> => {
  enter("Kind", "Holiday");
  enter("Days", "3");
  await flush();
};
const start = (): string => root.querySelector('[data-block-id="start"]')?.textContent ?? "";
const mine = (): string => root.querySelector('[data-block-id="mine"]')?.textContent ?? "";

describe("fields of a process", () => {
  it("validates choices, derives one permission for both blocks and refuses a display", () => {
    expect(validateScreens(app())).toMatchObject({ ok: true });
    expect(deriveManifestSpec(app()).permissions).toEqual([{ kind: "egress", channel: "flow", targets: ["leave"] }]);
    expect(deriveManifestSpec({ version: 1, screens: [{ id: "m", title: "M", blocks: [{ id: "mine", type: "requests", target: "leave" }] }] }).permissions).toEqual([{ kind: "egress", channel: "flow", targets: ["leave"] }]);
    expect(validateScreens({ ...app(undefined, true), display: {} })).toMatchObject({ ok: false });
  });

  it("sends yes and no and one of the choices", async () => {
    const { start: sent } = mount();
    await flush();
    await fill();
    control("Half a day").click();
    await flush();
    await send();
    expect(sent).toHaveBeenCalledWith("leave", { kind: "Holiday", half: true, days: 3 });
    expect(workflowInput(FIELDS, { kind: "Unpaid", days: "1" }, "en")).toEqual({ input: { kind: "Unpaid", half: false, days: 1 } });
  });

  it("marks every field that is missing and goes to the first one", async () => {
    const { start: sent } = mount();
    await flush();
    await send();
    expect(sent).not.toHaveBeenCalled();
    expect(control("Kind").getAttribute("aria-invalid")).toBe("true");
    expect(control("Days").getAttribute("aria-invalid")).toBe("true");
    expect(document.activeElement).toBe(control("Kind"));
    const described = control("Days").getAttribute("aria-describedby") ?? "";
    expect(root.querySelector(`#${described}`)?.textContent).toBe("Please fill in “Days”.");
    enter("Kind", "Holiday");
    await flush();
    expect(control("Kind").getAttribute("aria-invalid")).toBeNull();
    expect((await axe.run(root)).violations).toEqual([]);
  });

  it("shows which rule of the process an entry breaks, and keeps the entries", async () => {
    const { start: sent } = mount();
    await flush();
    await fill();
    sent.mockRejectedValueOnce(Object.assign(new Error("x"), { code: "invalid_params", messageKey: "gateway.flow_input_invalid", fields: [{ field: "days", rule: "range", min: 0.5, max: 30 }] }));
    await send();
    expect(start()).toContain("“Days” must be between 0.5 and 30.");
    expect(start()).toContain("Flow did not accept all entries.");
    expect(document.activeElement).toBe(control("Days"));
    expect(control("Days").value).toBe("3");
    // A rule about a field the form does not have: the process was changed.
    sent.mockRejectedValueOnce(Object.assign(new Error("x"), { code: "invalid_params", messageKey: "gateway.flow_input_invalid", fields: [{ field: "cost_centre", rule: "required" }] }));
    await send();
    expect(start()).toContain("The workflow has changed and no longer fits this form.");
    expect(start()).not.toContain("cost_centre");
  });

  it("has words for every rule Flow names", () => {
    for (const locale of ["de", "en"] as const) {
      const t = translator(locale);
      const texts = ["required", "type", "range", "length", "date", "choice", "unknown", "invalid"].map((rule) => problemText({ field: "f", rule, min: 1, max: 1200 }, "Feld", t, locale));
      expect(texts.every((x) => x.includes("Feld") && !/[{}]/u.test(x))).toBe(true);
      expect(problemText({ field: "f", rule: "length", max: 1200 }, "Feld", t, locale)).toContain(locale === "de" ? "höchstens 1.200" : "at most 1,200");
    }
  });

  it.each([
    ["gateway.flow_delegation_required", "Vollmacht"],
    ["gateway.flow_quota", "keine weiteren Anträge"],
    ["gateway.flow_not_startable", "lässt sich gerade nicht starten"],
    ["gateway.flow_sign_in_again", "neue Anmeldung"],
  ])("%s has a text of its own", async (messageKey, part) => {
    const { start: sent } = mount(app({ ...START, fields: [] }), "de");
    await flush();
    sent.mockRejectedValueOnce(Object.assign(new Error("x"), { code: "conflict", messageKey }));
    await send();
    expect(root.querySelector("[role=alert]")?.textContent).toContain(part);
  });
});

describe("the state after sending", () => {
  const LEAVE = { ...START, fields: [] };
  /** Timers of the block only; promises and renders stay real. */
  const clock = (): void => {
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout", "Date"] });
  };
  const settle = async (): Promise<void> => {
    for (let i = 0; i < 8; i += 1) await vi.advanceTimersByTimeAsync(1);
  };
  const sendNow = async (): Promise<void> => {
    await settle();
    root.querySelector("form")?.dispatchEvent(new Event("submit", { cancelable: true }));
    await settle();
  };

  it("points at My requests, follows the run and stops at the decision", async () => {
    clock();
    const { run, runs } = mount(app(LEAVE));
    await sendNow();
    expect(start()).toContain("Sent. You find the state under My requests.");
    expect(start()).toContain("In progress");
    // The list reads again as soon as something was sent.
    expect(runs).toHaveBeenCalledTimes(2);
    run.mockResolvedValue(state("waiting"));
    await vi.advanceTimersByTimeAsync(5_000);
    expect(run).toHaveBeenCalledWith("leave", "42");
    expect(start()).toContain("Waiting for a decision");
    run.mockResolvedValue(state("rejected"));
    runs.mockResolvedValue([{ runId: "42", startedAt: "2026-12-01T08:00:00Z", status: "rejected" }]);
    await vi.advanceTimersByTimeAsync(5_000);
    await settle();
    // Rejected reads rejected in both blocks, never completed.
    for (const shown of [start(), mine()]) {
      expect(shown).toContain("Rejected");
      expect(shown).not.toContain("Completed");
    }
    const asked = run.mock.calls.length;
    await vi.advanceTimersByTimeAsync(60_000);
    expect(run).toHaveBeenCalledTimes(asked);
  });

  it("asks less often after a minute and ends after ten", async () => {
    clock();
    const { run } = mount(app(LEAVE, false));
    await sendNow();
    expect(start()).toContain("Started. Run number: 42.");
    await vi.advanceTimersByTimeAsync(60_000);
    const first = run.mock.calls.length;
    expect(first).toBeGreaterThanOrEqual(11);
    await vi.advanceTimersByTimeAsync(60_000);
    expect(run.mock.calls.length - first).toBeLessThanOrEqual(5);
    await vi.advanceTimersByTimeAsync(POLL_FOR_MS);
    const last = run.mock.calls.length;
    expect(start()).toContain("The state is no longer refreshed here. Last known state: In progress.");
    await vi.advanceTimersByTimeAsync(POLL_FOR_MS);
    expect(run).toHaveBeenCalledTimes(last);
  });

  it("asks nothing while the page is hidden, and at once when it is shown", async () => {
    clock();
    const { run } = mount(app(LEAVE));
    await sendNow();
    hidden = true;
    await vi.advanceTimersByTimeAsync(120_000);
    expect(run).not.toHaveBeenCalled();
    hidden = false;
    run.mockResolvedValue(state("approved"));
    document.dispatchEvent(new Event("visibilitychange"));
    await settle();
    expect(run).toHaveBeenCalledTimes(1);
    expect(start()).toContain("Approved");
  });

  it("an unreachable state is said quietly, and the block goes on asking", async () => {
    clock();
    const { run } = mount(app(LEAVE));
    await sendNow();
    run.mockRejectedValueOnce(Object.assign(new Error("x"), { code: "unavailable" }));
    await vi.advanceTimersByTimeAsync(5_000);
    expect(start()).toContain("State not available right now");
    expect(root.querySelector("[role=alert]")).toBeNull();
    run.mockResolvedValue(state("completed", "need_info"));
    await vi.advanceTimersByTimeAsync(5_000);
    expect(start()).toContain("Completed · Decision: need_info");
  });

  it("stops when the block goes away, and the author's own confirmation wins", async () => {
    clock();
    const { run } = mount(app({ ...LEAVE, successMessage: "Thank you." }));
    await sendNow();
    expect(start()).toContain("Thank you.");
    expect(start()).toContain("Run number: 42.");
    handle?.destroy();
    handle = undefined;
    await vi.advanceTimersByTimeAsync(60_000);
    expect(run).not.toHaveBeenCalled();
  });
});

describe("My requests", () => {
  const ITEMS: FlowRunItem[] = [
    { runId: "5", startedAt: "2026-12-05T08:00:00Z", status: "waiting" },
    { runId: "4", startedAt: "2026-12-04T08:00:00Z", status: "approved" },
    { runId: "3", startedAt: "2026-12-03T08:00:00Z", status: "rejected", decision: "rejected" },
    { runId: "2", startedAt: "2026-12-02T08:00:00Z", status: "ended" },
    { runId: "1", startedAt: "2026-12-01T08:00:00Z", status: "unknown" },
  ];

  it.each(["en", "de"] as const)("lists the own requests with date, words and shape (%s)", async (locale) => {
    const { runs } = mount(app(), locale);
    runs.mockResolvedValue(ITEMS);
    await flush();
    root.querySelector<HTMLButtonElement>(".pb-data-refresh")?.click();
    await flush();
    const rows = [...root.querySelectorAll('[data-block-id="mine"] li')];
    expect(rows.map((li) => li.querySelector(".pb-run-state")?.textContent)).toEqual(
      locale === "de" ? ["Wartet auf eine Entscheidung", "Genehmigt", "Abgelehnt", "Ohne Ergebnis beendet", "Stand gerade nicht verfügbar"] : ["Waiting for a decision", "Approved", "Rejected", "Ended without a result", "State not available right now"],
    );
    expect(rows.every((li) => li.querySelector("svg[aria-hidden=true]") !== null)).toBe(true);
    // The number the person got when sending names the row.
    expect(rows[0]?.textContent).toContain(locale === "de" ? "Laufnummer: 5." : "Run number: 5.");
    expect(rows[0]?.textContent).toMatch(locale === "de" ? /Gesendet am 05\.12\.2026/u : /Sent on 5 Dec 2026/u);
    expect((await axe.run(root)).violations).toEqual([]);
  });

  it.each(["en", "de"] as const)("names the step a waiting request waits at, as plain text (%s)", async (locale) => {
    const { runs } = mount(app(), locale);
    runs.mockResolvedValue([
      { runId: "7", startedAt: "2026-12-07T08:00:00Z", status: "waiting", waitingStep: { title: "<b>Prüfung</b> durch den Einkauf", kind: "approval" } },
      { runId: "6", startedAt: "2026-12-06T08:00:00Z", status: "waiting", waitingStep: { title: "Versand", kind: "retry" } },
    ]);
    await flush();
    root.querySelector<HTMLButtonElement>(".pb-data-refresh")?.click();
    await flush();
    const rows = [...root.querySelectorAll('[data-block-id="mine"] li')];
    expect(rows.map((li) => li.querySelector(".pb-run-state")?.textContent)).toEqual(
      locale === "de"
        ? ["Wartet auf: <b>Prüfung</b> durch den Einkauf", "Wird gleich erneut versucht: Versand"]
        : ["Waiting for: <b>Prüfung</b> durch den Einkauf", "Trying again shortly: Versand"],
    );
    expect(root.querySelector('[data-block-id="mine"] b')).toBeNull();
  });

  it("says when there is none, and quietly when Flow is not there", async () => {
    const { runs } = mount();
    await flush();
    expect(mine()).toContain("in the last 90 days and have not deleted");
    runs.mockRejectedValue(Object.assign(new Error("x"), { code: "unavailable" }));
    root.querySelector<HTMLButtonElement>(".pb-data-refresh")?.click();
    await flush();
    expect(mine()).toContain("State not available right now");
    expect(root.querySelector('[data-block-id="mine"] [role=alert]')).toBeNull();
    // The refresh button stays the way back.
    runs.mockResolvedValue(ITEMS);
    root.querySelector<HTMLButtonElement>(".pb-data-refresh")?.click();
    await flush();
    expect(mine()).toContain("Approved");
  });

  it("an app that carries an older SDK shows the quiet state instead of stopping", async () => {
    const screens = app();
    const base = sampleClient(screens);
    const flow = Object.fromEntries(Object.entries(base.flow).filter(([name]) => name !== "runs")) as unknown as StudioClient["flow"];
    handle = renderApp(root, screens, { client: { ...base, flow }, locale: "en" });
    await flush();
    expect(mine()).toContain("State not available right now");
  });

  it("the builder's preview shows samples and says so", async () => {
    const screens = app();
    handle = renderApp(root, screens, { client: sampleClient(screens), locale: "de", editor: {} });
    await flush();
    expect(mine()).toContain("Beispieldaten");
    expect(mine()).toContain("Abgelehnt");
  });
});

describe("what a run says to its starter", () => {
  it("shows the notes as plain text under the state", async () => {
    const { runs } = mount(app(START, true));
    runs.mockResolvedValue([{ runId: "42", startedAt: "2026-12-01T08:00:00Z", status: "completed", notes: { result: "Abgeschlossen.\nDanke.", raw: "<b>no markup</b>" } }]);
    await flush();
    root.querySelector<HTMLButtonElement>(".pb-data-refresh")?.click();
    await flush();
    const notes = root.querySelectorAll('[data-block-id="mine"] .pb-run-note');
    expect([...notes].map((n) => n.textContent)).toEqual(["Abgeschlossen.\nDanke.", "<b>no markup</b>"]);
    expect(root.querySelector('[data-block-id="mine"] b')).toBeNull();
    expect((await axe.run(root)).violations).toEqual([]);
  });
});
