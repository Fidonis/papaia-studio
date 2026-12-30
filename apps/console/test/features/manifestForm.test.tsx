/**
 * Manifest form: editing settings through selects, toggles and lists,
 * options limited to what the server says the author may request, inline
 * explanations, accessibility, and the shared buffer with the code view.
 */
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { type ReactNode, useState } from "react";
import { beforeAll, describe, expect, it } from "vitest";
import { parse } from "yaml";

import type { ManifestOptions } from "../../src/api/types";
import type { PublishPreview } from "../../src/api/types";
import { ManifestSettings } from "../../src/features/builder/manifest/ManifestSettings";
import { DRAFT } from "../fixtures";
import { axe, json, present, renderApp, renderWithProviders, type Recorded } from "../utils";

beforeAll(() => {
  const empty: DOMRectList = Object.assign([], { item: () => null });
  Range.prototype.getClientRects = () => empty;
  Range.prototype.getBoundingClientRect = () => new DOMRect();
});

const MANIFEST = `# Purchase requests
apiVersion: papaia-studio/v1
kind: App
metadata:
  slug: purchase-requests
  name: Purchase requests # catalog name
  team: purchasing
  criticality: low
spec:
  visibility:
    reach: private
`;

type Tier = "G" | "T" | "H" | "K";
const allowed = (tier: Tier, level = "Q2") => ({ allowed: true, reason_code: "granted", required_level: level, tier });
const refused = (tier: Tier, level = "Q3") => ({ allowed: false, reason_code: "qualification_required", required_level: level, tier });

const OPTIONS: ManifestOptions = {
  author: { level: "Q2", state: "active", attribute_names: ["department"] },
  teams: [
    { name: "purchasing", display_name: "Purchasing" },
    { name: "finance", display_name: "Finance" },
  ],
  views: [
    { name: "open-orders", purpose: "Open orders", data_class: "internal", aggregating: false, identity_mode: "user", columns: [{ name: "region", type: "text" }], params: [{ name: "department", type: "string", required: false, enum: [] }], works_council: false, decision: allowed("G") },
  ],
  connectors: [
    {
      name: "crm",
      auth_mode: "obo",
      tools: [
        { name: "get_contact", description: "Read a contact", data_class: "partner_contact", max_access: "write", arguments: ["region"], input_schema: { properties: { region: { type: "string" } }, required: [] }, output_lists: [], access: [{ ...allowed("T"), access: "read" }, { ...refused("H"), access: "write" }] },
      ],
    },
  ],
  llm_models: [{ alias: "local", location: "on_prem", max_class: "confidential", images: false, decision: allowed("G", "Q1"), with_data: refused("H") }],
  export_formats: [
    { ...allowed("G"), format: "xlsx" },
    { ...allowed("G"), format: "csv" },
    { ...allowed("G"), format: "pdf" },
  ],
  egress_targets: [],
  preset: {
    name: "default",
    testgroup_max: 5,
    reach_review_threshold: 50,
    offline_max_class: "internal",
    assistant_max_class: "internal",
    egress_max_class: "internal",
    works_council_enabled: true,
    purpose_categories: { allowed: ["quality", "absence_statistics_aggregated"], case_by_case: ["performance"], forbidden: ["surveillance"] },
    export_rules: {},
    review: [{ tier: "G", approver_roles: [], entries: [], sla_working_days: 0, post_review: true, blocked: false }],
  },
};

const ROUTES = { "GET /api/v1/builder/manifest-options": OPTIONS };

/** Holds the text like the builder does and exposes the latest value. */
function Harness({ appId, initial, onText }: { readonly appId?: string; readonly initial: string; readonly onText: (text: string) => void }): ReactNode {
  const [text, setText] = useState(initial);
  return (
    <ManifestSettings
      {...(appId === undefined ? {} : { appId })}
      text={text}
      saved={initial}
      onChange={(next) => {
        setText(next);
        onText(next);
      }}
      onSave={() => undefined}
      onDiscard={() => {
        setText(initial);
        onText(initial);
      }}
      saving={false}
      saveError={undefined}
      files={["index.html", "papaia-studio.yaml", "prompts/system.md"]}
      preview={undefined}
      onEditAsFile={() => undefined}
    />
  );
}

function setup(initial = MANIFEST): { latest: () => string; container: HTMLElement } {
  let current = initial;
  const { container } = renderWithProviders(
    <Harness
      initial={initial}
      onText={(t) => {
        current = t;
      }}
    />,
    { routes: ROUTES },
  );
  return { latest: () => current, container };
}

describe("manifest settings form", () => {
  it("has no accessibility violations", async () => {
    const { container } = setup();
    await screen.findByRole("option", { name: "Finance" });
    expect(await axe(container)).toHaveNoViolations();
  });

  it("names every reach choice by its label, also for tools that only read aria-labelledby", async () => {
    const { container } = setup();
    for (const name of ["Only me", "Test group", "Team", "Department", "Everyone in the company"]) {
      const radio = await screen.findByRole("radio", { name });
      const labelledBy = radio.getAttribute("aria-labelledby") ?? "";
      expect(document.getElementById(labelledBy)?.textContent).toBe(name);
      expect(radio.id).not.toBe("");
    }
    expect(await axe(container)).toHaveNoViolations();
  });

  it("offers purpose categories and teams in plain language", async () => {
    setup();
    const category = await screen.findByRole("combobox", { name: /^Purpose category/u });
    expect(await within(category).findByRole("option", { name: "Absence statistics (aggregated)" })).toBeInTheDocument();
    expect(within(category).getByRole("option", { name: "Quality" })).toBeInTheDocument();
    expect(within(category).queryByRole("option", { name: "absence_statistics_aggregated" })).toBeNull();
    const team = await screen.findByRole("combobox", { name: /^Team/u });
    expect(within(team).getByRole("option", { name: "Purchasing" })).toBeInTheDocument();
  });

  it("asks for photos and speech separately, each with its own class", async () => {
    const { latest, container } = setup();
    await userEvent.click(await screen.findByRole("checkbox", { name: "Turn spoken words into text" }));
    await userEvent.selectOptions(screen.getByRole("combobox", { name: /^How sensitive is what is spoken/u }), "internal");
    await userEvent.click(screen.getByRole("checkbox", { name: "Take photos" }));
    const permissions = (): unknown => (parse(latest()) as { spec: { permissions: unknown } }).spec.permissions;
    expect(permissions()).toEqual([{ kind: "media", capture: ["speech"], class: "internal" }, { kind: "media", capture: ["photo"] }]);
    expect(await axe(container)).toHaveNoViolations();
    await userEvent.click(screen.getByRole("checkbox", { name: "Turn spoken words into text" }));
    expect(permissions()).toEqual([{ kind: "media", capture: ["photo"] }]);
  });

  it("takes one use out of an entry that lists both", async () => {
    const both = `${MANIFEST}  permissions:\n    - kind: media\n      capture: [photo, speech]\n      class: internal\n`;
    const { latest } = setup(both);
    await userEvent.click(await screen.findByRole("checkbox", { name: "Take photos" }));
    expect((parse(latest()) as { spec: { permissions: unknown } }).spec.permissions).toEqual([{ kind: "media", capture: ["speech"], class: "internal" }]);
  });

  it("edits a text field in place and keeps the comment", async () => {
    const { latest } = setup();
    const name = await screen.findByRole("textbox", { name: /^Name(?! of)/u });
    await userEvent.clear(name);
    await userEvent.type(name, "Orders");
    expect(latest()).toContain("  name: Orders # catalog name\n");
    expect(latest()).toContain("# Purchase requests\n");
    expect(screen.getByText("Unsaved changes to the manifest")).toBeInTheDocument();
  });

  it("offers the reach as explained choices and the team from the server", async () => {
    const { latest } = setup();
    await userEvent.click(await screen.findByRole("radio", { name: /Everyone in the company/u }));
    expect(latest()).toContain("    reach: org\n");
    await userEvent.selectOptions(await screen.findByRole("combobox", { name: /^Team/u }), "finance");
    expect(latest()).toContain("  team: finance\n");
  });

  it("links a client-side error to its field", async () => {
    setup();
    const slug = await screen.findByRole("textbox", { name: /^Short name/u });
    await userEvent.clear(slug);
    await userEvent.type(slug, "No Spaces");
    await waitFor(() => {
      expect(slug).toHaveAttribute("aria-invalid", "true");
    });
    const described = (slug.getAttribute("aria-describedby") ?? "").split(" ");
    const messages = described.map((id) => document.getElementById(id)?.textContent ?? "");
    expect(messages.join(" ")).toMatch(/format/iu);
    // The summary moves focus to the field.
    await userEvent.click(present(screen.getAllByRole("button", { name: "General" })[0]));
    expect(slug).toHaveFocus();
  });

  it("adds a data view chosen from the list and binds its parameter", async () => {
    const { latest } = setup();
    const add = await screen.findByRole("group", { name: "Add access" });
    await userEvent.selectOptions(within(add).getByRole("combobox", { name: /Kind of access/u }), "view");
    await userEvent.selectOptions(within(add).getByRole("combobox", { name: /Data view/u }), "open-orders");
    await userEvent.click(within(add).getByRole("button", { name: "Add" }));
    expect(latest()).toContain("  permissions:\n    - kind: view\n      view: open-orders\n");
    await userEvent.selectOptions(await screen.findByRole("combobox", { name: /Value for department/u }), "claim");
    expect(latest()).toContain("      params:\n        department:\n          from_claim: department\n");
  });

  it("explains what a tool permission means and refuses access above the author's level", async () => {
    const { latest } = setup();
    const add = await screen.findByRole("group", { name: "Add access" });
    await userEvent.selectOptions(within(add).getByRole("combobox", { name: /Kind of access/u }), "tool");
    await userEvent.selectOptions(within(add).getByRole("combobox", { name: /System/u }), "crm");
    await userEvent.click(within(add).getByRole("button", { name: "Add" }));
    await userEvent.click(await screen.findByRole("checkbox", { name: /get_contact/u }));
    expect(latest()).toContain("tools: [get_contact]");
    expect(await screen.findByText("Raises the review to T")).toBeInTheDocument();
    await userEvent.selectOptions(screen.getByRole("combobox", { name: /^Access/u }), "write");
    expect(latest()).toContain("access: write");
    expect(await screen.findByText("Needs qualification Q3")).toBeInTheDocument();
    expect(screen.getByRole("option", { name: "Delete" })).toBeDisabled();
  });

  it("chooses export formats with toggles", async () => {
    const { latest } = setup();
    const add = await screen.findByRole("group", { name: "Add access" });
    await userEvent.selectOptions(within(add).getByRole("combobox", { name: /Kind of access/u }), "export");
    await userEvent.click(within(add).getByRole("button", { name: "Add" }));
    await userEvent.click(await screen.findByRole("checkbox", { name: "XLSX" }));
    await userEvent.click(screen.getByRole("checkbox", { name: "PDF" }));
    expect(latest()).toContain("formats: [xlsx, pdf]");
  });

  it("creates a table with access, columns with a type select, and offline capture", async () => {
    const { latest } = setup();
    await userEvent.type(await screen.findByRole("textbox", { name: /Name of the new table/u }), "requests");
    await userEvent.click(screen.getByRole("button", { name: "Add table" }));
    expect(latest()).toContain("    - kind: store\n      tables: [requests]\n");
    const table = screen.getByRole("heading", { name: "Table requests" }).closest<HTMLElement>("[data-manifest-path]");
    if (table === null) throw new Error("table card not found");
    const columns = within(table).getByRole("group", { name: "Columns" });
    await userEvent.type(within(columns).getByRole("textbox", { name: /Column name/u }), "photo");
    await userEvent.selectOptions(within(columns).getByRole("combobox", { name: /Type/u }), "attachment");
    await userEvent.click(within(columns).getByRole("button", { name: "Add column" }));
    expect(latest()).toContain("{name: photo, type: attachment}");
    await userEvent.click(screen.getByRole("checkbox", { name: /requests offline/u }));
    expect(latest()).toContain("  offline:\n    tables: [requests]\n");
    // Taking the access away also removes the offline entry that needs it.
    await userEvent.click(within(table).getByRole("checkbox", { name: /may read and write/u }));
    expect(latest()).not.toContain("offline:");
    expect(latest()).not.toContain("kind: store");
  });

  it("sets who may read and who may write a table with group choices, no text editing", async () => {
    const { latest } = setup();
    await userEvent.type(await screen.findByRole("textbox", { name: /Name of the new table/u }), "vermerke");
    await userEvent.click(screen.getByRole("button", { name: "Add table" }));
    const table = screen.getByRole("heading", { name: "Table vermerke" }).closest<HTMLElement>("[data-manifest-path]");
    if (table === null) throw new Error("table card not found");
    const readers = within(table).getByRole("group", { name: "Who may read" });
    const writers = within(table).getByRole("group", { name: "Who may write" });
    // Without a choice only the app's owners use the table.
    expect(within(table).getByText(/only the people responsible for the app/u)).toBeInTheDocument();
    expect(within(readers).queryAllByRole("textbox")).toHaveLength(0);
    await userEvent.click(within(writers).getByRole("checkbox", { name: "Purchasing" }));
    await userEvent.click(within(readers).getByRole("checkbox", { name: "Finance" }));
    const grants = (): unknown => (parse(latest()) as { spec: { store: { tables: { grants?: unknown }[] } } }).spec.store.tables[0]?.grants;
    const all = { read: true, insert: true, update: true, delete: true };
    // The owners keep their rights when the first group is chosen.
    expect(grants()).toEqual([
      { who: { kind: "owner" }, ...all },
      { who: { kind: "group", id: "purchasing", label: "Purchasing" }, ...all },
      { who: { kind: "group", id: "finance", label: "Finance" }, read: true },
    ]);
    // Writing implies reading.
    expect(within(readers).getByRole("checkbox", { name: "Purchasing" })).toBeChecked();
    await userEvent.click(within(table).getByRole("checkbox", { name: /only their own entries/u }));
    expect(grants()).toEqual([
      { who: { kind: "owner" }, ...all },
      { who: { kind: "group", id: "purchasing", label: "Purchasing" }, ...all, rows: "own" },
      { who: { kind: "group", id: "finance", label: "Finance" }, read: true, rows: "own" },
    ]);
    // Clearing every choice returns to the owner default.
    for (const name of ["Purchasing", "Finance", "People responsible for the app"]) {
      const box = within(readers).getByRole("checkbox", { name });
      if ((box as HTMLInputElement).checked) await userEvent.click(box);
    }
    expect(latest()).not.toContain("grants:");
  });

  it("offers a directory group the author is not in for the rights of a table", async () => {
    let current = MANIFEST;
    renderWithProviders(<Harness appId="app-1" initial={MANIFEST} onText={(text) => { current = text; }} />, {
      routes: {
        ...ROUTES,
        "GET /api/v1/apps/app-1/share-options": {
          directory: "ok",
          audiences: ["only_me", "idp_group"],
          groups: [
            { id: "g-purchasing", path: "/purchasing", label: { de: "Einkauf", en: "Purchasing" }, mine: true },
            { id: "g-dispatch", path: "/dispatch", label: { de: "Disposition", en: "Dispatch" }, mine: false },
          ],
          list_limit: 12,
          connections: [],
          tables: [],
        },
      },
    });
    await userEvent.type(await screen.findByRole("textbox", { name: /Name of the new table/u }), "orders");
    await userEvent.click(screen.getByRole("button", { name: "Add table" }));
    const more = await screen.findByRole("combobox", { name: "Another group" });
    expect(within(more).getAllByRole("option").map((option) => option.textContent)).toEqual(["Choose a group", "Dispatch"]);
    await userEvent.selectOptions(more, "Dispatch");
    await userEvent.click(within(screen.getByRole("group", { name: "Who may read" })).getByRole("checkbox", { name: "Dispatch" }));
    const tables = (parse(current) as { spec: { store: { tables: { grants?: unknown[] }[] } } }).spec.store.tables;
    expect(tables[0]?.grants).toContainEqual({ who: { kind: "group", id: "/dispatch", label: "Dispatch" }, read: true });
    // Every group stands below now, so there is nothing left to choose.
    expect(screen.queryByRole("combobox", { name: "Another group" })).toBeNull();
  });

  it("turns the language model on with an allowed model and explains data use", async () => {
    const { latest } = setup();
    await userEvent.click(await screen.findByRole("checkbox", { name: /Use a language model/u }));
    expect(latest()).toContain("    - kind: llm\n      models: [local]\n");
    await userEvent.click(screen.getByRole("checkbox", { name: /With data from the app/u }));
    expect(latest()).toContain("with_data: true");
    expect(await screen.findByText("Needs qualification Q3")).toBeInTheDocument();
    const memory = screen.getByRole("checkbox", { name: /Include what the company keeps/u });
    expect(memory).not.toBeChecked();
    expect(screen.getByText(/Not for apps whose answers go to people outside/u)).toBeInTheDocument();
    await userEvent.click(memory);
    expect(latest()).toContain("company_memory: true");
  });

  it("lists only warnings and blockers from the checks, each message once", async () => {
    const finding = (severity: "info" | "warn", key: string, line: number) => ({ severity, code: key, file: "papaia-studio.yaml", line, message_key: key, detail: null });
    const preview = {
      check_report: {
        blocked: false,
        counts: { info: 2, warn: 2, block: 0 },
        findings: [finding("info", "check.diff.changed", 1), finding("info", "check.diff.changed", 2), finding("warn", "check.manifest.purpose_forbidden", 2), finding("warn", "check.manifest.purpose_forbidden", 3)],
      },
      authorization: { allowed: true, reason_code: "granted", message_key: "policy.granted", required_level: null },
      owners: { required: false, accountable_missing: false, deputy_missing: false, deputy: null, emergency_contact_missing: false, may_choose_deputy: false },
    } as unknown as PublishPreview;
    renderWithProviders(
      <ManifestSettings text={MANIFEST} saved={MANIFEST} onChange={() => undefined} onSave={() => undefined} onDiscard={() => undefined} saving={false} saveError={undefined} files={[]} preview={preview} onEditAsFile={() => undefined} embedded />,
      { routes: ROUTES },
    );
    const repeated = await screen.findByText("(2 times)");
    const list = repeated.closest("ul");
    if (list === null) throw new Error("issue list missing");
    expect(within(list).getAllByRole("listitem")).toHaveLength(1);
    expect(within(list).queryByText(/changed/iu)).toBeNull();
  });

  it("shows a syntax error instead of a form and offers the code view", async () => {
    renderWithProviders(
      <ManifestSettings text={"metadata:\n  name: [a\n"} saved={undefined} onChange={() => undefined} onSave={() => undefined} onDiscard={() => undefined} saving={false} saveError={undefined} files={[]} preview={undefined} onEditAsFile={() => undefined} />,
      { routes: ROUTES },
    );
    expect(await screen.findByText(/The YAML in the file is not valid \(line \d+\)/u)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Advanced: edit as file" })).toBeInTheDocument();
    expect(screen.queryByRole("textbox", { name: /^Name(?! of)/u })).toBeNull();
  });
});

describe("builder settings tab", () => {
  const files = (req: Recorded): Response => {
    const path = new URL(req.url, "http://x").searchParams.get("path");
    return json(path === "papaia-studio.yaml" ? { path, content: MANIFEST, head_commit_id: "c2" } : { path, content: "<h1>Hello</h1>", head_commit_id: "c2" });
  };
  const routes = {
    ...ROUTES,
    "GET /api/v1/apps/app-1/drafts/current": DRAFT,
    "GET /api/v1/apps/app-1/drafts/d-1/files": files,
    "PUT /api/v1/apps/app-1/drafts/d-1/files": { commit_id: "c3" },
  };

  it("edits the manifest in the form, shows the same text in the code view and saves it", async () => {
    const { calls } = renderApp("/build/app-1", { routes });
    await userEvent.click(await screen.findByRole("tab", { name: "Settings" }));
    const name = await screen.findByRole("textbox", { name: /^Name(?! of)/u });
    await userEvent.clear(name);
    await userEvent.type(name, "Orders");
    // Leaving the page now would lose the change: the builder knows it is unsaved.
    expect(screen.getByRole("button", { name: "Submit the app" })).toBeDisabled();
    await userEvent.click(screen.getByRole("button", { name: "Advanced: edit as file" }));
    const editor = await screen.findByRole("textbox", { name: /papaia-studio\.yaml/u });
    await waitFor(() => {
      expect(editor.textContent).toContain("name: Orders # catalog name");
    });
    await userEvent.click(screen.getByRole("tab", { name: "Settings" }));
    await userEvent.click(await screen.findByRole("button", { name: "Save" }));
    await waitFor(() => {
      const put = calls.find((c) => c.method === "PUT");
      expect(put?.url).toContain("path=papaia-studio.yaml");
      expect((put?.body as { content: string }).content).toContain("  name: Orders # catalog name\n");
      // No note typed: the audit trail gets a plain default instead of a refused save.
      expect((put?.body as { note: string }).note).toBe("Settings changed");
    });
  });

  async function editName(): Promise<void> {
    await userEvent.click(await screen.findByRole("tab", { name: "Settings" }));
    const name = await screen.findByRole("textbox", { name: /^Name(?! of)/u });
    await userEvent.clear(name);
    await userEvent.type(name, "Orders");
  }

  it("sends the note the author typed", async () => {
    const { calls } = renderApp("/build/app-1", { routes });
    await editName();
    await userEvent.type(screen.getByRole("textbox", { name: /^Note on the change/u }), "  Renamed for the team  ");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => {
      expect((calls.find((c) => c.method === "PUT")?.body as { note: string } | undefined)?.note).toBe("Renamed for the team");
    });
  });

  it("explains a save the server refused as malformed instead of the generic error", async () => {
    const refused = json(
      { title: "Unprocessable content", status: 422, code: "validation_failed", errors: [{ loc: ["body", "note"], msg: "String should have at least 1 character", type: "string_too_short" }] },
      422,
    );
    renderApp("/build/app-1", { routes: { ...routes, "PUT /api/v1/apps/app-1/drafts/d-1/files": refused } });
    await editName();
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Not saved");
    expect(alert).toHaveTextContent(/note on the change is missing or too long/u);
    expect(alert).not.toHaveTextContent("Invalid input");
    expect(screen.queryByText("String should have at least 1 character")).toBeNull();
    // The unsaved change is still there to save again.
    expect(screen.getByRole("form", { name: "Unsaved changes to the manifest" })).toBeInTheDocument();
  });

  it("explains other malformed saves without naming server internals", async () => {
    const refused = json({ title: "Unprocessable content", status: 422, code: "validation_failed", errors: [{ loc: ["body", "base_commit_id"], msg: "String should match pattern", type: "string_pattern_mismatch" }] }, 422);
    renderApp("/build/app-1", { routes: { ...routes, "PUT /api/v1/apps/app-1/drafts/d-1/files": refused } });
    await editName();
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/arrived incomplete and were not saved/u);
    expect(screen.queryByText(/String should match pattern/u)).toBeNull();
  });
});

describe("sharing with assistants (ADR-0072)", () => {
  const WITH_VIEW = `${MANIFEST}  permissions:
    - kind: view
      view: open-orders
`;

  it("offers each view as one opt-in question and writes spec.assistant", async () => {
    const { latest, container } = setup(WITH_VIEW);
    const box = await screen.findByRole("checkbox", { name: "Allow questions about the data view open-orders" });
    expect(box).not.toBeChecked();
    expect(screen.getByText(/at most the rows the person may see/u)).toBeInTheDocument();
    await userEvent.click(box);
    expect(latest()).toContain("  assistant:\n    queries:\n      - name: open_orders\n");
    expect(latest()).toContain("view: open-orders");
    expect(await screen.findByText(/at least tier T/u)).toBeInTheDocument();
    // The full form edits title and examples; switching off removes the block.
    expect(screen.getByRole("textbox", { name: /Question in plain words/u })).toBeInTheDocument();
    expect(await axe(container)).toHaveNoViolations();
    await userEvent.click(screen.getByRole("checkbox", { name: "Allow questions about the data view open-orders" }));
    expect(latest()).not.toContain("assistant:");
  });

  it("refuses views above the rule set's ceiling for assistants", async () => {
    const strict = { ...OPTIONS, preset: { ...OPTIONS.preset, assistant_max_class: "public" } };
    renderWithProviders(
      <Harness initial={WITH_VIEW} onText={() => undefined} />,
      { routes: { "GET /api/v1/builder/manifest-options": strict } },
    );
    const box = await screen.findByRole("checkbox", { name: "Allow questions about the data view open-orders" });
    expect(box).toBeDisabled();
    expect(screen.getByText(/only up to Public/iu)).toBeInTheDocument();
  });
});

describe("the app on the home screen (ADR-0105)", () => {
  const look = (yaml: string): unknown => (parse(yaml) as { spec: { home_screen?: unknown } }).spec.home_screen;

  it("sets name, symbol and colour and shows the picture people get", async () => {
    const { latest, container } = setup();
    expect(look(latest())).toBeUndefined();
    await userEvent.type(await screen.findByRole("textbox", { name: /^Label on the start screen/u }), "My orders ");
    await userEvent.click(screen.getByRole("radio", { name: "Lorry" }));
    await userEvent.click(screen.getByRole("radio", { name: "Teal" }));
    // The space at the end is not part of the name.
    expect(look(latest())).toEqual({ name: "My orders", icon: "truck", color: "teal" });
    expect(container.querySelector(".home-screen__icon")?.getAttribute("src")).toBe("/gw/v1/home-screen-icons/truck-teal-192.png");
    expect(screen.queryByRole("alert")).toBeNull();
    expect(await axe(container)).toHaveNoViolations();
  });

  it("reports a value the list does not have at its field and shows the default", async () => {
    const { container } = setup(`${MANIFEST}  home_screen:\n    icon: skull\n`);
    const symbol = await screen.findByRole("group", { name: "Symbol" });
    expect(within(symbol).getByRole("radio", { name: "Tiles" })).toBeChecked();
    expect(container.querySelector(".manifest-issues")?.textContent).toContain("On the phone");
  });
});
