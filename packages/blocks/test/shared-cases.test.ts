/** The shared cases of packages/core/tests/fixtures/screens, which the Python implementation runs too. */
import { readdirSync } from "node:fs";
import { join } from "node:path";

import { describe, expect, it } from "vitest";

import { deriveManifestSpec, foldPhrase, validateScreens } from "../src/index.js";
import { schemaIssues } from "../src/validate.js";
import { readJson, referenceValidators, REPO_ROOT } from "./helpers.js";

interface Case {
  readonly screens: unknown;
  readonly derived?: { permissions: object[]; store: { tables: object[] }; offline?: { tables: string[] } };
  readonly issues?: { code: string; path: string; severity?: string }[];
}

/**
 * Places where this implementation names a more exact path than the Python one
 * for the same problem (a missing property, missing options). New cases use the same paths.
 */
const FINER_PATHS: Readonly<Record<string, string>> = {
  "53-invalid-schema.json /screens/0/blocks/0": "/screens/0/blocks/0/label",
  "53-invalid-schema.json /screens/0/blocks/2": "/screens/0/blocks/2/type",
  "55-invalid-columns.json /tables/0/columns/0": "/tables/0/columns/0/options",
  "63-invalid-voice-action.json /voice/commands/0/action": "/voice/commands/0/action/kind",
};

const DIR = join(REPO_ROOT, "packages", "core", "tests", "fixtures", "screens");
const cases = readdirSync(DIR)
  .filter((name) => name.endsWith(".json"))
  .sort()
  .map((name) => [name, readJson(join(DIR, name)) as Case] as const);
const { screens: reference } = referenceValidators();

describe("shared cases", () => {
  it.each(cases)("%s", (name, shared) => {
    expect(schemaIssues(shared.screens).length === 0).toBe(reference(shared.screens));
    const result = validateScreens(shared.screens);
    if (shared.derived === undefined) {
      if (result.ok) throw new Error("expected an invalid app");
      expect(result.errors.map((e) => e.path)).toEqual(expect.arrayContaining((shared.issues ?? []).filter((i) => i.severity !== "warning").map((i) => FINER_PATHS[`${name} ${i.path}`] ?? i.path)));
      return;
    }
    if (!result.ok) throw new Error(JSON.stringify(result.errors));
    const derived = deriveManifestSpec(result.value);
    if (name === "07-unused-table-warning.json") {
      // Here the permission names used tables only; the Python side names every table.
      expect(derived.permissions).toEqual([]);
      expect(derived.store).toEqual(shared.derived.store);
      return;
    }
    // The Python side always writes `store`, also without tables.
    expect({ permissions: derived.permissions, store: derived.store ?? { tables: [] }, ...(derived.offline === undefined ? {} : { offline: derived.offline }) }).toEqual(shared.derived);
  });
});

describe("foldPhrase", () => {
  it.each([
    ["Öffne: Übersicht!", "oeffne uebersicht"],
    ["  STRASSE, Straße ", "strasse strasse"],
    ["Café nº 7", "cafe no 7"],
    ["Öffne", "oeffne"],
    ["?!", ""],
  ])("%j", (text, folded) => {
    expect(foldPhrase(text)).toBe(folded);
  });
});
