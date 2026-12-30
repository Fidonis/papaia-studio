import { readFileSync } from "node:fs";
import { join } from "node:path";

import { describe, expect, it } from "vitest";

import { starterScreens, TEMPLATE_KINDS } from "../src/starters.js";
import { schemaIssues, validateScreens } from "../src/validate.js";
import { CORE_SCHEMA_DIR, PACKAGE_ROOT, everyBlock, referenceValidators } from "./helpers.js";

// Every ready-made app, starters and templates alike.
const STARTERS = TEMPLATE_KINDS;

function errorsOf(input: unknown): { path: string; message: string }[] {
  const result = validateScreens(input);
  return result.ok ? [] : result.errors;
}

describe("schema copy", () => {
  it("is byte-identical to the contract in packages/core", () => {
    const copy = readFileSync(join(PACKAGE_ROOT, "src", "schema", "screens.v1.json"), "utf8");
    const contract = readFileSync(join(CORE_SCHEMA_DIR, "screens.v1.json"), "utf8");
    expect(copy).toBe(contract);
  });
});

describe("validateScreens", () => {
  it("accepts an app with every block kind", () => {
    const result = validateScreens(everyBlock());
    expect(result).toEqual({ ok: true, value: everyBlock() });
  });

  it.each(STARTERS)("accepts the %s starter in both languages", (kind) => {
    expect(errorsOf(starterScreens(kind, { locale: "de" }))).toEqual([]);
    expect(errorsOf(starterScreens(kind, { locale: "en", title: "My app" }))).toEqual([]);
  });

  it("rejects input that is not an object", () => {
    expect(errorsOf(null)).toEqual([{ path: "", message: "must be of type object" }]);
    expect(errorsOf([])).toEqual([{ path: "", message: "must be of type object" }]);
  });

  it("refuses other versions with a clear message", () => {
    expect(errorsOf({ version: 2, screens: [] })).toEqual([{ path: "/version", message: "version 2 is not supported by this runtime (expected 1)" }]);
  });

  it("reports missing and unknown properties with JSON pointers", () => {
    expect(errorsOf({ version: 1 })).toContainEqual({ path: "/screens", message: "is required" });
    expect(errorsOf({ version: 1, screens: [{ id: "a", title: "A", blocks: [] }], extra: true })).toContainEqual({ path: "/extra", message: "is not allowed here" });
  });

  it("picks the block form by its type and reports inside it", () => {
    const bad = { version: 1, screens: [{ id: "a", title: "A", blocks: [{ id: "b", type: "heading", text: "" }] }] };
    expect(errorsOf(bad)).toEqual([{ path: "/screens/0/blocks/0/text", message: "must not be empty" }]);
    const unknown = { version: 1, screens: [{ id: "a", title: "A", blocks: [{ id: "b", type: "video" }] }] };
    expect(errorsOf(unknown)[0]?.path).toBe("/screens/0/blocks/0/type");
  });

  it("checks patterns, enums, lengths and ranges", () => {
    const app = everyBlock();
    const screen = app.screens[0];
    if (screen === undefined) throw new Error("no screen");
    const bad = {
      ...app,
      screens: [
        {
          ...screen,
          id: "Main",
          blocks: [
            { id: "w", type: "heading", text: "x", width: "double" },
            { id: "p", type: "table", source: "orders", pageSize: 1 },
          ],
        },
      ],
    };
    const paths = errorsOf(bad).map((e) => e.path);
    expect(paths).toEqual(expect.arrayContaining(["/screens/0/id", "/screens/0/blocks/0/width", "/screens/0/blocks/1/pageSize"]));
  });

  it("checks source names and parameter bindings", () => {
    const bad = { version: 1, sources: { "Bad-Name": { kind: "table", table: "t" }, v: { kind: "view", view: "x", params: { p: {} } } }, screens: [{ id: "a", title: "A", blocks: [] }] };
    const paths = errorsOf(bad).map((e) => e.path);
    expect(paths).toEqual(expect.arrayContaining(["/sources/Bad-Name", "/sources/v/params/p"]));
  });

  it("reports broken references in plain words", () => {
    const app = everyBlock();
    app.screens[0]?.blocks.push(
      { id: "k2", type: "kpi", source: "nope", label: "Missing" },
      { id: "k3", type: "kpi", source: "orders", label: "No field", aggregate: "sum" },
      { id: "c2", type: "chart", source: "orders", x: "colour" },
      { id: "t2", type: "table", source: "sales", editable: true },
      { id: "f2", type: "form", table: "orders", fields: [{ column: "customer" }, { column: "customer" }, { column: "ghost" }] },
      { id: "l2", type: "checklist", table: "orders", items: ["a"] },
      { id: "x2", type: "custom", module: "x.js", sources: ["gone"], tables: ["nothing"] },
      { id: "k-count", type: "heading", text: "duplicate id" },
    );
    const errors = errorsOf(app);
    const messages = errors.map((e) => `${e.path} ${e.message}`);
    expect(messages).toEqual(
      expect.arrayContaining([
        '/screens/0/blocks/10/source there is no data source "nope"',
        '/screens/0/blocks/11/field "sum" needs a field to calculate with',
        '/screens/0/blocks/12/x the table "orders" has no column "colour"',
        "/screens/0/blocks/13/editable only tables of the app can be edited, not data views",
        '/screens/0/blocks/14/fields/1/column the column "customer" appears twice in the form',
        '/screens/0/blocks/14/fields/2/column the table "orders" has no column "ghost"',
        '/screens/0/blocks/16/sources/0 there is no data source "gone"',
        '/screens/0/blocks/16/tables/0 there is no table "nothing"',
        '/screens/0/blocks/17/id the block id "k-count" is used twice',
      ]),
    );
    expect(messages.some((m) => m.startsWith('/screens/0/blocks/15/table the table "orders" needs a column "item"'))).toBe(true);
  });

  it("checks tables and columns", () => {
    const app = {
      version: 1,
      sources: { s: { kind: "table", table: "missing" } },
      tables: [
        { name: "a", columns: [{ name: "id", type: "text" }, { name: "x", type: "choice" }, { name: "x", type: "text", options: ["o"] }] },
        { name: "a", columns: [{ name: "y", type: "text" }] },
      ],
      screens: [{ id: "s", title: "S", blocks: [] }, { id: "s", title: "T", blocks: [] }],
    };
    const messages = errorsOf(app).map((e) => `${e.path} ${e.message}`);
    expect(messages).toEqual(
      expect.arrayContaining([
        '/tables/0/columns/0/name "id" is added by the platform; choose another name',
        "/tables/0/columns/1/options a choice column needs at least one option",
        '/tables/0/columns/2/name the column name "x" is used twice',
        "/tables/0/columns/2/options options are only allowed for choice columns",
        '/tables/1/name the table name "a" is used twice',
        '/sources/s/table there is no table "missing"',
        '/screens/1/id the screen id "s" is used twice',
      ]),
    );
  });

  it("refuses one view used with two different parameter bindings", () => {
    const app = {
      version: 1,
      sources: { a: { kind: "view", view: "v", params: { p: { value: 1 } } }, b: { kind: "view", view: "v", params: { p: { value: 2 } } } },
      screens: [{ id: "s", title: "S", blocks: [] }],
    };
    expect(errorsOf(app)).toEqual([{ path: "/sources/b/params", message: 'the view "v" is already used with other parameters' }]);
  });
});

describe("schema stage agrees with a reference validator", () => {
  const { screens: reference } = referenceValidators();
  const base = everyBlock();
  const variants: unknown[] = [
    base,
    { version: 1, screens: [] },
    { version: 1, screens: [{ id: "a", title: "A", blocks: [{ id: "h", type: "heading", text: "x", level: 3 }] }] },
    { version: 1, screens: [{ id: "a", title: "", blocks: [] }] },
    { version: 1, screens: [{ id: "a", title: "A", blocks: [{ id: "f", type: "form", table: "t", fields: [] }] }] },
    { version: 1, screens: [{ id: "a", title: "A", blocks: [{ id: "c", type: "custom", module: "x.ts" }] }] },
    { version: 1, screens: [{ id: "a", title: "A", blocks: [{ id: "c", type: "custom", module: "lib/x.js", sources: ["ok"] }] }] },
    { version: 1, sources: { s: { kind: "view", view: "v", params: { p: { value: 1, from_claim: "x" } } } }, screens: [{ id: "a", title: "A", blocks: [] }] },
    { version: 1, sources: { s: { kind: "nope" } }, screens: [{ id: "a", title: "A", blocks: [] }] },
    { version: 1, tables: [{ name: "t", columns: [] }], screens: [{ id: "a", title: "A", blocks: [] }] },
    { version: 1, tables: [{ name: "t", class: "secret", columns: [{ name: "a", type: "text" }] }], screens: [{ id: "a", title: "A", blocks: [] }] },
    { version: 1, screens: [{ id: "a", title: "A", mode: "kiosk", blocks: [] }] },
    { version: 1, screens: [{ id: "a", title: "A", blocks: [{ id: "k", type: "kpi", source: "s", label: "L", aggregate: "median" }] }] },
    { version: 1, screens: [{ id: "a", title: "A", blocks: [{ id: "t", type: "table", source: "s", columns: [{ field: "a", extra: 1 }] }] }] },
    { version: 1, screens: [{ id: "a", title: "A", blocks: [{ id: "t", type: "text", text: 5 }] }] },
    { version: 1, screens: [{ id: "a", title: "A", blocks: [{ id: "l", type: "checklist", table: "t", items: [] }] }] },
    ...STARTERS.map((kind) => starterScreens(kind)),
  ];
  it.each(variants.map((v, i) => [i, v] as const))("variant %i", (_, variant) => {
    expect(schemaIssues(variant).length === 0).toBe(reference(variant));
  });
});
