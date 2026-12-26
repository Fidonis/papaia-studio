/** Models of the administration (ADR-0106): keys never enter the form, changes wait, a test names one plain result. */
import { existsSync, readFileSync } from "node:fs";
import { dirname, join } from "node:path";

import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { MODEL_TEST_OUTCOMES } from "../../src/api/gateway";
import type { ConfigChange, LlmModel } from "../../src/api/types";
import { DataCatalogPage } from "../../src/features/admin/catalog/DataCatalogPage";
import { aliasProblem, backendForms, backendProblems, keyName, modelSpec, newModel } from "../../src/features/admin/models/models";
import { axe, json, type Recorded, renderWithProviders, type Rendered, sessionWith } from "../utils";

const BACKEND = { id: "papaia-litellm", base_url: "http://litellm:4000/v1", model: "papaia-chat", api_key_ref: "env:PAPAIA_STUDIO_SECRET_LITELLM", location: "local", max_class: "internal" };
const model = (alias: string, changes: Partial<LlmModel> = {}): LlmModel => ({
  id: `m-${alias}`, alias, backends: [{ ...BACKEND, model: alias }], location: "local", max_class: "internal", required_groups: ["sales"], enabled: true, state: "active", created_at: "2026-12-20T09:00:00Z", pending_change_id: null, platform_bound: "none", platform_max_class: null, ...changes,
});
const change = (name: string): ConfigChange => ({ id: `c-${name}`, collection: "llm-models", name, diff: "+x", status: "pending", is_own: true, proposed_at: "2026-12-20T09:00:00Z", decided_at: null, waiting_for: [] });
const KEY = `sk-${"Abcdefgh12345678".repeat(2)}`;

function open(models: readonly LlmModel[], routes: Record<string, unknown> = {}, roles: readonly string[] = ["platform_admin"]): Rendered {
  return renderWithProviders(<DataCatalogPage />, {
    session: sessionWith(roles),
    path: "/admin/catalog?tab=llm",
    pattern: "/admin/catalog",
    routes: { "GET /api/v1/llm-models": models, "GET /api/v1/config-changes": { items: [], next_page_token: null }, ...routes },
  });
}

function answer(alias: string, status: "applied" | "pending_confirmation", sent: Recorded[]): Record<string, unknown> {
  return {
    [`PUT /api/v1/config/llm-models/${alias}`]: (req: Recorded) => {
      sent.push(req);
      return json({ collection: "llm-models", name: alias, changed: true, diff: "+ x", status, change_id: null }, status === "applied" ? 200 : 202);
    },
  };
}

const row = async (name: RegExp): Promise<HTMLElement> => within(await screen.findByRole("table", { name: /Approved language models/u })).findByRole("row", { name });
const press = async (name: string | RegExp): Promise<void> => { await userEvent.click(await screen.findByRole("button", { name })); };

describe("keys", () => {
  it("takes the name of a place and nothing that could be the key", () => {
    expect(keyName("env", "LITELLM")).toBe("LITELLM");
    expect(keyName("env", " env:PAPAIA_STUDIO_SECRET_LITELLM ")).toBe("LITELLM");
    expect(keyName("env", "PAPAIA_STUDIO_SECRET_LITELLM")).toBe("LITELLM");
    expect(keyName("file", "/run/secrets/papaia-studio/models.key")).toBe("models.key");
    for (const bad of [KEY, `env:${KEY}`, "a1b2c3", "ABCDEFGH12345678ABCDEFGH", "env:HOME", "Bearer abcdefghij"]) expect(keyName("env", bad)).toBeNull();
    for (const bad of [KEY, "../../etc/passwd", "/etc/passwd", "a1b2c3d4e5f6a7b8c9d0e1f2"]) expect(keyName("file", bad)).toBeNull();
  });
});

describe("the form", () => {
  it("keeps what it does not show, and the groups and the switch of an entry", () => {
    const stored = model("a", { enabled: false, backends: [{ ...BACKEND, extra: 1 }, { ...BACKEND, id: "second" }] });
    const spec = modelSpec(backendForms(stored), stored);
    expect(spec).toEqual({ required_groups: ["sales"], enabled: false, backends: [{ ...BACKEND, extra: 1, images: false }, { ...BACKEND, id: "second", images: false }] });
    expect(modelSpec([], model("a", { enabled: false, state: "pending_creation" }))["enabled"]).toBe(true);
  });

  it("starts with address, key and name in the platform, and empty elsewhere", () => {
    expect(newModel([model("papaia-chat", { platform_bound: "within" })])).toMatchObject({ alias: "papaia-documents", backends: [{ baseUrl: "http://litellm:4000/v1", keyKind: "env", keyName: "LITELLM", model: "papaia-documents", images: true }] });
    expect(newModel([model("local")])).toMatchObject({ alias: "", backends: [{ baseUrl: "", keyName: "", images: false }] });
  });

  it("names what the server would refuse", () => {
    const [good] = backendForms(model("a"));
    if (good === undefined) throw new Error("no form");
    expect(backendProblems(good)).toEqual({});
    expect(backendProblems({ ...good, baseUrl: "https://me:pw@models.example.com/v1" })).toEqual({ baseUrl: "parts" });
    expect(backendProblems({ ...good, baseUrl: "https://models.example.com/v1?key=1" })).toEqual({ baseUrl: "parts" });
    expect(backendProblems({ ...good, baseUrl: "models.example.com", model: "", keyName: "" })).toEqual({ baseUrl: "invalid", model: "missing", keyName: "missing" });
    expect(backendProblems({ ...good, model: KEY })).toEqual({ model: "key" });
    expect(backendProblems({ ...good, location: "third_country", maxClass: "special" })).toEqual({ maxClass: "location" });
    expect(aliasProblem("Documents", [])).toBe("invalid");
    expect(aliasProblem("documents", ["documents"])).toBe("known");
  });
});

describe("the list", () => {
  it("shows address, model, place of the key and state", async () => {
    const { container } = open([model("chat"), model("old", { enabled: false }), model("new", { enabled: false, state: "pending_creation" })], { "GET /api/v1/config-changes": { items: [change("chat")], next_page_token: null } });
    await waitFor(async () => { expect(await row(/chat/u)).toHaveTextContent(/litellm:4000.*LITELLM.*Switched on.*Waiting for a second person/u); });
    expect(await row(/old/u)).toHaveTextContent(/Switched off/u);
    expect(await row(/new/u)).toHaveTextContent(/Awaiting confirmation/u);
    // Nothing to test or to switch before a second person agreed.
    expect(screen.queryByRole("button", { name: "Test “new”" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Test “old”" })).toBeNull();
    expect(await axe(container)).toHaveNoViolations();
  });

  it("offers no change to people who may only look", async () => {
    open([model("chat")], {}, ["auditor"]);
    await row(/chat/u);
    for (const name of [/Test/u, /Edit/u, /Switch off/u, "Add a model"]) expect(screen.queryByRole("button", { name })).toBeNull();
  });

  it("says in the platform what operations has to do, until a model reads images", async () => {
    const first = open([model("papaia-chat", { platform_bound: "within" })]);
    expect(await screen.findByText(/opens only papaia-chat, papaia-structured and papaia-documents/u)).toBeInTheDocument();
    first.unmount();
    open([model("papaia-chat", { platform_bound: "within", backends: [{ ...BACKEND, images: true }] })]);
    await row(/papaia-chat/u);
    expect(screen.queryByText(/opens only papaia-chat/u)).toBeNull();
  });
});

describe("adding and changing", () => {
  it("never shows or sends a pasted key, and proposes the entry", async () => {
    const sent: Recorded[] = [];
    const { container } = open([], answer("documents", "pending_confirmation", sent));
    await press("Add a model");
    const dialog = await screen.findByRole("dialog", { name: "Add a model" });
    const key = within(dialog).getByRole("textbox", { name: /^Name of the setting/u });
    await userEvent.click(key);
    await userEvent.paste(KEY);
    expect(key).toHaveValue("");
    expect(within(dialog).getByText(/Never enter the key itself/u)).toBeInTheDocument();
    expect(document.body.innerHTML).not.toContain("Abcdefgh");
    await press("Submit for approval");
    expect(sent).toHaveLength(0);
    expect(within(dialog).getByText("This name is not allowed.")).toBeInTheDocument();
    await userEvent.type(key, "MODELS");
    await userEvent.type(within(dialog).getByRole("textbox", { name: /^Name in Studio/u }), "documents");
    await userEvent.type(within(dialog).getByRole("textbox", { name: /^Address/u }), "https://models.example.com/v1");
    await userEvent.type(within(dialog).getByRole("textbox", { name: /^Model name/u }), "sees");
    await userEvent.selectOptions(within(dialog).getByRole("combobox", { name: /^Highest sensitivity/u }), "personal");
    await userEvent.click(within(dialog).getByRole("checkbox", { name: "The model reads images" }));
    expect(await axe(container)).toHaveNoViolations();
    await press("Submit for approval");
    expect(await screen.findByText("The change is waiting for approval by a second person.")).toBeInTheDocument();
    expect(sent.map((r) => r.body)).toEqual([{ spec: { enabled: true, required_groups: [], backends: [{ id: "main", base_url: "https://models.example.com/v1", model: "sees", api_key_ref: "env:PAPAIA_STUDIO_SECRET_MODELS", location: "local", max_class: "personal", images: true }] } }]);
  });

  it("changes one address of several and keeps the others", async () => {
    const sent: Recorded[] = [];
    open([model("chat", { backends: [BACKEND, { ...BACKEND, id: "second", model: "b" }] })], answer("chat", "pending_confirmation", sent));
    await press("Edit “chat”");
    const second = await screen.findByRole("group", { name: "Address 2: second" });
    await userEvent.click(within(second).getByRole("checkbox", { name: "The model reads images" }));
    await press("Submit for approval");
    await waitFor(() => { expect(sent).toHaveLength(1); });
    expect(sent[0]?.body).toMatchObject({ spec: { required_groups: ["sales"], backends: [{ id: "papaia-litellm", images: false }, { id: "second", model: "b", images: true }] } });
  });

  it("asks once before switching off and changes nothing else", async () => {
    const sent: Recorded[] = [];
    open([model("chat")], { ...answer("chat", "applied", sent), "GET /api/v1/config-changes": { items: [change("chat")], next_page_token: null } });
    await waitFor(async () => { expect(await row(/chat/u)).toHaveTextContent(/Waiting for a second person/u); });
    await press("Switch off “chat”");
    const dialog = await screen.findByRole("dialog", { name: "Switch off “chat”?" });
    expect(within(dialog).getByText(/The waiting change is withdrawn/u)).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("button", { name: "Switch off" }));
    expect(await screen.findByText("The change is applied.")).toBeInTheDocument();
    expect(sent.map((r) => r.body)).toEqual([{ spec: { backends: [{ ...BACKEND, model: "chat" }], required_groups: ["sales"], enabled: false } }]);
  });
});

describe("testing", () => {
  it("sends names only and says what was found", async () => {
    const sent: Recorded[] = [];
    open([model("chat")], { "POST /gw/v1/admin/models/test": (req: Recorded) => { sent.push(req); return json({ outcome: "works", step: "picture", seconds: 3.4 }); } });
    await press("Test “chat”");
    expect(sent).toHaveLength(0);
    await press("Start the test");
    expect(await screen.findByText("The model works.")).toBeInTheDocument();
    expect(screen.getByText(/It read the test picture/u)).toBeInTheDocument();
    expect(screen.getByText("Duration: 3.4 seconds")).toBeInTheDocument();
    expect(sent.map((r) => r.body)).toEqual([{ alias: "chat", backend: "papaia-litellm" }]);
  });

  it.each([
    [json({ outcome: "model_not_allowed", step: "question", seconds: 0.2 }), /does not open this model/u],
    [json({ outcome: "route_closed", step: null, seconds: 0 }), /names no sensitivity for this model/u],
    [json({ title: "Not found", status: 404, code: "model_not_in_force" }, 404), /not in force yet/u],
    [json({ title: "Stopped", status: 409, code: "model_stopped" }, 409), /emergency stop/u],
    [json({ title: "Too many requests", status: 429 }, 429), /wait a minute/u],
  ])("explains a failure in plain words", async (response, words) => {
    open([model("chat")], { "POST /gw/v1/admin/models/test": () => response.clone() });
    await press("Test “chat”");
    await press("Start the test");
    expect(await screen.findByText(words)).toBeInTheDocument();
  });

  it("has a sentence for every word of the gateway", () => {
    const relative = "services/gateway/src/papaia_studio_gateway/model_test.py";
    let dir = process.cwd();
    while (!existsSync(join(dir, relative))) dir = dirname(dir);
    const source = readFileSync(join(dir, relative), "utf8");
    const body = source.slice(source.indexOf("Outcome = Literal["), source.indexOf("]", source.indexOf("Outcome = Literal[") + 20));
    expect([...body.matchAll(/^\s+"([a-z_]+)",/gmu)].map((m) => m[1])).toEqual([...MODEL_TEST_OUTCOMES]);
  });
});
