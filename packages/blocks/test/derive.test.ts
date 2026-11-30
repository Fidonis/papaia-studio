import { describe, expect, it } from "vitest";

import { deriveManifestSpec, effectiveTableClass } from "../src/derive.js";
import { starterScreens, type StarterKind } from "../src/starters.js";
import type { Block, ScreensV1 } from "../src/types.js";
import { everyBlock, referenceValidators } from "./helpers.js";

const { spec: specErrors, media: mediaErrors } = referenceValidators();

function app(blocks: Block[], extra: Partial<ScreensV1> = {}): ScreensV1 {
  return {
    version: 1,
    sources: {
      t: { kind: "table", table: "items" },
      v: { kind: "view", view: "kpis", params: { team: { from_claim: "department" }, year: { value: 2026 } } },
      unused: { kind: "view", view: "never-read" },
    },
    tables: [
      {
        name: "items",
        columns: [
          { name: "title", type: "text" },
          { name: "body", type: "longtext" },
          { name: "pick", type: "choice", options: ["a"] },
          { name: "n", type: "integer" },
          { name: "d", type: "decimal" },
          { name: "b", type: "boolean" },
          { name: "day", type: "date" },
          { name: "at", type: "datetime" },
          { name: "pic", type: "photo" },
        ],
      },
      { name: "people", class: "public", columns: [{ name: "who", type: "text", personal: true }, { name: "pic", type: "photo" }] },
      { name: "checks", columns: [{ name: "item", type: "text" }, { name: "done", type: "boolean" }, { name: "period", type: "text" }, { name: "note", type: "longtext" }] },
    ],
    screens: [{ id: "s", title: "S", blocks }],
    ...extra,
  };
}

function permissions(blocks: Block[]): object[] {
  return deriveManifestSpec(app(blocks)).permissions;
}

describe("deriveManifestSpec", () => {
  it("text blocks need nothing; all tables are still declared", () => {
    const part = deriveManifestSpec(app([{ id: "h", type: "heading", text: "Hi" }, { id: "t", type: "text", text: "x" }]));
    expect(part.permissions).toEqual([]);
    expect(part.store?.tables.map((t) => (t as { name: string }).name)).toEqual(["items", "people", "checks"]);
    expect(part.media).toBeUndefined();
  });

  it("maps column types and raises the class of tables with personal columns", () => {
    const part = deriveManifestSpec(app([]));
    expect(part.store?.tables[0]).toEqual({
      name: "items",
      class: "internal",
      columns: [
        { name: "title", type: "text" },
        { name: "body", type: "text" },
        { name: "pick", type: "text" },
        { name: "n", type: "integer" },
        { name: "d", type: "decimal" },
        { name: "b", type: "boolean" },
        { name: "day", type: "date" },
        { name: "at", type: "datetime" },
        { name: "pic", type: "attachment" },
      ],
    });
    expect(part.store?.tables[1]).toEqual({ name: "people", class: "personal", columns: [{ name: "who", type: "text", personal: true }, { name: "pic", type: "attachment" }] });
    expect(effectiveTableClass({ name: "x", class: "confidential", columns: [{ name: "a", type: "text", personal: true }] })).toBe("confidential");
  });

  it("kpi, chart and table on a view give a view permission with the bindings; unused sources give none", () => {
    for (const block of [
      { id: "k", type: "kpi", source: "v", label: "L" },
      { id: "c", type: "chart", source: "v", x: "month" },
      { id: "t", type: "table", source: "v" },
    ] satisfies Block[]) {
      expect(permissions([block])).toEqual([{ kind: "view", view: "kpis", params: { team: { from_claim: "department" }, year: { value: 2026 } } }]);
    }
  });

  it("blocks on a table give one store permission for the used tables only", () => {
    expect(permissions([{ id: "k", type: "kpi", source: "t", label: "L" }])).toEqual([{ kind: "store", tables: ["items"] }]);
    expect(
      permissions([
        { id: "l", type: "checklist", table: "checks", items: ["a"] },
        { id: "k", type: "kpi", source: "t", label: "L" },
      ]),
    ).toEqual([{ kind: "store", tables: ["items", "checks"] }]);
  });

  it("export on a table block adds the csv export permission", () => {
    expect(permissions([{ id: "t", type: "table", source: "t", export: true }])).toEqual([
      { kind: "store", tables: ["items"] },
      { kind: "export", formats: ["csv"] },
    ]);
  });

  it("a form without photos needs the store only", () => {
    expect(permissions([{ id: "f", type: "form", table: "items", fields: [{ column: "title" }] }])).toEqual([{ kind: "store", tables: ["items"] }]);
  });

  it("a photo field adds the media permission with the most sensitive table class", () => {
    const part = deriveManifestSpec(
      app([
        { id: "f", type: "form", table: "items", fields: [{ column: "pic" }] },
        { id: "g", type: "form", table: "people", fields: [{ column: "pic" }] },
      ]),
    );
    expect(part.permissions).toEqual([{ kind: "store", tables: ["items", "people"] }, { kind: "media", capture: ["photo"], class: "personal" }]);
    expect(part.media).toBeUndefined();
    expect(mediaErrors(part.permissions[1])).toEqual([]);
  });

  it("custom blocks bring their declared sources and tables", () => {
    expect(permissions([{ id: "x", type: "custom", module: "a.js", sources: ["v", "t"], tables: ["checks"] }])).toEqual([
      { kind: "view", view: "kpis", params: { team: { from_claim: "department" }, year: { value: 2026 } } },
      { kind: "store", tables: ["items", "checks"] },
    ]);
  });

  it("views are listed once, sorted, and parameters are key-ordered", () => {
    const screens = app([], {
      sources: {
        b: { kind: "view", view: "zeta" },
        a: { kind: "view", view: "alpha", params: { z: { value: "1" }, a: { value: true } } },
        c: { kind: "view", view: "zeta" },
      },
    });
    screens.screens[0]?.blocks.push({ id: "1", type: "table", source: "b" }, { id: "2", type: "table", source: "c" }, { id: "3", type: "kpi", source: "a", label: "L" });
    const part = deriveManifestSpec(screens);
    expect(JSON.stringify(part.permissions)).toBe('[{"kind":"view","view":"alpha","params":{"a":{"value":true},"z":{"value":"1"}}},{"kind":"view","view":"zeta"}]');
  });

  it("is deterministic and does not depend on block order", () => {
    const blocks: Block[] = [
      { id: "t", type: "table", source: "t", export: true },
      { id: "c", type: "chart", source: "v", x: "a" },
      { id: "f", type: "form", table: "people", fields: [{ column: "pic" }] },
      { id: "l", type: "checklist", table: "checks", items: ["a"] },
    ];
    const first = JSON.stringify(deriveManifestSpec(app(blocks)));
    expect(JSON.stringify(deriveManifestSpec(app(blocks)))).toBe(first);
    expect(JSON.stringify(deriveManifestSpec(app([...blocks].reverse())))).toBe(first);
  });

  it("does not modify its input", () => {
    const input = everyBlock();
    const before = JSON.stringify(input);
    deriveManifestSpec(input);
    expect(JSON.stringify(input)).toBe(before);
  });

  const cases: [string, ScreensV1][] = [
    ["every block", everyBlock()],
    ...(["dashboard", "form", "checklist", "list"] as StarterKind[]).map((k): [string, ScreensV1] => [`starter ${k}`, starterScreens(k)]),
  ];
  it.each(cases)("%s: the derived part is a valid manifest spec", (_, screens) => {
    const part = deriveManifestSpec(screens);
    expect(specErrors({ permissions: part.permissions, ...(part.store === undefined ? {} : { store: part.store }) })).toEqual([]);
  });

  it("every block: the expected permissions", () => {
    expect(deriveManifestSpec(everyBlock()).permissions).toEqual([
      { kind: "view", view: "sales-by-month", params: { department: { from_claim: "department" } } },
      { kind: "store", tables: ["orders", "checks"] },
      { kind: "export", formats: ["csv"] },
      { kind: "media", capture: ["photo"], class: "personal" },
    ]);
  });
});
