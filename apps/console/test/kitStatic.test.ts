/**
 * Kit static check of the console stylesheets (PLT-24-A2, STU-30-A2, STUDIO-034).
 *
 * The kit is the only source of colours, radii and fonts: the console's own
 * colour, radius, font and shadow variables take their values from the kit's
 * `--pk-*` variables (directly, mixed with `color-mix(in srgb, …)` or scaled
 * with `calc`), no stylesheet writes a colour literal or a font name, and the
 * console ships no font of its own. What stays the console's own is layout:
 * sizes, gaps and the builder's grid, named without the kit's prefix.
 */
import { readdirSync, readFileSync } from "node:fs";
import { join, relative } from "node:path";

import { describe, expect, it } from "vitest";

import { repositoryRoot } from "./kitTokens";

// The test pipeline processes only tokens.css (vitest.config.ts), so the sheets are read from disk.
const ROOT = join(repositoryRoot(), "apps/console");

function sheets(dir: string): string[] {
  return readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
    const path = join(dir, entry.name);
    if (entry.isDirectory()) return sheets(path);
    return entry.name.endsWith(".css") ? [path] : [];
  });
}

const SHEETS: Readonly<Record<string, string>> = Object.fromEntries(
  [...sheets(join(ROOT, "src")), join(ROOT, "public/offline.css")].map((path) => [relative(ROOT, path), readFileSync(path, "utf-8")]),
);
const ALL = SHEETS;

/** The console's variables that carry a colour, a radius, a font or a shadow. */
const DESIGN_VARIABLE = /^--(?:color-|radius|font-(?!features)|shadow-|hero-glow-)/u;
/** A colour or a font name written out: hex, a colour function or a quoted family. */
const LITERAL_COLOUR = /#[0-9a-f]{3,8}\b|\b(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch)\(/iu;
/**
 * The ground of the app sandbox: an app draws on white in both themes, like a
 * page of its own (the sandbox keeps its layout, ticket "out of scope").
 */
const SANDBOX_GROUND = new Set([".runner__frame", ".preview-frame"]);

interface Declaration {
  readonly file: string;
  readonly selector: string;
  readonly property: string;
  readonly value: string;
}

function strip(css: string): string {
  return css.replace(/\/\*[\s\S]*?\*\//gu, "");
}

/** Declarations with the selector of their innermost rule (at-rules unwrapped). */
function declarations(file: string, css: string): Declaration[] {
  const out: Declaration[] = [];
  const stack: string[] = [];
  let buffer = "";
  for (const ch of strip(css)) {
    if (ch === "{") {
      stack.push(buffer.trim());
      buffer = "";
    } else if (ch === "}" || ch === ";") {
      const text = buffer.trim();
      const colon = text.indexOf(":");
      if (colon > 0 && stack.length > 0) {
        out.push({ file, selector: stack[stack.length - 1] ?? "", property: text.slice(0, colon).trim(), value: text.slice(colon + 1).trim() });
      }
      buffer = "";
      if (ch === "}") stack.pop();
    } else {
      buffer += ch;
    }
  }
  return out;
}

const DECLARATIONS = Object.entries(ALL).flatMap(([file, css]) => declarations(file, css));

/**
 * A value made only of kit variables: var(--pk-…), another console colour role
 * (itself checked here), color-mix in srgb, calc, numbers and percentages.
 */
function fromKit(value: string): boolean {
  if (/^999px$|^50%$/u.test(value)) return true; // the round shape, as the kit's own pills
  if (!/var\(--(?:pk-|color-)[a-z0-9-]+\)/u.test(value)) return value === "transparent";
  const rest = value
    .replace(/var\(--(?:pk-|color-)[a-z0-9-]+\)/gu, "")
    .replace(/color-mix\(in srgb,/gu, "")
    .replace(/calc\(/gu, "")
    .replace(/\b(?:transparent|inset)\b/gu, "")
    .replace(/-?\d*\.?\d+(?:%|px|rem|em)?/gu, "")
    .replace(/[\s,()*/+-]/gu, "");
  return rest === "";
}

describe("kit static check of the console stylesheets", () => {
  it("reads every stylesheet of the console", () => {
    expect(Object.keys(ALL).length).toBeGreaterThan(15);
    expect(DECLARATIONS.length).toBeGreaterThan(500);
  });

  it("never gives a kit variable a value", () => {
    expect(DECLARATIONS.filter((d) => d.property.startsWith("--pk-")).map((d) => `${d.file}: ${d.property}`)).toEqual([]);
  });

  it("takes every colour, radius, font and shadow variable from the kit", () => {
    const own = DECLARATIONS.filter((d) => DESIGN_VARIABLE.test(d.property) && !fromKit(d.value)).map((d) => `${d.file}: ${d.property}: ${d.value}`);
    expect(own).toEqual([]);
  });

  it("writes no colour literal outside the variables", () => {
    const own = DECLARATIONS.filter((d) => LITERAL_COLOUR.test(d.value))
      .filter((d) => !(SANDBOX_GROUND.has(d.selector) && d.property === "background" && d.value === "#ffffff"))
      .map((d) => `${d.file}: ${d.selector} { ${d.property}: ${d.value} }`);
    expect(own).toEqual([]);
  });

  it("names no font: every family is a kit variable or a console variable that refers to one", () => {
    const own = DECLARATIONS.filter((d) => d.property === "font-family" || d.property === "font")
      .filter((d) => !/^var\(--(?:pk-font-(?:body|brand|mono)|font-(?:sans|heading|mono|label))\)$/u.test(d.value) && d.value !== "inherit")
      .map((d) => `${d.file}: ${d.selector} { ${d.property}: ${d.value} }`);
    expect(own).toEqual([]);
  });

  it("ships no font of its own and loads no font face", () => {
    expect(Object.entries(ALL).filter(([, css]) => strip(css).includes("@font-face")).map(([file]) => file)).toEqual([]);
    expect(Object.keys(SHEETS).some((file) => file.endsWith("/fonts.css"))).toBe(false);
  });

  it("writes every radius through a variable", () => {
    const own = DECLARATIONS.filter((d) => /^border(?:-[a-z]+)*-radius$/u.test(d.property))
      .filter((d) => !/^(?:0|50%|999px|inherit)$/u.test(d.value) && !/^(?:(?:var\(--(?:pk-)?radius[a-z0-9-]*\)|0)\s*)+$/u.test(d.value))
      .map((d) => `${d.file}: ${d.selector} { ${d.property}: ${d.value} }`);
    expect(own).toEqual([]);
  });
});
