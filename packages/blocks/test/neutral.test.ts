/**
 * Neutral starting points (M2): valid for every kind and language, built
 * from the author's own title, text and fields, and free of the example
 * content of the templates.
 */
import { describe, expect, it } from "vitest";

import { neutralScreens, starterScreens, validateScreens } from "../src/index.js";
import type { StarterKind } from "../src/index.js";

const KINDS: readonly StarterKind[] = ["dashboard", "form", "checklist", "list"];

describe("neutral starting points", () => {
  it.each(KINDS.flatMap((kind) => (["de", "en"] as const).map((locale) => [kind, locale] as const)))("%s (%s) is valid without and with fields", (kind, locale) => {
    expect(validateScreens(neutralScreens(kind, { locale })).ok).toBe(true);
    const fields = [{ label: "Gerät" }, { label: "Ausgeliehen von" }, { label: "Rückgabe am", type: "date" as const }, { label: "Menge", type: "integer" as const }, { label: "id" }];
    expect(validateScreens(neutralScreens(kind, { locale, title: "Werkzeugausleihe", intro: "Wer hat welches Werkzeug?", fields })).ok).toBe(true);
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
