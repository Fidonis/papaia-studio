/**
 * WCAG 2.2 AA contrast of the design tokens, in light and dark mode.
 * jsdom cannot compute rendered contrast, so the tokens are checked directly.
 * Every colour role of tokens.css refers to the kit (STUDIO-034, PLT-24-A2),
 * so the roles have no theme blocks of their own: a role takes the kit's
 * value of each theme (test/tokenValues.ts resolves `var(--pk-…)` and
 * `color-mix(in srgb, …)` as the browser does). The blue accent preset
 * (tenant branding) and the higher-contrast block are checked as well.
 */
import { describe, expect, it } from "vitest";

import css from "../src/styles/tokens.css?raw";
import { contrast, resolveColours, section } from "./tokenValues";

const ROLES = section("/* Colour roles");
const BLUE = section("/* Accent blue");
const MORE = section("/* Higher contrast");

const light = resolveColours(ROLES, "light");
const dark = resolveColours(ROLES, "dark");
const blueLight = resolveColours({ ...ROLES, ...BLUE }, "light");
const blueDark = resolveColours({ ...ROLES, ...BLUE }, "dark");
const moreLight = resolveColours({ ...ROLES, ...MORE }, "light");
const moreDark = resolveColours({ ...ROLES, ...MORE }, "dark");

const SURFACES = ["color-bg", "color-surface", "color-surface-raised", "color-surface-hover"];

/*
 * `color-primary` is a fill (buttons, the brand), as in the Fidonis themes;
 * text and icons in the primary hue (links, the active navigation item) use
 * `color-primary-text`, which therefore has to read on every surface. The
 * fill itself only has to stand out as a UI component (3:1, see UI_PAIRS).
 */
const TEXT_PAIRS: readonly [string, string][] = [
  ...SURFACES.flatMap((s): [string, string][] => [
    ["color-text", s],
    ["color-text-muted", s],
    ["color-primary-text", s],
    ["color-highlight", s],
    ["color-info-text", s],
    ["color-success-text", s],
    ["color-warning-text", s],
  ]),
  ["color-on-primary", "color-primary"],
  ["color-on-primary", "color-primary-hover"],
  ["color-primary-text", "color-primary-surface"],
  // The active navigation row and selected choices: ink text on the primary tint.
  ["color-text", "color-primary-surface"],
  ["color-on-accent", "color-accent"],
  ["color-on-danger", "color-danger"],
  ["color-on-danger", "color-danger-hover"],
  ["color-danger", "color-danger-surface"],
  ["color-danger", "color-bg"],
  ["color-danger", "color-surface-raised"],
  ["color-warning-text", "color-warning-surface"],
  ["color-success-text", "color-success-surface"],
  ["color-info-text", "color-info-surface"],
  ["color-neutral-text", "color-neutral-surface"],
  ["color-on-frame-bar", "color-frame-bar"],
  ["color-frame-bar", "color-on-frame-bar"],
  ["color-text", "color-diff-add"],
  ["color-text", "color-diff-remove"],
  ["color-diff-add-strong", "color-diff-add"],
  ["color-diff-remove-strong", "color-diff-remove"],
  ["color-text-inverse", "color-text"],
  ...["g", "t", "h", "k"].map((t): [string, string] => [`color-tier-${t}-text`, `color-tier-${t}-surface`]),
  ...["public", "internal", "partner", "personal", "employee", "confidential", "special", "secret"].map(
    (c): [string, string] => [`color-dc-${c}-text`, `color-dc-${c}-surface`],
  ),
  ...["a", "b", "c", "d", "e", "f"].map((a): [string, string] => [`color-avatar-${a}-text`, `color-avatar-${a}-surface`]),
];

const UI_PAIRS: readonly [string, string][] = [
  ["color-border", "color-bg"],
  ["color-border", "color-surface-raised"],
  ["color-border", "color-surface"],
  ["color-border-strong", "color-surface-raised"],
  ["color-focus", "color-bg"],
  ["color-focus", "color-surface"],
  ["color-focus", "color-surface-raised"],
  ["color-primary", "color-bg"],
  ["color-primary", "color-surface-raised"],
  ["color-danger", "color-surface-raised"],
];

/** Pairs that involve the action colour; an accent preset must keep all of them. */
const ACCENT_TEXT_PAIRS = TEXT_PAIRS.filter(([fg, bg]) => [fg, bg].some((t) => t.startsWith("color-primary") || t === "color-on-primary" || t === "color-highlight"));
const ACCENT_UI_PAIRS = UI_PAIRS.filter(([fg]) => fg.startsWith("color-primary"));

describe("token structure", () => {
  it("has no theme block of its own: the kit switches the theme", () => {
    expect(Object.keys(light).length).toBeGreaterThan(40);
    expect(css).not.toMatch(/data-theme|prefers-color-scheme/u);
  });

  it("follows the kit's light and dark theme", () => {
    expect([light["color-bg"], light["color-surface-raised"], light["color-text"]]).toEqual(["#f3f5f7", "#ffffff", "#0b0e12"]);
    expect(light["color-primary"]).toBe("#0a2f4d");
    expect(light["color-primary-text"]).toBe("#1b5e8c");
    expect(dark["color-bg"]).toBe("#101214");
    expect(dark["color-surface-raised"]).toBe("#17191c");
    expect(dark["color-border-subtle"]).toBe("#272c32");
    expect(dark["color-text"]).toBe("#eef1f4");
    expect(dark["color-primary"]).toBe("#2b6fa8");
    expect(dark["color-on-primary"]).toBe("#ffffff");
    expect(dark["color-primary-text"]).toBe("#4ba5dd");
    expect(dark["color-focus"]).toBe("#4ba5dd");
    expect(dark["color-accent"]).toBe("#d1a33c");
  });

  it("changes only the highlight in the blue preset", () => {
    expect(Object.keys(BLUE)).toEqual(["color-highlight"]);
    expect(blueLight["color-highlight"]).toBe("#1b5e8c");
  });
});

describe.each([
  ["blue accent, light", blueLight],
  ["blue accent, dark", blueDark],
])("%s", (_name, tokens) => {
  it.each(ACCENT_TEXT_PAIRS)("%s on %s meets 4.5:1", (fg, bg) => {
    expect(contrast(tokens[fg] ?? "", tokens[bg] ?? "")).toBeGreaterThanOrEqual(4.5);
  });

  it.each(ACCENT_UI_PAIRS)("%s on %s meets 3:1", (fg, bg) => {
    expect(contrast(tokens[fg] ?? "", tokens[bg] ?? "")).toBeGreaterThanOrEqual(3);
  });
});

describe.each([
  ["light", light],
  ["dark", dark],
  ["light, higher contrast", moreLight],
  ["dark, higher contrast", moreDark],
])("%s theme", (_name, tokens) => {
  it.each(TEXT_PAIRS)("%s on %s meets 4.5:1", (fg, bg) => {
    expect(tokens[fg], fg).toBeDefined();
    expect(tokens[bg], bg).toBeDefined();
    expect(contrast(tokens[fg] ?? "", tokens[bg] ?? "")).toBeGreaterThanOrEqual(4.5);
  });

  it.each(UI_PAIRS)("%s on %s meets 3:1", (fg, bg) => {
    expect(tokens[fg], fg).toBeDefined();
    expect(contrast(tokens[fg] ?? "", tokens[bg] ?? "")).toBeGreaterThanOrEqual(3);
  });
});
