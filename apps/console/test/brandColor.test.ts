/**
 * Tenant branding colours (ADR-0059): the run-time palette of a custom
 * accent meets the same contrast rules as tokens.css, the preset palettes
 * match tokens.css, and the accent reaches `<html>` only through the
 * attribute and the CSSOM.
 */
import { afterEach, describe, expect, it } from "vitest";

import { accentPalette, contrast, INK, normaliseHex, PRESET_PALETTES, textOn, WHITE } from "../src/lib/brandColor";
import { applyAccent } from "../src/lib/branding";
import { KIT, resolveColours, section } from "./tokenValues";

const ROLES = section("/* Colour roles");
const BLUE = section("/* Accent blue");
const ACCENT_ROLES = ["color-primary", "color-primary-hover", "color-on-primary", "color-primary-text", "color-primary-surface", "color-highlight"];

/** The primary roles of a preset in `theme`, resolved from the kit's values. */
function block(accent: "gold" | "blue", theme: "light" | "dark"): Record<string, string> {
  const all = resolveColours(accent === "blue" ? { ...ROLES, ...BLUE } : ROLES, theme);
  return Object.fromEntries(ACCENT_ROLES.map((role) => [role, all[role] ?? ""]));
}

function asTokens(p: (typeof PRESET_PALETTES)["gold"]["light"]): Record<string, string> {
  return {
    "color-primary": p.primary,
    "color-primary-hover": p.primaryHover,
    "color-on-primary": p.onPrimary,
    "color-primary-text": p.primaryText,
    "color-primary-surface": p.primarySurface,
    "color-highlight": p.highlight,
  };
}

const LIGHT_SURFACES = [KIT.light["pk-color-surface-raised"] ?? "", KIT.light["pk-color-surface-page"] ?? "", KIT.light["pk-color-surface-hover"] ?? ""];
// The kit's dark theme: page ground, raised surface, hover.
const DARK_SURFACES = [KIT.dark["pk-color-surface-page"] ?? "", KIT.dark["pk-color-surface-raised"] ?? "", KIT.dark["pk-color-surface-hover"] ?? ""];

describe("colour helpers", () => {
  it("normalises hex values", () => {
    expect(normaliseHex(" 2F9E6E ")).toBe("#2f9e6e");
    expect(normaliseHex("#abc")).toBeUndefined();
    expect(normaliseHex("teal")).toBeUndefined();
  });

  it("picks the text colour with the higher contrast, or none below 4.5:1", () => {
    expect(textOn("#0a2f4d")).toBe(WHITE);
    expect(textOn("#2f9e6e")).toBe(INK);
    expect(textOn("#777777")).toBeUndefined();
  });
});

describe("presets", () => {
  it.each([
    ["gold", "light"],
    ["gold", "dark"],
    ["blue", "light"],
    ["blue", "dark"],
  ] as const)("%s %s matches tokens.css", (accent, theme) => {
    expect(asTokens(PRESET_PALETTES[accent][theme])).toEqual(block(accent, theme));
  });
});

describe.each(["#2f9e6e", "#0a2f4d", "#d9480f", "#ffd400", "#5b21b6", "#94691c"])("custom accent %s", (colour) => {
  it("meets AA in the light theme", () => {
    const p = accentPalette(colour, "light");
    expect(p).toBeDefined();
    if (p === undefined) return;
    expect(contrast(p.onPrimary, p.primary)).toBeGreaterThanOrEqual(4.5);
    expect(contrast(p.onPrimary, p.primaryHover)).toBeGreaterThanOrEqual(4.5);
    for (const bg of [...LIGHT_SURFACES, p.primarySurface]) expect(contrast(p.primaryText, bg)).toBeGreaterThanOrEqual(4.5);
    expect(contrast("#07070a", p.primarySurface)).toBeGreaterThanOrEqual(4.5);
  });

  it("meets AA in the dark theme and stands out from the page", () => {
    const p = accentPalette(colour, "dark");
    expect(p).toBeDefined();
    if (p === undefined) return;
    expect(contrast(p.onPrimary, p.primary)).toBeGreaterThanOrEqual(4.5);
    expect(contrast(p.onPrimary, p.primaryHover)).toBeGreaterThanOrEqual(4.5);
    expect(contrast(p.primary, "#101214")).toBeGreaterThanOrEqual(3);
    expect(contrast(p.primary, "#17191c")).toBeGreaterThanOrEqual(3);
    for (const bg of DARK_SURFACES) expect(contrast(p.highlight, bg)).toBeGreaterThanOrEqual(4.5);
    for (const bg of [...DARK_SURFACES, p.primarySurface]) expect(contrast(p.primaryText, bg)).toBeGreaterThanOrEqual(4.5);
    expect(contrast("#eef1f4", p.primarySurface)).toBeGreaterThanOrEqual(4.5);
  });
});

describe("applyAccent", () => {
  const root = document.documentElement;
  afterEach(() => {
    root.removeAttribute("data-accent");
    root.removeAttribute("style");
  });

  it("toggles the attribute for the blue preset and sets no properties", () => {
    const undo = applyAccent(root, "blue", "#0a2f4d", "light");
    expect(root.getAttribute("data-accent")).toBe("blue");
    expect(root.style.getPropertyValue("--color-primary")).toBe("");
    undo();
    expect(root.hasAttribute("data-accent")).toBe(false);
  });

  it("sets a custom palette through the CSSOM and removes it again", () => {
    const undo = applyAccent(root, "custom", "#2f9e6e", "light");
    expect(root.getAttribute("data-accent")).toBe("custom");
    expect(root.style.getPropertyValue("--color-primary")).toBe("#2f9e6e");
    expect(root.style.getPropertyValue("--color-on-primary")).toBe(INK);
    undo();
    expect(root.style.getPropertyValue("--color-primary")).toBe("");
  });

  it("falls back to gold for a colour that cannot carry AA text", () => {
    applyAccent(root, "custom", "#777777", "light");
    expect(root.hasAttribute("data-accent")).toBe(false);
    expect(root.style.getPropertyValue("--color-primary")).toBe("");
  });
});
