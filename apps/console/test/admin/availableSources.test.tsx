/** "Connections" (S-03): catalog entries are offered, never active; connecting proposes a connector. */
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { AvailableSourcesPanel, connectErrors, sourceTitle, suggestedName } from "../../src/features/admin/catalog/AvailableSourcesPanel";
import { createTranslator } from "../../src/i18n";
import { axe, renderWithProviders } from "../utils";

const PAPERLESS = {
  id: "paperless.documents", provider: "paperless", version: "0.2.0", kind: "mcp",
  title: { de: "Dokumente", en: "Documents" },
  state: "offered", connectable: true, reason: null, audience: "mcp-paperless",
  origin: "platform:paperless/paperless.documents@0.2.0", max_class: "confidential",
  functions: [
    { name: "search_documents", title: { de: "Dokumente suchen", en: "Search documents" }, effect: "read", data_class: "confidential" },
    { name: "add_note", title: { de: "Notiz anfügen", en: "Add note" }, effect: "write", data_class: "confidential" },
    { name: "delete_note", title: { de: "Notiz löschen", en: "Delete note" }, effect: "delete", data_class: "internal" },
  ],
  connectors: [],
};
const FLOW = { ...PAPERLESS, id: "flow.runs", provider: "papaia-flow", kind: "rest", title: { de: "Abläufe starten" }, connectable: false, reason: "Only MCP servers become connections.", functions: [] };
const GONE = { ...PAPERLESS, id: "qdrant.collections", provider: "core:rag", title: { de: "Wissenssammlungen", en: "Knowledge collections" }, state: "missing", connectable: false, connectors: ["rag"] };

describe("available sources helpers", () => {
  it("picks the title by language with German as the fallback", () => {
    expect(sourceTitle(PAPERLESS, "en")).toBe("Documents");
    expect(sourceTitle(FLOW, "en")).toBe("Abläufe starten");
  });

  it("suggests a valid connector name and checks the form", () => {
    expect(suggestedName("paperless.documents")).toBe("paperless-documents");
    expect(connectErrors("dms", "group:owners")).toEqual({});
    expect(connectErrors("", "owners")).toEqual({ name: "name", owner: "owner" });
  });
});

describe("available sources panel", () => {
  it("lists every connection with its kind, functions, effects and data classes", async () => {
    const { calls, container } = renderWithProviders(<AvailableSourcesPanel />, {
      routes: {
        "GET /api/v1/platform-sources": [PAPERLESS, FLOW, GONE],
        "POST /api/v1/platform-sources/paperless.documents:connect": { id: "c-1", name: "paperless-documents", state: "pending_creation" },
      },
    });
    expect(await screen.findByText("Documents")).toBeInTheDocument();
    // STU-01-A1: per function whether it reads, writes or deletes, and its data class.
    const row = screen.getByRole("row", { name: /Documents/u });
    expect(within(row).getByText("Search documents")).toBeInTheDocument();
    expect(within(row).getByText("reads")).toBeInTheDocument();
    expect(within(row).getByText("writes")).toBeInTheDocument();
    expect(within(row).getByText("deletes")).toBeInTheDocument();
    expect(within(row).getByText("MCP server")).toBeInTheDocument();
    expect(within(row).getByText("paperless 0.2.0")).toBeInTheDocument();
    // The provider's own reason is marked as English next to a badge in the interface language (M6).
    expect(screen.getByText("Only MCP servers become connections.")).toHaveAttribute("lang", "en");
    expect(screen.getByText("Cannot be enabled")).toBeInTheDocument();
    // STU-01-A4: a removed add-on is marked, its connectors stay listed.
    expect(screen.getByText("No longer present")).toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: /^Enable / })).toHaveLength(1);
    expect(await axe(container)).toHaveNoViolations();

    await userEvent.click(screen.getByRole("button", { name: "Enable Documents" }));
    const drawer = await screen.findByRole("dialog", { name: "Enable Documents" });
    expect(within(drawer).getByLabelText(/Data owner/u)).toHaveValue("");
    await userEvent.click(within(drawer).getByRole("button", { name: "Create proposal" }));
    expect(await within(drawer).findByText("Please enter group: and the group name, or person: and the identifier of the person.")).toBeInTheDocument();
    expect(calls.some((c) => c.url.endsWith(":connect"))).toBe(false);
    await userEvent.type(within(drawer).getByLabelText(/Data owner/u), "group:dms");
    await userEvent.click(within(drawer).getByRole("button", { name: "Create proposal" }));
    expect(await screen.findByText("Proposal created. It waits for an administrator and the data owner.")).toBeInTheDocument();
    const sent = calls.find((c) => c.url.endsWith(":connect"));
    expect(sent?.body).toEqual({ name: "paperless-documents", data_owner: "group:dms" });
  });
});

describe("why a source cannot be connected", () => {
  const entry = (id: string, reason_code: string | null, reason: string) => ({ ...FLOW, id, title: { de: id, en: id }, reason, reason_code });
  const CODES = ["not_mcp", "stopped", "own_entry", "no_person", "no_address"] as const;

  it("is told in the interface language when the reason is known", async () => {
    renderWithProviders(<AvailableSourcesPanel />, {
      routes: {
        "GET /api/v1/platform-sources": [...CODES.map((code) => entry(code, code, "raw server text")), entry("f", "a_newer_reason", "A newer server says why.")],
      },
    });
    const { label } = createTranslator("en");
    // A reason this console does not know yet keeps the server's sentence, marked as English.
    expect(await screen.findByText("A newer server says why.")).toHaveAttribute("lang", "en");
    for (const code of CODES) expect(screen.getByText(label("adminArea.sources.reasons", code))).not.toHaveAttribute("lang");
    expect(screen.queryByText("raw server text")).toBeNull();
  });

  it("has a sentence of its own in German and English for every code", () => {
    const de = createTranslator("de");
    const en = createTranslator("en");
    for (const code of CODES) {
      const words = [de.label("adminArea.sources.reasons", code), en.label("adminArea.sources.reasons", code)];
      expect(new Set([code, ...words]).size).toBe(3);
    }
    expect(de.label("adminArea.sources.reasons", "stopped")).toBe("Das Add-on ist angehalten.");
  });
});
