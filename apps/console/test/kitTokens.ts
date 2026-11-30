/**
 * The colour values of the vendored kit (`css/tokens.css` of the wheel in
 * kit.lock), for tests that check the console's references to them.
 */
import { existsSync, mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";

import { copyKitAssets } from "../scripts/kit-assets.mjs";

/** The repository root, found from the working directory (vitest runs from the console or the root). */
export function repositoryRoot(): string {
  for (let dir = process.cwd(); ; dir = dirname(dir)) {
    if (existsSync(join(dir, "kit.lock")) && existsSync(join(dir, "apps/console/package.json"))) return dir;
    if (dirname(dir) === dir) throw new Error(`repository root not found above ${process.cwd()}`);
  }
}

export interface KitColours {
  readonly light: Readonly<Record<string, string>>;
  readonly dark: Readonly<Record<string, string>>;
}

function colours(css: string, selector: string): Record<string, string> {
  const start = css.indexOf(selector);
  if (start < 0) throw new Error(`kit tokens: ${selector} not found`);
  const body = css.slice(css.indexOf("{", start) + 1, css.indexOf("}", start));
  const found: Record<string, string> = {};
  for (const match of body.matchAll(/--(pk-(?:color|chart)-[a-z0-9-]+):\s*(#[0-9a-fA-F]{6})\s*;/gu)) {
    found[match[1] ?? ""] = (match[2] ?? "").toLowerCase();
  }
  return found;
}

/** The text of the kit's `css/tokens.css` from the locked wheel. */
export function kitTokensCss(): string {
  const out = mkdtempSync(join(tmpdir(), "kit-tokens-"));
  try {
    const { version } = copyKitAssets({ repo: repositoryRoot(), out });
    return readFileSync(join(out, version, "css", "tokens.css"), "utf-8");
  } finally {
    rmSync(out, { recursive: true, force: true });
  }
}

/** Light and dark colour values of the kit's tokens. */
export function kitColours(): KitColours {
  const css = kitTokensCss();
  return { light: colours(css, ':root[data-theme="light"]'), dark: colours(css, ':root[data-theme="dark"]') };
}
