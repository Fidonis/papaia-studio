/**
 * The console's primary colour is the kit's (S-24 Nr. 4, STU-30-A2, PLT-24-A2):
 * the console never sets a value of its own for a kit variable, and its
 * primary roles (`--color-primary`, its hover and the text on it) refer to the
 * kit's variables in the one block of colour roles, so Studio fills its
 * actions in the platform's navy.
 */
import { describe, expect, it } from "vitest";

import tokens from "../src/styles/tokens.css?raw";
import { kitColours } from "./kitTokens";

const STYLES = import.meta.glob<string>("../src/**/*.css", { query: "?raw", import: "default", eager: true });
const SCRIPTS = import.meta.glob<string>("../src/**/*.{ts,tsx}", { query: "?raw", import: "default", eager: true });

/** The kit variables the primary roles refer to. */
const PRIMARY: Readonly<Record<string, string>> = {
  "color-primary": "pk-color-primary",
  "color-primary-hover": "pk-color-primary-hover",
  "color-on-primary": "pk-color-on-primary",
};

describe("kit primary", () => {
  it("is never given a value by the console's stylesheets", () => {
    const own = Object.entries(STYLES).flatMap(([file, css]) =>
      [...css.matchAll(/(?:^|[;{\s])(--pk-[a-z0-9-]+)\s*:/gmu)].map((m) => `${file}: ${m[1] ?? ""}`),
    );
    expect(Object.keys(STYLES).length).toBeGreaterThan(5);
    expect(own).toEqual([]);
  });

  it("is never set by the console's scripts", () => {
    const own = Object.entries(SCRIPTS).filter(([, source]) => /setProperty\(\s*["'`]--pk-/u.test(source)).map(([file]) => file);
    expect(own).toEqual([]);
  });

  it("is what every primary role of the console refers to", () => {
    for (const [role, kit] of Object.entries(PRIMARY)) {
      const values = [...tokens.matchAll(new RegExp(`--${role}:\\s*([^;]+);`, "gu"))].map((m) => (m[1] ?? "").trim());
      // One block: the kit switches the theme, the blue preset keeps the kit's primary.
      expect(values.length, role).toBe(1);
      expect(new Set(values), role).toEqual(new Set([`var(--${kit})`]));
    }
  });

  it("is the platform's navy in the light theme", () => {
    const { light, dark } = kitColours();
    expect(light["pk-color-primary"]).toBe("#0a2f4d");
    expect(dark["pk-color-primary"]).toBe("#2b6fa8");
    expect(tokens).not.toMatch(/#94691c/iu);
  });
});
