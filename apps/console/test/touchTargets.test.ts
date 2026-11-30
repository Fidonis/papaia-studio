/**
 * Touch targets (ADR-0063): on coarse pointers every control size token is at
 * least 44 px, and the components that are not sized by the tokens carry their
 * own coarse-pointer rule. jsdom does not evaluate media queries against a
 * pointer type, so the style sheets are checked as text.
 */
import { readFileSync } from "node:fs";

import { describe, expect, it } from "vitest";

import tokens from "../src/styles/tokens.css?raw";

// Only tokens.css is processed by the test pipeline (vitest.config.ts); the
// other sheets are read from disk.
const read = (path: string): string => readFileSync(new URL(path, import.meta.url), "utf8");
const catalog = read("../src/features/catalog/catalog.css");
const components = read("../src/styles/components.css");
const layout = read("../src/styles/layout.css");

const REM_PX = 16;
const MIN_PX = 44;

function coarseBlocks(css: string): string[] {
  const out: string[] = [];
  let at = css.indexOf("@media (pointer: coarse)");
  while (at >= 0) {
    let depth = 0;
    let end = at;
    for (let i = css.indexOf("{", at); i < css.length; i += 1) {
      if (css[i] === "{") depth += 1;
      if (css[i] === "}") {
        depth -= 1;
        if (depth === 0) {
          end = i;
          break;
        }
      }
    }
    out.push(css.slice(at, end + 1));
    at = css.indexOf("@media (pointer: coarse)", end);
  }
  return out;
}

describe("touch targets", () => {
  it("defines a 44 px touch target token", () => {
    const match = /--target-touch:\s*([\d.]+)rem/u.exec(tokens);
    expect(match).not.toBeNull();
    expect(Number(match?.[1]) * REM_PX).toBeGreaterThanOrEqual(MIN_PX);
  });

  it("raises every control size to the touch target on coarse pointers", () => {
    const [block] = coarseBlocks(tokens);
    expect(block).toBeDefined();
    for (const size of ["sm", "md", "lg"]) {
      expect(block).toContain(`--control-${size}: var(--target-touch)`);
    }
  });

  it("covers the controls that are not sized by the tokens", () => {
    const rules = coarseBlocks(components).join("\n");
    for (const selector of [".choice", ".combobox__clear", '.tabs [role="tab"]', ".menu__item", ".listbox__option", ".short-id__copy", ".switch::before"]) {
      expect(rules).toContain(selector);
    }
    expect(coarseBlocks(layout).join("\n")).toContain(".sidebar__row");
  });

  it("makes the whole catalog card a link to the app", () => {
    expect(catalog).toMatch(/\.app-card__title a::after\s*\{[^}]*inset:\s*0/u);
    expect(catalog).toContain(".chip {");
    expect(catalog).not.toMatch(/\.chip \{[^}]*min-height:\s*1\.75rem/u);
  });
});
