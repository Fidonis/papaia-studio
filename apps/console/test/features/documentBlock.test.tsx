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
import { addBlock, addColumn, type Block, type DefaultTexts, type DocumentBlock, findBlock, findTable, fromRuntime, imageModel, removeBlock, type Screens, toRuntime, usages } from "../../src/features/builder/simple/model";
import { axe, renderWithProviders } from "../utils";

const allowed = { allowed: true, reason_code: "ok", required_level: "Q1", tier: "G" } as const;
const model = (alias: string, images: boolean) => ({ alias, images, location: "local", max_class: "internal", decision: allowed, with_data: allowed });
const options = (...models: readonly ReturnType<typeof model>[]): ManifestOptions => ({ llm_models: models, views: [], connectors: [], teams: [] }) as unknown as ManifestOptions;

const TEXTS: DefaultTexts = { heading: "H", text: "T", kpi: "K", chart: "C", table: "T", form: "F", checklist: "L", item: "I", entries: "Entries", submit: "S", status: "S", statusGood: "G", statusOther: "O", statusHigh: "H", document: "Read a document", imageModel: "vision" };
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
    expect(block().check).toEqual({ kind: "dangerous_goods", resultColumn: "dangerous_goods_check", signsColumn: "signs_of_dangerous_goods" });
    expect(current.labels?.["dangerous_goods_check"]).toEqual({ found: "Signs found", possible: "Possible", none: "No indication found", unreadable: "Not readable" });
    expect(errorsOf(current)).toEqual([]);
    // What the block fills in itself is no field to read.
    expect(screen.queryByRole("checkbox", { name: "Dangerous goods check" })).not.toBeInTheDocument();
    await flip("Check for dangerous goods");
    expect(block().check).toBeUndefined();
    const columns = findTable(current, "notes")?.columns.length;
    await flip("Check for dangerous goods");
    expect(findTable(current, "notes")?.columns).toHaveLength(columns ?? 0);
    expect(errorsOf(current)).toEqual([]);
  });

  it("keeps page and text in columns of the right kind", async () => {
    const block = await open();
    await flip("Keep the picture of the first page");
    await flip("Keep the text that was read");
    expect(block()).toMatchObject({ pageColumn: "picture", textColumn: "text_of_the_document" });
    expect(errorsOf(current)).toEqual([]);
  });

  it("finds article and UN number in the chosen list", async () => {
    const block = await open();
    await flip("Check for dangerous goods");
    await userEvent.selectOptions(screen.getByRole("combobox", { name: /Your list of dangerous goods articles/u }), "Goods");
    expect(block().check?.articles).toEqual({ table: "goods", articleColumn: "name", unColumn: "un_no" });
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
    for (const text of ["Lieferschein prüfen", "Lieferscheine fotografieren und auf Gefahrgut prüfen", "Check a delivery note for dangerous goods"]) expect(chooseStarter(text).kind).toBe("document");
    expect(chooseStarter("Schäden mit Foto melden").kind).toBe("form");
    expect(errorsOf(fromRuntime(starterScreens("document", { locale: "de", model: "vision" })))).toEqual([]);
  });
});
