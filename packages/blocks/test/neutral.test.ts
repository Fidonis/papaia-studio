/**
 * Neutral starting points (M2): valid for every kind and language, built
 * from the author's own title, text and fields, and free of the example
 * content of the templates.
 */
import { describe, expect, it } from "vitest";

import { effectiveTableClass, foldPhrase, NEUTRAL_KINDS, neutralScreens, starterScreens, validateScreens } from "../src/index.js";
import { namesSomething } from "../src/neutral.js";

const KINDS = NEUTRAL_KINDS;

describe("neutral starting points", () => {
  it.each(KINDS.flatMap((kind) => (["de", "en"] as const).map((locale) => [kind, locale] as const)))("%s (%s) is valid without and with fields", (kind, locale) => {
    expect(validateScreens(neutralScreens(kind, { locale })).ok).toBe(true);
    const fields = [{ label: "Gerät" }, { label: "Ausgeliehen von" }, { label: "Rückgabe am", type: "date" as const }, { label: "Menge", type: "integer" as const }, { label: "id" }];
    expect(validateScreens(neutralScreens(kind, { locale, title: "Werkzeugausleihe", intro: "Wer hat welches Werkzeug?", fields })).ok).toBe(true);
  });

  it("marks personal fields and raises the table to personal (SK-4)", () => {
    const screens = neutralScreens("form", { fields: [{ label: "Name Besucher", personal: true }, { label: "Ankunft", type: "datetime" }] });
    expect(screens.tables?.[0]?.columns[0]).toMatchObject({ label: "Name Besucher", personal: true });
    expect(screens.tables?.[0]?.columns[1]?.personal).toBeUndefined();
    const table = screens.tables?.[0];
    expect(table === undefined ? undefined : effectiveTableClass(table)).toBe("personal");
  });

  it("lets a form's entries be corrected and removed (SK-5)", () => {
    const blocks = neutralScreens("form", {}).screens.flatMap((s) => s.blocks);
    expect(blocks.find((b) => b.type === "table")).toMatchObject({ editable: true });
    const starter = starterScreens("form", { locale: "de" }).screens.flatMap((s) => s.blocks);
    expect(starter.find((b) => b.type === "table")).toMatchObject({ editable: true });
  });

  it("sums an amount or a quantity, never a number that names something (CT-2)", () => {
    const kpis = (fields: { label: string; type?: "integer" | "decimal" | "text" }[]) =>
      neutralScreens("dashboard", { fields }).screens.flatMap((s) => s.blocks).filter((b) => b.type === "kpi");
    const withCentre = kpis([{ label: "Kostenstelle", type: "integer" }, { label: "Monat" }, { label: "Plan", type: "decimal" }, { label: "Ist", type: "decimal" }]);
    expect(withCentre.map((b) => ("field" in b ? b.field : undefined))).toEqual([undefined, "plan"]);
    const onlyCodes = kpis([{ label: "Kundennummer", type: "integer" }, { label: "PLZ", type: "integer" }]);
    expect(onlyCodes.map((b) => b.id)).toEqual(["kpi-count"]);
    const quantity = kpis([{ label: "Kostenstelle", type: "integer" }, { label: "Menge", type: "integer" }]);
    expect(quantity.map((b) => ("field" in b ? b.field : undefined))).toEqual([undefined, "menge"]);
    expect(namesSomething({ name: "cost_center", label: "Kostenstelle" })).toBe(true);
    expect(namesSomething({ name: "amount", label: "Betrag" })).toBe(false);
  });

  it("uses the author's title, text and fields", () => {
    const screens = neutralScreens("form", { title: "Werkzeugausleihe", intro: "Wer hat welches Werkzeug?", fields: [{ label: "Gerät" }, { label: "Rückgabe am", type: "date" }, { label: "Gerät" }] });
    expect(screens.screens[0]?.title).toBe("Werkzeugausleihe");
    expect(screens.screens[0]?.blocks[0]).toEqual({ id: "intro", type: "text", text: "Wer hat welches Werkzeug?" });
    expect(screens.tables?.[0]?.columns).toEqual([
      { name: "geraet", label: "Gerät", type: "text", required: true },
      { name: "rueckgabe_am", label: "Rückgabe am", type: "date" },
      { name: "geraet_2", label: "Gerät", type: "text" },
    ]);
    const checklist = neutralScreens("checklist", { fields: [{ label: "Fenster zu" }, { label: "Licht aus" }] });
    expect(checklist.screens[0]?.blocks[1]).toMatchObject({ type: "checklist", items: ["Fenster zu", "Licht aus"] });
  });

  it("a voice app has commands for the author's fields, without a phrase twice", () => {
    const screens = neutralScreens("voice", { locale: "de", fields: [{ label: "Gerät" }, { label: "geraet" }, { label: "alles anzeigen" }, { label: "Foto", type: "photo" }, { label: "Defekt", type: "boolean" }] });
    const commands = screens.voice?.commands ?? [];
    const phrases = commands.flatMap((c) => c.phrases.map(foldPhrase));
    expect(new Set(phrases).size).toBe(phrases.length);
    expect(commands.filter((c) => c.action.kind === "fill").map((c) => c.phrases)).toEqual([["Gerät"]]);
    expect(commands.find((c) => c.phrases.includes("alles anzeigen"))?.action).toEqual({ kind: "reset" });
    expect(validateScreens(screens).ok).toBe(true);
    const many = Array.from({ length: 30 }, (_, i) => ({ label: `Feld ${String(i)}` }));
    expect(validateScreens(neutralScreens("voice", { fields: many })).ok).toBe(true);
  });

  it("a display only shows", () => {
    const screens = neutralScreens("display", { locale: "en" });
    expect(screens.display).toBeDefined();
    expect(new Set(screens.screens.flatMap((s) => s.blocks.map((b) => b.type)))).toEqual(new Set(["text", "kpi", "chart", "table"]));
  });

  it("carries none of the templates' example content", () => {
    for (const kind of KINDS) {
      for (const locale of ["de", "en"] as const) {
        const neutral = JSON.stringify(neutralScreens(kind, { locale }));
        const example = starterScreens(kind, { locale });
        const texts = example.screens.flatMap((s) => s.blocks.flatMap((b) => ("text" in b ? [b.text] : "items" in b ? b.items : [])));
        const columns = (example.tables ?? []).flatMap((t) => t.columns.flatMap((c) => [c.label ?? "", ...(c.options ?? [])]));
        for (const text of [...texts, ...columns].filter((x) => x.length > 8)) expect(neutral, `${kind}/${locale}`).not.toContain(text);
      }
    }
  });
});
