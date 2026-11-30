/**
 * German feature catalogues use the glossary terms (STU-30-A4, modul-studio
 * S-24 no. 5): no outdated word of the term table is left, and the
 * placeholders shared with the English catalogues still reach the text.
 */
import { describe, expect, it } from "vitest";

import { createTranslator } from "../src/i18n";

interface Tree { readonly [key: string]: string | Tree }

const modules = import.meta.glob<Record<string, Tree>>("../src/features/**/i18n/*de.ts", { eager: true });

function texts(tree: Tree, prefix: string): [string, string][] {
  return Object.entries(tree).flatMap(([key, value]) =>
    typeof value === "string" ? [[`${prefix}.${key}`, value] as [string, string]] : texts(value, `${prefix}.${key}`),
  );
}

const german: [string, string][] = Object.entries(modules).flatMap(([file, exports]) =>
  Object.entries(exports).flatMap(([name, tree]) => texts(tree, `${file}#${name}`)),
);

/** Outdated words of S-24 no. 5 and the kit glossary, with the term that replaces each. */
const OUTDATED: readonly (readonly [RegExp, string])[] = [
  [/Notabschaltung/u, "Not-Aus"],
  [/(?<!\p{L})Assistent(?:en)?(?!\p{L})/u, "Bauhilfe (building aid) or Assistant (module)"],
  [/(?<!\p{L})Administration(?!\p{L})/u, "Verwaltung"],
  [/Prüfpfad|Prüfprotokoll/u, "Audit-Log"],
  [/(?<!\p{L})Historie(?!\p{L})/u, "Versionen"],
  [/(?<!\p{L})Inbox(?!\p{L})/u, "Meine Aufgaben"],
  [/Verfügbare Quellen/u, "Anbindungen"],
  [/(?<!\p{L})Sprachmodell/u, "Modell"],
  [/(?<!\p{L})Werkzeug/u, "Funktion (also in compounds such as Funktionsänderung)"],
  [/\{(?:block|blocks|tool|admins|killswitch)\}/u, "a placeholder name that is no outdated term"],
];

describe("German feature catalogues", () => {
  it("are all read", () => {
    expect(Object.keys(modules).length).toBeGreaterThanOrEqual(17);
    expect(german.length).toBeGreaterThan(1500);
  });

  it("contain no outdated term", () => {
    const found = german.flatMap(([key, text]) =>
      OUTDATED.filter(([pattern]) => pattern.test(text)).map(([, use]) => `${key}: "${text}" -> ${use}`),
    );
    expect(found).toEqual([]);
  });

  it("address people with Sie", () => {
    const found = german.filter(([, text]) => /(?<!\p{L})(?:du|dich|dir|dein(?:e[mnrs]?)?)(?!\p{L})/iu.test(text));
    expect(found).toEqual([]);
  });
});

describe("placeholders", () => {
  const { t } = createTranslator("de");

  it("fill the builder texts", () => {
    expect(t("simple.history.added", { name: "Tabelle" })).toBe("Tabelle hinzugefügt");
    expect(t("simple.outline.movedAnnounce", { name: "Tabelle", position: 2, total: 3 })).toBe("Tabelle ist jetzt an Position 2 von 3.");
    expect(t("simple.problems.block", { name: "Formular", field: "Tabelle" })).toBe("Formular: „Tabelle“ fehlt oder passt nicht");
    expect(t("simple.data.usedBy", { names: "Tabelle, Kennzahl" })).toBe("Wird verwendet von: Tabelle, Kennzahl");
    expect(t("simple.history.toolAdded", { function: "Suche" })).toBe("Funktion „Suche“ hinzugefügt");
  });

  it("fill the administration texts", () => {
    expect(t("adminArea.toolChanges.approveText", { function: "crm/search" })).toBe(
      "Die neuen Werte gelten sofort für jede App, die crm/search nutzt.",
    );
    expect(t("adminArea.profile.facts.roles", { administrators: 2, emergencyStop: 1 })).toBe(
      "Mindestzahl der Rolleninhaber: Plattformverwaltung 2, Not-Aus 1.",
    );
  });
});
