/** Documents: capture through the shell and reading through the gateway (ADR-0103). */
import { afterEach, describe, expect, it, vi } from "vitest";

import type { DocumentOutcome, DocumentRequest } from "../src/bridge/index.js";
import { validateParams } from "../src/bridge/index.js";
import { KilledError, MediaCancelledError, NO_IMAGE_MODEL_KEY } from "../src/index.js";
import type { DocumentReadRequest } from "../src/index.js";
import { harness, type Harness } from "./helpers.js";

let h: Harness | undefined;

afterEach(() => {
  h?.close();
  h = undefined;
});

const ID = "0b4c3a5e-6d7f-4a1b-9c2d-3e4f5a6b7c8d";
const PAGE = { attachmentId: ID, width: 1448, height: 2048, bytes: 181_000 };

function documentHost(outcome: DocumentOutcome) {
  return { captureDocument: vi.fn<(request: DocumentRequest) => Promise<DocumentOutcome>>(() => Promise.resolve(outcome)) };
}

const REQUEST: DocumentReadRequest = {
  model: "vision",
  pages: [ID],
  fields: [
    { name: "number", label: "Number", type: "text", hint: "top right" },
    { name: "kind", label: "Kind", type: "choice", options: ["A", "B"] },
  ],
  checks: ["dangerous_goods"],
};
const ANSWER = {
  pages: ["Delivery note 4711"],
  complete: true,
  fields: { number: { status: "read", value: "4711", in_text: true }, kind: { status: "not_read", value: null, in_text: null } },
  opinions: { dangerous_goods: "no" },
  model: "vision",
};

describe("media.captureDocument", () => {
  it("returns every page and never touches the gateway", async () => {
    const host = documentHost({ status: "captured", pages: [PAGE, PAGE] });
    h = harness({ host });
    await expect(h.client.media.captureDocument({ maxPages: 3 })).resolves.toEqual({ pages: [{ ...PAGE, mime: "image/jpeg" }, { ...PAGE, mime: "image/jpeg" }] });
    expect(host.captureDocument.mock.calls[0]?.[0]).toEqual({ maxEdge: 2048, maxPages: 3 });
    expect(h.transport.calls).toHaveLength(0);
  });

  it("allows four pages by default", async () => {
    const host = documentHost({ status: "captured", pages: [PAGE] });
    h = harness({ host });
    await h.client.media.captureDocument();
    expect(host.captureDocument.mock.calls[0]?.[0]).toEqual({ maxEdge: 2048, maxPages: 4 });
  });

  it("maps cancelling, a kill switch and a missing dialog", async () => {
    h = harness({ host: documentHost({ status: "cancelled" }) });
    await expect(h.client.media.captureDocument()).rejects.toBeInstanceOf(MediaCancelledError);
    h.close();
    const onKilled = vi.fn();
    h = harness({ host: { ...documentHost({ status: "refused", code: "killed" }), onKilled } });
    await expect(h.client.media.captureDocument()).rejects.toBeInstanceOf(KilledError);
    expect(onKilled).toHaveBeenCalledOnce();
    h.close();
    h = harness({ host: {} });
    await expect(h.client.media.captureDocument()).rejects.toMatchObject({ code: "unsupported" });
  });

  it("refuses more than eight pages before a dialog opens", () => {
    expect(validateParams("media.document", { max_pages: 8 }, 1000)).toBe(true);
    for (const params of [{ max_pages: 9 }, { max_pages: 0 }, { max_edge: 10 }, { pages: 1 }]) {
      expect(validateParams("media.document", params, 1000)).toBe(false);
    }
  });
});

describe("documents.read", () => {
  it("sends fields and pages and returns checked readings", async () => {
    h = harness({ fixtures: { document: { result: ANSWER } } });
    const reading = await h.client.documents.read(REQUEST);
    expect(reading.fields).toEqual({ number: { status: "read", value: "4711", inText: true }, kind: { status: "not_read", value: null, inText: null } });
    expect(reading).toMatchObject({ pages: ["Delivery note 4711"], complete: true, opinions: { dangerous_goods: "no" }, model: "vision" });
    expect(h.transport.calls[0]?.params).toEqual({ model: "vision", attachments: [ID], fields: REQUEST.fields, checks: ["dangerous_goods"] });
  });

  it("sends a dictated text instead of pages", async () => {
    h = harness({ fixtures: { document: { result: { ...ANSWER, opinions: { hazardous_waste: "unclear" } } } } });
    const reading = await h.client.documents.read({ model: "plain", text: "Rubble for site 4", fields: REQUEST.fields, checks: ["hazardous_waste"] });
    expect(reading.opinions).toEqual({ hazardous_waste: "unclear" });
    expect(h.transport.calls[0]?.params).toEqual({ model: "plain", text: "Rubble for site 4", fields: REQUEST.fields, checks: ["hazardous_waste"] });
  });

  it("says that no model reads images", async () => {
    h = harness();
    await expect(h.client.documents.read(REQUEST)).rejects.toMatchObject({ code: "method_not_allowed", messageKey: NO_IMAGE_MODEL_KEY });
  });

  it.each([
    ["a status it does not know", { ...ANSWER, fields: { number: { status: "guessed", value: "1", in_text: null } } }],
    ["a value that is no single value", { ...ANSWER, fields: { number: { status: "read", value: ["1"], in_text: null } } }],
    ["another view", { ...ANSWER, opinions: { dangerous_goods: "free" } }],
    ["no pages", { ...ANSWER, pages: "text" }],
  ])("refuses %s", async (_, result) => {
    h = harness({ fixtures: { document: { result } } });
    await expect(h.client.documents.read(REQUEST)).rejects.toMatchObject({ code: "protocol_error" });
  });

  it("takes a closed set of parameters", () => {
    const good = { model: "vision", attachments: [ID], fields: [{ name: "a", label: "A", type: "text" }] };
    expect(validateParams("document.read", good, 1000)).toBe(true);
    const field = good.fields[0];
    const many = (count: number) => ({ ...good, fields: Array.from({ length: count }, (_, i) => ({ ...field, name: `f${String(i)}` })) });
    expect(validateParams("document.read", many(56), 10_000)).toBe(true);
    expect(validateParams("document.read", many(57), 10_000)).toBe(false);
    for (const params of [
      { ...good, prompt: "x" },
      { ...good, attachments: [] },
      { ...good, attachments: ["x"] },
      { ...good, attachments: Array.from({ length: 9 }, () => ID) },
      { ...good, fields: [] },
      { ...good, fields: [{ ...field, type: "photo" }] },
      { ...good, fields: [{ ...field, type: "choice" }] },
      { ...good, fields: [{ ...field, options: ["a"] }] },
      { ...good, fields: [{ ...field, name: "A b" }] },
      { ...good, checks: ["other"] },
      { ...good, checks: ["dangerous_goods", "dangerous_goods"] },
      { ...good, text: "both" },
      { model: "vision", fields: good.fields },
      { model: "vision", fields: good.fields, text: "" },
      { model: "vision", fields: good.fields, text: "x".repeat(12_001) },
    ]) {
      expect(validateParams("document.read", params, 1000)).toBe(false);
    }
  });

  it("names the models that read images", async () => {
    h = harness({ fixtures: { app: { slug: "a", name: "A", version: "1", status: "draft", image_models: ["vision"] } } });
    expect((await h.client.app.info()).imageModels).toEqual(["vision"]);
  });
});
