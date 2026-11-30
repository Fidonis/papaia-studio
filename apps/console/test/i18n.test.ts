/**
 * i18n completeness: every key exists in German and English, no text is
 * empty, placeholders match between languages, plural nodes are complete, and
 * the generated core catalog covers both languages and every reason code the
 * console relies on.
 */
import { describe, expect, it } from "vitest";

import { ERROR_CODES } from "@papaia-studio/sdk";

import coreMessages from "../src/i18n/core-messages.json";
import { browserLocale, CATALOGS, createTranslator, interpolate, isLocale, LOCALES, matchLocale } from "../src/i18n";

interface Tree { readonly [key: string]: string | Tree }

function flatten(tree: Tree, prefix = ""): Map<string, string> {
  const out = new Map<string, string>();
  for (const [key, value] of Object.entries(tree)) {
    const full = prefix === "" ? key : `${prefix}.${key}`;
    if (typeof value === "string") out.set(full, value);
    else for (const [k, v] of flatten(value, full)) out.set(k, v);
  }
  return out;
}

function placeholders(text: string): string[] {
  return [...text.matchAll(/\{([a-zA-Z0-9_]+)\}/gu)].map((m) => m[1] ?? "").sort();
}

const flat = Object.fromEntries(LOCALES.map((l) => [l, flatten(CATALOGS[l] as unknown as Tree)])) as Record<
  (typeof LOCALES)[number],
  Map<string, string>
>;

describe("console catalogs", () => {
  it("have identical key sets in every locale", () => {
    const de = [...flat.de.keys()].sort();
    const en = [...flat.en.keys()].sort();
    expect(en).toEqual(de);
    expect(de.length).toBeGreaterThan(400);
  });

  it.each(LOCALES)("%s has no empty or untrimmed texts", (locale) => {
    for (const [key, text] of flat[locale]) {
      expect(text.trim(), key).not.toBe("");
      expect(text, key).toBe(text.trim());
    }
  });

  it("uses the same placeholders in every locale", () => {
    for (const [key, text] of flat.de) {
      expect(placeholders(flat.en.get(key) ?? ""), key).toEqual(placeholders(text));
    }
  });

  it("has complete plural nodes", () => {
    for (const locale of LOCALES) {
      for (const key of flat[locale].keys()) {
        if (key.endsWith(".one")) expect(flat[locale].has(`${key.slice(0, -4)}.other`), key).toBe(true);
      }
    }
  });
});

/**
 * Words the German interface does not use (docs/glossary.md), with the term
 * that replaces each. Product names of other tools never appear either.
 */
const DEPRECATED_DE: readonly (readonly [RegExp, string])[] = [
  [/Verfügbare Quellen/u, "Anbindungen (suite glossary no. 5)"],
  [/\bConnector/u, "Verbindung"],
  [/\bDatenansicht/u, "Datensicht"],
  [/\bQualifizierung/u, "Qualifikation (Stufe) or Schulung (Tätigkeit)"],
  [/\bChampion/u, "Ansprechperson des Teams"],
  [/\bPreset/u, "Regelwerk"],
  [/\bDatenfl(?:u|ü)ss/u, "Datenweg (a flow is an Ablauf of papaia Flow)"],
];

function deprecatedIn(entries: Iterable<readonly [string, string]>): string[] {
  const found: string[] = [];
  for (const [key, text] of entries) {
    for (const [pattern, use] of DEPRECATED_DE) if (pattern.test(text)) found.push(`${key}: "${text}" -> ${use}`);
  }
  return found;
}

function flatCore(tree: unknown, prefix = ""): [string, string][] {
  if (typeof tree === "string") return [[prefix, tree]];
  if (tree === null || typeof tree !== "object") return [];
  return Object.entries(tree).flatMap(([k, v]) => flatCore(v, prefix === "" ? k : `${prefix}.${k}`));
}

describe("German terminology (glossary)", () => {
  it("keeps deprecated words out of the console's German texts", () => {
    expect(deprecatedIn(flat.de)).toEqual([]);
  });

  it("keeps deprecated words out of the German core and gateway texts", () => {
    expect(deprecatedIn(flatCore((coreMessages as Record<string, unknown>)["de"]))).toEqual([]);
  });

  it("finds a deprecated word when one slips in", () => {
    expect(deprecatedIn([["x", "Verfügbare Quellen"], ["y", "Preset-Editor"], ["z", "Anbindungen"]])).toHaveLength(2);
  });
});

describe("core catalog (generated from papaia_studio_core.messages)", () => {
  const core = coreMessages as Readonly<Record<string, Readonly<Record<string, string>>>>;

  it("covers the same keys in German and English", () => {
    expect(Object.keys(core["de"] ?? {}).sort()).toEqual(Object.keys(core["en"] ?? {}).sort());
    expect(Object.keys(core["en"] ?? {}).length).toBeGreaterThan(20);
  });

  it("contains the reason codes the console shows", () => {
    for (const code of ["killed", "undeclared", "unapproved", "user_forbidden", "author_ceiling", "constraint", "rate_limited", "schema_drift", "separation_of_duties"]) {
      expect(core["en"]?.[`policy.${code}`], code).toBeTypeOf("string");
    }
    // Every gateway reason code of the SDK protocol that maps to a core reason has a text.
    for (const code of [ERROR_CODES.killed, ERROR_CODES.undeclared, ERROR_CODES.unapproved]) {
      expect(core["de"]?.[`policy.${code}`], code).toBeTypeOf("string");
    }
  });

  it("never contains placeholders (resource names must not leak)", () => {
    for (const texts of Object.values(core)) {
      for (const [key, text] of Object.entries(texts)) expect(placeholders(text), key).toEqual([]);
    }
  });
});

describe("translator", () => {
  it("interpolates and leaves unknown placeholders visible", () => {
    expect(interpolate("Hi {name}, {missing}", { name: "Ada" })).toBe("Hi Ada, {missing}");
    expect(interpolate("plain")).toBe("plain");
  });

  it("selects plural forms per locale", () => {
    expect(createTranslator("en").tp("catalog.count", 1)).toBe("1 app found");
    expect(createTranslator("en").tp("catalog.count", 3)).toBe("3 apps found");
    expect(createTranslator("de").tp("dataSheet.days", 1)).toBe("1 Tag");
    expect(createTranslator("de").tp("dataSheet.days", 1000)).toBe("1.000 Tage");
  });

  it("falls back to a generic text for unknown core keys, never the key", () => {
    const en = createTranslator("en");
    expect(en.core("policy.does_not_exist")).toBe(en.t("errors.generic"));
    expect(en.core(null)).toBe(en.t("errors.generic"));
    expect(en.core("policy.killed")).toContain("switched off");
  });

  it("formats invalid dates as empty strings", () => {
    expect(createTranslator("de").date("not a date")).toBe("");
    expect(createTranslator("de").dateTime("2026-11-14T10:00:00Z")).not.toBe("");
  });

  it("takes the first supported browser language", () => {
    expect(browserLocale(["fr-FR", "en-US", "de-DE"])).toBe("en");
    expect(browserLocale(["de-AT"])).toBe("de");
    expect(browserLocale(["fr-FR"])).toBeUndefined();
    expect(browserLocale([])).toBeUndefined();
  });

  it("matches BCP 47 tags", () => {
    expect(matchLocale("de-AT")).toBe("de");
    expect(matchLocale("en_GB")).toBe("en");
    expect(matchLocale("fr")).toBeUndefined();
    expect(matchLocale(null)).toBeUndefined();
    expect(isLocale("en")).toBe(true);
  });
});
