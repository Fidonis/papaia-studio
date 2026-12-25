/** Matching of spoken and typed commands (ADR-0090): fixed rules, no guessing. */
import { describe, expect, it } from "vitest";

import type { Column, ScreensV1, VoiceCommand } from "../src/index.js";
import { commandsIn, commandsOf, dateRangeOptions, draftFromWords, examplesOf, filterValue, matchCommand, matchOption, withoutFullStop, type FilterOption } from "../src/render/commands.js";
import { shortened } from "../src/render/voice.js";

const COMMANDS: VoiceCommand[] = [
  { id: "region", phrases: ["Region"], action: { kind: "filter", filter: "f", field: "region" } },
  { id: "north", phrases: ["Region Nord", "nur Nord"], action: { kind: "filter", filter: "f", field: "region", value: "Nord" } },
  { id: "south", phrases: ["nur West"], action: { kind: "filter", filter: "f", field: "region", value: "West" } },
  { id: "who", phrases: ["Kunde ist"], action: { kind: "fill", block: "new", column: "customer" } },
  { id: "many", phrases: ["Wie viele Aufträge"], action: { kind: "read", block: "count" } },
];
const screens = (commands: VoiceCommand[] = COMMANDS, titles = ["Übersicht", "Aufträge"]): ScreensV1 => ({
  version: 1,
  voice: { commands },
  screens: titles.map((title, i) => ({ id: `s${String(i)}`, title, blocks: i === 0 ? [{ id: "f", type: "filter", fields: [{ field: "region", control: "select" }] }] : [] })),
});

function result(text: string, app: ScreensV1 = screens()): unknown {
  const match = matchCommand(text, commandsOf(app, "de"));
  if (match.kind === "command") return [match.command.action, match.rest];
  return match.kind === "ambiguous" ? match.commands.map((c) => c.phrase) : "unknown";
}

describe("matchCommand", () => {
  it("ignores case, umlauts, punctuation and polite words", () => {
    const orders = [{ kind: "screen", screen: "s1" }, ""];
    for (const text of ["Aufträge", "AUFTRAEGE!", "Öffne: Aufträge, bitte.", "Bitte Aufträge", "open aufträge"]) expect(result(text)).toEqual(orders);
  });

  it("the longest phrase wins", () => {
    expect(result("Region Nord")).toEqual([COMMANDS[1]?.action, ""]);
    expect(result("Region Süd")).toEqual([COMMANDS[0]?.action, "Süd"]);
    expect(result("Wie viele Aufträge?")).toEqual([COMMANDS[4]?.action, ""]);
  });

  it("finds a phrase as whole words inside a sentence, and only there", () => {
    expect(result("Kannst du die Aufträge zeigen")).toEqual([{ kind: "screen", screen: "s1" }, ""]);
    expect(result("Zeig mir die Region Süd")).toEqual([COMMANDS[0]?.action, "Süd"]);
    expect(result("Auftragsliste")).toBe("unknown");
    expect(result("Überregional")).toBe("unknown");
    expect(result("?!")).toBe("unknown");
  });

  it("reports words that a command found inside a sentence does not use", () => {
    const ignored = (text: string): unknown => {
      const match = matchCommand(text, commandsOf(screens(), "de"));
      return match.kind === "command" ? [match.command.phrase, match.ignored] : match.kind;
    };
    expect(ignored("Wie viele Aufträge haben wir in Atlantis?")).toEqual(["Wie viele Aufträge", "in Atlantis"]);
    expect(ignored("Heute: wie viele Aufträge nicht bezahlt")).toEqual(["Wie viele Aufträge", "Heute … nicht bezahlt"]);
    expect(ignored("Wie viele Aufträge gibt es denn?")).toEqual(["Wie viele Aufträge", ""]);
    expect(ignored("Kannst du mir die Aufträge zeigen")).toEqual(["Aufträge", ""]);
    expect(ignored("nur Nord im Mai")).toEqual(["nur Nord", "im Mai"]);
    expect(commandsIn("Wie viele Aufträge in Region Nord", commandsOf(screens(), "de")).map((c) => c.phrase)).toEqual(["Wie viele Aufträge", "Region Nord", "Aufträge", "Region"]);
  });

  it("keeps dictated words as written, whatever they contain", () => {
    expect(result("Kunde ist: Übersicht Aufträge GmbH & Co. KG.")).toEqual([COMMANDS[3]?.action, "Übersicht Aufträge GmbH & Co. KG."]);
    expect(result("bitte Kunde ist Ada")).toEqual([COMMANDS[3]?.action, "Ada"]);
    // Only the start of the sentence marks text for a field.
    expect(result("ich glaube der Kunde ist Ada")).toBe("unknown");
    expect(result("Kunde ist -5")).toEqual([COMMANDS[3]?.action, "-5"]);
  });

  it("does nothing when two commands fit equally well", () => {
    expect(result("nur Nord oder nur West")).toEqual(["nur Nord", "nur West"]);
    expect(result("Liste", screens([], ["Liste", "Liste"]))).toEqual(["Liste", "Liste"]);
  });

  it("understands built-in words in both languages; the app's own phrases come first", () => {
    expect(result("Aktualisieren")).toEqual([{ kind: "refresh" }, ""]);
    expect(result("reset filters")).toEqual([{ kind: "reset" }, ""]);
    expect(result("Hilfe")).toEqual([{ kind: "help" }, ""]);
    const own: VoiceCommand = { id: "h", phrases: ["Hilfe"], action: { kind: "screen", screen: "s1" } };
    expect(result("Hilfe", screens([own]))).toEqual([own.action, ""]);
  });

  it("lists one example per command, and no filter word without filters", () => {
    expect(examplesOf(screens(), "de").map((c) => c.phrase)).toEqual(["Region", "Region Nord", "nur West", "Kunde ist", "Wie viele Aufträge", "Übersicht", "Aufträge", "Aktualisieren", "Filter zurücksetzen", "Hilfe"]);
    expect(examplesOf({ version: 1, voice: {}, screens: [{ id: "a", title: "A", blocks: [] }] }, "en").map((c) => c.phrase)).toEqual(["Refresh", "Help"]);
  });
});

describe("matchOption", () => {
  const options = ["Nord", "Nordost", "Süd", "Werk Eins", "Werk Zwei"].map((label): FilterOption => ({ label, value: { kind: "one", value: label } }));
  const labels = (text: string): unknown => {
    const match = matchOption(text, options);
    return match.kind === "one" ? match.option.label : match.kind === "many" ? match.options.map((o) => o.label) : "none";
  };
  it("takes one value or says which ones fit", () => {
    expect(labels("nord")).toBe("Nord");
    expect(labels("ist Sued bitte")).toBe("Süd");
    expect(labels("Zwei")).toBe("Werk Zwei");
    expect(labels("Werk")).toEqual(["Werk Eins", "Werk Zwei"]);
    expect(labels("Mond")).toBe("none");
    expect(labels("")).toBe("none");
  });
  it("knows the named ranges", () => {
    for (const [text, range] of [["heute", "today"], ["letzten 7 Tage", "last_7_days"], ["this quarter", "this_quarter"]] as const) {
      expect(matchOption(text, dateRangeOptions("de"))).toMatchObject({ kind: "one", option: { value: { kind: "named", range } } });
    }
  });
  it("turns a configured value into what the control holds", () => {
    const value = (control: "select" | "multi" | "daterange" | "search"): unknown => filterValue({ field: "x", control }, "today");
    expect([value("select"), value("multi"), value("daterange"), value("search")]).toEqual([
      { kind: "one", value: "today" },
      { kind: "many", values: ["today"] },
      { kind: "named", range: "today" },
      { kind: "search", text: "today" },
    ]);
  });
});

describe("draftFromWords", () => {
  const NOW = new Date(2026, 11, 31, 12);
  const draft = (type: Column["type"], text: string, locale: "de" | "en" = "de"): unknown => draftFromWords({ name: "c", type, ...(type === "choice" ? { options: ["Hoch", "Sehr hoch"] } : {}) }, text, locale, NOW);
  it.each([
    ["integer", "1.200", "de", "1200"],
    ["integer", "1,200.", "en", "1200"],
    ["integer", "12.5", "de", undefined],
    ["integer", "1,5", "de", undefined],
    ["integer", "zwölf", "de", undefined],
    ["decimal", "-1.234,50", "de", "-1234,5"],
    ["decimal", "1,234.5", "en", "1234.5"],
    ["decimal", "1.2.3", "en", undefined],
    ["date", "morgen", "de", "2027-01-01"],
    ["date", "24.12.2026", "de", "2026-12-24"],
    ["date", "24. Dezember.", "de", "2026-12-24"],
    ["date", "December 24th, 2025", "en", "2025-12-24"],
    ["date", "2026-02-30", "de", undefined],
    ["date", "03/04/2026", "en", undefined],
    ["date", "irgendwann", "de", undefined],
    ["datetime", "2026-12-24 08:30", "de", "2026-12-24T08:30"],
    ["datetime", "heute", "de", undefined],
    ["choice", "hoch", "de", "Hoch"],
    ["choice", "sehr hoch", "de", "Sehr hoch"],
    ["choice", "niedrig", "de", undefined],
    ["text", "  Ada Ltd.", "de", "Ada Ltd."],
    ["text", " ", "de", undefined],
    ["longtext", "x".repeat(4001), "de", undefined],
    ["boolean", "ja", "de", undefined],
    ["photo", "x", "de", undefined],
  ] as const)("%s from %j (%s)", (type, text, locale, expected) => {
    expect(draft(type, text, locale)).toBe(expected);
  });
  it("drops the full stop of a recognised sentence", () => {
    expect(withoutFullStop(" Ada. ")).toBe("Ada");
  });
});

describe("shortened", () => {
  it("cuts long texts between words", () => {
    const text = shortened("word ".repeat(200));
    expect(text.length).toBeLessThanOrEqual(500);
    expect(text.endsWith("word…")).toBe(true);
    expect(shortened("short")).toBe("short");
  });
});
