/** Aiming an emergency stop by name: search, pasted ids, links, and what happens when the search fails. */
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import type { KillFoundTarget, KillLevel } from "../../src/api/types";
import { looksLikeId } from "../../src/features/admin/killswitch/TargetPicker";
import { IMPACT } from "../fixtures";
import { axe, json, present, type Recorded, renderApp, sessionWith } from "../utils";

const APP_ID = "0b5e2c1a-3f4d-4a6b-8c7d-9e0f1a2b3c4d";
const UNKNOWN_ID = "ffffffff-3f4d-4a6b-8c7d-9e0f1a2b3c4d";
const target = (id: string, name: string, more: Partial<KillFoundTarget> = {}): KillFoundTarget => ({ id, name, slug: null, release_number: null, ...more });

const FOUND: Partial<Record<KillLevel, readonly KillFoundTarget[]>> = {
  app: [target(APP_ID, "Müller – “Urlaub”", { slug: "urlaub" }), target("a-2", "Travel", { slug: "travel" })],
  release: [target("r-4", "Travel", { slug: "travel", release_number: 4 }), target("r-3", "Travel", { slug: "travel", release_number: 3 })],
  owner: [target("u-pat", "Pat Person")],
  connector: [target("crm", "crm")],
  source: [target("platform:paperless", "paperless")],
  view: [target("open-orders", "open-orders")],
};

/** Answers like the server: words of the name, or the exact id. */
function search(request: Recorded): Response {
  const query = new URL(request.url, "http://x").searchParams;
  const q = query.get("q") ?? "";
  const items = (FOUND[query.get("level") as KillLevel] ?? []).filter((i) => i.id === q || q.toLowerCase().split(" ").every((w) => `${i.name} ${String(i.release_number)}`.toLowerCase().includes(w)));
  return json({ items, more: false });
}

function open(path = "/admin/emergency-stop", targets: unknown = search) {
  return renderApp(path, {
    session: sessionWith(["killswitch"], 0),
    routes: {
      "GET /api/v1/me": { tenant: "default" },
      "GET /api/v1/killswitches": { items: [], next_page_token: null },
      "GET /api/v1/killswitches:targets": targets,
      "POST /api/v1/killswitches:preview": IMPACT,
      "POST /api/v1/killswitches": { id: "k-9" },
    },
  });
}

const field = (): Promise<HTMLElement> => screen.findByRole("combobox", { name: /^Target/u });

async function toDialog(): Promise<HTMLElement> {
  await userEvent.click(screen.getByRole("button", { name: "Show impact" }));
  await userEvent.type(await screen.findByRole("textbox", { name: /^Reason/u }), "Suspected leak");
  await userEvent.click(screen.getByRole("button", { name: "Switch off now" }));
  return screen.findByRole("dialog");
}

describe("target of an emergency stop", () => {
  it.each([
    ["App", "app", "urlaub", /^Müller/u, "muller", APP_ID],
    ["Version", "release", "travel 3", /^Travel, version 3/u, "TRAVEL,  version 3", "r-3"],
    ["All apps of an accountable person", "owner", "pat", /^Pat Person/u, "pat person", "u-pat"],
    ["Integration", "connector", "cr", /^crm/u, "crm", "crm"],
    ["Platform source", "source", "paper", /^paperless/u, "Paperless", "platform:paperless"],
    ["Data view", "view", "orders", /^open-orders/u, "open–orders", "open-orders"],
  ])("finds and confirms by name: %s", async (_, level, words, option, typed, id) => {
    const { calls, container } = open(`/admin/emergency-stop?level=${level}`);
    await userEvent.type(await field(), words);
    const choice = await screen.findByRole("option", { name: option });
    if (level === "app") expect(await axe(container)).toHaveNoViolations();
    await userEvent.click(choice);
    const dialog = await toDialog();
    const fire = within(dialog).getByRole("button", { name: "Switch off now" });
    const box = within(dialog).getByRole("textbox");
    if (level === "app") {
      // Another letter is another name; dashes and quotes are not.
      await userEvent.type(box, typed);
      expect(fire).toBeDisabled();
      await userEvent.clear(box);
      await userEvent.type(box, "müller - \"urlaub\"");
    } else await userEvent.type(box, typed);
    expect(fire).toBeEnabled();
    await userEvent.click(fire);
    await waitFor(() => {
      expect(calls.find((c) => c.method === "POST" && c.url === "/api/v1/killswitches")?.body).toEqual({ level, target: id, reason: "Suspected leak" });
    });
  });

  it("names a pasted id and the target of a link", async () => {
    open();
    await userEvent.click(await field());
    await userEvent.paste(APP_ID);
    expect(await screen.findByRole("option", { name: /^Müller/u })).toBeInTheDocument();
    await userEvent.keyboard("{Enter}");
    await waitFor(async () => { expect(await field()).toHaveValue("Müller – “Urlaub”"); });
  });

  it("takes the target of a link and asks for its name", async () => {
    open(`/admin/emergency-stop?level=app&target=${APP_ID}`);
    await waitFor(async () => { expect(await field()).toHaveValue("Müller – “Urlaub”"); });
    expect(within(await toDialog()).getByRole("textbox", { name: "Type “Müller – “Urlaub”” to confirm" })).toBeInTheDocument();
  });

  it("offers an unknown id on purpose only, and never a mistyped name", async () => {
    open();
    await userEvent.type(await field(), "Travvel");
    expect(await screen.findByText("No matches")).toBeInTheDocument();
    expect(screen.queryByRole("option")).toBeNull();
    await userEvent.clear(await field());
    await userEvent.paste(UNKNOWN_ID);
    await userEvent.click(await screen.findByRole("option", { name: new RegExp(`^Use the identifier “${UNKNOWN_ID}”`, "u") }));
    expect(within(await toDialog()).getByRole("textbox", { name: `Type “${UNKNOWN_ID}” to confirm` })).toBeInTheDocument();
  });

  it("does not stand in the way when the names cannot be loaded", async () => {
    const { calls } = open("/admin/emergency-stop", () => json({ title: "Forbidden" }, 403));
    await userEvent.click(await field());
    expect(await screen.findByText(/^The names cannot be loaded right now/u)).toBeInTheDocument();
    await userEvent.paste(APP_ID);
    await userEvent.click(await screen.findByRole("option", { name: /^Use the identifier/u }));
    const dialog = await toDialog();
    await userEvent.type(within(dialog).getByRole("textbox"), APP_ID);
    await userEvent.click(within(dialog).getByRole("button", { name: "Switch off now" }));
    await waitFor(() => { expect(calls.some((c) => c.method === "POST" && c.url === "/api/v1/killswitches")).toBe(true); });
  });

  it("offers nothing of the last search while the next one runs", async () => {
    let release: () => void = () => undefined;
    open("/admin/emergency-stop", async (request: Recorded) => {
      if (request.url.includes("q=")) await new Promise<void>((resolve) => { release = resolve; });
      return search(request);
    });
    await userEvent.click(await field());
    expect(await screen.findByRole("option", { name: /^Travel/u })).toBeInTheDocument();
    await userEvent.paste("travel");
    expect(screen.queryByRole("option")).toBeNull();
    await userEvent.keyboard("{Enter}");
    release();
    expect(await screen.findByRole("option", { name: /^Travel/u })).toBeInTheDocument();
    expect(await field()).toHaveValue("travel");
  });

  it("forgets the target when the level changes, and keeps the organisation harder", async () => {
    open(`/admin/emergency-stop?level=app&target=${APP_ID}`);
    await waitFor(async () => { expect(await field()).toHaveValue("Müller – “Urlaub”"); });
    await userEvent.click(screen.getByRole("radio", { name: /^All apps of an accountable person/u }));
    expect(await field()).toHaveValue("");
    await userEvent.click(screen.getByRole("radio", { name: /^Whole organisation/u }));
    const dialog = await toDialog();
    const box = within(dialog).getByRole("textbox", { name: "Type “default” to confirm" });
    await userEvent.type(box, "Default");
    expect(within(dialog).getByRole("button", { name: "Switch off now" })).toBeDisabled();
    await userEvent.clear(box);
    await userEvent.type(box, "default");
    expect(within(dialog).getByRole("button", { name: "Switch off now" })).toBeEnabled();
  });

  it("knows which texts can be an id", () => {
    expect(looksLikeId("app", "Travel")).toBe(false);
    expect(looksLikeId("release", APP_ID)).toBe(true);
    expect(looksLikeId("source", "paperless")).toBe(false);
    expect(looksLikeId("source", "platform:core:rag")).toBe(true);
    expect(looksLikeId("owner", "Pat Person")).toBe(false);
    expect(present(looksLikeId("connector", "crm"))).toBe(true);
  });
});
