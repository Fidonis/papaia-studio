/** Workflow block (ADR-0071): starts a papaia Flow run through a flow egress target. */
import type { FlowResult, JsonObject, StudioClient } from "@papaia-studio/sdk";
import axe from "axe-core";
import { afterEach, beforeEach, describe, expect, it } from "vitest";

import { deriveManifestSpec } from "../src/derive.js";
import { renderApp, type AppHandle } from "../src/render/app.js";
import { workflowInput } from "../src/render/workflow.js";
import { sampleClient } from "../src/sample.js";
import type { ScreensV1 } from "../src/types.js";
import { validateScreens } from "../src/validate.js";
import { flush, referenceValidators } from "./helpers.js";

const SCREENS: ScreensV1 = {
  version: 1,
  screens: [
    {
      id: "main",
      title: "Leave",
      blocks: [
        {
          id: "start",
          type: "workflow",
          target: "leave-request",
          title: "Request leave",
          label: "Submit",
          fields: [
            { name: "days", label: "Days", type: "number", required: true },
            { name: "note", label: "Note", type: "longtext" },
          ],
        },
      ],
    },
  ],
};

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

function fakeClient(): { client: StudioClient; starts: [string, JsonObject | undefined][] } {
  const base = sampleClient(SCREENS);
  const starts: [string, JsonObject | undefined][] = [];
  const start = (target: string, input?: JsonObject): Promise<FlowResult> => {
    starts.push([target, input]);
    return Promise.resolve({ delivered: true, runId: "42", state: "running" });
  };
  return { client: { ...base, flow: { ...base.flow, start } }, starts };
}

function type(input: HTMLInputElement | HTMLTextAreaElement, value: string): void {
  input.value = value;
  input.dispatchEvent(new Event("input", { bubbles: true }));
}

describe("workflow block", () => {
  it("validates and derives exactly its flow target", () => {
    expect(validateScreens(SCREENS)).toMatchObject({ ok: true });
    expect(referenceValidators().screens(SCREENS)).toBe(true);
    const derived = deriveManifestSpec(SCREENS);
    expect(derived.permissions).toEqual([{ kind: "egress", channel: "flow", targets: ["leave-request"] }]);
    expect(referenceValidators().spec({ permissions: derived.permissions })).toEqual([]);
    const url = { ...SCREENS, screens: [{ id: "m", title: "M", blocks: [{ id: "s", type: "workflow", target: "https://flow.example" }] }] };
    expect(referenceValidators().screens(url)).toBe(false);
  });

  it("builds typed input and names the first missing or wrong field", () => {
    const fields = SCREENS.screens[0]?.blocks[0]?.type === "workflow" ? (SCREENS.screens[0].blocks[0].fields ?? []) : [];
    expect(workflowInput(fields, { days: "2,5", note: " x " }, "de")).toEqual({ input: { days: 2.5, note: "x" } });
    expect(workflowInput(fields, { days: "2.500", note: "x" }, "de")).toEqual({ input: { days: 2500, note: "x" } });
    expect(workflowInput(fields, { note: "x" }, "de")).toEqual({ errors: { days: "form.missing" } });
    expect(workflowInput(fields, { days: "many" }, "de")).toEqual({ errors: { days: "workflow.number" } });
  });

  it("starts the run with the entered values and shows the run number", async () => {
    const fake = fakeClient();
    handle = renderApp(root, SCREENS, { client: fake.client, locale: "en" });
    await flush();
    const form = root.querySelector("form");
    const button = root.querySelector<HTMLButtonElement>("button[type=submit]");
    expect(button?.textContent).toBe("Submit");
    if (form === null) throw new Error("form missing");
    form.dispatchEvent(new Event("submit", { cancelable: true }));
    await flush();
    expect(root.textContent).toContain("Please fill in “Days”.");
    expect(fake.starts).toEqual([]);
    const days = root.querySelector<HTMLInputElement>("input");
    if (days === null) throw new Error("input missing");
    type(days, "3");
    await flush();
    form.dispatchEvent(new Event("submit", { cancelable: true }));
    await flush();
    expect(fake.starts).toEqual([["leave-request", { days: 3 }]]);
    expect(root.textContent).toContain("Started. Process number: 42.");
    const results = await axe.run(root);
    expect(results.violations).toEqual([]);
  });

  it("does nothing in the editor preview", async () => {
    const fake = fakeClient();
    handle = renderApp(root, SCREENS, { client: fake.client, locale: "de", editor: {} });
    await flush();
    root.querySelector("form")?.dispatchEvent(new Event("submit", { cancelable: true }));
    await flush();
    expect(fake.starts).toEqual([]);
    expect(root.textContent).toContain("Pflichtfeld");
  });
});
