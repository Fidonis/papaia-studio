/**
 * Dashboards, display apps and voice apps in the simple builder (ADR-0088 to
 * ADR-0090): ready starting points, the inspectors of the new blocks, turning
 * an app into a display, voice commands and the sample data of the preview.
 */
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { neutralScreens, sampleClient, starterScreens, validateScreens } from "@papaia-studio/blocks";
import { describe, expect, it, vi } from "vitest";

import type { Draft, ManifestOptions } from "../../src/api/types";
import { sampleKey } from "../../src/features/builder/simple/Canvas";
import { numberText, parseNumber } from "../../src/features/builder/simple/fields";
import { chooseStarter, STARTER_KINDS } from "../../src/features/builder/simple/infer";
import { derivedSpec } from "../../src/features/builder/simple/manifestSync";
import {
  addBlock, answerLists, type Block, catalogFields, type DefaultTexts, defaultRules, displayConflicts, endDisplay, ensureToolSource, findBlock, fromRuntime, makeDisplay, moveBlockToScreen, paletteFor, removeBlock, removeScreen,
  rulesFor, type Screens, SCREENS_PATH, serialiseScreens, setLabel, setVoice, sourceFields, suggestCommands, toolFields, toRuntime, unknownFields, updateBlock, updateFilterField, upsertTable,
} from "../../src/features/builder/simple/model";
import { screenProblems, targetOf } from "../../src/features/builder/simple/problems";
import { voiceTexts } from "../../src/features/builder/simple/voiceTexts";
import { AUTOSAVE_DELAY_MS } from "../../src/features/builder/simple/useBlockDraft";
import { plainChanges } from "../../src/features/builder/shareText";
import { createTranslator } from "../../src/i18n";
import { axe, json, present, type Recorded, renderApp } from "../utils";

vi.setConfig({ testTimeout: 20_000 });

const TEXTS: DefaultTexts = { heading: "H", text: "T", kpi: "K", chart: "C", table: "Tb", form: "F", checklist: "Cl", item: "I", entries: "Entries", submit: "S", status: "Status", statusGood: "Fine", statusOther: "Open", statusHigh: "High", accepted: "Accepted", done: "Done" };

const MANIFEST = `apiVersion: papaia-studio/v1
kind: App
metadata:
  slug: orders
  name: Orders
  team: purchasing
spec:
  sdk: "^0.2"
  visibility:
    reach: private
  permissions: []
`;

const DRAFT: Draft = {
  id: "d-1", app_id: "app-1", app_name: "Orders", app_slug: "orders", commit_id: "c2", head_commit_id: "c2", console_url: null, updated_at: "2026-11-02T10:00:00Z",
  files: [{ path: "papaia-studio.yaml", size: 300, sha256: "a".repeat(64) }, { path: SCREENS_PATH, size: 900, sha256: "c".repeat(64) }],
};

const PREVIEW = {
  approvers: [], owners: { required: true, accountable_missing: false, deputy_missing: false, deputy: "Erika Muster", emergency_contact_missing: false, may_choose_deputy: true },
  team_change: null, authorization: { allowed: true, message_key: "policy.granted" }, check_report: { blocked: false, findings: [] }, outcome: "auto_promote", review_required: false,
  sla_working_days: 0, tier: "G", triggers: [], forbidden_purpose: null, works_council: false, capability_diff: [],
};

const OPTIONS = {
  author: { level: "Q2", state: "active", attribute_names: [] }, teams: [{ name: "purchasing", display_name: "Purchasing" }], views: [], connectors: [], llm_models: [], export_formats: [], egress_targets: [],
  preset: { name: "default", testgroup_max: 5, reach_review_threshold: 50, offline_max_class: "internal", egress_max_class: "internal", works_council_enabled: true, purpose_categories: { allowed: [], case_by_case: [], forbidden: [] }, export_rules: {}, review: [] },
};

function routes(screens: Screens): Record<string, unknown> {
  return {
    "GET /api/v1/apps/app-1/drafts/current": DRAFT,
    "GET /api/v1/apps/app-1/drafts/d-1/files": (req: Recorded) => {
      const path = new URL(req.url, "http://x").searchParams.get("path");
      return json({ path, content: path === SCREENS_PATH ? serialiseScreens(screens) : MANIFEST, head_commit_id: "c2" });
    },
    "GET /api/v1/apps/app-1/drafts/d-1/publish-preview": PREVIEW,
    "GET /api/v1/apps/app-1/commits": { items: [], next_page_token: null },
    "GET /api/v1/builder/manifest-options": OPTIONS,
    "POST /api/v1/apps/app-1/drafts/d-1/commits": (req: Recorded) => json({ sha: `c-${(req.body as { parent: string }).parent}`, created_at: "2026-11-17T10:00:00Z", message: "m", via: "ui", draft: "main", parent_sha: "c2" }, 201),
  };
}

function savedScreens(calls: readonly Recorded[]): Screens | undefined {
  const bodies = calls.filter((c) => c.method === "POST" && c.url.endsWith("/drafts/d-1/commits")).map((c) => c.body as { changes: { path: string; content_b64: string }[] });
  const file = bodies[bodies.length - 1]?.changes.find((c) => c.path === SCREENS_PATH);
  return file === undefined ? undefined : (JSON.parse(new TextDecoder().decode(Uint8Array.from(atob(file.content_b64), (c) => c.charCodeAt(0)))) as Screens);
}

const blocksOf = (screens: Screens): Block[] => screens.screens.flatMap((s) => s.blocks);
const valid = (screens: Screens): unknown => {
  const result = validateScreens(JSON.parse(serialiseScreens(screens)));
  return result.ok ? [] : result.errors;
};
const LINES: Screens = fromRuntime(starterScreens("display", { locale: "en" }));
const ORDERS: Screens = fromRuntime(starterScreens("dashboard", { locale: "en" }));
const WITH_FORM: Screens = { ...ORDERS, screens: [...ORDERS.screens, { id: "new", title: "New entry", blocks: [{ id: "entry", type: "form", table: "orders", fields: [{ column: "customer" }] }] }] };
const ROUND: Screens = fromRuntime(starterScreens("voice", { locale: "en" }));

describe("starting points", () => {
  it.each(STARTER_KINDS.flatMap((kind) => (["de", "en"] as const).map((locale) => [kind, locale] as const)))("%s in %s is valid, neutral and as a template", (kind, locale) => {
    expect(validateScreens(neutralScreens(kind, { locale })).ok).toBe(true);
    expect(validateScreens(neutralScreens(kind, { locale, title: "My app", intro: "What it is for", fields: [{ label: "Device", type: "text" }, { label: "Return date", type: "date" }] })).ok).toBe(true);
    expect(validateScreens(neutralScreens(kind, { locale, fields: [{ label: "Photo", type: "photo" }] })).ok).toBe(true);
    expect(validateScreens(starterScreens(kind, { locale })).ok).toBe(true);
  });

  it("derives reading only for the display and speech for the voice app", () => {
    expect(derivedSpec(LINES).permissions).toEqual([{ kind: "store", tables: ["deliveries"] }]);
    expect(derivedSpec(ROUND).permissions).toContainEqual({ kind: "media", capture: ["speech"], class: "internal" });
  });

  it("finds display and voice from the description, without mistaking invoices or plain lists", () => {
    expect(chooseStarter("Anzeigetafel für die Halle")).toMatchObject({ kind: "display" });
    expect(chooseStarter("Production figures on a screen in the hall")).toMatchObject({ kind: "display" });
    expect(chooseStarter("Rundgang per Sprache, freihändig")).toMatchObject({ kind: "voice" });
    expect(chooseStarter("Table of invoices")).toMatchObject({ kind: "list" });
    expect(chooseStarter("Bestand anzeigen")).toMatchObject({ kind: "list" });
  });
});

describe("edits of dashboard parts", () => {
  it("adds a filter for what the page holds, and once everything is covered opens the one there", () => {
    const withFilter = addBlock({ ...ORDERS, screens: [{ id: "main", title: "Main", blocks: blocksOf(ORDERS).filter((b) => b.type !== "filter" && b.type !== "form") }] }, "main", "filter", TEXTS);
    expect(findBlock(withFilter.screens, withFilter.id)?.block).toMatchObject({ fields: [{ field: "region", control: "select" }, { field: "status", control: "select" }, { field: "ordered_on", control: "daterange" }] });
    expect(valid(withFilter.screens)).toEqual([]);
    let current = withFilter.screens;
    let added = addBlock(current, "main", "filter", TEXTS);
    for (let i = 0; i < 9 && added.screens !== current; i += 1) {
      current = added.screens;
      expect(valid(current)).toEqual([]);
      added = addBlock(current, "main", "filter", TEXTS);
    }
    expect(added.screens).toBe(current);
    expect(findBlock(current, added.id)?.block.type).toBe("filter");
  });

  it("adds a filter and a status list to an empty app with a table of its own", () => {
    const empty: Screens = { version: 1, screens: [{ id: "main", title: "Main", blocks: [] }] };
    expect(valid(addBlock(empty, "main", "filter", TEXTS).screens)).toEqual([]);
    expect(valid(addBlock(empty, "main", "status", TEXTS).screens)).toEqual([]);
  });

  it("writes rules that fit the column and keeps the author's rules while they fit", () => {
    const state = { name: "s", label: "S", type: "choice" as const, options: ["Offen", "Erledigt", "Störung", "Sonstiges"] };
    const rules = defaultRules(state, TEXTS);
    expect(rules.map((r) => r.tone)).toEqual(["warn", "good", "bad", "neutral"]);
    const own = rules.map((r) => ({ ...r, text: `${r.text}!` }));
    expect(rulesFor(state, own, TEXTS)).toBe(own);
    expect(rulesFor({ name: "n", label: "N", type: "integer" }, own, TEXTS).every((r) => typeof r.value === "number")).toBe(true);
    expect(rulesFor({ name: "b", label: "B", type: "boolean" }, own, TEXTS).map((r) => r.value)).toEqual([true, false]);
    // The type of a field of a company data source is not known here: nothing is replaced.
    expect(rulesFor({ name: "v", label: "V" }, own, TEXTS)).toBe(own);
  });

  it("clears a setting instead of leaving an empty one the runtime refuses", () => {
    const kpi = present(findBlock(ORDERS, "kpi-sum")).block;
    const next = updateBlock(ORDERS, { ...kpi, compare: undefined } as Block);
    expect(Object.keys(present(findBlock(next, "kpi-sum")).block)).not.toContain("compare");
    expect(screenProblems(next)).toEqual([]);
    const table = present(ORDERS.tables?.[0]);
    expect(screenProblems(upsertTable(ORDERS, { ...table, columns: table.columns.map((c) => ({ ...c, required: undefined })) }))).toEqual([]);
  });

  it("reads numbers as people write them", () => {
    expect(parseNumber("1.250,5", "de")).toBe(1250.5);
    expect(parseNumber("1.250", "de")).toBe(1250);
    expect(parseNumber("1.25", "de")).toBe(1.25);
    expect(parseNumber("1,250.5", "en")).toBe(1250.5);
    expect(parseNumber("-3", "en")).toBe(-3);
    expect(parseNumber("12 Stück", "de")).toBeUndefined();
    expect(numberText(1.5, "de")).toBe("1,5");
  });
});

describe("display apps", () => {
  it("names what goes, removes it and keeps the app valid", () => {
    const both = setVoice(WITH_FORM, { class: "internal" });
    const conflicts = displayConflicts(both);
    expect(conflicts.blocks.map((b) => b.type)).toEqual(["filter", "form"]);
    expect(conflicts.options.map((b) => b.id)).toEqual(["chart-region", "chart-status", "orders-table"]);
    expect(conflicts.voice).toBe(true);
    const shown = makeDisplay(both);
    expect(valid(shown)).toEqual([]);
    expect(shown.voice).toBeUndefined();
    // The page that only held the form is gone.
    expect(shown.screens.map((s) => s.id)).toEqual(["overview"]);
    expect(paletteFor(shown)).not.toEqual(expect.arrayContaining(["form"]));
    expect(paletteFor(shown)).toEqual(expect.arrayContaining(["kpi", "chart", "status", "table"]));
    expect("display" in endDisplay(shown)).toBe(false);
  });
});

describe("voice commands", () => {
  it("suggests each command once and only what is missing", () => {
    expect(suggestCommands(ROUND, voiceTexts("en"))).toEqual([]);
    const less = setVoice(ROUND, { commands: present(ROUND.voice?.commands).filter((c) => c.id !== "fill-remark") });
    expect(suggestCommands(less, voiceTexts("en")).map((c) => c.phrases)).toEqual([["enter Remark"]]);
    expect(suggestCommands({ ...ROUND, voice: undefined }, voiceTexts("de")).map((c) => c.phrases[0])).toEqual(["Machine", "Condition", "Entries vorlesen", "Latest state vorlesen", "Remark eintragen"]);
  });

  it("go with the block, page or field they use, and stay when a block only moves", () => {
    const kinds = (s: Screens): string[] => (s.voice?.commands ?? []).map((c) => c.action.kind);
    expect(kinds(ROUND)).toEqual(expect.arrayContaining(["read", "filter", "fill"]));
    expect(kinds(removeBlock(ROUND, "filter"))).not.toContain("filter");
    expect(kinds(removeScreen(ROUND, "entry"))).not.toContain("fill");
    expect(kinds(moveBlockToScreen(ROUND, "round-form", "overview"))).toEqual(kinds(ROUND));
    for (const next of [removeBlock(ROUND, "filter"), removeScreen(ROUND, "entry")]) expect(valid(next)).toEqual([]);
  });

  it("follow a selection field that changes and lose the value of the old one", () => {
    const next = updateFilterField(ROUND, "filter", 1, { field: "remark", control: "search" });
    const actions = present(next.voice?.commands).map((c) => c.action).filter((a) => a.kind === "filter" && a.field === "remark");
    expect(actions).toHaveLength(1);
    expect(actions.every((a) => !("value" in a))).toBe(true);
    expect(valid(next)).toEqual([]);
  });

  it("leads from the validator's path to the command", () => {
    const [first, second] = present(ROUND.voice?.commands);
    const twice = setVoice(ROUND, { commands: [present(first), { ...present(second), phrases: [present(present(first).phrases[0])] }] });
    expect(screenProblems(twice).map((p) => p.target)).toEqual([{ kind: "voice", command: present(second).id, field: "phrases" }]);
    expect(targetOf(LINES, "/display/refreshSeconds")).toEqual({ kind: "display" });
    expect(targetOf(ROUND, "/voice/class")).toEqual({ kind: "voice" });
  });
});

describe("sample data", () => {
  it("never records in the preview", async () => {
    await expect(sampleClient(toRuntime(ROUND), { locale: "en" }).media.listen()).rejects.toMatchObject({ code: "unsupported" });
  });

  it("is rebuilt when a state or a filter reads another field", () => {
    const status = present(findBlock(ORDERS, "order-states")).block;
    expect(sampleKey(updateBlock(ORDERS, { ...status, valueField: "region" } as Block))).not.toBe(sampleKey(ORDERS));
  });
});

describe("share dialog", () => {
  it("says in plain words that an app may turn speech into text", () => {
    const change = { kind: "permission", op: "added", subject: "media:speech", tier: "T", before: null, after: null } as unknown as Parameters<typeof plainChanges>[1][number];
    expect(plainChanges(createTranslator("en"), [change])[0]).toMatch(/spoken words turned into text/u);
  });
});

describe("workspace", () => {
  it("sets target, comparison and trend line of a key figure", async () => {
    const { calls, container } = renderApp("/build/app-1", { routes: routes(ORDERS) });
    const outline = await screen.findByRole("list", { name: "Building blocks on “Order overview”" }, { timeout: 5000 });
    await userEvent.click(within(outline).getByRole("button", { name: "Key figure: Total order value" }));
    await userEvent.type(await screen.findByRole("textbox", { name: "Target value" }), "25,000");
    await userEvent.selectOptions(screen.getByRole("combobox", { name: "Better is" }), "down");
    await userEvent.selectOptions(screen.getByRole("combobox", { name: "Comparison" }), "quarter");
    await userEvent.selectOptions(screen.getByRole("combobox", { name: "Trend line" }), "none");
    expect(await axe(container)).toHaveNoViolations();
    await waitFor(() => {
      expect(present(findBlock(present(savedScreens(calls)), "kpi-sum")).block).toMatchObject({ target: 25_000, better: "down", compare: { field: "ordered_on", period: "quarter" } });
    }, { timeout: AUTOSAVE_DELAY_MS + 4000 });
    expect(present(findBlock(present(savedScreens(calls)), "kpi-sum")).block).not.toHaveProperty("spark");
  });

  it("changes a chart to stacked bars, a selection field and a rule", async () => {
    const { calls, container } = renderApp("/build/app-1", { routes: routes(ORDERS) });
    const outline = await screen.findByRole("list", { name: "Building blocks on “Order overview”" }, { timeout: 5000 });
    await userEvent.click(within(outline).getByRole("button", { name: "Chart: Order value by region" }));
    await userEvent.selectOptions(await screen.findByRole("combobox", { name: "Chart type" }), "stacked_bar");
    expect(screen.getByRole("combobox", { name: "Split by" })).toHaveValue("status");
    await userEvent.click(within(outline).getByRole("button", { name: "Filter" }));
    const field = await screen.findByRole("listitem", { name: "Filter field 2: Region" });
    await userEvent.selectOptions(within(field).getByRole("combobox", { name: "Control" }), "select");
    await userEvent.selectOptions(within(await screen.findByRole("listitem", { name: "Filter field 2: Region" })).getByRole("combobox", { name: "At the start" }), "North");
    expect(await axe(container)).toHaveNoViolations();
    await userEvent.click(within(outline).getByRole("button", { name: "States: Latest orders" }));
    const rule = await screen.findByRole("listitem", { name: /^Rule 1/u });
    await userEvent.selectOptions(within(rule).getByRole("combobox", { name: "Meaning" }), "bad");
    await userEvent.click(within(rule).getByRole("button", { name: /^Move rule .* down$/u }));
    expect(await axe(container)).toHaveNoViolations();
    await waitFor(() => {
      const saved = present(savedScreens(calls));
      expect(present(findBlock(saved, "chart-region")).block).toMatchObject({ chart: "stacked_bar", series: "status" });
      expect(present(findBlock(saved, "filter")).block).toMatchObject({ fields: [{}, { field: "region", control: "select", default: "North" }, {}] });
      expect(present(findBlock(saved, "order-states")).block).toMatchObject({ rules: [{}, { value: "Open", tone: "bad" }, {}] });
      expect(valid(saved)).toEqual([]);
    }, { timeout: AUTOSAVE_DELAY_MS + 4000 });
  });

  it("asks before it turns an app into a display, and one undo brings everything back", async () => {
    const { container } = renderApp("/build/app-1", { routes: routes(ORDERS) });
    await userEvent.click(await screen.findByRole("tab", { name: "Settings" }, { timeout: 5000 }));
    await userEvent.click(await screen.findByRole("switch", { name: /Show only/u }));
    expect(await screen.findByText("“Filter” is removed.")).toBeInTheDocument();
    expect(await axe(container)).toHaveNoViolations();
    await userEvent.click(screen.getByRole("button", { name: "Turn into a display" }));
    expect(await screen.findByRole("tab", { name: "Display", selected: true })).toBeInTheDocument();
    expect(screen.queryByRole("tab", { name: "Voice" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Add Form" })).toBeNull();
    expect(screen.getByText(/Nobody can enter anything in a display/u)).toBeInTheDocument();
    await userEvent.selectOptions(screen.getByRole("combobox", { name: "Reload data every" }), "60");
    expect(await axe(container)).toHaveNoViolations();
    const undo = within(screen.getByRole("region", { name: "Status, undo and submit" })).getByRole("button", { name: "Undo" });
    await userEvent.click(undo);
    await userEvent.click(undo);
    expect(await screen.findByRole("tab", { name: "Voice" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Add Form" })).toBeInTheDocument();
  });

  it("switches voice on with fitting commands and changes one", async () => {
    const plain: Screens = { version: 1, sources: present(ROUND.sources), tables: present(ROUND.tables), screens: ROUND.screens };
    const { calls, container } = renderApp("/build/app-1", { routes: routes(plain) });
    await userEvent.click(await screen.findByRole("tab", { name: "Voice" }, { timeout: 5000 }));
    await userEvent.click(await screen.findByRole("switch", { name: /Operate by voice/u }));
    const command = await screen.findByRole("listitem", { name: "Command “Machine”" });
    await userEvent.click(within(command).getByText("Machine", { selector: ".simple-command__phrase" }));
    expect(await axe(container)).toHaveNoViolations();
    await userEvent.type(within(command).getByRole("textbox", { name: /What someone says/u }), "\nShow machine");
    await userEvent.selectOptions(within(command).getByRole("combobox", { name: "Select" }), "=Press");
    await userEvent.click(screen.getByRole("button", { name: "Remove command “enter Remark”" }));
    await waitFor(() => {
      const commands = present(savedScreens(calls)?.voice?.commands);
      expect(commands.find((c) => c.phrases[0] === "Machine")).toMatchObject({ phrases: ["Machine", "Show machine"], action: { kind: "filter", field: "machine", value: "Press" } });
      expect(commands.some((c) => c.phrases[0] === "enter Remark")).toBe(false);
    }, { timeout: AUTOSAVE_DELAY_MS + 4000 });
    // What was removed is offered again; a command of one's own opens at once.
    expect(screen.getByRole("button", { name: "Suggest 1 matching command" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Add command" }));
    expect((await screen.findByRole("listitem", { name: "Command “New command”" })).querySelector("details")).toHaveAttribute("open");
  });

  it("leads from a phrase used twice to the command", async () => {
    renderApp("/build/app-1", { routes: routes(ROUND) });
    await userEvent.click(await screen.findByRole("tab", { name: "Voice" }, { timeout: 5000 }));
    const command = await screen.findByRole("listitem", { name: "Command “load again”" });
    const phrases = within(command).getByRole("textbox", { name: /What someone says/u });
    await userEvent.clear(phrases);
    await userEvent.type(phrases, "MACHINE!");
    await userEvent.click(screen.getByRole("tab", { name: "Data" }));
    await userEvent.click(await screen.findByRole("button", { name: /^Voice command “MACHINE!”/u }));
    await waitFor(() => {
      expect(screen.getByDisplayValue("MACHINE!")).toHaveFocus();
    });
    expect(screen.getByDisplayValue("MACHINE!").closest("details")).toHaveAttribute("open");
  });
});

describe("company functions", () => {
  const allowed = { allowed: true, reason_code: "ok", required_level: "Q1", tier: "G" };
  const tool = (name: string, output_lists: unknown[]): unknown => ({ name, description: "", data_class: "internal", max_access: "read", arguments: [], input_schema: { properties: {}, required: [] }, output_lists, access: [{ ...allowed, access: "read" }] });
  const INVOICES = [{ path: "items", fields: [{ name: "issue_date", type: "date" }, { name: "net", type: "number" }, { name: "status", type: "text", options: ["open", "paid"] }] }];
  const CONNECTED = {
    ...OPTIONS,
    connectors: [{ name: "demo", auth_mode: "gateway_sts", tools: [tool("list_invoices", INVOICES), tool("two_lists", [{ path: "open", fields: [{ name: "a", type: null }] }, { path: "done", fields: [{ name: "b", type: null }] }]), tool("silent", [])] }],
  } as unknown as ManifestOptions;
  const connected = (screens: Screens): Record<string, unknown> => ({ ...routes(screens), "GET /api/v1/builder/manifest-options": json(CONNECTED) });
  const DISPLAY: Screens = fromRuntime(starterScreens("display", { locale: "en" }));

  it("know where the entries are and what they are called", () => {
    expect(answerLists(CONNECTED, "demo", "silent")).toEqual([]);
    expect(answerLists(undefined, "demo", "list_invoices")).toEqual([]);
    const { screens, id } = ensureToolSource(DISPLAY, "demo", "list_invoices", "items");
    expect(present(screens.sources)[id]).toEqual({ kind: "tool", connector: "demo", tool: "list_invoices", rows: "items" });
    const fields = sourceFields(screens, id, catalogFields(CONNECTED));
    expect(fields.map((f) => [f.name, f.type])).toEqual([["issue_date", "date"], ["net", "decimal"], ["status", "choice"]]);
    // Two lists and none chosen: nothing is guessed.
    expect(toolFields(CONNECTED, { kind: "tool", connector: "demo", tool: "two_lists" })).toEqual([]);
    expect(toolFields(CONNECTED, { kind: "tool", connector: "demo", tool: "two_lists", rows: "done" }).map((f) => f.name)).toEqual(["b"]);
  });

  it("name the settings that no field of the answer fits", () => {
    const { screens, id } = ensureToolSource(DISPLAY, "demo", "list_invoices", "items");
    const bound = updateBlock(screens, { id: "kpi-pallets", type: "kpi", source: id, label: "Net", aggregate: "sum", field: "betrag" });
    expect(unknownFields(bound, catalogFields(CONNECTED)).map((u) => [u.block.id, u.field])).toEqual([["kpi-pallets", "betrag"]]);
    expect(unknownFields(bound, () => [])).toEqual([]);
  });

  it("names for values are added, changed and removed", () => {
    const one = setLabel(setLabel(DISPLAY, "status", "paid", "Paid"), "status", "open", "Open");
    expect(one.labels).toEqual({ status: { paid: "Paid", open: "Open" } });
    expect(validateScreens(toRuntime(one)).ok).toBe(true);
    expect(setLabel(setLabel(one, "status", "paid", undefined), "status", "open", undefined)).not.toHaveProperty("labels");
  });

  it("can be added and bound without typing a field name, and an empty display is not called ready", async () => {
    const { calls, container } = renderApp("/build/app-1", { routes: connected(DISPLAY) });
    const bar = await screen.findByRole("region", { name: "Status, undo and submit" }, { timeout: 5000 });
    expect(await within(bar).findByText("One point should be checked first")).toBeInTheDocument();
    expect(within(bar).getByText(/The display stays empty/u)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("tab", { name: "Data" }));
    await userEvent.selectOptions(await screen.findByRole("combobox", { name: "Add a function" }), "demo/two_lists");
    const add = present(screen.getByRole("combobox", { name: "Add a function" }).closest("form"));
    await userEvent.click(within(add).getByRole("button"));
    await userEvent.selectOptions(await screen.findByRole("combobox", { name: "List with the entries" }), "=done");
    expect(await axe(container)).toHaveNoViolations();
    await userEvent.click(present(screen.getAllByRole("button", { name: /^Key figure: Pallets/u })[0]));
    await userEvent.selectOptions(await screen.findByRole("combobox", { name: "Data from" }), "tool:demo/list_invoices");
    const value = await screen.findByRole("combobox", { name: "Value from column" });
    expect(within(value).getAllByRole("option").map((o) => o.textContent)).toEqual(expect.arrayContaining(["net"]));
    await userEvent.selectOptions(value, "net");
    await waitFor(() => {
      const saved = present(savedScreens(calls));
      expect(Object.values(present(saved.sources))).toEqual(expect.arrayContaining([
        { kind: "tool", connector: "demo", tool: "two_lists", rows: "done" },
        { kind: "tool", connector: "demo", tool: "list_invoices", rows: "items" },
      ]));
      expect(present(findBlock(saved, "kpi-pallets")).block).toMatchObject({ field: "net" });
    }, { timeout: AUTOSAVE_DELAY_MS + 4000 });
  });
});

describe("after an entry is gone", () => {
  it("the keyboard goes on at a neighbour or the add button, and it is said", async () => {
    renderApp("/build/app-1", { routes: routes(ROUND) });
    await userEvent.click(await screen.findByRole("tab", { name: "Voice" }, { timeout: 5000 }));
    const list = (): HTMLElement[] => [...document.querySelectorAll<HTMLElement>(".simple-commands ol > li")];
    const count = list().length;
    expect(count).toBeGreaterThan(2);
    const remove = async (index: number): Promise<void> => {
      const entry = present(list()[index]);
      await userEvent.click(present(entry.querySelector("summary")));
      await userEvent.click(within(entry).getByRole("button", { name: /^Remove/u }));
    };
    await remove(0);
    await waitFor(() => {
      expect(present(list()[0]).querySelector("summary")).toHaveFocus();
    });
    expect(screen.getByText(/^Removed: /u)).toBeInTheDocument();
    await remove(list().length - 1);
    await waitFor(() => {
      expect(present(list()[count - 3]).querySelector("summary")).toHaveFocus();
    });
    // The button that suggests what is missing goes away with its last use.
    await userEvent.click(screen.getByRole("button", { name: /^Suggest/u }));
    await waitFor(() => {
      expect(present(list()[count - 2]).querySelector("summary")).toHaveFocus();
    });
  });

  it("choosing a block in the outline brings it into view, choosing it in the preview does not move it", async () => {
    const shown: string[] = [];
    Element.prototype.scrollIntoView = function scroll(this: Element) {
      shown.push(this.getAttribute("data-block-id") ?? "");
    };
    try {
      renderApp("/build/app-1", { routes: routes(ORDERS) });
      const outline = await screen.findByRole("button", { name: /^Table: /u }, { timeout: 5000 });
      await userEvent.click(outline);
      await waitFor(() => {
        expect(shown).toEqual(["orders-table"]);
      });
      await userEvent.click(present(document.querySelector<HTMLElement>('.simple-canvas__app [data-block-id="kpi-count"]')));
      await new Promise((resolve) => setTimeout(resolve, 100));
      expect(shown).toEqual(["orders-table"]);
      await userEvent.click(screen.getByRole("button", { name: "Large preview" }));
      expect(document.querySelector(".simple-ws--wide")).not.toBeNull();
    } finally {
      Reflect.deleteProperty(Element.prototype, "scrollIntoView");
    }
  });
});
