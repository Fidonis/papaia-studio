/** Utilities: fuzzy ranking, theme, storage, formatting, avatars. */
import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { avatarTone, initials } from "../../src/components/Avatar";
import { createTranslator } from "../../src/i18n";
import { cx } from "../../src/lib/cx";
import { fuzzyFilter, fuzzyScore } from "../../src/lib/fuzzy";
import { readPreference, writePreference } from "../../src/lib/storage";
import { applyTheme, ThemeProvider, useTheme } from "../../src/lib/theme";

describe("fuzzy", () => {
  it("prefers prefixes and word starts, ignores accents and case", () => {
    expect(fuzzyScore("", "x")).toBe(0);
    expect(fuzzyScore("zz", "Catalog")).toBeNull();
    expect(fuzzyFilter(["Audit trail", "Catalog", "Data catalog"], "cat", (s) => [s])).toEqual(["Catalog", "Data catalog"]);
    expect(fuzzyFilter(["Prüfprotokoll"], "prufp", (s) => [s])).toEqual(["Prüfprotokoll"]);
    expect(fuzzyFilter(["Kill switches", "Key values"], "ksw", (s) => [s])).toEqual(["Kill switches"]);
  });
});

describe("theme", () => {
  function Probe(): React.ReactNode {
    const { preference, resolved } = useTheme();
    return (
      <p>
        {preference}/{resolved}
      </p>
    );
  }

  it("follows the system outside the kit frame and stores nothing", () => {
    window.localStorage.clear();
    render(
      <ThemeProvider>
        <Probe />
      </ThemeProvider>,
    );
    expect(screen.getByText("system/light")).toBeInTheDocument();
    expect(document.documentElement).not.toHaveAttribute("data-theme");
    expect(window.localStorage.length).toBe(0);
  });

  it("applies to any root", () => {
    const el = document.createElement("div");
    applyTheme("light", el);
    expect(el.dataset["theme"]).toBe("light");
    applyTheme("system", el);
    expect(el.dataset["theme"]).toBeUndefined();
  });
});

describe("storage", () => {
  it("prefixes keys and removes on undefined", () => {
    writePreference("x", "1");
    expect(window.localStorage.getItem("papaia-studio.x")).toBe("1");
    writePreference("x", undefined);
    expect(readPreference("x")).toBeUndefined();
  });
});

describe("formatting", () => {
  it("formats relative times, lists, percentages and compact numbers per locale", () => {
    const now = new Date("2026-11-14T12:00:00Z");
    const en = createTranslator("en");
    const de = createTranslator("de");
    expect(en.relativeTime("2026-11-14T09:00:00Z", now)).toBe("3 hours ago");
    expect(de.relativeTime("2026-11-16T12:00:00Z", now)).toBe("übermorgen");
    expect(en.relativeTime("bad", now)).toBe("");
    expect(en.list(["a", "b", "c"])).toBe("a, b, and c");
    expect(de.list(["a", "b", "c"])).toBe("a, b und c");
    expect(en.percent(0.25)).toBe("25%");
    expect(de.compact(1234)).toMatch(/1\.?2/u);
  });
});

describe("misc", () => {
  it("joins class names and derives avatar initials and stable tones", () => {
    expect(cx("a", false, undefined, "b", "")).toBe("a b");
    expect(initials("Erika Example")).toBe("EE");
    expect(initials("tom.becker")).toBe("TB");
    expect(initials("  ")).toBe("?");
    expect(avatarTone("Erika Example")).toBe(avatarTone("Erika Example"));
  });
});
