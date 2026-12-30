/** The document block in the builder (ADR-0103): what the switches add, and what is said without a model. */
import { starterScreens, validateScreens } from "@papaia-studio/blocks";
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { type ReactNode, useEffect, useState } from "react";
import { describe, expect, it } from "vitest";

import type { ManifestOptions } from "../../src/api/types";
import { EditorContext } from "../../src/features/builder/simple/context";
import { chooseStarter } from "../../src/features/builder/simple/infer";
import { BlockInspector } from "../../src/features/builder/simple/Inspector";
import { derivedSpec } from "../../src/features/builder/simple/manifestSync";
import { addBlock, addColumn, type Block, type DefaultTexts, type DocumentBlock, findBlock, findTable, fromRuntime, imageModel, removeBlock, type Screens, toRuntime, updateBlock, usages, withFields } from "../../src/features/builder/simple/model";
import { axe, renderWithProviders } from "../utils";

const allowed = { allowed: true, reason_code: "ok", required_level: "Q1", tier: "G" } as const;
const model = (alias: string, images: boolean) => ({ alias, images, location: "local", max_class: "internal", decision: allowed, with_data: allowed });
const options = (...models: readonly ReturnType<typeof model>[]): ManifestOptions => ({ llm_models: models, views: [], connectors: [], teams: [] }) as unknown as ManifestOptions;

const TEXTS: DefaultTexts = { heading: "H", text: "T", kpi: "K", chart: "C", table: "T", form: "F", checklist: "L", item: "I", entries: "Entries", submit: "S", status: "S", statusGood: "G", statusOther: "O", statusHigh: "H", accepted: "Accepted", done: "Done", document: "Read a document", imageModel: "vision" };
const START: Screens = {
  version: 1,
  tables: [
    { name: "notes", label: "Notes", columns: [{ name: "number", label: "Number", type: "text", required: true }, { name: "arrived", label: "Arrived", type: "date" }, { name: "picture", label: "Picture", type: "photo" }] },
    { name: "goods", label: "Goods", columns: [{ name: "name", label: "Article", type: "text" }, { name: "un_no", label: "UN number", type: "text" }] },
  ],
  screens: [{ id: "main", title: "Main", blocks: [] }],
};
const errorsOf = (screens: Screens): unknown => {
  const result = validateScreens(toRuntime(screens));
  return result.ok ? [] : result.errors;
};

let current: Screens = START;
function Workspace({ start, id, catalog }: { readonly start: Screens; readonly id: string; readonly catalog: ManifestOptions | undefined }): ReactNode {
  const [screens, setScreens] = useState(start);
  useEffect(() => {
    current = screens;
  }, [screens]);
  return (
    <EditorContext value={{ screens, change: (_, fn) => { setScreens(fn); }, options: catalog, viewFields: () => [], select: () => undefined, reach: { reach: "private" } as never }}>
      <main>
        <BlockInspector blockId={id} onOpenCode={() => undefined} />
      </main>
    </EditorContext>
  );
}

async function open(catalog: ManifestOptions | undefined = options(model("plain", false), model("vision", true))) {
  const { screens, id = "" } = addBlock(START, "main", "document", TEXTS);
  renderWithProviders(<Workspace start={screens} id={id} catalog={catalog} />);
  await screen.findByRole("group", { name: /Settings/u });
  return (): DocumentBlock => findBlock(current, id)?.block as DocumentBlock;
}
const flip = async (name: string): Promise<void> => {
  await userEvent.click(screen.getByRole("switch", { name }));
};

describe("document block in the builder", () => {
  it("starts valid on a table of the app, without its photo column", () => {
    const { screens, id } = addBlock(START, "main", "document", TEXTS);
    expect(findBlock(screens, id)?.block).toEqual({ id: "document", type: "document", title: "Read a document", model: "vision", table: "notes", fields: [{ column: "number" }, { column: "arrived" }], maxPages: 4 });
    expect(errorsOf(screens)).toEqual([]);
    expect(errorsOf(addBlock({ version: 1, screens: START.screens }, "main", "document", TEXTS).screens)).toEqual([]);
  });

  it("derives the photo and model permission, and takes them back with the block", () => {
    const { screens, id = "" } = addBlock(START, "main", "document", TEXTS);
    expect(derivedSpec(screens).permissions).toEqual([{ kind: "store", tables: ["notes"] }, { kind: "media", capture: ["photo"], class: "internal" }, { kind: "llm", models: ["vision"], with_data: true }]);
    expect(derivedSpec(removeBlock(screens, id)).permissions).toEqual([]);
  });

  it("reads a new column too, but no photo", () => {
    const { screens, id } = addBlock(START, "main", "document", TEXTS);
    const more = addColumn(addColumn(screens, "notes", { name: "weight", type: "decimal" }), "notes", { name: "extra", type: "photo" });
    expect((findBlock(more, id)?.block as DocumentBlock).fields.map((f) => f.column)).toEqual(["number", "arrived", "weight"]);
    expect(errorsOf(more)).toEqual([]);
  });

  it("sets up everything for the check with one switch, and keeps the columns when it goes off", async () => {
    const block = await open();
    await flip("Check for dangerous goods");
    expect(block().checks).toEqual([{ kind: "dangerous_goods", resultColumn: "dangerous_goods_check", signsColumn: "signs_of_dangerous_goods" }]);
    expect(current.labels?.["dangerous_goods_check"]).toEqual({ found: "Signs found", possible: "Possible", none: "No indication found", unreadable: "Not readable" });
    expect(errorsOf(current)).toEqual([]);
    // What the block fills in itself is no field to read.
    expect(screen.queryByRole("checkbox", { name: "Dangerous goods check" })).not.toBeInTheDocument();
    await flip("Check for dangerous goods");
    expect(block().checks).toBeUndefined();
    const columns = findTable(current, "notes")?.columns.length;
    await flip("Check for dangerous goods");
    expect(findTable(current, "notes")?.columns).toHaveLength(columns ?? 0);
    expect(errorsOf(current)).toEqual([]);
  });

  it("adds a second check without touching the first", async () => {
    const block = await open();
    await flip("Check for dangerous goods");
    await flip("Check for hazardous waste");
    expect(block().checks?.map((c) => [c.kind, c.resultColumn])).toEqual([["dangerous_goods", "dangerous_goods_check"], ["hazardous_waste", "hazardous_waste_check"]]);
    expect(errorsOf(current)).toEqual([]);
    await flip("Check for dangerous goods");
    expect(block().checks?.map((c) => c.kind)).toEqual(["hazardous_waste"]);
    expect(errorsOf(current)).toEqual([]);
  });

  it("builds limits with an order and a unit, valid after every step", async () => {
    const lab: Screens = { ...START, tables: [{ name: "notes", label: "Notes", columns: [{ name: "lead", label: "Lead", type: "decimal" }, { name: "unit", label: "Unit", type: "text" }, { name: "kind", label: "Kind", type: "choice", options: ["soil", "rubble"] }] }] };
    const { screens, id = "" } = addBlock(lab, "main", "document", TEXTS);
    renderWithProviders(<Workspace start={screens} id={id} catalog={options(model("vision", true))} />);
    const block = (): DocumentBlock => findBlock(current, id)?.block as DocumentBlock;
    await screen.findByRole("group", { name: /Settings/u });
    const valid = (): void => { expect(errorsOf(current)).toEqual([]); };
    await flip("Traffic light from your own limits");
    // No limit comes from us.
    expect(block().limits).toEqual({ rules: [], resultColumn: "result_of_the_limits", reasonColumn: "reasons_for_the_result" });
    expect(screen.getByText(/No limits yet: every result is “not decidable”/u)).toBeInTheDocument();
    valid();
    await userEvent.click(screen.getByRole("button", { name: "Add rule" }));
    expect(block().limits?.rules).toEqual([{ field: "lead", op: "gt", value: 0, tone: "bad", text: "Limit exceeded" }]);
    valid();
    await userEvent.selectOptions(screen.getByRole("combobox", { name: /Unit of “Lead” is in the field/u }), "Unit");
    expect(block().limits?.rules[0]?.unit).toBe("?");
    valid();
    const unit = screen.getByRole("textbox", { name: /Unit of the limits for “Lead”/u });
    await userEvent.clear(unit);
    await userEvent.type(unit, "mg/kg{Tab}");
    await userEvent.click(screen.getByRole("button", { name: "Add rule" }));
    expect(block().limits?.rules.map((r) => r.unit)).toEqual(["mg/kg", "mg/kg"]);
    valid();
    const second = within(screen.getAllByRole("listitem")[1] ?? document.body);
    await userEvent.selectOptions(second.getByRole("combobox", { name: "Field" }), "Kind");
    await userEvent.selectOptions(second.getByRole("combobox", { name: "Meaning" }), "Good");
    expect(block().limits?.rules[1]).toEqual({ field: "kind", op: "eq", value: "soil", tone: "good", text: "Limit exceeded" });
    valid();
    expect(await axe(document.body)).toHaveNoViolations();
    // A field that is no longer read takes its limits and its unit with it.
    await userEvent.click(screen.getByRole("checkbox", { name: "Unit" }));
    expect(block().fields).toEqual([{ column: "lead" }, { column: "kind" }]);
    expect(block().limits?.rules[0]).not.toHaveProperty("unit");
    valid();
    await userEvent.click(screen.getByRole("checkbox", { name: "Lead" }));
    expect(block().limits?.rules.map((r) => r.field)).toEqual(["kind"]);
    valid();
  });

  it("builds acceptance routes in order with their limits and one unit per value, valid after every step", async () => {
    const lab: Screens = { ...START, tables: [{ name: "notes", label: "Notes", columns: [{ name: "lead", label: "Lead", type: "decimal" }, { name: "unit", label: "Unit", type: "text" }, { name: "ph", label: "pH", type: "decimal" }] }] };
    const { screens, id = "" } = addBlock(lab, "main", "document", TEXTS);
    renderWithProviders(<Workspace start={screens} id={id} catalog={options(model("vision", true))} />);
    const block = (): DocumentBlock => findBlock(current, id)?.block as DocumentBlock;
    await screen.findByRole("group", { name: /Settings/u });
    const valid = (): void => { expect(errorsOf(current)).toEqual([]); };
    await flip("Acceptance routes");
    // No route comes from us, and limits are off while routes are on.
    expect(block().routes).toEqual({ routes: [], resultColumn: "result_of_the_routes", routeColumn: "acceptance_route", reasonColumn: "reasons_for_the_route" });
    expect(screen.getByRole("switch", { name: "Traffic light from your own limits" })).toBeDisabled();
    expect(screen.getByText(/No routes yet/u)).toBeInTheDocument();
    valid();
    // The explanation is there on demand only.
    expect(screen.getByText(/A route is ruled out by a confirmed value/u)).not.toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Add route" }));
    expect(block().routes?.routes).toEqual([{ name: "Route 1", tone: "good", limits: [{ field: "lead", max: 0 }] }]);
    valid();
    // The last limit of a route stays: without one the route would take everything.
    expect(screen.getByRole("button", { name: "Remove the limit of “Lead”" })).toBeDisabled();
    await userEvent.selectOptions(screen.getByRole("combobox", { name: /Unit of “Lead” is in the field/u }), "Unit");
    const unit = screen.getByRole("textbox", { name: /Unit of the limits for “Lead”/u });
    await userEvent.clear(unit);
    await userEvent.type(unit, "mg/kg{Tab}");
    expect(block().routes?.routes[0]?.limits).toEqual([{ field: "lead", max: 0, unit: "mg/kg" }]);
    valid();
    const first = within(screen.getByRole("listitem", { name: "Route 1: Route 1" }));
    const max = first.getByRole("textbox", { name: "At most" });
    await userEvent.clear(max);
    await userEvent.type(max, "90");
    await userEvent.click(first.getByRole("button", { name: "Add limit" }));
    const ph = within(first.getByRole("listitem", { name: "pH" }));
    await userEvent.clear(ph.getByRole("textbox", { name: "At most" }));
    await userEvent.type(ph.getByRole("textbox", { name: "At most" }), "12");
    await userEvent.type(ph.getByRole("textbox", { name: "At least" }), "6");
    expect(block().routes?.routes[0]?.limits).toEqual([{ field: "lead", max: 90, unit: "mg/kg" }, { field: "ph", max: 12, min: 6 }]);
    valid();
    // A second route starts as a copy of the first; the author changes name, kind, price and values.
    await userEvent.click(screen.getByRole("button", { name: "Add route" }));
    const second = within(screen.getByRole("listitem", { name: "Route 2: Route 2" }));
    const name = second.getByRole("textbox", { name: /Name of the route/u });
    await userEvent.clear(name);
    await userEvent.type(name, "External landfill{Tab}");
    await userEvent.selectOptions(within(screen.getByRole("listitem", { name: "Route 2: External landfill" })).getByRole("combobox", { name: "Kind" }), "warn");
    await userEvent.type(screen.getByRole("textbox", { name: /Price/u }), "48 EUR/t");
    expect(block().routes?.routes[1]).toEqual({ name: "External landfill", tone: "warn", price: "48 EUR/t", limits: [{ field: "lead", max: 90, unit: "mg/kg" }, { field: "ph", max: 12, min: 6 }] });
    valid();
    await userEvent.click(screen.getByRole("button", { name: "Move route “External landfill” up" }));
    expect(block().routes?.routes.map((r) => r.name)).toEqual(["External landfill", "Route 1"]);
    valid();
    expect(await axe(document.body)).toHaveNoViolations();
    // A field that is no longer read takes its limits and its unit with it.
    await userEvent.click(screen.getByRole("checkbox", { name: "Unit" }));
    expect(block().routes?.routes[0]?.limits[0]).toEqual({ field: "lead", max: 90 });
    valid();
    await userEvent.click(screen.getByRole("checkbox", { name: "pH" }));
    expect(block().routes?.routes.map((r) => r.limits.map((l) => l.field))).toEqual([["lead"], ["lead"]]);
    valid();
    await flip("Acceptance routes");
    expect(block().routes).toBeUndefined();
    valid();
  });

  it("names a route left without limits as a problem instead of letting it take everything", () => {
    const lab: Screens = { ...START, tables: [{ name: "notes", label: "Notes", columns: [{ name: "lead", label: "Lead", type: "decimal" }, { name: "ph", label: "pH", type: "decimal" }] }] };
    const { screens, id = "" } = addBlock(lab, "main", "document", TEXTS);
    const block = findBlock(screens, id)?.block as DocumentBlock;
    const routed: DocumentBlock = { ...block, routes: { routes: [{ name: "Recycling", tone: "good", limits: [{ field: "ph", min: 6, max: 12 }] }] } };
    expect(errorsOf(updateBlock(screens, routed))).toEqual([]);
    const without = { ...routed, ...withFields(routed, [{ column: "lead" }]) };
    expect(without.routes?.routes[0]?.limits).toEqual([]);
    expect(errorsOf(updateBlock(screens, without))).toEqual([expect.objectContaining({ path: "/screens/0/blocks/0/routes/routes/0/limits" })]);
  });

  it("opens the acceptance template with routes that the builder can show", () => {
    const screens = fromRuntime(starterScreens("acceptance", { locale: "en" }));
    expect(errorsOf(screens)).toEqual([]);
    const block = screens.screens[0]?.blocks.find((b) => b.type === "document");
    expect(block?.type === "document" ? block.routes?.routes.map((r) => r.name) : undefined).toEqual(["Recycling in the own plant", "Backfilling of the own pit", "Own landfill", "External landfill"]);
  });

  it("reads a text with any model and then keeps no page", async () => {
    const block = await open(options(model("plain", false), model("vision", true)));
    await flip("Keep the pictures of the pages");
    await userEvent.selectOptions(screen.getByRole("combobox", { name: /What is read/u }), "Dictated or typed text");
    expect(block()).toMatchObject({ input: "text" });
    expect(block().pageColumn).toBeUndefined();
    await userEvent.selectOptions(screen.getByRole("combobox", { name: /Model/u }), "plain");
    expect(errorsOf(current)).toEqual([]);
    expect(derivedSpec(current).permissions).toEqual([{ kind: "store", tables: ["notes"] }, { kind: "llm", models: ["plain"], with_data: true }]);
  });

  it("keeps page and text in columns of the right kind", async () => {
    const block = await open();
    await flip("Keep the pictures of the pages");
    await flip("Keep the text that was read");
    expect(block()).toMatchObject({ pageColumn: "picture", textColumn: "text_of_the_document" });
    expect(errorsOf(current)).toEqual([]);
  });

  it("finds article and UN number in the chosen list", async () => {
    const block = await open();
    await flip("Check for dangerous goods");
    await userEvent.selectOptions(screen.getByRole("combobox", { name: /Your list of dangerous goods articles/u }), "Goods");
    expect(block().checks?.[0]?.articles).toEqual({ table: "goods", articleColumn: "name", unColumn: "un_no" });
    expect(errorsOf(current)).toEqual([]);
    expect(usages(current, { table: "goods" }).map((b: Block) => b.type)).toEqual(["document"]);
  });

  it("chooses fields, their hints and the limit", async () => {
    const block = await open();
    await userEvent.click(screen.getByRole("checkbox", { name: "Arrived" }));
    await userEvent.type(screen.getByRole("textbox", { name: /Where to find “Number”/u }), "x");
    await userEvent.selectOptions(screen.getByRole("combobox", { name: /Most pages/u }), "8");
    expect(block()).toMatchObject({ fields: [{ column: "number", hint: "x" }], maxPages: 8 });
    // At least one field stays.
    expect(screen.getByRole("checkbox", { name: /Number/u })).toBeDisabled();
    expect(await axe(document.body)).toHaveNoViolations();
  });

  it("offers only models that read images and says what to do when there is none", async () => {
    await open(options(model("plain", false), model("vision", true), model("eyes", true)));
    const choices = within(screen.getByRole("combobox", { name: /Model/u })).getAllByRole("option").map((o) => o.textContent);
    expect(choices).toEqual(["vision", "eyes"]);
    expect(screen.queryByText("No model reads images yet")).not.toBeInTheDocument();
  });

  it("does not stop the author without a model", async () => {
    await open(options(model("plain", false)));
    expect(screen.getByText("No model reads images yet")).toBeInTheDocument();
    expect(screen.getByRole("option", { name: "vision (reads no images)" })).toBeInTheDocument();
    expect(imageModel(options(model("plain", false)))).toBeUndefined();
    expect(imageModel(options(model("plain", false), model("eyes", true)))).toBe("eyes");
  });

  it("finds the starting point from what people write", () => {
    for (const text of ["Lieferschein prüfen", "Lieferscheine fotografieren und auf Gefahrgut prüfen", "Check a delivery note for dangerous goods", "Laborwerte prüfen", "Check laboratory values"]) expect(chooseStarter(text).kind).toBe("document");
    expect(chooseStarter("Schäden mit Foto melden").kind).toBe("form");
    expect(errorsOf(fromRuntime(starterScreens("document", { locale: "de", model: "vision" })))).toEqual([]);
  });
});
