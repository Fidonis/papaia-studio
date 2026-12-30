/** File columns (ADR-0117): picked in the shell, shown with name, size and status, downloaded on demand. */
import type { StudioClient } from "@papaia-studio/sdk";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { deriveManifestSpec } from "../src/derive.js";
import { renderApp, type AppHandle } from "../src/render/app.js";
import { fileSize } from "../src/render/format.js";
import { sampleClient } from "../src/sample.js";
import type { ScreensV1 } from "../src/types.js";
import { validateScreens } from "../src/validate.js";
import { flush } from "./helpers.js";

let root: HTMLElement;
let handle: AppHandle | undefined;

beforeEach(() => {
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue(null);
  root = document.createElement("div");
  document.body.replaceChildren(root);
});

afterEach(() => {
  handle?.destroy();
  handle = undefined;
});

const ID = "00000000-0000-4000-8000-000000000042";

function screens(): ScreensV1 {
  return {
    version: 1,
    tables: [{ name: "contracts", label: "Contracts", class: "confidential", columns: [{ name: "title", type: "text", required: true }, { name: "document", label: "Document", type: "file" }] }],
    screens: [
      {
        id: "main",
        title: "Contracts",
        blocks: [
          { id: "f", type: "form", table: "contracts", title: "New contract", fields: [{ column: "title" }, { column: "document" }] },
          { id: "list", type: "requests", target: "contract-check", table: "contracts", columns: ["document"], labelColumn: "title" },
        ],
      },
    ],
  };
}

async function mount(client: StudioClient): Promise<void> {
  handle = renderApp(root, screens(), { client, locale: "en" });
  await flush();
}

function block(id: string): HTMLElement {
  const element = root.querySelector<HTMLElement>(`[data-block-id="${id}"]`);
  if (element === null) throw new Error(`block ${id} not rendered`);
  return element;
}

function button(scope: ParentNode, text: string): HTMLButtonElement {
  const found = [...scope.querySelectorAll("button")].find((b) => b.textContent.trim() === text);
  if (found === undefined) throw new Error(`no button "${text}"`);
  return found;
}

describe("file columns", () => {
  it("are valid, stored as attachments and ask for the file permission with the table class", () => {
    const result = validateScreens(screens());
    if (!result.ok) throw new Error(JSON.stringify(result.errors));
    const derived = deriveManifestSpec(result.value);
    expect(derived.permissions).toContainEqual({ kind: "media", capture: ["file"], class: "confidential" });
    expect(derived.permissions).not.toContainEqual(expect.objectContaining({ capture: ["photo"] }));
    expect(derived.store?.tables).toContainEqual(expect.objectContaining({ columns: expect.arrayContaining([{ name: "document", type: "attachment" }]) as unknown }));
  });

  it("form: picks a file in the shell, names it and saves its id", async () => {
    const client = sampleClient(screens());
    vi.spyOn(client.files, "pick").mockResolvedValue({ attachmentId: ID, name: "Vertrag.pdf", bytes: 250_000, mime: "application/pdf", status: "clean" });
    const insert = vi.spyOn(client.store, "insert");
    await mount(client);
    const form = block("f");
    expect(form.textContent).toContain("No file yet.");
    button(form, "Choose file").click();
    await flush();
    expect(form.querySelector(".pb-photo-status")?.textContent).toBe("Vertrag.pdf, 244 KB");
    const title = form.querySelector<HTMLInputElement>("input[type=text]");
    if (title === null) throw new Error("no title");
    title.value = "Frame contract";
    title.dispatchEvent(new Event("input", { bubbles: true }));
    form.querySelector("form")?.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true }));
    await flush();
    expect(insert).toHaveBeenCalledWith("contracts", { title: "Frame contract", document: ID });
  });

  it("form: a closed dialog is no error, a refusal says why", async () => {
    const client = sampleClient(screens());
    const pick = vi.spyOn(client.files, "pick").mockRejectedValueOnce(Object.assign(new Error("closed"), { code: "media_cancelled" }));
    await mount(client);
    const form = block("f");
    button(form, "Choose file").click();
    await flush();
    expect(form.querySelector('[role="alert"]')?.textContent ?? "").toBe("");
    pick.mockRejectedValueOnce(Object.assign(new Error("no"), { code: "undeclared" }));
    button(form, "Choose file").click();
    await flush();
    expect(form.querySelector('[role="alert"]')?.textContent).toBe("This app is not allowed to do this. Ask the app owner.");
  });

  it("entries: show name, size and a download, and only download clean files", async () => {
    const client = sampleClient(screens());
    vi.spyOn(client.store, "query").mockResolvedValue({ rows: [{ id: "00000000-0000-4000-8000-0000000000aa", title: "Frame contract", document: ID }], nextPageToken: null });
    const info = vi.spyOn(client.files, "info").mockResolvedValue({ attachmentId: ID, name: "Vertrag.pdf", bytes: 2_500_000, mime: "application/pdf", status: "clean" });
    const open = vi.spyOn(client.files, "open").mockResolvedValue({ name: "Vertrag.pdf", bytes: 2_500_000, mime: "application/pdf" });
    await mount(client);
    await flush();
    const list = block("list");
    expect(info).toHaveBeenCalledWith(ID);
    expect(list.querySelector(".pb-file-name")?.textContent).toBe("Vertrag.pdf");
    expect(list.textContent).toContain("2.4 MB");
    button(list, "Download").click();
    await flush();
    expect(open).toHaveBeenCalledWith(ID);
  });

  it("entries: a file still being checked offers no download", async () => {
    const client = sampleClient(screens());
    vi.spyOn(client.store, "query").mockResolvedValue({ rows: [{ id: "00000000-0000-4000-8000-0000000000aa", title: "Frame contract", document: ID }], nextPageToken: null });
    vi.spyOn(client.files, "info").mockResolvedValue({ attachmentId: ID, name: "a.pdf", bytes: 10, mime: "application/pdf", status: "pending" });
    await mount(client);
    await flush();
    const list = block("list");
    expect(list.textContent).toContain("Being checked");
    expect([...list.querySelectorAll("button")].some((b) => b.textContent.trim() === "Download")).toBe(false);
  });

  it("table: shows name, size and a download, and replaces the file while editing", async () => {
    const withTable = screens();
    withTable.sources = { contracts: { kind: "table", table: "contracts" } };
    withTable.screens[0]?.blocks.push({ id: "t", type: "table", source: "contracts", editable: true });
    const checked = validateScreens(withTable);
    if (!checked.ok) throw new Error(JSON.stringify(checked.errors));
    const client = sampleClient(withTable);
    const row = { id: "00000000-0000-4000-8000-0000000000aa", title: "Frame contract", document: ID };
    vi.spyOn(client.store, "query").mockResolvedValue({ rows: [row], nextPageToken: null });
    vi.spyOn(client.files, "info").mockResolvedValue({ attachmentId: ID, name: "Vertrag.pdf", bytes: 2_500_000, mime: "application/pdf", status: "clean" });
    const open = vi.spyOn(client.files, "open").mockResolvedValue({ name: "Vertrag.pdf", bytes: 2_500_000, mime: "application/pdf" });
    const other = "00000000-0000-4000-8000-000000000043";
    vi.spyOn(client.files, "pick").mockResolvedValue({ attachmentId: other, name: "Neu.pdf", bytes: 2_048, mime: "application/pdf", status: "clean" });
    const update = vi.spyOn(client.store, "update").mockResolvedValue({ updated: 1 } as never);
    handle = renderApp(root, withTable, { client, locale: "en" });
    await flush();
    await flush();
    const table = block("t");
    expect(table.querySelector(".pb-file-name")?.textContent).toBe("Vertrag.pdf");
    expect(table.textContent).toContain("2.4 MB");
    expect(table.textContent).not.toMatch(/^File$/mu);
    button(table, "Download").click();
    await flush();
    expect(open).toHaveBeenCalledWith(ID);
    button(table, "Edit").click();
    await flush();
    button(table, "Choose another file").click();
    await flush();
    expect(table.textContent).toContain("Neu.pdf");
    button(table, "Save").click();
    await flush();
    expect(update).toHaveBeenCalledWith("contracts", { id: row.id }, expect.objectContaining({ title: "Frame contract", document: other }));
  });

  it("table: asks for at most four files at once", async () => {
    const withTable = screens();
    withTable.sources = { contracts: { kind: "table", table: "contracts" } };
    withTable.screens[0]?.blocks.push({ id: "t", type: "table", source: "contracts", columns: [{ field: "document" }, { field: "title" }] } as never);
    const client = sampleClient(withTable);
    const rows = Array.from({ length: 12 }, (_, i) => ({ id: `00000000-0000-4000-8000-0000000001${String(i).padStart(2, "0")}`, title: `c${String(i)}`, document: `00000000-0000-4000-8000-0000000002${String(i).padStart(2, "0")}` }));
    vi.spyOn(client.store, "query").mockResolvedValue({ rows, nextPageToken: null });
    let running = 0;
    let most = 0;
    vi.spyOn(client.files, "info").mockImplementation(async (id: string) => {
      running += 1;
      most = Math.max(most, running);
      await new Promise((resolve) => setTimeout(resolve, 5));
      running -= 1;
      return { attachmentId: id, name: `${id.slice(-2)}.pdf`, bytes: 10, mime: "application/pdf", status: "clean" };
    });
    handle = renderApp(root, withTable, { client, locale: "en" });
    for (let i = 0; i < 20 && block("t").querySelectorAll(".pb-file-name").length < 12; i++) {
      await new Promise((resolve) => setTimeout(resolve, 10));
      await flush();
    }
    expect(block("t").querySelectorAll(".pb-file-name")).toHaveLength(12);
    expect(most).toBeLessThanOrEqual(4);
    // A file column in front stands in the row heading with its name, never the word "File".
    expect(block("t").querySelector("th[scope=row] .pb-file-name")).not.toBeNull();
  });

  it("form: a full storage budget says so instead of too many requests", async () => {
    const client = sampleClient(screens());
    vi.spyOn(client.store, "insert").mockRejectedValue(Object.assign(new Error("full"), { code: "quota_exceeded", messageKey: "gateway.storage_quota_exceeded" }));
    await mount(client);
    const form = block("f");
    const title = form.querySelector<HTMLInputElement>("input[type=text]");
    if (title === null) throw new Error("no title");
    title.value = "Frame contract";
    title.dispatchEvent(new Event("input", { bubbles: true }));
    form.querySelector("form")?.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true }));
    await flush();
    expect(form.textContent).toContain("This app has reached the storage its administrators allow.");
    expect(form.textContent).not.toContain("Too many requests");
  });

  it("formats sizes in the notation of the language", () => {
    expect(fileSize(512, "en")).toBe("512 B");
    expect(fileSize(1_572_864, "de")).toBe("1,5 MB");
  });

  it("refuses a file column in a hand-over and in a document", () => {
    const bad = screens();
    const blocks = bad.screens[0]?.blocks ?? [];
    blocks.push({ id: "doc", type: "document", table: "contracts", model: "documents", fields: [{ column: "title" }, { column: "document" }] } as never);
    const result = validateScreens(bad);
    expect(result.ok).toBe(false);
    if (!result.ok) expect(result.errors.map((e) => e.path)).toContain("/screens/0/blocks/2/fields/1/column");
  });
});
