/**
 * Write without code (S-04 no. 1): a table row action binds a writing
 * function of a connection to the row's fields. The block asks nothing
 * itself; the shell confirms before the gateway sends anything.
 */
import { readFileSync } from "node:fs";
import { join } from "node:path";

import type { JsonObject, StudioClient } from "@papaia-studio/sdk";
import { afterEach, beforeEach, describe, expect, it } from "vitest";

import { deriveManifestSpec } from "../src/derive.js";
import { renderApp, type AppHandle } from "../src/render/app.js";
import { actionArgs } from "../src/render/table.js";
import { sampleClient } from "../src/sample.js";
import type { ScreensV1 } from "../src/types.js";
import { validateScreens } from "../src/validate.js";
import { flush, referenceValidators, REPO_ROOT } from "./helpers.js";

const CASE = JSON.parse(
  readFileSync(join(REPO_ROOT, "packages", "core", "tests", "fixtures", "screens", "10-table-write-action.json"), "utf8"),
) as { screens: ScreensV1; derived: { permissions: unknown[] } };

const SCREENS = CASE.screens;

type Call = [string, string, JsonObject | undefined];

function client(answer: (tool: string) => Promise<unknown>): { client: StudioClient; calls: Call[] } {
  const calls: Call[] = [];
  const base = sampleClient(SCREENS);
  const call = (connector: string, tool: string, args?: JsonObject): Promise<unknown> => {
    calls.push([connector, tool, args]);
    if (tool === "list_documents") return Promise.resolve({ results: [{ id: 7, title: "Invoice 1001" }] });
    if (tool === "list_drafts") return Promise.resolve({ rows: [] });
    return answer(tool);
  };
  return { client: { ...base, data: { ...base.data, call: call as StudioClient["data"]["call"] } }, calls };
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

async function mount(answer: (tool: string) => Promise<unknown>): Promise<Call[]> {
  const fake = client(answer);
  handle = renderApp(root, SCREENS, { client: fake.client, locale: "en" });
  await flush();
  return fake.calls;
}

function actionButton(): HTMLButtonElement {
  const button = root.querySelector<HTMLButtonElement>('[data-block-id="docs"] td.pb-actions button');
  if (button === null) throw new Error("no action button");
  return button;
}

describe("row actions", () => {
  it("are valid screens and derive one write and one delete permission (shared case 10)", () => {
    expect(validateScreens(SCREENS)).toMatchObject({ ok: true });
    expect(referenceValidators().screens(SCREENS)).toBe(true);
    const derived = deriveManifestSpec(SCREENS);
    expect(derived.permissions).toEqual(CASE.derived.permissions);
    expect(referenceValidators().spec({ permissions: derived.permissions })).toEqual([]);
  });

  it("take arguments from the row's fields and fixed values", () => {
    const action = { label: "x", connector: "c", tool: "t", args: { document_id: { field: "id" }, tag: { value: "ok" } } };
    expect(actionArgs(action, { id: 7 })).toEqual({ document_id: 7, tag: "ok" });
    expect(actionArgs(action, { title: "no id" })).toBeUndefined();
  });

  it("call the writing function with the row's values and reload the rows", async () => {
    const calls = await mount(() => Promise.resolve({ ok: true }));
    const button = actionButton();
    expect(button.textContent).toBe("Geprüft");
    expect(button.getAttribute("aria-label")).toBe("Geprüft: Invoice 1001");
    button.click();
    await flush();
    expect(calls.filter(([, tool]) => tool === "set_tag")).toEqual([["paperless", "set_tag", { document_id: 7, tag: "geprüft" }]]);
    expect(calls.filter(([, tool]) => tool === "list_documents").length).toBeGreaterThanOrEqual(2);
    expect(root.querySelector('[data-block-id="docs"] [role="status"]')?.textContent).toBe("Geprüft: done.");
  });

  it("say that nothing changed when the person cancelled the shell's dialog", async () => {
    await mount(() => Promise.reject(Object.assign(new Error("x"), { code: "confirmation_required" })));
    actionButton().click();
    await flush();
    expect(root.querySelector('[data-block-id="docs"] [role="status"]')?.textContent).toBe("Nothing was changed.");
  });

  it("name the connection when it refused the person", async () => {
    await mount(() => Promise.reject(Object.assign(new Error("x"), { code: "downstream_denied" })));
    actionButton().click();
    await flush();
    expect(root.querySelector('[data-block-id="docs"] [role="status"]')?.textContent).toBe(
      "You do not have the right for this in paperless. Nothing was changed.",
    );
  });
});
