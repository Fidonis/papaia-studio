/**
 * The ready-made block templates next to `block-app`: both language versions
 * are valid, ask for the same rights, and use only fields that their fixtures
 * (answers of the demo connector) contain.
 */
import { readFileSync } from "node:fs";
import { join } from "node:path";

import { describe, expect, it } from "vitest";
import { parse } from "yaml";

import { deriveManifestSpec, validateScreens, type ScreensV1 } from "../src/index.js";
import { readJson, REPO_ROOT } from "./helpers.js";

type Row = Record<string, unknown>;
interface Fixtures {
  app: { slug: string };
  data: Record<string, { cases: { match: unknown; result: { items: Row[] } }[] }>;
  store?: Record<string, Row[]>;
}

const NAMES = ["management-dashboard", "wall-display", "voice-app"] as const;
const FILES = ["app.screens.json", "app.screens.en.json"] as const;

function load(name: string, file: string): ScreensV1 {
  const result = validateScreens(readJson(join(REPO_ROOT, "templates", name, file)));
  if (!result.ok) throw new Error(JSON.stringify(result.errors));
  return result.value;
}

/** Every id, field and value the texts do not touch: what both languages must share. */
function shape(screens: ScreensV1): unknown {
  return screens.screens.map((s) => [s.id, s.blocks.map((b) => [b.id, b.type, b.width, "source" in b ? b.source : undefined])]);
}

/** Fields each block reads from a source of the screen. */
function fieldsRead(screens: ScreensV1): [string, string][] {
  const read: [string, string][] = [];
  const add = (source: string, ...fields: (string | undefined)[]): void => {
    for (const field of fields) if (field !== undefined) read.push([source, field]);
  };
  for (const block of screens.screens.flatMap((s) => s.blocks)) {
    if (block.type === "kpi") add(block.source, block.field, block.compare?.field, block.spark?.field);
    if (block.type === "chart") add(block.source, block.x, block.y, block.series);
    if (block.type === "status") add(block.source, block.labelField, block.valueField);
    if (block.type === "table") add(block.source, ...(block.columns ?? []).map((c) => c.field));
  }
  return read;
}

describe.each(NAMES)("template %s", (name) => {
  const root = join(REPO_ROOT, "templates", name);
  const fixtures = readJson(join(root, "fixtures", "gateway.json")) as Fixtures;

  it("has the derived permissions and store in its manifest, in both languages", () => {
    const manifest = parse(readFileSync(join(root, "papaia-studio.yaml"), "utf8")) as { metadata: { slug: string }; spec: Record<string, unknown> };
    expect(manifest.metadata.slug).toBe(name);
    expect(fixtures.app.slug).toBe(name);
    for (const file of FILES) {
      const derived = deriveManifestSpec(load(name, file));
      expect(manifest.spec["permissions"]).toEqual(derived.permissions);
      expect(manifest.spec["store"]).toEqual(derived.store);
    }
    expect(shape(load(name, FILES[0]))).toEqual(shape(load(name, FILES[1])));
  });

  it.each(FILES)("%s reads only fields the fixtures have", (file) => {
    const screens = load(name, file);
    const rowsOf = (id: string): Row[] => {
      const source = screens.sources?.[id];
      if (source?.kind === "table") return fixtures.store?.[source.table] ?? [];
      if (source?.kind !== "tool") return [];
      return fixtures.data[`${source.connector}/${source.tool}`]?.cases.find((c) => JSON.stringify(c.match) === JSON.stringify(source.args))?.result.items ?? [];
    };
    for (const [source, field] of fieldsRead(screens)) expect(Object.keys(rowsOf(source)[0] ?? {}), `${source}.${field}`).toContain(field);
    for (const screen of screens.screens) {
      const shown = new Set(screen.blocks.flatMap((b) => ("source" in b ? rowsOf(b.source).flatMap((r) => Object.keys(r)) : [])));
      for (const block of screen.blocks) {
        if (block.type === "filter") for (const { field } of block.fields) expect(shown, `${block.id}.${field}`).toContain(field);
      }
    }
  });

  it("uses the same start-up files as block-app", () => {
    for (const file of ["app.js", "app.css"]) {
      expect(readFileSync(join(root, file), "utf8")).toBe(readFileSync(join(REPO_ROOT, "templates", "block-app", file), "utf8"));
    }
  });
});

it("the wall display can only read", () => {
  expect(deriveManifestSpec(load("wall-display", "app.screens.json"))).toEqual({ permissions: [{ kind: "tool", connector: "demo", tools: ["list_invoices"] }] });
});
