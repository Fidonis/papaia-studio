/**
 * Terms that the glossary keeps apart stay apart in the console (STU-30-A4):
 * the data paths page is not named or drawn like the module Flow, the building
 * aid is not named like the module Assistant, and the integrations of the
 * catalogue are named differently from a person's stored connections.
 */
import { describe, expect, it } from "vitest";

import { createTranslator } from "../src/i18n";
import { NAVIGATION, type NavItem } from "../src/layout/navigation";

const items = NAVIGATION.flatMap((s) => s.items);
const de = createTranslator("de").t;
const en = createTranslator("en").t;

function item(predicate: (i: NavItem) => boolean): NavItem {
  const found = items.find(predicate);
  if (!found) throw new Error("navigation entry missing");
  return found;
}

describe("data paths (glossary entry 54, no workflow symbol)", () => {
  const entry = item((i) => i.to === "/admin/data-paths");

  it("are named Datenwege / Data paths", () => {
    expect(de(entry.label)).toBe("Datenwege");
    expect(en(entry.label)).toBe("Data paths");
  });

  it("do not borrow the name or symbol of the module Flow", () => {
    for (const label of [de(entry.label), en(entry.label)]) {
      expect(label).not.toMatch(/Flow|Ablauf|Workflow/u);
    }
    expect(entry.icon).not.toBe("workflow");
    expect(items.filter((i) => i.icon === "workflow")).toEqual([]);
  });
});

describe("building aid (glossary entries 45 and 50)", () => {
  it("is the Bauhilfe / Build helper, never the Assistant", () => {
    expect(de("tour.steps.builderAssistant.title")).toBe("Bauhilfe");
    expect(en("tour.steps.builderAssistant.title")).toBe("Build helper");
  });
});

describe("integrations and connections (glossary entries 5 and 7)", () => {
  it("carry different names", () => {
    const integrations = item((i) => i.id === "connections");
    const catalogue = item((i) => i.id === "connectors");
    expect(de(integrations.label)).toBe("Anbindungen");
    expect(en(integrations.label)).toBe("Integrations");
    expect(de(catalogue.label)).not.toMatch(/Verbindung/u);
    expect(en(catalogue.label)).not.toMatch(/Connection/u);
  });
});
