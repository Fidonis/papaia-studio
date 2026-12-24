/** Chat clients (ADR-0099): the list with the built-in client, the switch, the ceiling and what waits for a second person. */
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import type { ConfigChange, ConfigDocument } from "../../src/api/types";
import { BUILTIN, chatClients, idProblem } from "../../src/features/admin/clients/clients";
import { SettingsPage } from "../../src/features/admin/settings/SettingsPage";
import { axe, json, type Recorded, renderWithProviders, type Rendered, sessionWith } from "../utils";

const doc = (name: string, spec: Record<string, unknown>): ConfigDocument => ({ collection: "builder-clients", name, spec, version: 1, content_hash: "h", updated_at: null });
const change = (name: string, collection = "builder-clients"): ConfigChange => ({ id: `c-${name}`, collection, name, diff: "+enabled: true", status: "pending", is_own: true, proposed_at: "2026-12-20T09:00:00Z", decided_at: null, waiting_for: [] });
const DESK = doc("desk", { name: "Desk assistant", class_ceiling: "internal", enabled: true });
const OLD = doc("old", { name: "Old tool", class_ceiling: "public", enabled: false });

function open(routes: Record<string, unknown> = {}, roles: readonly string[] = ["platform_admin"]): Rendered {
  return renderWithProviders(<SettingsPage />, {
    session: sessionWith(roles),
    path: "/admin/settings?tab=clients",
    pattern: "/admin/settings",
    routes: {
      "GET /api/v1/admin/settings": { settings: {}, version: 1 },
      "GET /api/v1/presets": { active: { builder_clients_enabled: true }, active_name: "midsize", active_version: 1, builtin: [] },
      "GET /api/v1/config/builder-clients": [DESK, OLD],
      "GET /api/v1/config-changes": { items: [], next_page_token: null },
      ...routes,
    },
  });
}

/** Answers a PUT with `status` and keeps what was sent. */
function answer(name: string, status: "applied" | "pending_confirmation", sent: Recorded[]): Record<string, unknown> {
  return {
    [`PUT /api/v1/config/builder-clients/${name}`]: (req: Recorded) => {
      sent.push(req);
      return json({ collection: "builder-clients", name, changed: true, diff: "+ x", status, change_id: null }, status === "applied" ? 200 : 202);
    },
  };
}

const row = async (name: RegExp): Promise<HTMLElement> => within(await screen.findByRole("table", { name: "External programs" })).findByRole("row", { name });

describe("what counts as in force", () => {
  it("knows the built-in client without a registration and lists what waits", () => {
    const list = chatClients([OLD, DESK], [change("new"), change("desk"), change("mail", "egress-targets")], "Builder tools");
    expect(list.map((c) => [c.id, c.spec?.enabled, c.waiting])).toEqual([[BUILTIN, true, false], ["desk", true, true], ["new", undefined, true], ["old", false, false]]);
    expect(list[0]).toMatchObject({ builtin: true, spec: { name: "Builder tools", class_ceiling: "internal" } });
    // A registration of its name governs it.
    expect(chatClients([doc(BUILTIN, { name: "Chat", class_ceiling: "public", enabled: false })], [], "x")[0]?.spec).toEqual({ name: "Chat", class_ceiling: "public", enabled: false });
  });

  it("refuses ids of the platform, known ones and names the server does not take", () => {
    expect(idProblem("desk-2", ["desk"])).toBeUndefined();
    expect(idProblem("Desk", [])).toBe("invalid");
    expect(idProblem("desk", ["desk"])).toBe("known");
    for (const id of ["papaia-studio-cli", "papaia-studio-builder-mcp", "papaia-work"]) expect(idProblem(id, [])).toBe("reserved");
  });
});

describe("chat clients", () => {
  it("lists programs with state and ceiling", async () => {
    const { container } = open();
    expect(await row(/papaia Studio builder assistant/u)).toHaveTextContent(/Built-in.*Internal.*Switched on/u);
    expect(await row(/Desk assistant/u)).toHaveTextContent(/Internal.*Switched on/u);
    expect(await row(/Old tool/u)).toHaveTextContent(/Public.*Switched off/u);
    expect(await axe(container)).toHaveNoViolations();
  });

  it("asks once before switching off, says what happens and keeps name and ceiling", async () => {
    const sent: Recorded[] = [];
    open(answer("desk", "applied", sent));
    await userEvent.click(await screen.findByRole("button", { name: "Switch off “Desk assistant”" }));
    const dialog = await screen.findByRole("dialog", { name: "Switch off “Desk assistant”?" });
    expect(within(dialog).getByText(/Running connections of this program stop within seconds/u)).toBeInTheDocument();
    expect(sent).toHaveLength(0);
    await userEvent.click(within(dialog).getByRole("button", { name: "Switch off" }));
    expect(await screen.findByText("The change is applied.")).toBeInTheDocument();
    expect(sent.map((r) => r.body)).toEqual([{ spec: { name: "Desk assistant", class_ceiling: "internal", enabled: false } }]);
    await waitFor(() => { expect(screen.queryByRole("dialog")).toBeNull(); });
  });

  it("switches the built-in client off through a registration of its name", async () => {
    const sent: Recorded[] = [];
    open(answer(BUILTIN, "applied", sent));
    await userEvent.click(await screen.findByRole("button", { name: "Switch off “papaia Studio builder assistant”" }));
    await userEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Switch off" }));
    await waitFor(() => { expect(sent.map((r) => r.body)).toEqual([{ spec: { name: "papaia Studio builder assistant", class_ceiling: "internal", enabled: false } }]); });
  });

  it("shows that switching on waits for a second person", async () => {
    const sent: Recorded[] = [];
    let items: unknown[] = [];
    open({
      "GET /api/v1/config-changes": () => json({ items, next_page_token: null }),
      "PUT /api/v1/config/builder-clients/old": (req: Recorded) => {
        sent.push(req);
        items = [change("old")];
        return json({ collection: "builder-clients", name: "old", changed: true, diff: "+ x", status: "pending_confirmation", change_id: "c-old" }, 202);
      },
    });
    await userEvent.click(await screen.findByRole("button", { name: "Switch on “Old tool”" }));
    expect(await screen.findByText("The change is waiting for approval by a second person.")).toBeInTheDocument();
    await waitFor(async () => { expect(await row(/Old tool/u)).toHaveTextContent(/Switched off.*Waiting for a second person/u); });
    expect(screen.getByRole("button", { name: "Switch on “Old tool”" })).toBeDisabled();
    expect(sent[0]?.body).toEqual({ spec: { name: "Old tool", class_ceiling: "public", enabled: true } });
  });

  it("adds a program with id, name and ceiling", async () => {
    const sent: Recorded[] = [];
    open(answer("notes", "pending_confirmation", sent));
    const add = await screen.findByRole("button", { name: "Add a program" });
    await waitFor(() => { expect(add).toBeEnabled(); });
    await userEvent.click(add);
    const dialog = await screen.findByRole("dialog", { name: "Add a program" });
    const id = within(dialog).getByRole("textbox", { name: /^Identifier/u });
    await userEvent.type(id, "papaia-work");
    await userEvent.click(within(dialog).getByRole("button", { name: "Add" }));
    expect(within(dialog).getByText("This identifier belongs to a program of the platform.")).toBeInTheDocument();
    expect(within(dialog).getByText("Please enter a name.")).toBeInTheDocument();
    expect(sent).toHaveLength(0);
    await userEvent.clear(id);
    await userEvent.type(id, "notes");
    await userEvent.type(within(dialog).getByRole("textbox", { name: /^Name/u }), "Notes");
    await userEvent.selectOptions(within(dialog).getByRole("combobox", { name: /Highest data class/u }), "public");
    await userEvent.click(within(dialog).getByRole("button", { name: "Add" }));
    expect(await screen.findByText("The change is waiting for approval by a second person.")).toBeInTheDocument();
    expect(sent.map((r) => r.body)).toEqual([{ spec: { name: "Notes", class_ceiling: "public", enabled: true } }]);
  });

  it("lowers the ceiling and says that a waiting change is replaced", async () => {
    const sent: Recorded[] = [];
    open({ ...answer("desk", "applied", sent), "GET /api/v1/config-changes": { items: [change("desk")], next_page_token: null } });
    await waitFor(async () => { expect(await row(/Desk assistant/u)).toHaveTextContent(/Waiting for a second person/u); });
    await userEvent.click(screen.getByRole("button", { name: "Edit “Desk assistant”" }));
    const dialog = await screen.findByRole("dialog", { name: "Edit “Desk assistant”" });
    expect(within(dialog).getByText(/Your new change replaces it/u)).toBeInTheDocument();
    expect(within(dialog).getByRole("textbox", { name: /^Identifier/u })).toHaveAttribute("readonly");
    await userEvent.selectOptions(within(dialog).getByRole("combobox", { name: /Highest data class/u }), "public");
    await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));
    await waitFor(() => { expect(sent.map((r) => r.body)).toEqual([{ spec: { name: "Desk assistant", class_ceiling: "public", enabled: true } }]); });
  });

  it("says when all programs are switched off in the preset", async () => {
    open({ "GET /api/v1/presets": { active: { builder_clients_enabled: false }, active_name: "large", active_version: 1, builtin: [] } });
    expect(await screen.findByText(/switched off for everyone in the active preset/u)).toBeInTheDocument();
  });

  it("is for platform administrators only", async () => {
    open({}, ["team_reviewer"]);
    expect(await screen.findByRole("heading", { name: "No access" })).toBeInTheDocument();
    expect(screen.queryByRole("table")).toBeNull();
  });
});
