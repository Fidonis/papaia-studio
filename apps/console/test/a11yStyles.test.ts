/**
 * Style rules from the accessibility review (ADR-0064): meaningful text is at
 * least 12 px (B5), and page-header actions, segmented tabs and filter fields
 * never widen the page at 320 px (A5, B6; WCAG 1.4.10).
 */
import { readdirSync, readFileSync, statSync } from "node:fs";
import { dirname, join } from "node:path";

import { describe, expect, it } from "vitest";

import { kitTokensCss } from "./kitTokens";

import { shorten } from "../src/features/builder/simple/context";

/** The console package directory, found from the working directory (vitest runs from it or the repo root). */
function consoleDir(): string {
  let dir = process.cwd();
  for (;;) {
    const candidate = join(dir, "apps/console");
    try {
      if (statSync(join(candidate, "src/styles/tokens.css")).isFile()) return candidate;
    } catch {
      // not here
    }
    try {
      if (statSync(join(dir, "src/styles/tokens.css")).isFile()) return dir;
    } catch {
      // not here
    }
    const parent = dirname(dir);
    if (parent === dir) throw new Error(`console sources not found above ${process.cwd()}`);
    dir = parent;
  }
}

const SRC = join(consoleDir(), "src");
const BLOCKS = join(consoleDir(), "../../packages/blocks/src");

function cssFiles(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name);
    if (statSync(path).isDirectory()) return cssFiles(path);
    return name.endsWith(".css") ? [path] : [];
  });
}

const read = (path: string): string => readFileSync(path, "utf8");

describe("minimum text size", () => {
  it("keeps the smallest text token at 12 px", () => {
    // The smallest token is the kit's extra-small size, which the kit fixes at 0.75rem.
    const tokens = read(join(SRC, "styles/tokens.css"));
    expect(tokens).toMatch(/--text-2xs:\s*var\(--pk-text-xs\);/u);
    expect(kitTokensCss()).toMatch(/--pk-text-xs:\s*0\.75rem;/u);
  });

  it("uses no literal font size below 12 px in console or block styles", () => {
    const small = /font-size:\s*(0\.[0-6]\d*rem|(?:[0-9]|1[01])px)\b/u;
    const offenders = [...cssFiles(SRC), ...cssFiles(BLOCKS)].flatMap((file) =>
      read(file)
        .split("\n")
        .filter((line) => small.test(line))
        .map((line) => `${file}: ${line.trim()}`),
    );
    expect(offenders).toEqual([]);
  });
});

describe("reflow at 320 px", () => {
  const components = read(join(SRC, "styles/components.css"));

  it("lets page-header actions shrink and wrap on narrow screens", () => {
    expect(components).toMatch(/\.page-header__actions \{[^}]*max-width: 100%/u);
    expect(components).toMatch(/@media \(max-width: 40rem\) \{\s*\.page-header__actions \{ flex-shrink: 1; min-width: 0; \}/u);
  });

  it("wraps segmented tabs and keeps filter fields and selects inside the page", () => {
    expect(components).toMatch(/\.tabs--segmented \.tabs__list \{[^}]*flex-wrap: wrap;[^}]*max-width: 100%/u);
    expect(components).toContain(".filters .field { margin-bottom: 0; min-width: min(12rem, 100%); max-width: 100%; }");
    expect(components).toContain(".field select { max-width: 100%; }");
  });
});

describe("no truncated names (B4)", () => {
  it("wraps sidebar labels and outline block names instead of cutting them off", () => {
    const layout = read(join(SRC, "styles/layout.css"));
    expect(layout).toMatch(/\.sidebar__label \{ min-width: 0; overflow-wrap: anywhere;/u);
    expect(layout).not.toMatch(/\.sidebar__label \{[^}]*nowrap/u);
    const simple = read(join(SRC, "features/builder/simple/simple.css"));
    expect(simple).not.toMatch(/\.simple-outline__block-name span \{[^}]*ellipsis/u);
  });

  it("shortens long block texts at a word, never mid-word", () => {
    expect(shorten("Short title")).toBe("Short title");
    const long = "Störungsmeldung mit Foto und Standort für die Instandhaltung im Werk Nord und Süd";
    const short = shorten(long);
    expect(short.endsWith("…")).toBe(true);
    expect(long.startsWith(short.slice(0, -1))).toBe(true);
    expect(long.charAt(short.length - 1)).toBe(" ");
  });
});

describe("canvas follows the console theme (B9)", () => {
  it("switches the block runtime to dark with the console's data-theme, and keeps light when chosen", () => {
    const blocks = read(join(BLOCKS, "blocks.css"));
    expect(blocks).toContain(':root:not([data-theme="light"]) .pb-root {');
    expect(blocks).toMatch(/:root\[data-theme="dark"\] \.pb-root \{[^}]*--pb-bg: #101214;[^}]*color-scheme: dark;/u);
  });
});

describe("icon-only search button on phones", () => {
  it("hides the word visually but keeps it as the accessible name", () => {
    const layout = read(join(SRC, "styles/layout.css"));
    expect(layout).not.toMatch(/\.topbar__search-text[^{]*\{ display: none; \}/u);
    expect(layout).toMatch(/\.topbar__search-text \{ position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset\(50%\);/u);
  });
});

describe("sticky workspace bar (M4)", () => {
  const simple = read(join(SRC, "features/builder/simple/simple.css"));

  it("keeps save state, undo and submit in view below the top bar", () => {
    expect(simple).toMatch(/\.simple-bar \{\s*position: sticky; top: var\(--topbar-height\);/u);
    expect(simple).toMatch(/\.simple-ws__right \{ position: sticky; top: calc\(var\(--topbar-height\) \+ var\(--simple-bar-height, 0px\)/u);
  });

  it("pads scrolling so focused fields never end up under the bar (WCAG 2.4.11)", () => {
    expect(simple).toContain("html:has(.simple-bar) { scroll-padding-top: calc(var(--topbar-height) + var(--simple-bar-height, 0px) + var(--space-2)); }");
  });
});

describe("code workspace tabs at 1366 px (B7)", () => {
  const builder = read(join(SRC, "features/builder/builder.css"));

  it("wraps the side and centre tabs instead of cutting off the last one", () => {
    expect(builder).toContain(".builder__side .tabs__list, .builder__center .tabs__list { display: flex; flex-wrap: wrap; overflow: visible; }");
    expect(builder).toMatch(/\.builder__side \.tabs \[role="tab"\][^{]*\{[^}]*white-space: normal;/u);
  });
});

describe("compact catalog cards on phones (F8)", () => {
  const catalog = read(join(SRC, "features/catalog/catalog.css"));

  it("tightens cards and leaves owner and version to the details below 40rem", () => {
    const phone = /@media \(max-width: 40rem\) \{([\s\S]*?)\n\}/u.exec(catalog)?.[1] ?? "";
    expect(phone).toContain(".app-card__foot { display: none; }");
    expect(phone).toContain("line-clamp: 2;");
  });
});

describe("the platform frame keeps the kit's look", () => {
  const base = read(join(SRC, "styles/base.css"));
  const OUTSIDE = ":not(:where(.pk-sidebar, .pk-page-header) *)";

  it("lets no rule for a bare element reach the navigation or the page header", () => {
    // The kit's rules sit in cascade layers: any unlayered rule of the console wins over them.
    const bare = base.split("\n").filter((line) => /^(?::is\()?(?:h[1-6]|p|ul|ol|a|button)\b.*\{/u.test(line));
    expect(bare.length).toBeGreaterThanOrEqual(9);
    for (const line of bare) expect(line).toContain(OUTSIDE);
    // A link that looks like a button keeps the button's text colour on its fill.
    const links = bare.filter((line) => /^a\b/u.test(line));
    expect(links).toHaveLength(2);
    for (const line of links) expect(line).toContain(":not(:where(.pk-btn))");
  });
});
